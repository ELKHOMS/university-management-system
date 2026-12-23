"""Permissions, ownership and the main flows through the web pages."""
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from academics.models import Attendance, Course, Enrollment, ExamResult, Student
from accounts.models import AuditLog

from . import factories as f


class Base(TestCase):
    def setUp(self):
        self.term = f.term()
        self.instr = f.instructor()
        self.other_instr = f.instructor()
        self.course = f.course("CS101")
        self.section = f.section(self.course, self.term, instr=self.instr)
        self.exams = f.standard_exams(self.section)
        self.student = f.student()
        self.enrollment = Enrollment.objects.create(student=self.student, section=self.section)
        self.admin = f.admin()

    def login(self, user):
        self.client.force_login(user)


class AccessTests(Base):
    def test_anonymous_is_sent_to_login(self):
        for url in ("/", "/manage/", "/instructor/", "/student/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/login/", r["Location"])

    def test_roles_are_separated(self):
        matrix = [(self.student.user, ["/manage/", "/instructor/"], ["/student/"]),
                  (self.instr.user, ["/manage/", "/student/"], ["/instructor/"]),
                  (self.admin, ["/student/", "/instructor/"], ["/manage/", "/manage/students/", "/manage/audit/"])]
        for user, denied, allowed in matrix:
            self.login(user)
            for url in denied:
                self.assertEqual(self.client.get(url).status_code, 403, (user.role, url))
            for url in allowed:
                self.assertEqual(self.client.get(url).status_code, 200, (user.role, url))

    def test_root_redirects_by_role(self):
        for user, target in ((self.admin, "/manage/"), (self.instr.user, "/instructor/"), (self.student.user, "/student/")):
            self.login(user)
            self.assertEqual(self.client.get("/")["Location"], target)

    def test_instructor_cannot_open_another_instructors_section(self):
        self.login(self.other_instr.user)
        for name in ("section", "attendance", "roster"):
            self.assertEqual(self.client.get(reverse(f"instructor:{name}", args=[self.section.pk])).status_code, 404)
        r = self.client.post(reverse("instructor:marks", args=[self.section.pk, self.exams[0].pk]),
                             {f"mark_{self.enrollment.pk}": "20"})
        self.assertEqual(r.status_code, 404)
        self.assertFalse(ExamResult.objects.exists())

    def test_student_cannot_drop_someone_elses_registration(self):
        self.login(f.student().user)
        r = self.client.post(reverse("student:drop", args=[self.enrollment.pk]))
        self.assertEqual(r.status_code, 404)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.status, "enrolled")

    def test_login_and_failed_login_are_audited(self):
        self.client.post("/login/", {"username": self.student.user.username, "password": "wrong"})
        self.client.post("/login/", {"username": self.student.user.username, "password": f.PW})
        self.assertTrue(AuditLog.objects.filter(action="login_failed").exists())
        self.assertTrue(AuditLog.objects.filter(action="login", user=self.student.user).exists())


class InstructorFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.instr.user)

    def test_marks_attendance_and_finalize(self):
        for ex, v in zip(self.exams, ("18", "40", "70")):
            r = self.client.post(reverse("instructor:marks", args=[self.section.pk, ex.pk]),
                                 {f"mark_{self.enrollment.pk}": v})
            self.assertEqual(r.status_code, 302)
        self.assertEqual(ExamResult.objects.count(), 3)
        r = self.client.post(reverse("instructor:attendance", args=[self.section.pk]),
                             {"date": "2026-10-04", "topic": "Loops", f"status_{self.enrollment.pk}": "late"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Attendance.objects.get().status, "late")
        page = self.client.get(reverse("instructor:section", args=[self.section.pk]))
        self.assertContains(page, "Loops")
        self.client.post(reverse("instructor:finalize", args=[self.section.pk]))
        self.enrollment.refresh_from_db()
        # 9 + 24 + 42 = 75 -> B
        self.assertEqual((self.enrollment.final_mark, self.enrollment.letter), (Decimal("75.00"), "B"))
        self.assertEqual(self.student.user.notifications.count(), 1)

    def test_invalid_mark_is_rejected_without_saving(self):
        r = self.client.post(reverse("instructor:marks", args=[self.section.pk, self.exams[0].pk]),
                             {f"mark_{self.enrollment.pk}": "25"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "between 0 and 20")
        r = self.client.post(reverse("instructor:marks", args=[self.section.pk, self.exams[0].pk]),
                             {f"mark_{self.enrollment.pk}": "abc"})
        self.assertContains(r, "must be numbers")
        self.assertFalse(ExamResult.objects.exists())

    def test_attendance_outside_term_rejected(self):
        self.client.post(reverse("instructor:attendance", args=[self.section.pk]),
                         {"date": "2030-01-01", f"status_{self.enrollment.pk}": "present"})
        self.assertFalse(Attendance.objects.exists())

    def test_assessment_weights_cannot_pass_100(self):
        r = self.client.post(reverse("instructor:exam_create", args=[self.section.pk]),
                             {"title": "Bonus", "kind": "quiz", "date": "2026-11-01", "max_mark": "10", "weight": "5"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.section.exams.count(), 3)

    def test_roster_export_is_excel(self):
        r = self.client.get(reverse("instructor:roster", args=[self.section.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))


class StudentFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.student.user)

    def test_register_and_drop_through_pages(self):
        other = f.section(f.course("MA101"), self.term, meetings=((2, 9),))
        page = self.client.get(reverse("student:register"))
        self.assertContains(page, "MA101")
        self.client.post(reverse("student:enroll", args=[other.pk]))
        e = Enrollment.objects.get(student=self.student, section=other)
        self.client.post(reverse("student:drop", args=[e.pk]))
        e.refresh_from_db()
        self.assertEqual(e.status, "dropped")

    def test_register_shows_the_rule_that_blocks(self):
        clash = f.section(f.course("MA102"), self.term, meetings=((0, 9),))  # same slot as CS101
        page = self.client.get(reverse("student:register"))
        self.assertContains(page, "Time clash with CS101")
        self.client.post(reverse("student:enroll", args=[clash.pk]))
        self.assertFalse(Enrollment.objects.filter(section=clash).exists())

    def test_pages_and_transcript(self):
        ExamResult.objects.create(exam=self.exams[0], enrollment=self.enrollment, mark=Decimal("16"))
        for name in ("dashboard", "timetable", "grades", "attendance"):
            self.assertEqual(self.client.get(reverse(f"student:{name}")).status_code, 200)
        self.assertContains(self.client.get(reverse("student:grades")), "80.00")  # 16/20 so far
        pdf = self.client.get(reverse("student:transcript"))
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))


class AdminFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.login(self.admin)

    def test_create_student_with_account(self):
        r = self.client.post(reverse("manage:student_create"), {
            "first_name": "Laila", "last_name": "Zaki", "email": "LAILA@example.com", "username": "laila",
            "password": "An0ther-strong-pass", "department": f.dept().pk, "student_number": "S99999",
            "enrollment_year": 2026, "status": "active"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        s = Student.objects.get(student_number="S99999")
        self.assertEqual((s.user.role, s.user.email), ("student", "laila@example.com"))
        self.assertTrue(self.client.login(username="laila", password="An0ther-strong-pass"))

    def test_duplicate_email_and_weak_password_rejected(self):
        r = self.client.post(reverse("manage:student_create"), {
            "first_name": "X", "last_name": "Y", "email": self.student.user.email, "username": "xy",
            "password": "123", "department": f.dept().pk, "student_number": "S1", "enrollment_year": 2026,
            "status": "active"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("email", r.context["form"].errors)
        self.assertIn("password", r.context["form"].errors)

    def test_prerequisite_loop_rejected(self):
        b = f.course("CS201", prereqs=[self.course])
        r = self.client.post(reverse("manage:course_update", args=[self.course.pk]), {
            "code": "CS101", "title": "Intro", "department": self.course.department.pk, "credits": 3,
            "prerequisites": [b.pk]})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "loop")

    def test_protected_delete_shows_message(self):
        r = self.client.post(reverse("manage:course_delete", args=[self.course.pk]), follow=True)
        self.assertContains(r, "still used")
        self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())

    def test_crud_changes_are_audited(self):
        self.client.post(reverse("manage:department_create"), {"code": "EE", "name": "Electrical"})
        log = AuditLog.objects.filter(action="create", object_type="Department").latest("created_at")
        self.assertEqual(log.user, self.admin)

    def test_search_filter_and_exports(self):
        r = self.client.get(reverse("manage:student_list"), {"q": self.student.student_number})
        self.assertContains(r, self.student.student_number)
        r = self.client.get(reverse("manage:export_enrolments"), {"term": self.term.pk})
        self.assertTrue(r.content.startswith(b"PK"))
        r = self.client.get(reverse("manage:student_transcript", args=[self.student.pk]))
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_dashboard_flags_low_attendance(self):
        for i in range(4):
            Attendance.objects.create(session=self.section.sessions.create(date=date(2026, 9, 10 + i)),
                                      enrollment=self.enrollment, status="absent" if i else "present")
        self.assertContains(self.client.get(reverse("manage:dashboard")), "CS101 25%")


class SeedTests(TestCase):
    def test_seed_demo_runs(self):
        from django.core.management import call_command
        call_command("seed_demo", students=30, verbosity=0)
        self.assertEqual(Student.objects.count(), 30)
        self.assertTrue(Enrollment.objects.filter(status="completed").exists())
        self.assertTrue(Attendance.objects.exists())


class LockoutTests(TestCase):
    def test_account_locks_after_five_failures(self):
        s = f.student()
        for _ in range(5):
            self.client.post("/login/", {"username": s.user.username, "password": "wrong"})
        r = self.client.post("/login/", {"username": s.user.username, "password": f.PW})
        self.assertContains(r, "Too many failed attempts")
        self.assertNotIn("_auth_user_id", self.client.session)
        other = f.student()  # other accounts are not affected
        r = self.client.post("/login/", {"username": other.user.username, "password": f.PW})
        self.assertEqual(r.status_code, 302)
