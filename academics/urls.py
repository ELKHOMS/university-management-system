from django.urls import include, path

from .views import common, instructor, manage, student

M = manage


def crud_urls(name, views, detail=None):
    lst, create, update, delete = views
    return [path(f"{name}s/", lst.as_view(), name=f"{name}_list"),
            path(f"{name}s/new/", create.as_view(), name=f"{name}_create"),
            path(f"{name}s/<int:pk>/edit/", update.as_view(), name=f"{name}_update"),
            path(f"{name}s/<int:pk>/delete/", delete.as_view(), name=f"{name}_delete")]


manage_patterns = [
    path("", M.Dashboard.as_view(), name="dashboard"),
    *crud_urls("department", M.DEPARTMENT), *crud_urls("term", M.TERM), *crud_urls("course", M.COURSE),
    *crud_urls("section", (M.SectionList, M.SectionEdit, M.SectionEdit, M.SectionDelete)),
    *crud_urls("student", (M.StudentList, M.StudentEdit, M.StudentEdit, M.StudentDelete)),
    *crud_urls("instructor", (M.InstructorList, M.InstructorEdit, M.InstructorEdit, M.InstructorDelete)),
    path("students/<int:pk>/", M.StudentDetail.as_view(), name="student_detail"),
    path("students/<int:pk>/transcript.pdf", M.StudentTranscript.as_view(), name="student_transcript"),
    path("audit/", M.AuditList.as_view(), name="audit"),
    path("reports/", M.Reports.as_view(), name="reports"),
    path("reports/enrolments.xlsx", M.EnrollmentExport.as_view(), name="export_enrolments"),
]

instructor_patterns = [
    path("", instructor.Dashboard.as_view(), name="dashboard"),
    path("sections/<int:pk>/", instructor.SectionDetail.as_view(), name="section"),
    path("sections/<int:pk>/exams/", instructor.ExamCreate.as_view(), name="exam_create"),
    path("sections/<int:pk>/exams/<int:exam_pk>/marks/", instructor.Marks.as_view(), name="marks"),
    path("sections/<int:pk>/attendance/", instructor.TakeAttendance.as_view(), name="attendance"),
    path("sections/<int:pk>/finalize/", instructor.Finalize.as_view(), name="finalize"),
    path("sections/<int:pk>/roster.xlsx", instructor.RosterExport.as_view(), name="roster"),
]

student_patterns = [
    path("", student.Dashboard.as_view(), name="dashboard"),
    path("timetable/", student.Timetable.as_view(), name="timetable"),
    path("register/", student.Register.as_view(), name="register"),
    path("register/<int:pk>/", student.Enroll.as_view(), name="enroll"),
    path("enrollments/<int:pk>/drop/", student.Drop.as_view(), name="drop"),
    path("grades/", student.Grades.as_view(), name="grades"),
    path("attendance/", student.AttendanceView.as_view(), name="attendance"),
    path("transcript.pdf", student.Transcript.as_view(), name="transcript"),
]

urlpatterns = [
    path("", common.dashboard, name="dashboard"),
    path("notifications/", common.notifications, name="notifications"),
    path("notifications/<int:pk>/read/", common.notification_read, name="notification_read"),
    path("notifications/read-all/", common.notifications_read_all, name="notifications_read_all"),
    path("manage/", include((manage_patterns, "manage"))),
    path("instructor/", include((instructor_patterns, "instructor"))),
    path("student/", include((student_patterns, "student"))),
]
