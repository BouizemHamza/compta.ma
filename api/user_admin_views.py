"""Users & roles administration API (permission 'manage_users') + public invite acceptance."""
from django.shortcuts import get_object_or_404

from core import user_admin as svc
from core.models import User

from .http import ApiError, api, body, company_for


@api(("GET",))
def users_list(request, company_id):
    c = company_for(request, company_id, "manage_users")
    return svc.list_company_users(request.user, c)


@api(("POST",))
def users_invite(request, company_id):
    c = company_for(request, company_id, "manage_users")
    b = body(request)
    base_url = request.build_absolute_uri("/").rstrip("/")
    return svc.invite_user(
        request.user,
        c,
        email=b.get("email", ""),
        full_name=b.get("full_name", ""),
        scope=b.get("scope", "COMPANY"),
        role=b.get("role", ""),
        extra_permissions=b.get("extra_permissions"),
        base_url=base_url,
    )


@api(("PUT",))
def user_membership(request, company_id, user_id):
    c = company_for(request, company_id, "manage_users")
    target = get_object_or_404(User, pk=user_id)
    b = body(request)
    return svc.update_membership(
        request.user,
        c,
        target,
        scope=b.get("scope", "COMPANY"),
        role=b.get("role"),
        extra_permissions=b.get("extra_permissions"),
        remove=bool(b.get("remove", False)),
    )


@api(("POST",))
def user_active(request, company_id, user_id):
    c = company_for(request, company_id, "manage_users")
    target = get_object_or_404(User, pk=user_id)
    b = body(request)
    if "is_active" not in b:
        raise ApiError("Champ is_active requis.", field="is_active")
    return svc.set_user_active(request.user, c, target, is_active=bool(b["is_active"]))


@api(("POST",))
def user_resend_invite(request, company_id, user_id):
    c = company_for(request, company_id, "manage_users")
    target = get_object_or_404(User, pk=user_id)
    base_url = request.build_absolute_uri("/").rstrip("/")
    return svc.resend_invitation(request.user, c, target, base_url=base_url)


@api(("POST",), login=False)
def accept_invite(request):
    b = body(request)
    u = svc.accept_invitation(
        token=b.get("token", ""),
        password=b.get("password", ""),
        full_name=b.get("full_name", ""),
    )
    return {"activated": True, "email": u.email}
