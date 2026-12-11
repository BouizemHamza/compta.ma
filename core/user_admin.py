"""User and role administration services (invite, cabinet/company role assignment, deactivate).

All business rules live here (never in views):
- Strict tenant scoping: an admin may only inspect/manage users tied to the active company or its cabinet.
- Anti-escalation: non-superusers cannot edit superusers, assign cabinet-level roles without cabinet SUPER_ADMIN,
  or assign Role.SUPER_ADMIN without cabinet SUPER_ADMIN.
- Self-lockout guard: an admin cannot deactivate themselves or strip their own `manage_users` right.
- Invitation tokens are stored as SHA-256 hashes only and expire after INVITE_TTL_HOURS (72h).
- Every mutation is logged to the append-only AuditLog."""
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core import audit
from core.models import (
    ALL_PERMISSIONS,
    CabinetMembership,
    Company,
    CompanyMembership,
    ROLE_PERMISSIONS,
    Role,
    User,
    UserInvitation,
    permissions_for,
)
from ledger.errors import LedgerError

INVITE_TTL_HOURS = 72


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def can_manage_cabinet(actor: User, company: Company) -> bool:
    if actor.is_superuser:
        return True
    if not company.cabinet_id:
        return False
    return CabinetMembership.objects.filter(
        user=actor, cabinet_id=company.cabinet_id, role=Role.SUPER_ADMIN
    ).exists()


def visible_users_for_company(company: Company):
    """Users visible to a user-admin of `company` (direct members + same-cabinet members)."""
    q = Q(company_memberships__company=company)
    if company.cabinet_id:
        q |= Q(cabinet_memberships__cabinet_id=company.cabinet_id)
    return User.objects.filter(q).distinct().order_by("email")


def _validate_role(role: str) -> str:
    r = str(role or "").strip()
    if r not in Role.values:
        raise LedgerError(f"Rôle inconnu : {r!r}.")
    return r


def _validate_extra_permissions(perms) -> list[str]:
    if perms is None:
        return []
    if not isinstance(perms, list):
        raise LedgerError("extra_permissions doit être une liste.")
    cleaned = sorted({str(p).strip() for p in perms if str(p).strip()})
    bad = [p for p in cleaned if p not in ALL_PERMISSIONS]
    if bad:
        raise LedgerError("Permission(s) inconnue(s) : " + ", ".join(bad) + ".")
    return cleaned


def _check_target_manageable(actor: User, company: Company, target: User):
    if not visible_users_for_company(company).filter(pk=target.pk).exists():
        raise LedgerError("Utilisateur introuvable dans ce dossier ou ce cabinet.")
    if target.is_superuser and not actor.is_superuser:
        raise LedgerError("Impossible de modifier un super-administrateur système.")


def _issue_invitation(user: User, actor: User, company: Company, role: str, scope: str, base_url: str = "") -> tuple[UserInvitation, str]:
    raw_token = secrets.token_urlsafe(32)
    inv = UserInvitation.objects.create(
        user=user,
        company=company if scope == "COMPANY" else None,
        cabinet=company.cabinet if scope == "CABINET" else None,
        invited_by=actor,
        role=role,
        token_hash=_hash_token(raw_token),
        expires_at=timezone.now() + timedelta(hours=INVITE_TTL_HOURS),
    )
    path = f"/accepter-invitation?token={raw_token}"
    link = (base_url.rstrip("/") + path) if base_url else path
    target_label = company.cabinet.name if scope == "CABINET" and company.cabinet_id else company.name
    send_mail(
        subject=f"[Compta MA] Invitation à rejoindre {target_label}",
        message=(
            f"Bonjour {user.full_name or user.email},\n\n"
            f"Vous avez été invité(e) sur Compta MA ({target_label}) avec le rôle « {Role(role).label} ».\n"
            f"Activez votre compte et définissez votre mot de passe via ce lien (valide {INVITE_TTL_HOURS} h) :\n"
            f"{link}\n"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=True,
    )
    return inv, path


def list_company_users(actor: User, company: Company) -> dict:
    users = list(visible_users_for_company(company))
    uids = [u.id for u in users]
    co_map = {
        m.user_id: m
        for m in CompanyMembership.objects.filter(company=company, user_id__in=uids)
    }
    cab_map = (
        {m.user_id: m for m in CabinetMembership.objects.filter(cabinet_id=company.cabinet_id, user_id__in=uids)}
        if company.cabinet_id
        else {}
    )
    now = timezone.now()
    inv_map = {}
    for inv in UserInvitation.objects.filter(user_id__in=uids, accepted_at__isnull=True, expires_at__gt=now).order_by("-created_at"):
        inv_map.setdefault(inv.user_id, inv)

    rows = []
    for u in users:
        cm = co_map.get(u.id)
        cabm = cab_map.get(u.id)
        inv = inv_map.get(u.id)
        rows.append({
            "id": str(u.id),
            "email": u.email,
            "full_name": u.full_name,
            "is_active": u.is_active,
            "is_superuser": u.is_superuser,
            "is_self": u.id == actor.id,
            "has_usable_password": u.has_usable_password(),
            "last_login": u.last_login.isoformat() if u.last_login else None,
            "date_joined": u.date_joined.isoformat(),
            "company_membership": (
                {"role": cm.role, "role_label": Role(cm.role).label, "extra_permissions": sorted(cm.extra_permissions or [])}
                if cm else None
            ),
            "cabinet_membership": (
                {"role": cabm.role, "role_label": Role(cabm.role).label}
                if cabm else None
            ),
            "effective_permissions": sorted(permissions_for(u, company)),
            "pending_invitation": (
                {"id": str(inv.id), "expires_at": inv.expires_at.isoformat(), "role": inv.role}
                if inv else None
            ),
        })

    return {
        "company": {"id": str(company.id), "name": company.name},
        "cabinet": {"id": str(company.cabinet_id), "name": company.cabinet.name} if company.cabinet_id else None,
        "can_manage_cabinet": can_manage_cabinet(actor, company),
        "roles": [{"code": code, "label": label, "permissions": sorted(ROLE_PERMISSIONS[Role(code)])} for code, label in Role.choices],
        "all_permissions": ALL_PERMISSIONS,
        "users": rows,
    }


@transaction.atomic
def invite_user(
    actor: User,
    company: Company,
    *,
    email: str,
    full_name: str = "",
    scope: str = "COMPANY",
    role: str = Role.COLLABORATEUR,
    extra_permissions=None,
    base_url: str = "",
) -> dict:
    clean_email = str(email or "").strip().lower()
    try:
        validate_email(clean_email)
    except ValidationError:
        raise LedgerError("Adresse e-mail invalide.")

    clean_scope = str(scope or "COMPANY").strip().upper()
    if clean_scope not in ("COMPANY", "CABINET"):
        raise LedgerError("Portée invalide (COMPANY ou CABINET attendue).")

    clean_role = _validate_role(role)
    extras = _validate_extra_permissions(extra_permissions) if clean_scope == "COMPANY" else []

    cab_admin = can_manage_cabinet(actor, company)
    if clean_scope == "CABINET":
        if not company.cabinet_id:
            raise LedgerError("Cette société n'est rattachée à aucun cabinet.")
        if not cab_admin:
            raise LedgerError("Seul un administrateur du cabinet peut attribuer un rôle au niveau cabinet.")

    if clean_role == Role.SUPER_ADMIN and not cab_admin:
        raise LedgerError("Seul un administrateur du cabinet peut attribuer le rôle Administrateur système.")
    if "manage_users" in extras and not cab_admin:
        raise LedgerError("Seul un administrateur du cabinet peut déléguer le droit manage_users.")

    user = User.objects.filter(email=clean_email).first()
    created = False
    if user is None:
        user = User(email=clean_email, full_name=str(full_name or "").strip()[:255], is_active=True)
        user.set_unusable_password()
        user.save()
        created = True
    else:
        if user.is_superuser and not actor.is_superuser:
            raise LedgerError("Impossible de modifier un super-administrateur système.")
        if full_name and not user.full_name:
            user.full_name = str(full_name).strip()[:255]
            user.save(update_fields=["full_name"])

    if clean_scope == "CABINET":
        cm, _ = CabinetMembership.objects.update_or_create(
            user=user, cabinet=company.cabinet, defaults={"role": clean_role}
        )
        audit.log(
            "INVITE_USER" if created else "UPDATE_ROLE",
            cm,
            after={"email": user.email, "scope": "CABINET", "cabinet": str(company.cabinet_id), "role": clean_role},
            company=company,
        )
    else:
        m, _ = CompanyMembership.objects.update_or_create(
            user=user, company=company, defaults={"role": clean_role, "extra_permissions": extras}
        )
        audit.log(
            "INVITE_USER" if created else "UPDATE_ROLE",
            m,
            after={"email": user.email, "scope": "COMPANY", "role": clean_role, "extra_permissions": extras},
            company=company,
        )

    invite_path = None
    expires_at = None
    if created or not user.has_usable_password():
        inv, invite_path = _issue_invitation(user, actor, company, clean_role, clean_scope, base_url=base_url)
        expires_at = inv.expires_at.isoformat()
    else:
        target_label = company.cabinet.name if clean_scope == "CABINET" else company.name
        send_mail(
            subject=f"[Compta MA] Accès accordé : {target_label}",
            message=f"Bonjour {user.full_name or user.email},\n\nUn accès ({Role(clean_role).label}) vous a été accordé sur {target_label}.\n",
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )

    return {
        "user_id": str(user.id),
        "email": user.email,
        "created": created,
        "needs_activation": invite_path is not None,
        "invite_path": invite_path,
        "expires_at": expires_at,
    }


@transaction.atomic
def resend_invitation(actor: User, company: Company, target: User, *, base_url: str = "") -> dict:
    _check_target_manageable(actor, company, target)
    if not target.is_active:
        raise LedgerError("Réactivez d'abord l'utilisateur avant de renvoyer une invitation.")
    if target.has_usable_password():
        raise LedgerError("Cet utilisateur a déjà activé son mot de passe.")
    cm = CompanyMembership.objects.filter(user=target, company=company).first()
    cabm = CabinetMembership.objects.filter(user=target, cabinet_id=company.cabinet_id).first() if company.cabinet_id else None
    if cm:
        scope, role = "COMPANY", cm.role
    elif cabm:
        scope, role = "CABINET", cabm.role
    else:
        raise LedgerError("Aucun rôle associé à cet utilisateur.")
    inv, invite_path = _issue_invitation(target, actor, company, role, scope, base_url=base_url)
    audit.log("RESEND_INVITE", inv, after={"email": target.email, "scope": scope, "role": role}, company=company)
    return {"user_id": str(target.id), "email": target.email, "invite_path": invite_path, "expires_at": inv.expires_at.isoformat()}


@transaction.atomic
def update_membership(
    actor: User,
    company: Company,
    target: User,
    *,
    scope: str,
    role: str | None = None,
    extra_permissions=None,
    remove: bool = False,
) -> dict:
    _check_target_manageable(actor, company, target)
    clean_scope = str(scope or "").strip().upper()
    if clean_scope not in ("COMPANY", "CABINET"):
        raise LedgerError("Portée invalide (COMPANY ou CABINET attendue).")

    cab_admin = can_manage_cabinet(actor, company)
    if clean_scope == "CABINET":
        if not company.cabinet_id:
            raise LedgerError("Cette société n'est rattachée à aucun cabinet.")
        if not cab_admin:
            raise LedgerError("Seul un administrateur du cabinet peut modifier un rôle cabinet.")

    if remove:
        if clean_scope == "CABINET":
            existing = CabinetMembership.objects.filter(user=target, cabinet_id=company.cabinet_id).first()
            if existing is None:
                raise LedgerError("Cet utilisateur n'a pas de rôle au niveau cabinet.")
            before = {"email": target.email, "scope": "CABINET", "role": existing.role}
            existing.delete()
        else:
            existing = CompanyMembership.objects.filter(user=target, company=company).first()
            if existing is None:
                raise LedgerError("Cet utilisateur n'a pas de rôle direct sur cette société.")
            before = {"email": target.email, "scope": "COMPANY", "role": existing.role, "extra_permissions": existing.extra_permissions}
            existing.delete()
        if target.id == actor.id and "manage_users" not in permissions_for(actor, company):
            raise LedgerError("Vous ne pouvez pas retirer votre propre droit d'administration des utilisateurs.")
        audit.log("REMOVE_ROLE", target, before=before, after=None, company=company)
        return {"user_id": str(target.id), "removed": True, "scope": clean_scope}

    clean_role = _validate_role(role)
    if clean_role == Role.SUPER_ADMIN and not cab_admin:
        raise LedgerError("Seul un administrateur du cabinet peut attribuer le rôle Administrateur système.")

    if clean_scope == "CABINET":
        prev = CabinetMembership.objects.filter(user=target, cabinet_id=company.cabinet_id).first()
        before = {"role": prev.role} if prev else None
        cm, _ = CabinetMembership.objects.update_or_create(
            user=target, cabinet_id=company.cabinet_id, defaults={"role": clean_role}
        )
        if target.id == actor.id and "manage_users" not in permissions_for(actor, company):
            raise LedgerError("Vous ne pouvez pas retirer votre propre droit d'administration des utilisateurs.")
        audit.log("UPDATE_ROLE", cm, before=before, after={"email": target.email, "scope": "CABINET", "role": clean_role}, company=company)
        return {"user_id": str(target.id), "scope": "CABINET", "role": clean_role}

    extras = _validate_extra_permissions(extra_permissions)
    if "manage_users" in extras and not cab_admin:
        raise LedgerError("Seul un administrateur du cabinet peut déléguer le droit manage_users.")
    prev = CompanyMembership.objects.filter(user=target, company=company).first()
    before = {"role": prev.role, "extra_permissions": prev.extra_permissions} if prev else None
    m, _ = CompanyMembership.objects.update_or_create(
        user=target, company=company, defaults={"role": clean_role, "extra_permissions": extras}
    )
    if target.id == actor.id and "manage_users" not in permissions_for(actor, company):
        raise LedgerError("Vous ne pouvez pas retirer votre propre droit d'administration des utilisateurs.")
    audit.log(
        "UPDATE_ROLE",
        m,
        before=before,
        after={"email": target.email, "scope": "COMPANY", "role": clean_role, "extra_permissions": extras},
        company=company,
    )
    return {"user_id": str(target.id), "scope": "COMPANY", "role": clean_role, "extra_permissions": extras}


@transaction.atomic
def set_user_active(actor: User, company: Company, target: User, *, is_active: bool) -> dict:
    _check_target_manageable(actor, company, target)
    if target.id == actor.id and not is_active:
        raise LedgerError("Vous ne pouvez pas désactiver votre propre compte.")
    prev = target.is_active
    target.is_active = bool(is_active)
    target.save(update_fields=["is_active"])
    audit.log(
        "ACTIVATE_USER" if target.is_active else "DEACTIVATE_USER",
        target,
        before={"email": target.email, "is_active": prev},
        after={"email": target.email, "is_active": target.is_active},
        company=company,
    )
    return {"user_id": str(target.id), "email": target.email, "is_active": target.is_active}


@transaction.atomic
def accept_invitation(*, token: str, password: str, full_name: str = "") -> User:
    raw = str(token or "").strip()
    if not raw:
        raise LedgerError("Jeton d'invitation manquant.")
    inv = UserInvitation.objects.select_related("user", "company").filter(token_hash=_hash_token(raw)).first()
    if inv is None:
        raise LedgerError("Lien d'invitation invalide.")
    if inv.accepted_at is not None:
        raise LedgerError("Cette invitation a déjà été utilisée.")
    if timezone.now() > inv.expires_at:
        raise LedgerError("Cette invitation a expiré. Demandez un nouveau lien à votre administrateur.")
    user = inv.user
    if not user.is_active:
        raise LedgerError("Ce compte est désactivé.")
    if not password:
        raise LedgerError("Mot de passe obligatoire.")
    try:
        validate_password(password, user=user)
    except ValidationError as e:
        raise LedgerError(" ".join(e.messages))

    user.set_password(password)
    if full_name and str(full_name).strip():
        user.full_name = str(full_name).strip()[:255]
    user.save()
    inv.accepted_at = timezone.now()
    inv.save(update_fields=["accepted_at"])
    # Invalidate any other older open invitations for the same user
    UserInvitation.objects.filter(user=user, accepted_at__isnull=True).exclude(pk=inv.pk).update(accepted_at=inv.accepted_at)
    audit.log("ACCEPT_INVITE", inv, after={"email": user.email}, company=inv.company)
    return user
