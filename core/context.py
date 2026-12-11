"""Per-request context (current user, IP) so audit records know who did what,
including changes made outside a view (services, signals)."""
import threading

_state = threading.local()


def set_context(user=None, ip=None):
    _state.user = user
    _state.ip = ip


def clear_context():
    _state.user = None
    _state.ip = None


def current_user():
    u = getattr(_state, "user", None)
    return u if getattr(u, "is_authenticated", False) else None


def current_ip():
    return getattr(_state, "ip", None)
