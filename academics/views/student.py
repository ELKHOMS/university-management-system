"""Student pages: dashboard, timetable, registration, grades, attendance, transcript."""
from __future__ import annotations

from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views import View
from django.views.generic import TemplateView

from accounts.permissions import StudentRequired

from .. import grading, reports, services
from ..models import DAYS, Enrollment, Section, Term
from .manage import current_term


class StudentMixin(StudentRequired):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.role == "student" and not hasattr(request.user, "student"):
            raise Http404("No student record is linked to this account.")
        return super().dispatch(request, *args, **kwargs)

    @property
    def me(self):
        return self.request.user.student


def _all_enrollments(student):
    return list(student.enrollments.select_related("section__course", "section__term", "section__instructor__user")
                .prefetch_related("section__meetings").order_by("section__term__start_date", "section__course__code"))


class Dashboard(StudentMixin, TemplateView):
    template_name = "student/dashboard.html"

    def get_context_data(self, **kw):
        term = current_term()
        ens = _all_enrollments(self.me)
        current = [e for e in ens if e.section.term_id == getattr(term, "id", None) and e.status != "dropped"]
        for e in current:
            e.rate = services.attendance_rate(e)
            e.running = grading.final_mark(e) if e.status == "enrolled" else e.final_mark
        cgpa = grading.gpa(ens)
        return {**super().get_context_data(**kw), "me": self.me, "term": term, "current": current,
                "cgpa": cgpa, "credits": grading.earned_credits(ens),
                "probation": cgpa is not None and cgpa < grading.PROBATION_BELOW,
                "term_credits": sum(e.section.course.credits for e in current),
                "notifications": self.request.user.notifications.all()[:5]}


class Timetable(StudentMixin, TemplateView):
    template_name = "student/timetable.html"

    def get_context_data(self, **kw):
        term = current_term()
        ens = [e for e in _all_enrollments(self.me) if e.section.term_id == getattr(term, "id", None)
               and e.status == "enrolled"]
        days = []
        for num, name in DAYS:
            slots = sorted(((m, e.section) for e in ens for m in e.section.meetings.all() if m.day == num),
                           key=lambda x: x[0].start_time)
            if slots:
                days.append((name, slots))
        return {**super().get_context_data(**kw), "term": term, "days": days}


class Register(StudentMixin, TemplateView):
    template_name = "student/register.html"

    def get_context_data(self, **kw):
        term = Term.objects.filter(registration_open=True).order_by("start_date").first()
        sections = Section.objects.none()
        q = self.request.GET.get("q", "").strip()
        mine = set()
        if term:
            sections = (Section.objects.filter(term=term).select_related("course__department", "instructor__user")
                        .prefetch_related("meetings", "course__prerequisites"))
            if q:
                sections = sections.filter(Q(course__code__icontains=q) | Q(course__title__icontains=q))
            if dept := self.request.GET.get("department"):
                sections = sections.filter(course__department__code=dept)
            mine = set(self.me.enrollments.filter(section__term=term, status="enrolled").values_list("section_id", flat=True))
        rows = []
        for s in sections:
            try:
                services.check_enrollment(self.me, s) if s.id not in mine else None
                reason = None
            except services.RuleError as exc:
                reason = str(exc)
            rows.append({"s": s, "mine": s.id in mine, "reason": reason})
        load = services.term_load(self.me, term) if term else []
        return {**super().get_context_data(**kw), "term": term, "rows": rows, "q": q, "load": load,
                "load_credits": sum(e.section.course.credits for e in load), "max_credits": services.MAX_CREDITS}


class Enroll(StudentMixin, View):
    def post(self, request, pk):
        section = get_object_or_404(Section, pk=pk)
        try:
            services.enroll(self.me, section)
        except services.RuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"You are registered in {section.course.code} section {section.number}.")
        return redirect("student:register")


class Drop(StudentMixin, View):
    def post(self, request, pk):
        enrollment = get_object_or_404(Enrollment, pk=pk, student=self.me)
        try:
            services.drop(enrollment)
        except services.RuleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"You dropped {enrollment.section.course.code}.")
        return redirect("student:register")


class Grades(StudentMixin, TemplateView):
    template_name = "student/grades.html"

    def get_context_data(self, **kw):
        ens = [e for e in _all_enrollments(self.me) if e.status != "dropped"]
        terms = {}
        for e in ens:
            terms.setdefault(e.section.term, []).append(e)
        blocks = []
        for term in sorted(terms, key=lambda t: t.start_date, reverse=True):
            rows = []
            for e in terms[term]:
                results = {r.exam_id: r.mark for r in e.results.all()}
                rows.append({"e": e, "exams": [(x, results.get(x.id)) for x in e.section.exams.all()],
                             "running": grading.final_mark(e) if e.status == "enrolled" else e.final_mark})
            blocks.append({"term": term, "rows": rows, "gpa": grading.gpa(terms[term])})
        return {**super().get_context_data(**kw), "blocks": blocks, "cgpa": grading.gpa(ens),
                "credits": grading.earned_credits(ens)}


class AttendanceView(StudentMixin, TemplateView):
    template_name = "student/attendance.html"

    def get_context_data(self, **kw):
        term = current_term()
        rows = []
        for e in self.me.enrollments.filter(section__term=term).exclude(status="dropped").select_related("section__course"):
            records = list(e.attendance.select_related("session").order_by("-session__date"))
            rows.append({"e": e, "rate": services.attendance_rate(e), "records": records,
                         "absent": sum(r.status == "absent" for r in records)})
        return {**super().get_context_data(**kw), "term": term, "rows": rows}


class Transcript(StudentMixin, View):
    def get(self, request):
        resp = HttpResponse(reports.transcript_pdf(self.me), content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="transcript_{self.me.student_number}.pdf"'
        return resp
