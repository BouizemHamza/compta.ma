import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import RegexValidator
from django.db import models

ice_validator = RegexValidator(r"^\d{15}$", "L'ICE doit comporter exactement 15 chiffres.")


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Email obligatoire")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        return self._create(email, password, **extra)


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = None
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    totp_secret = models.CharField(max_length=64, blank=True, default="")
    totp_enabled = models.BooleanField(default=False)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    def __str__(self):
        return self.full_name or self.email


class Cabinet(models.Model):
    """Cabinet d'expertise comptable (fiduciaire) managing many client companies."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    license_number = models.CharField("N° d'inscription OEC", max_length=50, blank=True)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Company(models.Model):
    """A "dossier": one legal entity with its own books. The tenant key everywhere."""

    class LegalForm(models.TextChoices):
        SARL = "SARL"
        SARL_AU = "SARL-AU"
        SA = "SA"
        SAS = "SAS"
        PERSONNE_PHYSIQUE = "PP", "Personne physique"
        AUTRE = "AUTRE"

    class TvaRegime(models.TextChoices):
        ENCAISSEMENT = "ENCAISSEMENT", "Encaissements"
        DEBIT = "DEBIT", "Débits"

    class TvaPeriodicity(models.TextChoices):
        MENSUEL = "MENSUEL"
        TRIMESTRIEL = "TRIMESTRIEL"

    class AccountingModel(models.TextChoices):
        NORMAL = "NORMAL", "Modèle normal"
        SIMPLIFIE = "SIMPLIFIE", "Modèle simplifié"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cabinet = models.ForeignKey(Cabinet, null=True, blank=True, on_delete=models.PROTECT, related_name="companies")
    name = models.CharField("Raison sociale", max_length=255)
    legal_form = models.CharField(max_length=10, choices=LegalForm.choices)
    ice = models.CharField("ICE", max_length=15, unique=True, validators=[ice_validator])
    identifiant_fiscal = models.CharField("IF", max_length=20)
    registre_commerce = models.CharField("RC", max_length=50)
    numero_cnss = models.CharField(max_length=20, blank=True)
    patente = models.CharField(max_length=20, blank=True)
    address = models.TextField()
    city = models.CharField(max_length=100)
    tva_regime = models.CharField(max_length=12, choices=TvaRegime.choices, default=TvaRegime.ENCAISSEMENT)
    tva_periodicity = models.CharField(max_length=12, choices=TvaPeriodicity.choices, default=TvaPeriodicity.MENSUEL)
    accounting_model = models.CharField(max_length=10, choices=AccountingModel.choices, default=AccountingModel.NORMAL)
    tva_only = models.BooleanField(default=False, help_text="Client sans comptabilité complète : factures saisies dans le module TVA seule.")
    base_currency = models.CharField(max_length=3, default="MAD")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "companies"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Administrateur système"
    EXPERT_COMPTABLE = "EXPERT_COMPTABLE", "Expert-comptable"
    COLLABORATEUR = "COLLABORATEUR", "Collaborateur / comptable"
    CLIENT_USER = "CLIENT_USER", "Utilisateur société"
    AUDITEUR = "AUDITEUR", "Auditeur externe (lecture seule)"


# What each role may do. Fine-grained overrides live in membership.permissions.
ROLE_PERMISSIONS = {
    Role.SUPER_ADMIN: {"read", "write", "validate", "close_period", "manage_users", "manage_master_data", "payroll", "upload"},
    Role.EXPERT_COMPTABLE: {"read", "write", "validate", "close_period", "manage_master_data", "payroll", "upload"},
    Role.COLLABORATEUR: {"read", "write", "upload"},
    Role.CLIENT_USER: {"upload"},
    Role.AUDITEUR: {"read"},
}
ALL_PERMISSIONS = sorted(ROLE_PERMISSIONS[Role.SUPER_ADMIN])


class CabinetMembership(models.Model):
    """Cabinet-level role: applies to every company of the cabinet unless restricted
    by CompanyMembership. Avoids one row per user per client for large cabinets."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="cabinet_memberships")
    cabinet = models.ForeignKey(Cabinet, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.COLLABORATEUR)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "cabinet"], name="uniq_cabinet_member")]


class CompanyMembership(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="company_memberships")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CLIENT_USER)
    extra_permissions = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "company"], name="uniq_company_member")]


def companies_for(user):
    """Companies a user may access at all (read)."""
    if not getattr(user, "is_authenticated", False):
        return Company.objects.none()
    if user.is_superuser:
        return Company.objects.all()
    direct = Company.objects.filter(memberships__user=user)
    via_cabinet = Company.objects.filter(cabinet__memberships__user=user)
    return (direct | via_cabinet).distinct()


def permissions_for(user, company):
    """Set of permission strings for user on company. Direct membership wins over cabinet role."""
    if user.is_superuser:
        return set(ROLE_PERMISSIONS[Role.SUPER_ADMIN])
    m = CompanyMembership.objects.filter(user=user, company=company).first()
    if m:
        return set(ROLE_PERMISSIONS[Role(m.role)]) | set(m.extra_permissions)
    if company.cabinet_id:
        cm = CabinetMembership.objects.filter(user=user, cabinet_id=company.cabinet_id).first()
        if cm:
            return set(ROLE_PERMISSIONS[Role(cm.role)])
    return set()


class AppendOnlyError(Exception):
    pass


class AuditQuerySet(models.QuerySet):
    def update(self, **kw):
        raise AppendOnlyError("Le journal d'audit est en ajout seul.")

    def delete(self):
        raise AppendOnlyError("Le journal d'audit est en ajout seul.")


class AuditLog(models.Model):
    """Append-only trail. Enforced in Python here and by a trigger on PostgreSQL."""

    id = models.BigAutoField(primary_key=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    company = models.ForeignKey(Company, null=True, on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey(User, null=True, on_delete=models.PROTECT, related_name="+")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    action = models.CharField(max_length=20)  # CREATE / UPDATE / DELETE / VALIDATE / ...
    model = models.CharField(max_length=100)
    object_id = models.CharField(max_length=64)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)

    objects = AuditQuerySet.as_manager()

    class Meta:
        indexes = [models.Index(fields=["company", "model", "object_id"])]

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise AppendOnlyError("Le journal d'audit est en ajout seul.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Le journal d'audit est en ajout seul.")


class UserInvitation(models.Model):
    """Time-limited invitation token (stored as SHA-256 hash only) for onboarding invited users."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="invitations")
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    cabinet = models.ForeignKey(Cabinet, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    invited_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    role = models.CharField(max_length=20, choices=Role.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

