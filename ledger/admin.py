from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet

from core.models import companies_for

from . import closing
from .errors import LedgerError
from .models import (Account, Entry, EntryLine, FiscalYear, Journal, LedgerSettings, LetteringGroup, TaxCode,
                     ThirdParty)
from .services import validate_entry


class TenantAdmin(admin.ModelAdmin):
    """Restrict every list to the companies the logged-in user may access."""

    def get_queryset(self, request):
        return super().get_queryset(request).filter(company__in=companies_for(request.user))


class LineFormSet(BaseInlineFormSet):
    """Catch mistakes in the form (friendly message) instead of failing later with a server error."""

    def clean(self):
        super().clean()
        company_id = getattr(self.instance, "company_id", None)
        for form in self.forms:
            cd = getattr(form, "cleaned_data", None)
            if not cd or cd.get("DELETE") or not form.has_changed():
                continue
            for rel in ("account", "third_party", "tax_code"):
                obj = cd.get(rel)
                if obj is not None and company_id and obj.company_id != company_id:
                    raise ValidationError("Une ligne utilise un compte, tiers ou code TVA d'une autre société.")
            d, c = cd.get("debit") or 0, cd.get("credit") or 0
            if (d > 0) == (c > 0):
                raise ValidationError("Chaque ligne doit avoir un débit OU un crédit, supérieur à zéro.")


class LineInline(admin.TabularInline):
    model = EntryLine
    formset = LineFormSet
    extra = 2
    exclude = ("lettering", "lettered_at")

    def _locked(self, obj):
        return bool(obj and obj.status == Entry.Status.VALIDATED)

    def has_change_permission(self, request, obj=None):
        return not self._locked(obj)

    def has_add_permission(self, request, obj=None):
        return not self._locked(obj)

    def has_delete_permission(self, request, obj=None):
        return not self._locked(obj)


@admin.register(Entry)
class EntryAdmin(TenantAdmin):
    list_display = ("__str__", "entry_date", "company", "description", "status")
    list_filter = ("status", "journal")
    inlines = [LineInline]
    readonly_fields = ("number", "status", "validated_at", "validated_by", "created_by")
    actions = ["validate_selected"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.status == Entry.Status.VALIDATED:
            return False
        return super().has_delete_permission(request, obj)

    @admin.action(description="Valider les écritures sélectionnées")
    def validate_selected(self, request, queryset):
        done = 0
        for entry in queryset.filter(status=Entry.Status.DRAFT):
            try:
                validate_entry(entry, user=request.user)
                done += 1
            except LedgerError as exc:
                self.message_user(request, f"{entry.description[:40]} : {exc}", level=messages.ERROR)
        if done:
            self.message_user(request, f"{done} écriture(s) validée(s).", level=messages.SUCCESS)


@admin.register(FiscalYear)
class FiscalYearAdmin(TenantAdmin):
    list_display = ("company", "start_date", "end_date", "status")
    list_filter = ("status",)
    actions = ["act_close", "act_reopen", "act_closing_entry", "act_opening", "act_lock", "act_create_next"]

    def _run(self, request, queryset, fn, ok):
        for fy in queryset:
            try:
                fn(fy, user=request.user) if fn is not closing.create_next_fiscal_year else fn(fy)
                self.message_user(request, f"{fy} : {ok}", level=messages.SUCCESS)
            except (LedgerError, ValidationError) as exc:
                self.message_user(request, f"{fy} : {exc}", level=messages.ERROR)

    @admin.action(description="1. Clôturer provisoirement")
    def act_close(self, request, queryset):
        self._run(request, queryset, closing.provisional_close, "clôturé provisoirement.")

    @admin.action(description="Rouvrir (si à-nouveaux non validés)")
    def act_reopen(self, request, queryset):
        self._run(request, queryset, closing.reopen_fiscal_year, "rouvert.")

    @admin.action(description="Créer l'exercice suivant (12 mois)")
    def act_create_next(self, request, queryset):
        self._run(request, queryset, closing.create_next_fiscal_year, "exercice suivant prêt.")

    @admin.action(description="2a. Générer l'écriture de clôture classes 6/7 (brouillon)")
    def act_closing_entry(self, request, queryset):
        self._run(request, queryset, closing.generate_closing_entry, "écriture de clôture générée (brouillon).")

    @admin.action(description="2b. Générer les à-nouveaux (brouillon)")
    def act_opening(self, request, queryset):
        self._run(request, queryset, closing.generate_opening_entry, "à-nouveaux générés (brouillon).")

    @admin.action(description="3. Verrouiller définitivement (valide clôture + à-nouveaux)")
    def act_lock(self, request, queryset):
        self._run(request, queryset, closing.lock_fiscal_year, "verrouillé définitivement.")


for m in (Account, Journal, ThirdParty, TaxCode, LedgerSettings):
    admin.site.register(m, type(f"{m.__name__}Admin", (TenantAdmin,), {}))
admin.site.register(LetteringGroup)
