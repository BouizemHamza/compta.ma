"""Audit trail for INEO documents/comments/settings + lifecycle sync with linked ledger entries:
  * when a linked Entry becomes VALIDATED -> Document becomes POSTED (+ notification hook);
  * when a linked draft Entry is deleted  -> Document returns to IN_TREATMENT."""
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from core import audit
from ledger.models import Entry

from .models import Document, DocumentComment, IneoSettings

AUDITED = (Document, DocumentComment, IneoSettings)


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


@receiver(post_save, sender=Entry)
def _sync_doc_on_entry_validated(sender, instance, **kw):
    if instance.status != Entry.Status.VALIDATED:
        return
    docs = list(Document.objects.filter(entry=instance).exclude(status=Document.Status.POSTED))
    if not docs:
        return
    from . import services as ineo_svc
    for doc in docs:
        doc.status = Document.Status.POSTED
        doc.save()
        ineo_svc.notify_status(doc)


@receiver(pre_delete, sender=Entry)
def _sync_doc_on_entry_deleted(sender, instance, **kw):
    docs = list(Document.objects.filter(entry=instance))
    for doc in docs:
        doc.entry = None
        if doc.status != Document.Status.REJECTED:
            doc.status = Document.Status.IN_TREATMENT
        doc.save()
