import time

from django.conf import settings
from django.contrib.auth import logout

from . import audit
from .context import clear_context, set_context


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ip = fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")
        user = getattr(request, "user", None)
        set_context(user=user, ip=ip)
        try:
            # Enforce server-side session idle timeout for authenticated users
            if getattr(user, "is_authenticated", False):
                timeout = int(getattr(settings, "SESSION_IDLE_TIMEOUT_SECONDS", 1800))
                if timeout > 0:
                    now = int(time.time())
                    last = request.session.get("_last_activity")
                    if last is not None and (now - int(last)) > timeout:
                        audit.log("SESSION_TIMEOUT", user, after={"email": user.email})
                        logout(request)
                        request._session_expired = True
                        set_context(user=request.user, ip=ip)
                    else:
                        request.session["_last_activity"] = now
            return self.get_response(request)
        finally:
            clear_context()
