from django.contrib import admin

from .models import License


@admin.register(License)
class LicenseAdmin(admin.ModelAdmin):
    list_display = ("company", "license_id", "plan", "status", "valid_until", "max_users")
    list_filter = ("status", "plan")
    search_fields = ("company__name", "company__ice", "license_id")
    readonly_fields = ("license_id", "renewal_secret", "created_at", "updated_at")
