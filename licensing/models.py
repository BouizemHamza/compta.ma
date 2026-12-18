"""Licensing data models (runs on our managed cloud deployment).

NOTE ON PLACEHOLDER PLANS:
No real commercial pricing tiers or numbers are invented here. Plan identifiers
(`placeholder_starter`, `placeholder_pro`, `placeholder_enterprise`) and default
`max_users` values are clearly marked PLACEHOLDERs until final commercial packaging
is defined. `max_users` is informational only in v1 (not hard-enforced).
"""
import secrets
import uuid
from datetime import timedelta, timezone as dt_timezone

from django.db import models
from django.utils import timezone

from core.models import Company

DEFAULT_VALIDITY_DAYS = 35

# PLACEHOLDER plan identifiers (no real pricing tiers invented)
PLACEHOLDER_PLANS = (
    ("placeholder_starter", "PLACEHOLDER — Starter"),
    ("placeholder_pro", "PLACEHOLDER — Pro"),
    ("placeholder_enterprise", "PLACEHOLDER — Enterprise"),
)

DEFAULT_MODULES = ["core", "tva", "statements", "payroll", "ineo"]


def generate_renewal_secret() -> str:
    """Random opaque secret authenticating renewal calls (NOT the Ed25519 signing key)."""
    return secrets.token_urlsafe(48)


def default_valid_until():
    return timezone.now() + timedelta(days=DEFAULT_VALIDITY_DAYS)


class License(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspendue"
        CANCELLED = "cancelled", "Résiliée"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="licenses")
    license_id = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    # PLACEHOLDER plan name (replace with final commercial plan slugs before launch)
    plan = models.CharField(max_length=40, default="placeholder_pro")
    modules = models.JSONField(default=list)
    # Informational only in v1 — TODO: hard max_users enforcement out of scope for v1
    max_users = models.PositiveIntegerField(default=5)
    issued_at = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(default=default_valid_until)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    # Authenticates POST /api/licensing/renew/ — NOT the Ed25519 private signing key
    renewal_secret = models.CharField(max_length=128, default=generate_renewal_secret)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self):
        return f"{self.company.name} — {self.plan} ({self.status}, until {self.valid_until:%Y-%m-%d})"

    def to_payload(self) -> dict:
        """Build the exact JSON payload signed by Ed25519."""
        return {
            "license_id": str(self.license_id),
            "company_name": self.company.name,
            "plan": self.plan,
            "modules": list(self.modules or []),
            "max_users": int(self.max_users),
            "issued_at": self.issued_at.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "valid_until": self.valid_until.astimezone(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
