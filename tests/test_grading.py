from datetime import date
from decimal import Decimal

from django.test import TestCase

from academics import grading, services
from academics.models import Enrollment, ExamResult

from . import factories as f


class LetterScaleTests(TestCase):
    def test_boundaries(self):
        cases = {100: ("A", "4.0"), 90: ("A", "4.0"), Decimal("89.99"): ("A-", "3.7"), 85: ("A-", "3.7"),
                 80: ("B+", "3.3"), 75: ("B", "3.0"), 70: ("B-", "2.7"), 65: ("C+", "2.3"), 60: ("C", "2.0"),
                 50: ("D", "1.0"), Decimal("49.99"): ("F", "0.0"), 0: ("F", "0.0")}
        for mark, (letter, points) in cases.items():
            self.assertEqual(grading.letter_for(Decimal(mark)), (letter, Decimal(points)), mark)


class FinalMarkTests(TestCase):
    def setUp(self):
        t = f.term()
        self.section = f.section(f.course("CS101"), t)
        self.exams = f.standard_exams(self.section)  # quiz /20 10%, midterm /50 30%, final /100 60%
        self.e = Enrollment.objects.create(student=f.student(), section=self.section)

    def mark(self, exam, value):
        ExamResult.objects.create(exam=exam, enrollment=self.e, mark=Decimal(value))

    def test_nothing_graded(self):
        self.assertIsNone(grading.final_mark(self.e))

    def test_running_mark_scales_to_graded_weight(self):
        self.mark(self.exams[0], 15)  # 75% on 10%
        self.mark(self.exams[1], 40)  # 80% on 30%
        # (7.5 + 24) / 40 * 100 = 78.75
        self.assertEqual(grading.final_mark(self.e), Decimal("78.75"))

    def test_finalized_counts_missing_as_zero(self):
        self.mark(self.exams[0], 20)
        self.mark(self.exams[1], 50)
        self.assertEqual(grading.final_mark(self.e, finalized=True), Decimal("40.00"))

    def test_full_weighted_mark(self):
        for ex, v in zip(self.exams, (18, 41, 77)):
            self.mark(ex, v)
        # 9 + 24.6 + 46.2 = 79.8
        self.assertEqual(grading.final_mark(self.e, finalized=True), Decimal("79.80"))


class GpaTests(TestCase):
    def test_gpa_weights_by_credits_and_uses_latest_attempt(self):
        s = f.student()
        t1 = f.term("Fall 2025", current=False, open_=False, start=date(2025, 9, 1), end=date(2026, 1, 10))
        t2 = f.term("Spring 2026", current=False, open_=False, start=date(2026, 2, 1), end=date(2026, 6, 10))
        a, b = f.course("CS101", credits=3), f.course("MA101", credits=4)
        Enrollment.objects.create(student=s, section=f.section(a, t1), status="completed", letter="F",
                                  grade_points=Decimal("0.0"), final_mark=40)
        Enrollment.objects.create(student=s, section=f.section(b, t1), status="completed", letter="B",
                                  grade_points=Decimal("3.0"), final_mark=76)
        Enrollment.objects.create(student=s, section=f.section(a, t2), status="completed", letter="A",
                                  grade_points=Decimal("4.0"), final_mark=92)
        ens = list(s.enrollments.select_related("section__term", "section__course"))
        # retake replaces the F: (4.0*3 + 3.0*4) / 7 = 3.43
        self.assertEqual(grading.gpa(ens), Decimal("3.43"))
        self.assertEqual(grading.earned_credits(ens), 7)

    def test_no_completed_courses(self):
        self.assertIsNone(grading.gpa([]))


class FinalizeTests(TestCase):
    def setUp(self):
        self.section = f.section(f.course("CS101"), f.term())
        self.exams = f.standard_exams(self.section)
        self.student = f.student()
        self.e = Enrollment.objects.create(student=self.student, section=self.section)

    def test_finalize_sets_grades_and_notifies(self):
        for ex, v in zip(self.exams, (20, 45, 88)):
            ExamResult.objects.create(exam=ex, enrollment=self.e, mark=v)
        self.assertEqual(services.finalize_grades(self.section), 1)
        self.e.refresh_from_db()
        self.section.refresh_from_db()
        self.assertEqual((self.e.status, self.e.final_mark, self.e.letter), ("completed", Decimal("89.80"), "A-"))
        self.assertTrue(self.section.grades_finalized)
        self.assertEqual(self.student.user.notifications.count(), 1)
        with self.assertRaises(services.RuleError):
            services.record_marks(self.exams[0], {self.e.id: Decimal(5)})

    def test_weights_must_total_100(self):
        self.exams[2].delete()
        with self.assertRaisesMessage(services.RuleError, "40"):
            services.finalize_grades(self.section)

    def test_marks_are_range_checked(self):
        with self.assertRaises(services.RuleError):
            services.record_marks(self.exams[0], {self.e.id: Decimal(25)})  # quiz is out of 20
        with self.assertRaises(services.RuleError):
            services.record_marks(self.exams[0], {self.e.id + 999: Decimal(5)})  # not in the section
