"""Audit trail for all payroll mutations. Payslip READs are logged explicitly by services/views."""
from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from core import audit

from .models import (Employee, EmployeeAdvance, PayrollAccountMapping, PayrollParameterSet, PayrollPeriod,
                     PayrollVariable, Payslip, SalaryElement)

AUDITED = (Employee, SalaryElement, PayrollParameterSet, PayrollPeriod, EmployeeAdvance,
           PayrollVariable, Payslip, PayrollAccountMapping)


@receiver(pre_save)
def _before(sender, instance, **kw):
    if sender in AUDITED and not instance._state.adding:
        old = sender.objects.filter(pk=instance.pk).first()
        instance._audit_before = audit.snapshot(old) if old else None


@receiver(post_save)
def _saved(sender, instance, created, **kw):
    if sender not in AUDITED:
        return
    if sender is Payslip and getattr(instance, "_allow_validation", False):
        return  # logged explicitly as VALIDATE by service
    audit.log("CREATE" if created else "UPDATE", instance, before=getattr(instance, "_audit_before", None),
              after=audit.snapshot(instance), company=instance.company)


@receiver(pre_delete)
def _deleted(sender, instance, **kw):
    if sender in AUDITED:
        audit.log("DELETE", instance, before=audit.snapshot(instance), company=instance.company)
