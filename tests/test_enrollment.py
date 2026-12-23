from datetime import date
from decimal import Decimal

from django.test import TestCase

from academics import services
from academics.models import Enrollment

from . import factories as f


class EnrollmentRuleTests(TestCase):
    def setUp(self):
        self.term = f.term()
        self.student = f.student()
        self.intro = f.course("CS101")
        self.ds = f.course("CS201", prereqs=[self.intro])

    def test_happy_path_and_audit(self):
        s = f.section(self.intro, self.term)
        e = services.enroll(self.student, s)
        self.assertEqual(e.status, "enrolled")
        self.assertEqual(s.enrolled_count, 1)
        from accounts.models import AuditLog
        self.assertTrue(AuditLog.objects.filter(action="enroll").exists())

    def test_closed_registration(self):
        self.term.registration_open = False
        self.term.save()
        with self.assertRaisesMessage(services.RuleError, "closed"):
            services.enroll(self.student, f.section(self.intro, self.term))

    def test_inactive_student(self):
        self.student.status = "suspended"
        self.student.save()
        with self.assertRaisesMessage(services.RuleError, "active"):
            services.enroll(self.student, f.section(self.intro, self.term))

    def test_missing_prerequisite_then_passed(self):
        s = f.section(self.ds, self.term)
        with self.assertRaisesMessage(services.RuleError, "CS101"):
            services.enroll(self.student, s)
        old = f.term("Spring 2026", current=False, open_=False, start=date(2026, 2, 1), end=date(2026, 6, 1))
        Enrollment.objects.create(student=self.student, section=f.section(self.intro, old), status="completed",
                                  letter="C", grade_points=Decimal("2.0"), final_mark=61)
        services.enroll(self.student, s)

    def test_failed_prerequisite_does_not_count(self):
        old = f.term("Spring 2026", current=False, open_=False, start=date(2026, 2, 1), end=date(2026, 6, 1))
        Enrollment.objects.create(student=self.student, section=f.section(self.intro, old), status="completed",
                                  letter="F", grade_points=Decimal("0"), final_mark=30)
        with self.assertRaises(services.RuleError):
            services.enroll(self.student, f.section(self.ds, self.term))
        services.enroll(self.student, f.section(self.intro, self.term))  # retaking a failed course is allowed

    def test_already_passed(self):
        old = f.term("Spring 2026", current=False, open_=False, start=date(2026, 2, 1), end=date(2026, 6, 1))
        Enrollment.objects.create(student=self.student, section=f.section(self.intro, old), status="completed",
                                  letter="B", grade_points=Decimal("3.0"), final_mark=77)
        with self.assertRaisesMessage(services.RuleError, "already passed"):
            services.enroll(self.student, f.section(self.intro, self.term))

    def test_duplicate_and_same_course_other_section(self):
        s1 = f.section(self.intro, self.term, number="01", meetings=((0, 9),))
        s2 = f.section(self.intro, self.term, number="02", meetings=((1, 9),))
        services.enroll(self.student, s1)
        with self.assertRaisesMessage(services.RuleError, "already registered"):
            services.enroll(self.student, s1)
        with self.assertRaisesMessage(services.RuleError, "already taking"):
            services.enroll(self.student, s2)

    def test_capacity(self):
        s = f.section(self.intro, self.term, capacity=1)
        services.enroll(f.student(), s)
        with self.assertRaisesMessage(services.RuleError, "full"):
            services.enroll(self.student, s)

    def test_time_clash(self):
        services.enroll(self.student, f.section(self.intro, self.term, meetings=((0, 9),)))
        other = f.section(f.course("MA101"), self.term, meetings=((0, 10),))  # 10:00 overlaps 9:00-10:30
        with self.assertRaisesMessage(services.RuleError, "clash"):
            services.enroll(self.student, other)
        services.enroll(self.student, f.section(f.course("MA102"), self.term, meetings=((0, 11),)))  # back to back ok

    def test_credit_limit(self):
        for i, hour in enumerate((8, 10, 12, 14, 16, 18)):
            services.enroll(self.student, f.section(f.course(f"X{i}"), self.term, meetings=((i % 5, hour),)))
        self.assertEqual(sum(e.section.course.credits for e in services.term_load(self.student, self.term)), 18)
        with self.assertRaisesMessage(services.RuleError, "21 credits"):
            services.enroll(self.student, f.section(f.course("X9"), self.term, meetings=((6, 8),)))

    def test_drop_frees_seat_and_reenroll(self):
        s = f.section(self.intro, self.term, capacity=1)
        e = services.enroll(self.student, s)
        services.drop(e)
        self.assertEqual(s.seats_left, 1)
        services.enroll(self.student, s)
        e.refresh_from_db()
        self.assertEqual(e.status, "enrolled")
        self.assertEqual(Enrollment.objects.count(), 1)

    def test_drop_after_period(self):
        e = services.enroll(self.student, f.section(self.intro, self.term))
        self.term.registration_open = False
        self.term.save()
        with self.assertRaisesMessage(services.RuleError, "add/drop"):
            services.drop(e)


class AttendanceTests(TestCase):
    def test_rate_ignores_excused(self):
        t = f.term()
        s = f.section(f.course("CS101"), t)
        e = Enrollment.objects.create(student=f.student(), section=s)
        for i, status in enumerate(["present", "late", "absent", "excused", "present"]):
            services.take_attendance(s, date(2026, 9, 10 + i), {e.id: status})
        self.assertAlmostEqual(services.attendance_rate(e), 3 / 4)

    def test_rejects_unknown_student_and_status(self):
        s = f.section(f.course("CS101"), f.term())
        e = Enrollment.objects.create(student=f.student(), section=s)
        with self.assertRaises(services.RuleError):
            services.take_attendance(s, date(2026, 9, 10), {e.id + 50: "present"})
        with self.assertRaises(services.RuleError):
            services.take_attendance(s, date(2026, 9, 10), {e.id: "asleep"})
