"""Audit trail: every create/update/delete of ledger master data and entries is recorded."""
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from core import audit

from core.models import Company

from .models import (Account, AnalyticAxis, AnalyticSection, AnalyticSplit, BankAccountConfig, BankMatch, Currency,
                     Entry, EntryLine, ExchangeRate, FiscalYear, Journal, LedgerSettings, LetteringGroup, TaxCode,
                     ThirdParty, VentilationKey, VentilationKeyLine)

AUDITED = (Account, Journal, FiscalYear, ThirdParty, TaxCode, Entry, EntryLine, LedgerSettings, Company,
           BankAccountConfig, BankMatch, LetteringGroup, AnalyticAxis, AnalyticSection, VentilationKey,
           VentilationKeyLine, AnalyticSplit, Currency, ExchangeRate)


def _company(instance):
    if isinstance(instance, Company):
        return instance
    return instance.company if hasattr(instance, "company") else None


@receiver(pre_save)
def _capture_before(sender, instance, **kwargs):
    if sender in AUDITED and not instance._state.adding:
        old = sender.objects.filter(pk=instance.pk).first()
        instance._audit_before = audit.snapshot(old) if old else None


@receiver(post_save)
def _log_save(sender, instance, created, **kwargs):
    if sender not in AUDITED:
        return
    if sender is Entry and getattr(instance, "_allow_validation", False):
        return  # logged explicitly as VALIDATE by the service
    audit.log("CREATE" if created else "UPDATE", instance,
              before=getattr(instance, "_audit_before", None), after=audit.snapshot(instance),
              company=_company(instance))


@receiver(pre_delete)
def _log_delete(sender, instance, **kwargs):
    if sender in AUDITED:
        audit.log("DELETE", instance, before=audit.snapshot(instance), company=_company(instance))
