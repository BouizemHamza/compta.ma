"""Audit of TVA master data and TVA-seule invoices (declarations are audited through explicit CALCULATE/VALIDATE log
entries, since a snapshot of every item would be noise)."""
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from core import audit

from .models import TvaOnlyInvoice, TvaProrataRate, TvaSettings

AUDITED = (TvaSettings, TvaProrataRate, TvaOnlyInvoice)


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
