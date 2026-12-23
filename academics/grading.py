"""Grading scale, final marks and GPA.

Scale (common in Egyptian and US universities, 4.0 points):
A 90+ 4.0 · A- 85 3.7 · B+ 80 3.3 · B 75 3.0 · B- 70 2.7 · C+ 65 2.3 · C 60 2.0 · D 50 1.0 · F below 50 0.0

* Final mark = sum over exams of weight% x (mark / max mark). A missing mark counts as 0
  once grades are finalized; before that, the running mark uses only graded exams.
* Term GPA = sum(points x credits) / sum(credits) over completed courses in the term.
* Cumulative GPA (CGPA): if a course was taken more than once, only the latest attempt counts.
* Academic standing: CGPA below 2.0 is probation.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

SCALE = [(Decimal(90), "A", Decimal("4.0")), (Decimal(85), "A-", Decimal("3.7")), (Decimal(80), "B+", Decimal("3.3")),
         (Decimal(75), "B", Decimal("3.0")), (Decimal(70), "B-", Decimal("2.7")), (Decimal(65), "C+", Decimal("2.3")),
         (Decimal(60), "C", Decimal("2.0")), (Decimal(50), "D", Decimal("1.0")), (Decimal(0), "F", Decimal("0.0"))]
PROBATION_BELOW = Decimal("2.0")


def letter_for(mark: Decimal) -> tuple[str, Decimal]:
    for floor, letter, points in SCALE:
        if mark >= floor:
            return letter, points
    return "F", Decimal("0.0")


def final_mark(enrollment, finalized: bool = False) -> Decimal | None:
    """Weighted mark out of 100. ``None`` when nothing is graded yet (and not finalizing)."""
    results = {r.exam_id: r.mark for r in enrollment.results.all()}
    total = Decimal(0)
    graded_weight = Decimal(0)
    for exam in enrollment.section.exams.all():
        if exam.id in results:
            total += exam.weight * results[exam.id] / exam.max_mark
            graded_weight += exam.weight
    if not finalized:
        if graded_weight == 0:
            return None
        total = total * 100 / graded_weight  # running mark on what has been graded so far
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def gpa(enrollments) -> Decimal | None:
    """GPA over completed enrollments, latest attempt per course."""
    latest = {}
    for e in sorted(enrollments, key=lambda e: e.section.term.start_date):
        if e.status == "completed" and e.grade_points is not None:
            latest[e.section.course_id] = e
    credits = sum(e.section.course.credits for e in latest.values())
    if not credits:
        return None
    points = sum(e.grade_points * e.section.course.credits for e in latest.values())
    return (points / credits).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def earned_credits(enrollments) -> int:
    passed = {e.section.course_id: e.section.course.credits for e in enrollments if e.passed}
    return sum(passed.values())
