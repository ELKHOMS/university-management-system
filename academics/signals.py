"""Record create/update/delete of the main records in the audit log."""
from django.db.models.signals import post_delete, post_save

from accounts import audit

from .models import Course, Department, Exam, Instructor, Meeting, Section, Student, Term

AUDITED = (Department, Course, Section, Term, Student, Instructor, Exam, Meeting)


def _saved(sender, instance, created, raw=False, **kwargs):
    if not raw:
        audit.log("create" if created else "update", instance)


def _deleted(sender, instance, **kwargs):
    audit.log("delete", instance)


for model in AUDITED:
    post_save.connect(_saved, sender=model, dispatch_uid=f"audit_save_{model.__name__}")
    post_delete.connect(_deleted, sender=model, dispatch_uid=f"audit_delete_{model.__name__}")
