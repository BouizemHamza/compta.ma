"""Audit of statement mapping (templates, lines) and fiscal-result adjustments."""
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from core import audit

from .models import FiscalResultItem, StatementLine, StatementTemplate

AUDITED = (StatementTemplate, StatementLine, FiscalResultItem)


@receiver(pre_save)
def _before(sender, instance, **kw):
    if sender in AUDITED and not instance._state.adding:
        old = sender.objects.filter(pk=instance.pk).first()
        instance._audit_before = audit.snapshot(old) if old else None


@receiver(post_save)
def _saved(sender, instance, created, **kw):
    if sender in AUDITED:
        audit.log("CREATE" if created else "UPDATE", instance, before=getattr(instance, "_audit_before", None),
                  after=audit.snapshot(instance), company=instance.company)


@receiver(pre_delete)
def _deleted(sender, instance, **kw):
    if sender in AUDITED:
        audit.log("DELETE", instance, before=audit.snapshot(instance), company=instance.company)
