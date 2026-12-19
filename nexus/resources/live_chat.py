"""Live Chat — support chat with your team, and conversations between your users.

::

    chat = client.live_chat

    # Website or app: prove who the signed-in user is (needs the identity secret).
    identity = chat.identity("user_42", name="Ada", email="ada@example.com")
    html = chat.widget_script("lcw_…", identity=identity)      # put before </body>

    # Your server: a conversation between two of your users, and a session for each.
    thread = chat.create_thread("group", ["client:7", "pilot:3"], external_ref="order:91", subject="Order #91")
    session = chat.session("client:7", name="Ada")             # hand session["token"] to the app
    chat.post(thread["id"], "Your order is on its way")

Two ways to say who a user is:

* **Identity verification** — :meth:`LiveChat.identity` / :func:`user_hash` sign
  the user id with the identity secret (Live Chat → Security & apps,
  ``NEXUS_LIVE_CHAT_IDENTITY_SECRET``). The browser or app passes it to the
  chat; the secret never leaves your server.
* **Server access** — :meth:`LiveChat.session` mints a session token directly.
  This and every conversation call need an API key granted "Live Chat — server
  access" (``NEXUS_LIVE_CHAT_SERVER_KEY`` when it isn't the client's own key).
  Server keys only: such a key can read and write any user's chats.

Errors raise (``NexusError`` subclasses; ``code`` from the server). With Live
Chat switched off (``NEXUS_LIVE_CHAT_ENABLED=false``) the server calls return
``None``.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

from .. import _payloads as p
from .base import Resource

__all__ = [
    "LiveChat",
    "LiveChatWebhookError",
    "IDENTITY_SECRET_ENV",
    "SERVER_KEY_ENV",
    "WEBHOOK_EVENTS",
    "user_hash",
    "widget_script",
    "verify_webhook",
]

IDENTITY_SECRET_ENV = "NEXUS_LIVE_CHAT_IDENTITY_SECRET"
SERVER_KEY_ENV = "NEXUS_LIVE_CHAT_SERVER_KEY"

#: Event types Live Chat sends besides the generic ``message.*`` ones.
WEBHOOK_EVENTS = ("livechat.message", "livechat.thread_created", "livechat.rated", "livechat.chat_ended", "livechat.user_blocked")

_WIDGET_KEY = re.compile(r"^lcw_[0-9a-z]{20}$")

Member = Union[str, Mapping[str, Any]]


# ── helpers usable without a client ─────────────────────────────────────────


def user_hash(secret: str, user_id: str) -> str:
    """Hex HMAC-SHA256 of ``user_id`` with the identity secret — what Live Chat checks."""
    if not user_id or len(user_id) > 128:
        raise ValueError("user_id must be 1–128 characters.")
    if not secret:
        raise ValueError("Live Chat identity secret missing. Create it under Live Chat → Security & apps and set %s." % IDENTITY_SECRET_ENV)
    return hmac.new(secret.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256).hexdigest()


def widget_script(
    widget_key: str,
    *,
    identity: Optional[Mapping[str, Any]] = None,
    locale: Optional[str] = None,
    attributes: Optional[Mapping[str, Any]] = None,
    hidden: bool = False,
    base_url: str = "https://services.inverge.net",
) -> str:
    """The website widget's embed code (put it before ``</body>``).

    With ``identity`` (from :meth:`LiveChat.identity`) the visitor is signed in;
    without it they chat anonymously. Every value is escaped for the page, so a
    user's name can't break out of the script. In Django/Jinja mark the result
    safe (``|safe`` / ``Markup``) — the template tags do it for you.
    """
    if not _WIDGET_KEY.match(widget_key or ""):
        raise ValueError("That is not a Live Chat widget key (lcw_ followed by 20 letters and digits).")
    settings: Dict[str, Any] = {}
    if identity is not None:
        settings["identity"] = dict(identity)
    if locale:
        settings["locale"] = locale
    if attributes is not None:
        settings["attributes"] = dict(attributes)
    if hidden:
        settings["hidden"] = True
    src = html.escape(base_url.rstrip("/") + "/lc/widget.js", quote=True)
    out = ""
    if settings:
        # \u-escape <, >, &, ' so no value can close the <script> element.
        data = json.dumps(settings, ensure_ascii=False, separators=(",", ":"))
        data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("'", "\\u0027")
        out += "<script>window.NexusChatSettings = %s;</script>\n" % data
    return out + '<script src="%s" data-widget="%s" async></script>' % (src, html.escape(widget_key, quote=True))


class LiveChatWebhookError(ValueError):
    """A webhook failed verification (signature, timestamp or replayed nonce)."""


def verify_webhook(
    body: Union[bytes, str],
    headers: Mapping[str, Any],
    secret: str,
    *,
    tolerance: int = 300,
    seen_nonce: Optional[Callable[[str], bool]] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Verify a Live Chat webhook and return its payload.

    Live Chat events come from your Messaging webhook endpoints: HMAC-SHA256
    (hex) of ``"{timestamp}.{nonce}.{raw body}"`` with the endpoint's
    ``whsec_…`` secret, in ``x-nexus-signature`` / ``x-nexus-timestamp`` /
    ``x-nexus-nonce``. Pass the RAW body. ``seen_nonce(nonce)`` returning True
    rejects a replay (e.g. ``not cache.add(nonce, 1, 600)``). The payload is
    ``{id, type, channel, created_at, data}`` — dedupe on ``id``.

    Raises :class:`LiveChatWebhookError`.
    """
    if not secret:
        raise LiveChatWebhookError("Live Chat webhook: no signing secret configured")
    h = {str(k).lower(): (v[0] if isinstance(v, (list, tuple)) else v) for k, v in headers.items()}
    sig, ts, nonce = str(h.get("x-nexus-signature") or ""), str(h.get("x-nexus-timestamp") or ""), str(h.get("x-nexus-nonce") or "")
    if not sig or not ts or not nonce:
        raise LiveChatWebhookError("Live Chat webhook: missing x-nexus-signature / x-nexus-timestamp / x-nexus-nonce")
    if not ts.isdigit() or abs((now if now is not None else time.time()) - int(ts)) > tolerance:
        raise LiveChatWebhookError("Live Chat webhook: timestamp outside the %ds tolerance" % tolerance)
    raw = body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), ("%s.%s." % (ts, nonce)).encode("utf-8") + bytes(raw), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig.lower()):
        raise LiveChatWebhookError("Live Chat webhook: signature mismatch")
    if seen_nonce is not None and seen_nonce(nonce):
        raise LiveChatWebhookError("Live Chat webhook: nonce already used (replay)")
    payload = json.loads(bytes(raw).decode("utf-8"))
    return payload if isinstance(payload, dict) else {}


def _thread_fields(kind: str, members: Sequence[Member], external_ref: Optional[str], subject: Optional[str], metadata: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if kind not in ("direct", "group"):
        raise ValueError("kind must be 'direct' or 'group'.")
    return {
        "kind": kind,
        "members": [p.livechat_member(m) for m in members],
        "externalRef": external_ref,
        "subject": subject,
        "metadata": dict(metadata) if metadata is not None else None,
    }


def _post_fields(text: str, client_id: Optional[str], as_user_id: Optional[str], data: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not text:
        raise ValueError("post() needs text.")
    return {
        "text": text,
        # A retry with the same id never posts twice.
        "clientId": client_id or "srv_" + secrets.token_hex(16),
        "asUserId": as_user_id,
        "data": dict(data) if data is not None else None,
    }


def _member(user_id: str, name: Optional[str], email: Optional[str], phone: Optional[str], avatar_url: Optional[str]) -> Dict[str, Any]:
    return {"userId": user_id, "name": name, "email": email, "phone": phone, "avatarUrl": avatar_url}


class _LiveChatBase:
    """Settings + the network-free parts shared by the sync and async resources."""

    def __init__(self, client: Any, identity_secret: Optional[str] = None, server_key: Optional[str] = None) -> None:
        self._client = client
        self._secret = identity_secret
        self._key = server_key

    @property
    def _identity_secret(self) -> str:
        return self._secret or os.environ.get(IDENTITY_SECRET_ENV, "")

    @property
    def _server_key(self) -> Optional[str]:
        return self._key or os.environ.get(SERVER_KEY_ENV) or None

    def user_hash(self, user_id: str) -> str:
        """The proof that ``user_id`` is who your server says (see :func:`user_hash`)."""
        return user_hash(self._identity_secret, user_id)

    def identity(self, user_id: str, *, name: Optional[str] = None, email: Optional[str] = None, phone: Optional[str] = None, avatar_url: Optional[str] = None) -> Dict[str, str]:
        """A verified identity for the website widget or an app SDK: ``{userId, userHash, name?, …}``."""
        return p.compact({"userId": user_id, "userHash": self.user_hash(user_id), "name": name or None, "email": email or None, "phone": phone or None, "avatarUrl": avatar_url or None})

    def widget_script(self, widget_key: str, *, identity: Optional[Mapping[str, Any]] = None, locale: Optional[str] = None, attributes: Optional[Mapping[str, Any]] = None, hidden: bool = False) -> str:
        """The website widget's embed code, served from this client's base URL (see :func:`widget_script`)."""
        base = getattr(getattr(self._client, "config", None), "base_url", None) or "https://services.inverge.net"
        return widget_script(widget_key, identity=identity, locale=locale, attributes=attributes, hidden=hidden, base_url=base)

    verify_webhook = staticmethod(verify_webhook)


class LiveChat(_LiveChatBase, Resource):
    """``client.live_chat``"""

    def using(self, *, identity_secret: Optional[str] = None, server_key: Optional[str] = None) -> "LiveChat":
        """A copy with another identity secret and/or server key."""
        return LiveChat(self._client, identity_secret or self._secret, server_key or self._key)

    def _call(self, request: p.Request) -> Any:
        return self._client.request(request, direct=True)

    def session(self, user_id: str, *, name: Optional[str] = None, email: Optional[str] = None, phone: Optional[str] = None, avatar_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """A chat session for a user your server vouches for: ``{token, expiresAt, user}`` — give ``token`` to the app."""
        return self._call(p.livechat_session(_member(user_id, name, email, phone, avatar_url), self._server_key))

    def create_thread(self, kind: str, members: Sequence[Member], *, external_ref: Optional[str] = None, subject: Optional[str] = None, metadata: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """A ``direct`` (2 members) or ``group`` (2–50) conversation. With ``external_ref``
        (your id, e.g. ``order:91``) creating it again returns the same one."""
        return self._call(p.livechat_thread_create(_thread_fields(kind, members, external_ref, subject, metadata), self._server_key))

    def direct(self, a: Member, b: Member, *, external_ref: Optional[str] = None, subject: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """The conversation between exactly these two users (the same one every time)."""
        return self.create_thread("direct", [a, b], external_ref=external_ref, subject=subject)

    def thread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        return self._call(p.livechat_thread(thread_id, self._server_key))

    def events(self, thread_id: str, *, after: Optional[int] = None, before: Optional[int] = None, limit: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Events in order (gap-free ``seq``): ``after`` = what's new since, ``before`` = history.
        Returns ``{seq, events, hasMore}``."""
        return self._call(p.livechat_events(thread_id, {"after": after, "before": before, "limit": limit}, self._server_key))

    def add_member(self, thread_id: str, member: Member) -> Optional[Dict[str, Any]]:
        """Add someone to a group conversation (they see its history)."""
        return self._call(p.livechat_add_member(thread_id, member if isinstance(member, Mapping) else {"userId": member}, self._server_key))

    def remove_member(self, thread_id: str, user_id: str) -> bool:
        return bool((self._call(p.livechat_remove_member(thread_id, user_id, self._server_key)) or {}).get("ok"))

    def post(self, thread_id: str, text: str, *, client_id: Optional[str] = None, as_user_id: Optional[str] = None, data: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Post to a direct/group conversation from your system — or as a member
        (``as_user_id``). Pass your own ``client_id`` when you may retry across requests."""
        return self._call(p.livechat_post(thread_id, _post_fields(text, client_id, as_user_id, data), self._server_key))

    def logout(self, user_id: str) -> bool:
        """Sign the user out of chat on every device."""
        return bool((self._call(p.livechat_logout(user_id, self._server_key)) or {}).get("ok"))

    def erase(self, user_id: str) -> bool:
        """Erase the user's chat data (a deletion request). Irreversible."""
        return bool((self._call(p.livechat_erase(user_id, self._server_key)) or {}).get("ok"))
