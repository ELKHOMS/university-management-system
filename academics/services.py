"""Business rules: enrolment checks, grading, attendance. Views call these;
they raise ``RuleError`` with a message that can be shown to the user."""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from accounts import audit
from accounts.models import Notification

from . import grading
from .models import Attendance, ClassSession, Enrollment, Exam, ExamResult, Section, Student

MAX_CREDITS = 18


class RuleError(Exception):
    pass


def term_load(student: Student, term) -> list[Enrollment]:
    return list(student.enrollments.filter(section__term=term).exclude(status=Enrollment.Status.DROPPED)
                .select_related("section__course").prefetch_related("section__meetings"))


def check_enrollment(student: Student, section: Section) -> None:
    if student.status != Student.Status.ACTIVE:
        raise RuleError("Only active students can register.")
    if not section.term.registration_open:
        raise RuleError(f"Registration for {section.term} is closed.")
    load = term_load(student, section.term)
    if any(e.section_id == section.id for e in load):
        raise RuleError("You are already registered in this section.")
    if any(e.section.course_id == section.course_id for e in load):
        raise RuleError(f"You are already taking {section.course.code} this term.")
    if student.enrollments.filter(status=Enrollment.Status.ENROLLED, section__course=section.course).exists():
        raise RuleError(f"You are currently taking {section.course.code}; register again only if you need to retake it.")
    history = student.enrollments.filter(status=Enrollment.Status.COMPLETED).select_related("section__course")
    if any(e.section.course_id == section.course_id and e.passed for e in history):
        raise RuleError(f"You have already passed {section.course.code}.")
    passed = {e.section.course_id for e in history if e.passed}
    missing = [c.code for c in section.course.prerequisites.all() if c.id not in passed]
    if missing:
        raise RuleError(f"Missing prerequisite(s): {', '.join(missing)}.")
    if section.seats_left <= 0:
        raise RuleError("This section is full.")
    credits = sum(e.section.course.credits for e in load) + section.course.credits
    if credits > MAX_CREDITS:
        raise RuleError(f"This would bring you to {credits} credits; the limit is {MAX_CREDITS} per term.")
    for e in load:
        for m in e.section.meetings.all():
            for new in section.meetings.all():
                if m.overlaps(new):
                    raise RuleError(f"Time clash with {e.section.course.code} on {m.get_day_display()} "
                                    f"{m.start_time:%H:%M}-{m.end_time:%H:%M}.")


@transaction.atomic
def enroll(student: Student, section: Section) -> Enrollment:
    section = Section.objects.select_for_update().get(pk=section.pk)  # seat check under a row lock
    check_enrollment(student, section)
    enrollment, created = Enrollment.objects.get_or_create(student=student, section=section)
    if not created:  # re-enrolling after a drop
        enrollment.status = Enrollment.Status.ENROLLED
        enrollment.save(update_fields=["status"])
    audit.log("enroll", enrollment, f"{student.student_number} enrolled in {section}")
    return enrollment


def drop(enrollment: Enrollment) -> None:
    enrollment = Enrollment.objects.select_related("section__term", "student").get(pk=enrollment.pk)
    if not enrollment.section.term.registration_open:
        raise RuleError("The add/drop period for this term is over.")
    if enrollment.status != Enrollment.Status.ENROLLED:
        raise RuleError("Only active registrations can be dropped.")
    enrollment.status = Enrollment.Status.DROPPED
    enrollment.save(update_fields=["status"])
    audit.log("drop", enrollment, f"{enrollment.student.student_number} dropped {enrollment.section}")


@transaction.atomic
def record_marks(exam: Exam, marks: dict[int, Decimal | None]) -> int:
    """marks: enrollment id -> mark (None clears it). Returns the number saved."""
    if exam.section.grades_finalized:
        raise RuleError("Grades for this section are finalized.")
    valid = set(exam.section.enrollments.filter(status=Enrollment.Status.ENROLLED).values_list("id", flat=True))
    saved = 0
    for enrollment_id, mark in marks.items():
        if enrollment_id not in valid:
            raise RuleError("A mark was given for a student who is not in this section.")
        if mark is None:
            ExamResult.objects.filter(exam=exam, enrollment_id=enrollment_id).delete()
            continue
        if mark < 0 or mark > exam.max_mark:
            raise RuleError(f"Marks must be between 0 and {exam.max_mark}.")
        ExamResult.objects.update_or_create(exam=exam, enrollment_id=enrollment_id, defaults={"mark": mark})
        saved += 1
    audit.log("marks", exam, f"{saved} marks saved for {exam}")
    return saved


@transaction.atomic
def finalize_grades(section: Section) -> int:
    weights = sum((e.weight for e in section.exams.all()), Decimal(0))
    if weights != 100:
        raise RuleError(f"Assessment weights add up to {weights}%, they must total 100% before finalizing.")
    if section.grades_finalized:
        raise RuleError("Grades are already finalized.")
    count = 0
    for e in section.enrollments.filter(status=Enrollment.Status.ENROLLED).prefetch_related("results"):
        mark = grading.final_mark(e, finalized=True)
        e.final_mark = mark
        e.letter, e.grade_points = grading.letter_for(mark)
        e.status = Enrollment.Status.COMPLETED
        e.save(update_fields=["final_mark", "letter", "grade_points", "status"])
        Notification.objects.create(user=e.student.user, title=f"Final grade for {section.course.code}: {e.letter}",
                                    body=f"Your final mark in {section.course} is {mark}.", link="/student/grades/")
        count += 1
    section.grades_finalized = True
    section.save(update_fields=["grades_finalized"])
    audit.log("finalize", section, f"Grades finalized for {section} ({count} students)")
    return count


@transaction.atomic
def take_attendance(section: Section, date, statuses: dict[int, str], topic: str = "") -> ClassSession:
    valid = set(section.enrollments.filter(status=Enrollment.Status.ENROLLED).values_list("id", flat=True))
    if set(statuses) - valid:
        raise RuleError("Attendance was given for a student who is not in this section.")
    allowed = set(Attendance.Status.values)
    if any(s not in allowed for s in statuses.values()):
        raise RuleError("Unknown attendance status.")
    session, _ = ClassSession.objects.update_or_create(section=section, date=date, defaults={"topic": topic})
    for enrollment_id, status in statuses.items():
        Attendance.objects.update_or_create(session=session, enrollment_id=enrollment_id, defaults={"status": status})
    audit.log("attendance", session, f"Attendance for {section} on {date}")
    return session


def attendance_rate(enrollment: Enrollment) -> float | None:
    """Share of sessions attended (present or late; excused sessions are not counted)."""
    rows = list(enrollment.attendance.exclude(status=Attendance.Status.EXCUSED).values_list("status", flat=True))
    if not rows:
        return None
    return sum(s in (Attendance.Status.PRESENT, Attendance.Status.LATE) for s in rows) / len(rows)
