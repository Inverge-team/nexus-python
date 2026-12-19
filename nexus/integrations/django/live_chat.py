"""Live Chat for Django: the website widget signed in as ``request.user``, and
webhook verification.

``settings.NEXUS`` (or flat ``NEXUS_LIVE_CHAT_*``)::

    "LIVE_CHAT_WIDGET_KEY": "lcw_…",                 # Live Chat → Widgets
    "LIVE_CHAT_IDENTITY_SECRET": env("…"),           # Live Chat → Security & apps
    "LIVE_CHAT_SERVER_KEY": env("…"),                # only if Server access is on another key
    "LIVE_CHAT_WEBHOOK_SECRET": env("…"),            # the Messaging webhook endpoint's whsec_…
    "LIVE_CHAT_USER_ID_PREFIX": "client:",           # so ids from different user tables never collide
    "LIVE_CHAT_IDENTIFY": "myapp.chat.identify",     # optional fn(user) -> {...} | None

Templates (before ``</body>``)::

    {% load nexus_live_chat %}
    {% nexus_live_chat %}
    {% nexus_live_chat locale="ar" plan=request.user.plan %}

Webhooks::

    from nexus.integrations.django.live_chat import live_chat_webhook

    @live_chat_webhook
    def nexus_events(request):
        event = request.nexus_webhook      # {id, type, channel, created_at, data}
        ...
        return HttpResponse(status=204)
"""

from __future__ import annotations

import functools
import hashlib
from typing import Any, Callable, Dict, Optional

from ...resources.live_chat import LiveChatWebhookError, user_hash, verify_webhook, widget_script
from .conf import django_settings

__all__ = ["render_widget", "identity_for", "live_chat_webhook"]

DEFAULT_BASE_URL = "https://services.inverge.net"


def _identify_fn(values: Dict[str, Any]) -> Optional[Callable[[Any], Optional[Dict[str, Any]]]]:
    path = values.get("LIVE_CHAT_IDENTIFY")
    if not path:
        return None
    if callable(path):
        return path
    from django.utils.module_loading import import_string

    return import_string(path)


def identity_for(user: Any, values: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, str]]:
    """The signed identity of a Django user, or None (anonymous / no secret)."""
    values = values or django_settings()
    secret = values.get("LIVE_CHAT_IDENTITY_SECRET")
    if not secret or user is None or not getattr(user, "is_authenticated", False):
        return None
    fn = _identify_fn(values)
    if fn is not None:
        fields = fn(user)
        if not fields:
            return None
    else:
        full = user.get_full_name() if hasattr(user, "get_full_name") else ""
        fields = {
            "userId": "%s%s" % (values.get("LIVE_CHAT_USER_ID_PREFIX") or "", user.pk),
            "name": full or getattr(user, "get_username", lambda: None)() or None,
            "email": getattr(user, "email", None) or None,
        }
    user_id = str(fields.get("userId") or "")
    if not user_id:
        return None
    out = {"userId": user_id, "userHash": user_hash(secret, user_id)}
    for key in ("name", "email", "phone", "avatarUrl"):
        if fields.get(key):
            out[key] = str(fields[key])
    return out


def render_widget(request: Any = None, *, widget: Optional[str] = None, locale: Optional[str] = None, identity: bool = True, attributes: Optional[Dict[str, Any]] = None, hidden: bool = False) -> str:
    """The embed code ('' when no widget key is configured)."""
    values = django_settings()
    key = widget or values.get("LIVE_CHAT_WIDGET_KEY")
    if not key:
        return ""
    if locale is None:
        try:
            from django.utils import translation

            locale = translation.get_language()
        except Exception:  # pragma: no cover
            locale = None
    who = identity_for(getattr(request, "user", None), values) if identity and request is not None else None
    return widget_script(key, identity=who, locale=locale, attributes=attributes or None, hidden=hidden, base_url=values.get("BASE_URL") or DEFAULT_BASE_URL)


def live_chat_webhook(view: Callable[..., Any]) -> Callable[..., Any]:
    """Verify a Live Chat webhook before the view runs (CSRF-exempt, POST only).

    A bad signature, a stale timestamp or a replayed nonce (remembered in the
    default cache) gets a 401 and never reaches the view; the verified event is
    ``request.nexus_webhook``.
    """
    from django.http import JsonResponse
    from django.views.decorators.csrf import csrf_exempt

    @csrf_exempt
    @functools.wraps(view)
    def wrapper(request: Any, *args: Any, **kwargs: Any) -> Any:
        if request.method != "POST":
            return JsonResponse({"error": {"code": "method_not_allowed"}}, status=405)
        secret = django_settings().get("LIVE_CHAT_WEBHOOK_SECRET") or ""

        def seen(nonce: str) -> bool:
            try:
                from django.core.cache import cache

                # add() is atomic: only the first delivery of a nonce gets through.
                return not cache.add("nexus:webhook-nonce:" + hashlib.sha256(nonce.encode()).hexdigest(), 1, 600)
            except Exception:
                return False

        try:
            request.nexus_webhook = verify_webhook(request.body, dict(request.headers), secret, seen_nonce=seen)
        except (LiveChatWebhookError, ValueError):
            return JsonResponse({"error": {"code": "invalid_signature"}}, status=401)
        return view(request, *args, **kwargs)

    return wrapper
