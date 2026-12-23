from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

DAYS = [(0, "Sunday"), (1, "Monday"), (2, "Tuesday"), (3, "Wednesday"), (4, "Thursday"), (5, "Friday"), (6, "Saturday")]


class Department(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"


class Instructor(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="instructor")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="instructors")
    title = models.CharField(max_length=60, default="Lecturer")
    office = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["user__last_name", "user__first_name"]

    def __str__(self):
        return f"{self.title} {self.user.get_full_name()}"


class Student(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        GRADUATED = "graduated", "Graduated"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="student")
    student_number = models.CharField(max_length=20, unique=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="students")
    enrollment_year = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["student_number"]

    def __str__(self):
        return f"{self.student_number} · {self.user.get_full_name()}"


class Term(models.Model):
    name = models.CharField(max_length=40, unique=True)  # e.g. "Fall 2025"
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)
    registration_open = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]

    def clean(self):
        if self.end_date and self.start_date and self.end_date <= self.start_date:
            raise ValidationError("The term must end after it starts.")

    def save(self, *args, **kwargs):
        if self.is_current:  # only one current term
            Term.objects.exclude(pk=self.pk).filter(is_current=True).update(is_current=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Course(models.Model):
    code = models.CharField(max_length=12, unique=True)
    title = models.CharField(max_length=160)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="courses")
    credits = models.PositiveSmallIntegerField(default=3)
    description = models.TextField(blank=True)
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="required_for")

    class Meta:
        ordering = ["code"]

    def clean(self):
        if self.credits < 1 or self.credits > 6:
            raise ValidationError({"credits": "Credits must be between 1 and 6."})

    def __str__(self):
        return f"{self.code} {self.title}"


class Section(models.Model):
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="sections")
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name="sections")
    instructor = models.ForeignKey(Instructor, on_delete=models.SET_NULL, null=True, blank=True, related_name="sections")
    number = models.CharField(max_length=5, default="01")
    capacity = models.PositiveIntegerField(default=40)
    room = models.CharField(max_length=40, blank=True)
    grades_finalized = models.BooleanField(default=False)

    class Meta:
        ordering = ["term", "course__code", "number"]
        constraints = [models.UniqueConstraint(fields=["course", "term", "number"], name="unique_section")]

    def __str__(self):
        return f"{self.course.code}-{self.number} ({self.term})"

    @property
    def enrolled_count(self) -> int:
        return self.enrollments.exclude(status=Enrollment.Status.DROPPED).count()

    @property
    def seats_left(self) -> int:
        return max(self.capacity - self.enrolled_count, 0)

    def schedule_text(self) -> str:
        return ", ".join(f"{m.get_day_display()[:3]} {m.start_time:%H:%M}-{m.end_time:%H:%M}" for m in self.meetings.all())


class Meeting(models.Model):
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="meetings")
    day = models.PositiveSmallIntegerField(choices=DAYS)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["day", "start_time"]

    def clean(self):
        if self.end_time <= self.start_time:
            raise ValidationError("A class must end after it starts.")

    def overlaps(self, other: "Meeting") -> bool:
        return self.day == other.day and self.start_time < other.end_time and other.start_time < self.end_time


class Enrollment(models.Model):
    class Status(models.TextChoices):
        ENROLLED = "enrolled", "Enrolled"
        DROPPED = "dropped", "Dropped"
        COMPLETED = "completed", "Completed"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="enrollments")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ENROLLED)
    final_mark = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    letter = models.CharField(max_length=2, blank=True)
    grade_points = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["section__term", "section__course__code"]
        constraints = [models.UniqueConstraint(fields=["student", "section"], name="unique_enrollment")]

    def __str__(self):
        return f"{self.student.student_number} in {self.section}"

    @property
    def passed(self) -> bool:
        return self.status == self.Status.COMPLETED and self.letter not in ("", "F")


class Exam(models.Model):
    class Kind(models.TextChoices):
        QUIZ = "quiz", "Quiz"
        ASSIGNMENT = "assignment", "Assignment"
        MIDTERM = "midterm", "Midterm"
        FINAL = "final", "Final exam"
        PROJECT = "project", "Project"

    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="exams")
    title = models.CharField(max_length=80)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    date = models.DateField()
    max_mark = models.DecimalField(max_digits=6, decimal_places=2, default=100)
    weight = models.DecimalField(max_digits=5, decimal_places=2, help_text="Share of the final mark, in %")

    class Meta:
        ordering = ["date"]

    def clean(self):
        if self.max_mark is not None and self.max_mark <= 0:
            raise ValidationError({"max_mark": "Must be positive."})
        if self.weight is not None and not (0 < self.weight <= 100):
            raise ValidationError({"weight": "Weight must be between 0 and 100."})

    def __str__(self):
        return f"{self.title} ({self.section})"


class ExamResult(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="results")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="results")
    mark = models.DecimalField(max_digits=6, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["exam", "enrollment"], name="unique_result")]

    def clean(self):
        if self.mark is not None and (self.mark < 0 or self.mark > self.exam.max_mark):
            raise ValidationError({"mark": f"Mark must be between 0 and {self.exam.max_mark}."})


class ClassSession(models.Model):
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="sessions")
    date = models.DateField()
    topic = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["section", "date"], name="unique_session")]


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        LATE = "late", "Late"
        ABSENT = "absent", "Absent"
        EXCUSED = "excused", "Excused"

    session = models.ForeignKey(ClassSession, on_delete=models.CASCADE, related_name="attendance")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="attendance")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PRESENT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "enrollment"], name="unique_attendance")]
