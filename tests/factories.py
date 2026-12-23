from datetime import date, time
from decimal import Decimal

from django.contrib.auth import get_user_model

from academics.models import Course, Department, Exam, Instructor, Meeting, Section, Student, Term

User = get_user_model()
PW = "Str0ng-pass-123"
_n = {"i": 0}


def _next():
    _n["i"] += 1
    return _n["i"]


def dept(code="CS"):
    return Department.objects.get_or_create(code=code, defaults={"name": f"{code} department"})[0]


def user(role, username=None, **kw):
    i = _next()
    u = User(username=username or f"{role}{i}", email=f"{role}{i}@example.com", role=role, first_name=role.title(),
             last_name=str(i), **kw)
    u.set_password(PW)
    u.save()
    return u


def admin():
    return user("admin")


def instructor(department=None):
    return Instructor.objects.create(user=user("instructor"), department=department or dept())


def student(department=None, number=None):
    i = _next()
    return Student.objects.create(user=user("student"), department=department or dept(),
                                  student_number=number or f"S{i:05d}", enrollment_year=2024)


def term(name="Fall 2026", start=date(2026, 9, 1), end=date(2027, 1, 15), current=True, open_=True):
    return Term.objects.create(name=name, start_date=start, end_date=end, is_current=current, registration_open=open_)


def course(code, credits=3, prereqs=(), department=None):
    c = Course.objects.create(code=code, title=f"Course {code}", department=department or dept(), credits=credits)
    c.prerequisites.set(prereqs)
    return c


def section(c, t, instr=None, capacity=30, meetings=((0, 9),), number="01"):
    s = Section.objects.create(course=c, term=t, instructor=instr, capacity=capacity, number=number)
    for day, hour in meetings:
        Meeting.objects.create(section=s, day=day, start_time=time(hour), end_time=time(hour + 1, 30))
    return s


def standard_exams(s):
    spec = [("Quiz", "quiz", 10, 20), ("Midterm", "midterm", 30, 50), ("Final", "final", 60, 100)]
    return [Exam.objects.create(section=s, title=t, kind=k, weight=Decimal(w), max_mark=Decimal(m), date=date(2026, 10, 1))
            for t, k, w, m in spec]
