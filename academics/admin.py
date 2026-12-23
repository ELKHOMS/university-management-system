from django.contrib import admin

from .models import (
    Attendance,
    ClassSession,
    Course,
    Department,
    Enrollment,
    Exam,
    ExamResult,
    Instructor,
    Meeting,
    Section,
    Student,
    Term,
)


class MeetingInline(admin.TabularInline):
    model = Meeting
    extra = 0


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "instructor", "capacity", "room", "grades_finalized")
    list_filter = ("term", "course__department")
    inlines = [MeetingInline]


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "department", "credits")
    search_fields = ("code", "title")
    filter_horizontal = ("prerequisites",)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("student_number", "user", "department", "enrollment_year", "status")
    search_fields = ("student_number", "user__first_name", "user__last_name")
    list_filter = ("department", "status")


for m in (Department, Instructor, Term, Enrollment, Exam, ExamResult, ClassSession, Attendance):
    admin.site.register(m)
