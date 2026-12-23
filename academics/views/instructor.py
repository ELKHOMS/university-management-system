"""Instructor pages: own sections, attendance, assessments and marks, final grades, roster export."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView

from accounts.permissions import InstructorRequired

from .. import grading, reports, services
from ..forms import ExamForm
from ..models import Attendance, ClassSession, Enrollment, Exam, Section
from .manage import current_term


class InstructorMixin(InstructorRequired):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not hasattr(request.user, "instructor"):
            if request.user.role == "instructor":
                raise Http404("No instructor profile is linked to this account.")
        return super().dispatch(request, *args, **kwargs)

    def section(self, pk) -> Section:
        """Only the instructor's own sections; any other id is a 404."""
        return get_object_or_404(Section.objects.select_related("course", "term"), pk=pk,
                                 instructor=self.request.user.instructor)


class Dashboard(InstructorMixin, TemplateView):
    template_name = "instructor/dashboard.html"

    def get_context_data(self, **kw):
        me = self.request.user.instructor
        term = current_term()
        sections = list(Section.objects.filter(instructor=me, term=term).select_related("course")
                        .prefetch_related("meetings", "exams"))
        for s in sections:
            s.weight_total = sum((e.weight for e in s.exams.all()), Decimal(0))
            s.last_session = s.sessions.first()
        today = date.today().weekday()  # Monday=0 in Python; our DAYS use Sunday=0
        dow = (today + 1) % 7
        todays = [(m, s) for s in sections for m in s.meetings.all() if m.day == dow]
        return {**super().get_context_data(**kw), "me": me, "term": term, "sections": sections,
                "today_classes": sorted(todays, key=lambda x: x[0].start_time),
                "past_sections": Section.objects.filter(instructor=me).exclude(term=term).select_related("course", "term")}


class SectionDetail(InstructorMixin, TemplateView):
    template_name = "instructor/section.html"

    def get_context_data(self, pk, **kw):
        section = self.section(pk)
        enrollments = list(section.enrollments.exclude(status=Enrollment.Status.DROPPED)
                           .select_related("student__user").prefetch_related("results", "attendance")
                           .order_by("student__user__last_name"))
        exams = list(section.exams.all())
        roster = []
        for e in enrollments:
            marks = {r.exam_id: r.mark for r in e.results.all()}
            roster.append({"e": e, "marks": [marks.get(x.id) for x in exams],
                           "running": grading.final_mark(e) if e.status == "enrolled" else e.final_mark,
                           "attendance": services.attendance_rate(e)})
        return {**super().get_context_data(**kw), "section": section, "exams": exams, "roster": roster,
                "weight_total": sum((x.weight for x in exams), Decimal(0)),
                "sessions": section.sessions.all()[:10], "exam_form": ExamForm(section=section)}


class ExamCreate(InstructorMixin, View):
    def post(self, request, pk):
        section = self.section(pk)
        if section.grades_finalized:
            messages.error(request, "Grades are finalized; assessments can't change.")
            return redirect("instructor:section", pk=pk)
        form = ExamForm(request.POST, section=section)
        if form.is_valid():
            exam = form.save(commit=False)
            exam.section = section
            exam.save()
            messages.success(request, f"{exam.title} added.")
        else:
            for err in form.errors.values():
                messages.error(request, " ".join(err))
        return redirect("instructor:section", pk=pk)


class Marks(InstructorMixin, View):
    template_name = "instructor/marks.html"

    def _ctx(self, exam):
        rows = (exam.section.enrollments.filter(status=Enrollment.Status.ENROLLED).select_related("student__user")
                .order_by("student__user__last_name"))
        existing = {r.enrollment_id: r.mark for r in exam.results.all()}
        return {"exam": exam, "section": exam.section, "rows": [(e, existing.get(e.id)) for e in rows]}

    def _exam(self, pk, exam_pk):
        section = self.section(pk)
        return get_object_or_404(Exam, pk=exam_pk, section=section)

    def get(self, request, pk, exam_pk):
        return render(request, self.template_name, self._ctx(self._exam(pk, exam_pk)))

    def post(self, request, pk, exam_pk):
        exam = self._exam(pk, exam_pk)
        marks = {}
        try:
            for key, value in request.POST.items():
                if key.startswith("mark_"):
                    value = value.strip()
                    marks[int(key[5:])] = Decimal(value) if value else None
            n = services.record_marks(exam, marks)
        except (InvalidOperation, ValueError):
            messages.error(request, "Marks must be numbers.")
            return render(request, self.template_name, self._ctx(exam))
        except services.RuleError as exc:
            messages.error(request, str(exc))
            return render(request, self.template_name, self._ctx(exam))
        messages.success(request, f"Saved {n} marks for {exam.title}.")
        return redirect("instructor:section", pk=pk)


class TakeAttendance(InstructorMixin, View):
    template_name = "instructor/attendance.html"

    def get(self, request, pk):
        section = self.section(pk)
        day = request.GET.get("date") or date.today().isoformat()
        session = ClassSession.objects.filter(section=section, date=day).first()
        existing = {a.enrollment_id: a.status for a in session.attendance.all()} if session else {}
        rows = (section.enrollments.filter(status=Enrollment.Status.ENROLLED).select_related("student__user")
                .order_by("student__user__last_name"))
        return render(request, self.template_name, {
            "section": section, "date": day, "topic": session.topic if session else "",
            "rows": [(e, existing.get(e.id, Attendance.Status.PRESENT)) for e in rows],
            "statuses": Attendance.Status.choices})

    def post(self, request, pk):
        section = self.section(pk)
        try:
            day = date.fromisoformat(request.POST["date"])
        except (KeyError, ValueError):
            messages.error(request, "Pick a valid date.")
            return redirect("instructor:attendance", pk=pk)
        if not (section.term.start_date <= day <= section.term.end_date):
            messages.error(request, "That date is outside the term.")
            return redirect("instructor:attendance", pk=pk)
        statuses = {int(k[7:]): v for k, v in request.POST.items() if k.startswith("status_")}
        try:
            services.take_attendance(section, day, statuses, request.POST.get("topic", "")[:160])
        except services.RuleError as exc:
            messages.error(request, str(exc))
            return redirect("instructor:attendance", pk=pk)
        messages.success(request, f"Attendance saved for {day:%d %b %Y}.")
        return redirect("instructor:section", pk=pk)


class Finalize(InstructorMixin, View):
    def post(self, request, pk):
        section = self.section(pk)
        try:
            n = services.finalize_grades(section)
        except services.RuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Final grades published for {n} students. They have been notified.")
        return redirect("instructor:section", pk=pk)


class RosterExport(InstructorMixin, View):
    def get(self, request, pk):
        section = self.section(pk)
        exams = list(section.exams.all())
        rows = []
        for e in (section.enrollments.exclude(status=Enrollment.Status.DROPPED).select_related("student__user")
                  .prefetch_related("results", "attendance").order_by("student__user__last_name")):
            marks = {r.exam_id: float(r.mark) for r in e.results.all()}
            rate = services.attendance_rate(e)
            running = grading.final_mark(e) if e.status == "enrolled" else e.final_mark
            rows.append([e.student.student_number, e.student.user.get_full_name(), e.student.user.email,
                         *[marks.get(x.id) for x in exams], float(running) if running is not None else None,
                         e.letter, round(rate * 100, 1) if rate is not None else None])
        header = ["Student no.", "Name", "Email", *[f"{x.title} (/{x.max_mark}, {x.weight}%)" for x in exams],
                  "Mark", "Grade", "Attendance %"]
        resp = HttpResponse(reports.workbook([(f"{section.course.code}-{section.number}", header, rows)]),
                            content_type=reports.XLSX)
        resp["Content-Disposition"] = f'attachment; filename="roster_{section.course.code}_{section.number}.xlsx"'
        return resp
