from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .models import Course, Department, Exam, Meeting, Section, Student, Term

User = get_user_model()


class StyledMixin:
    """Bootstrap classes on every widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            w = f.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


class DepartmentForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = ["code", "name"]


class TermForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Term
        fields = ["name", "start_date", "end_date", "is_current", "registration_open"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"})}


class CourseForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Course
        fields = ["code", "title", "department", "credits", "description", "prerequisites"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "prerequisites": forms.SelectMultiple(attrs={"size": 8})}

    def clean_prerequisites(self):
        prereqs = self.cleaned_data["prerequisites"]
        if self.instance.pk and self.instance in prereqs:
            raise forms.ValidationError("A course cannot be its own prerequisite.")
        # reject cycles: none of the prerequisites may (directly or indirectly) require this course
        if self.instance.pk:
            seen, stack = set(), [p for p in prereqs]
            while stack:
                c = stack.pop()
                if c.pk == self.instance.pk:
                    raise forms.ValidationError("These prerequisites would create a loop.")
                if c.pk not in seen:
                    seen.add(c.pk)
                    stack.extend(c.prerequisites.all())
        return prereqs


class SectionForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Section
        fields = ["course", "term", "number", "instructor", "capacity", "room"]


class MeetingForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Meeting
        fields = ["day", "start_time", "end_time"]
        widgets = {"start_time": forms.TimeInput(attrs={"type": "time"}), "end_time": forms.TimeInput(attrs={"type": "time"})}


MeetingFormSet = forms.inlineformset_factory(Section, Meeting, form=MeetingForm, extra=2, can_delete=True)


class PersonForm(StyledMixin, forms.Form):
    """Creates or edits the login account together with the student/instructor profile."""
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput, required=False,
                               help_text="Required for new accounts. Leave empty to keep the current password.")
    department = forms.ModelChoiceField(Department.objects.all())

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        if instance is not None and "initial" not in kwargs:
            u = instance.user
            kwargs["initial"] = {"first_name": u.first_name, "last_name": u.last_name, "email": u.email,
                                 "username": u.username, "department": instance.department}
        super().__init__(*args, **kwargs)

    def _user_pk(self):
        return self.instance.user.pk if self.instance else None

    def clean_username(self):
        v = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=v).exclude(pk=self._user_pk()).exists():
            raise forms.ValidationError("This username is taken.")
        return v

    def clean_email(self):
        v = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=v).exclude(pk=self._user_pk()).exists():
            raise forms.ValidationError("An account with this email exists.")
        return v

    def clean(self):
        data = super().clean()
        pw = data.get("password")
        if not self.instance and not pw:
            self.add_error("password", "Set a password for the new account.")
        elif pw:
            try:
                validate_password(pw)
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return data

    def save_user(self, role: str):
        d = self.cleaned_data
        user = self.instance.user if self.instance else User(role=role)
        for k in ("first_name", "last_name", "email", "username"):
            setattr(user, k, d[k])
        if d.get("password"):
            user.set_password(d["password"])
        user.save()
        return user


class StudentForm(PersonForm):
    student_number = forms.CharField(max_length=20)
    enrollment_year = forms.IntegerField(min_value=1990, max_value=2100)
    status = forms.ChoiceField(choices=Student.Status.choices)

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, instance=instance, **kwargs)
        if instance is not None:
            self.initial.update(student_number=instance.student_number, enrollment_year=instance.enrollment_year,
                                status=instance.status)

    def clean_student_number(self):
        v = self.cleaned_data["student_number"]
        if Student.objects.filter(student_number=v).exclude(pk=getattr(self.instance, "pk", None)).exists():
            raise forms.ValidationError("This student number is already used.")
        return v

    def save(self):
        user = self.save_user("student")
        s = self.instance or Student(user=user)
        d = self.cleaned_data
        s.department, s.student_number, s.enrollment_year, s.status = (
            d["department"], d["student_number"], d["enrollment_year"], d["status"])
        s.save()
        return s


class InstructorForm(PersonForm):
    title = forms.CharField(max_length=60, initial="Lecturer")
    office = forms.CharField(max_length=60, required=False)

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, instance=instance, **kwargs)
        if instance is not None:
            self.initial.update(title=instance.title, office=instance.office)

    def save(self):
        from .models import Instructor
        user = self.save_user("instructor")
        i = self.instance or Instructor(user=user)
        i.department, i.title, i.office = self.cleaned_data["department"], self.cleaned_data["title"], self.cleaned_data["office"]
        i.save()
        return i


class ExamForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Exam
        fields = ["title", "kind", "date", "max_mark", "weight"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, section=None, **kwargs):
        self.section = section
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        if self.section and data.get("weight") is not None:
            others = sum(e.weight for e in self.section.exams.exclude(pk=self.instance.pk))
            if others + data["weight"] > 100:
                raise forms.ValidationError(f"Weights would total {others + data['weight']}%; the maximum is 100%.")
        return data
