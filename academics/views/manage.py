"""Administrator pages: dashboard, CRUD for every record, reports, audit log."""
from __future__ import annotations

from django.contrib import messages
from django.db.models import Avg, Count, ProtectedError, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, TemplateView, UpdateView

from accounts.models import AuditLog
from accounts.permissions import AdminRequired

from .. import forms as F
from .. import grading, reports
from ..models import Course, Department, Enrollment, Instructor, Section, Student, Term
from ..services import attendance_rate


def current_term():
    return Term.objects.filter(is_current=True).first() or Term.objects.first()


class Dashboard(AdminRequired, TemplateView):
    template_name = "manage/dashboard.html"

    def get_context_data(self, **kw):
        term = current_term()
        ctx = super().get_context_data(**kw)
        active = Enrollment.objects.exclude(status=Enrollment.Status.DROPPED)
        ctx.update(
            term=term,
            counts={"Students": Student.objects.filter(status="active").count(),
                    "Instructors": Instructor.objects.count(), "Courses": Course.objects.count(),
                    "Sections this term": Section.objects.filter(term=term).count(),
                    "Enrolments this term": active.filter(section__term=term).count()},
            by_department=Department.objects.annotate(
                n_students=Count("students", filter=Q(students__status="active"), distinct=True),
                n_enrolments=Count("courses__sections__enrollments", distinct=True,
                                 filter=Q(courses__sections__term=term) & ~Q(courses__sections__enrollments__status="dropped")),
            ).order_by("-n_students"),
            full_sections=[s for s in Section.objects.filter(term=term).select_related("course")
                           .annotate(n=Count("enrollments", filter=~Q(enrollments__status="dropped"))) if s.n >= s.capacity],
            course_performance=course_performance()[:10],
            at_risk=students_at_risk()[:10],
            recent=AuditLog.objects.select_related("user")[:8],
        )
        if ctx["by_department"]:
            ctx["max_students"] = max(d.n_students for d in ctx["by_department"]) or 1
        return ctx


def course_performance():
    """Completed enrolments per course: students, average mark, pass rate."""
    rows = (Enrollment.objects.filter(status="completed").values("section__course__code", "section__course__title")
            .annotate(students=Count("id"), avg_mark=Avg("final_mark"),
                      passed=Count("id", filter=~Q(letter="F"))).order_by("section__course__code"))
    out = [{"code": r["section__course__code"], "title": r["section__course__title"], "students": r["students"],
            "avg_mark": r["avg_mark"], "pass_rate": r["passed"] / r["students"] if r["students"] else None} for r in rows]
    return sorted(out, key=lambda r: (r["pass_rate"] or 0))


def students_at_risk():
    """Active students with CGPA below 2.0 or attendance below 75% in a current course."""
    out = []
    term = current_term()
    for s in Student.objects.filter(status="active").select_related("user", "department").prefetch_related(
            "enrollments__section__term", "enrollments__section__course"):
        ens = list(s.enrollments.all())
        cgpa = grading.gpa(ens)
        low_att = []
        for e in ens:
            if e.section.term_id == getattr(term, "id", None) and e.status == "enrolled":
                rate = attendance_rate(e)
                if rate is not None and rate < 0.75:
                    low_att.append(f"{e.section.course.code} {rate:.0%}")
        if (cgpa is not None and cgpa < grading.PROBATION_BELOW) or low_att:
            out.append({"student": s, "cgpa": cgpa, "low_attendance": low_att})
    return sorted(out, key=lambda r: (r["cgpa"] if r["cgpa"] is not None else 9))


# ------------------------------------------------------------------ generic CRUD
class CrudList(AdminRequired, ListView):
    template_name = "manage/list.html"
    paginate_by = 20
    search_fields: tuple = ()
    filters: dict = {}  # query param -> (label, field lookup, choices callable)
    columns: list = []   # (header, accessor) ; accessor = attr path or callable
    entity = ""

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        if q and self.search_fields:
            cond = Q()
            for f in self.search_fields:
                cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond)
        for param, (_, lookup, _) in self.filters.items():
            v = self.request.GET.get(param)
            if v:
                qs = qs.filter(**{lookup: v})
        return qs

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        rows = []
        for obj in ctx["object_list"]:
            cells = []
            for _, acc in self.columns:
                if callable(acc):
                    cells.append(acc(obj))
                else:
                    v = obj
                    for part in acc.split("."):
                        v = getattr(v, part, None)
                        v = v() if callable(v) else v
                    cells.append(v)
            rows.append((obj, cells))
        params = self.request.GET.copy()
        params.pop("page", None)
        ctx.update(rows=rows, headers=[h for h, _ in self.columns], entity=self.entity, url_base=self.url_base,
                   filters=[(p, label, choices(), self.request.GET.get(p, "")) for p, (label, _, choices)
                            in self.filters.items()],
                   q=self.request.GET.get("q", ""), querystring=params.urlencode())
        return ctx


class CrudMixin(AdminRequired):
    template_name = "manage/form.html"
    entity = ""

    def get_success_url(self):
        return reverse(f"manage:{self.url_base}_list")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx.update(entity=self.entity, url_base=self.url_base)
        return ctx

    def form_valid(self, form):
        messages.success(self.request, f"{self.entity} saved.")
        return super().form_valid(form)


class CrudDelete(AdminRequired, DeleteView):
    template_name = "manage/confirm_delete.html"
    entity = ""

    def get_success_url(self):
        return reverse(f"manage:{self.url_base}_list")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx.update(entity=self.entity, url_base=self.url_base)
        return ctx

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, f"This {self.entity.lower()} is still used by other records, so it can't be "
                                         "deleted. Remove or reassign those first.")
            return redirect(self.get_success_url())
        messages.success(self.request, f"{self.entity} deleted.")
        return response


def crud(model, form, entity, url_base, columns, search=(), filters=None, queryset=None):
    """Build list/create/update/delete views for a model."""
    attrs = {"model": model, "entity": entity, "url_base": url_base}
    lst = type(f"{model.__name__}List", (CrudList,), {**attrs, "columns": columns, "search_fields": search,
                                                       "filters": filters or {}, "queryset": queryset})
    create = type(f"{model.__name__}Create", (CrudMixin, CreateView), {**attrs, "form_class": form})
    update = type(f"{model.__name__}Update", (CrudMixin, UpdateView), {**attrs, "form_class": form})
    delete = type(f"{model.__name__}Delete", (CrudDelete,), attrs)
    return lst, create, update, delete


def _depts():
    return [(d.pk, d.code) for d in Department.objects.all()]


def _terms():
    return [(t.pk, t.name) for t in Term.objects.all()]


DEPARTMENT = crud(Department, F.DepartmentForm, "Department", "department",
                  [("Code", "code"), ("Name", "name"), ("Students", lambda d: d.students.count()),
                   ("Courses", lambda d: d.courses.count())], search=("code", "name"))
TERM = crud(Term, F.TermForm, "Term", "term",
            [("Name", "name"), ("Start", "start_date"), ("End", "end_date"), ("Current", "is_current"),
             ("Registration open", "registration_open")], search=("name",))
COURSE = crud(Course, F.CourseForm, "Course", "course",
              [("Code", "code"), ("Title", "title"), ("Department", "department.code"), ("Credits", "credits"),
               ("Prerequisites", lambda c: ", ".join(p.code for p in c.prerequisites.all()) or "–")],
              search=("code", "title"), filters={"department": ("Department", "department_id", _depts)},
              queryset=Course.objects.select_related("department").prefetch_related("prerequisites"))


# Sections need the meeting formset, students/instructors need the account form: custom views.
class SectionList(CrudList):
    model, entity, url_base = Section, "Section", "section"
    queryset = Section.objects.select_related("course", "term", "instructor__user").prefetch_related("meetings")
    search_fields = ("course__code", "course__title", "room")
    filters = {"term": ("Term", "term_id", _terms), "department": ("Department", "course__department_id", _depts)}
    columns = [("Section", lambda s: f"{s.course.code}-{s.number}"), ("Course", "course.title"), ("Term", "term.name"),
               ("Instructor", lambda s: s.instructor.user.get_full_name() if s.instructor else "–"),
               ("Schedule", "schedule_text"), ("Seats", lambda s: f"{s.enrolled_count}/{s.capacity}"), ("Room", "room")]


class SectionEdit(AdminRequired, View):
    template_name = "manage/section_form.html"

    def get(self, request, pk=None):
        obj = get_object_or_404(Section, pk=pk) if pk else None
        return render(request, self.template_name, {"form": F.SectionForm(instance=obj),
                                                    "formset": F.MeetingFormSet(instance=obj or Section()), "object": obj})

    def post(self, request, pk=None):
        obj = get_object_or_404(Section, pk=pk) if pk else None
        form = F.SectionForm(request.POST, instance=obj)
        formset = F.MeetingFormSet(request.POST, instance=obj or Section())
        if form.is_valid() and formset.is_valid():
            section = form.save()
            formset.instance = section
            formset.save()
            messages.success(request, "Section saved.")
            return redirect("manage:section_list")
        return render(request, self.template_name, {"form": form, "formset": formset, "object": obj})


class SectionDelete(CrudDelete):
    model, entity, url_base = Section, "Section", "section"


class PersonList(CrudList):
    template_name = "manage/list.html"


class StudentList(PersonList):
    model, entity, url_base = Student, "Student", "student"
    queryset = Student.objects.select_related("user", "department")
    search_fields = ("student_number", "user__first_name", "user__last_name", "user__email")
    filters = {"department": ("Department", "department_id", _depts),
               "status": ("Status", "status", lambda: Student.Status.choices)}
    columns = [("Number", "student_number"), ("Name", "user.get_full_name"), ("Email", "user.email"),
               ("Department", "department.code"), ("Year", "enrollment_year"), ("Status", "get_status_display")]


class InstructorList(PersonList):
    model, entity, url_base = Instructor, "Instructor", "instructor"
    queryset = Instructor.objects.select_related("user", "department")
    search_fields = ("user__first_name", "user__last_name", "user__email")
    filters = {"department": ("Department", "department_id", _depts)}
    columns = [("Name", "user.get_full_name"), ("Title", "title"), ("Email", "user.email"),
               ("Department", "department.code"), ("Office", "office"),
               ("Sections", lambda i: i.sections.count())]


class PersonEdit(AdminRequired, View):
    model = form_class = None
    entity = url_base = ""

    def get(self, request, pk=None):
        obj = get_object_or_404(self.model, pk=pk) if pk else None
        return render(request, "manage/form.html", {"form": self.form_class(instance=obj), "object": obj,
                                                    "entity": self.entity, "url_base": self.url_base})

    def post(self, request, pk=None):
        obj = get_object_or_404(self.model, pk=pk) if pk else None
        form = self.form_class(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, f"{self.entity} saved.")
            return redirect(f"manage:{self.url_base}_list")
        return render(request, "manage/form.html", {"form": form, "object": obj, "entity": self.entity,
                                                    "url_base": self.url_base})


class StudentEdit(PersonEdit):
    model, form_class, entity, url_base = Student, F.StudentForm, "Student", "student"


class InstructorEdit(PersonEdit):
    model, form_class, entity, url_base = Instructor, F.InstructorForm, "Instructor", "instructor"


class StudentDelete(CrudDelete):
    model, entity, url_base = Student, "Student", "student"


class InstructorDelete(CrudDelete):
    model, entity, url_base = Instructor, "Instructor", "instructor"


class StudentDetail(AdminRequired, TemplateView):
    template_name = "manage/student_detail.html"

    def get_context_data(self, pk, **kw):
        s = get_object_or_404(Student.objects.select_related("user", "department"), pk=pk)
        ens = list(s.enrollments.select_related("section__course", "section__term").order_by("section__term__start_date"))
        return {**super().get_context_data(**kw), "s": s, "enrollments": ens, "cgpa": grading.gpa(ens),
                "credits": grading.earned_credits(ens),
                "attendance": {e.pk: attendance_rate(e) for e in ens if e.status == "enrolled"}}


class StudentTranscript(AdminRequired, View):
    def get(self, request, pk):
        s = get_object_or_404(Student, pk=pk)
        resp = HttpResponse(reports.transcript_pdf(s), content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="transcript_{s.student_number}.pdf"'
        return resp


class AuditList(AdminRequired, ListView):
    template_name = "manage/audit.html"
    paginate_by = 30

    def get_queryset(self):
        qs = AuditLog.objects.select_related("user")
        if a := self.request.GET.get("action"):
            qs = qs.filter(action=a)
        if q := self.request.GET.get("q", "").strip():
            qs = qs.filter(Q(detail__icontains=q) | Q(user__username__icontains=q) | Q(object_type__icontains=q))
        return qs

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        params = self.request.GET.copy()
        params.pop("page", None)
        ctx.update(actions=AuditLog.objects.values_list("action", flat=True).distinct().order_by("action"),
                   q=self.request.GET.get("q", ""), action=self.request.GET.get("action", ""),
                   querystring=params.urlencode())
        return ctx


class Reports(AdminRequired, TemplateView):
    template_name = "manage/reports.html"

    def get_context_data(self, **kw):
        return {**super().get_context_data(**kw), "performance": course_performance(), "at_risk": students_at_risk(),
                "terms": Term.objects.all()}


class EnrollmentExport(AdminRequired, View):
    def get(self, request):
        term = get_object_or_404(Term, pk=request.GET["term"]) if request.GET.get("term") else current_term()
        ens = (Enrollment.objects.filter(section__term=term).select_related(
            "student__user", "student__department", "section__course", "section__instructor__user"))
        rows = [(e.student.student_number, e.student.user.get_full_name(), e.student.department.code,
                 e.section.course.code, e.section.number, e.section.course.title, e.section.course.credits,
                 e.section.instructor.user.get_full_name() if e.section.instructor else "", e.get_status_display(),
                 float(e.final_mark) if e.final_mark is not None else None, e.letter) for e in ens]
        perf = [(r["code"], r["title"], r["students"], float(r["avg_mark"] or 0), r["pass_rate"])
                for r in course_performance()]
        data = reports.workbook([
            (f"Enrolments {term}"[:31], ["Student no.", "Name", "Dept", "Course", "Section", "Title", "Credits",
                                          "Instructor", "Status", "Final mark", "Grade"], rows),
            ("Course performance", ["Course", "Title", "Students graded", "Average mark", "Pass rate"], perf),
        ])
        resp = HttpResponse(data, content_type=reports.XLSX)
        resp["Content-Disposition"] = f'attachment; filename="enrolments_{term.name.replace(" ", "_")}.xlsx"'
        return resp


success = reverse_lazy("manage:dashboard")
