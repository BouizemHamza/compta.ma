from django.forms.models import model_to_dict

from .context import current_ip, current_user
from .models import AuditLog


def snapshot(instance):
    """JSON-safe dict of concrete field values."""
    data = model_to_dict(instance)
    return {k: (str(v) if v is not None and not isinstance(v, (int, float, bool, str, list, dict)) else v)
            for k, v in data.items()}


def log(action, instance, before=None, after=None, company=None):
    company = company or getattr(instance, "company", None)
    AuditLog.objects.create(
        company=company,
        user=current_user(),
        ip_address=current_ip(),
        action=action,
        model=instance.__class__.__name__,
        object_id=str(instance.pk),
        before=before,
        after=after,
    )
