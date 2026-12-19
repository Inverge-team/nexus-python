import hashlib
import hmac
import json
import os
import time
import unittest
from unittest import mock

from nexus.resources.live_chat import LiveChatWebhookError, WEBHOOK_EVENTS, user_hash, verify_webhook, widget_script
from support import make_client
from test_async import make_async_client, run

KEY = "lcw_abcdefghij0123456789"


def signed(body, secret="whsec_test", ts=None, nonce="n0nce"):
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), ("%d.%s." % (ts, nonce)).encode() + body.encode(), hashlib.sha256).hexdigest()
    return body, {"X-Nexus-Signature": sig, "X-Nexus-Timestamp": str(ts), "X-Nexus-Nonce": nonce}


class IdentityTest(unittest.TestCase):
    def test_user_hash_matches_the_server(self):
        # The same vector the Nexus backend computes.
        self.assertEqual(user_hash("s3cret", "client:7"), "54a8d0ea0edc9a32c29975c61fda1dbcf65ea76911f7bcfae2b27602fe3dcefb")

    def test_identity_from_the_env_and_using(self):
        client, _ = make_client()
        with mock.patch.dict(os.environ, {"NEXUS_LIVE_CHAT_IDENTITY_SECRET": "s3cret"}):
            ident = client.live_chat.identity("client:7", name="Ada", email="ada@example.com")
        self.assertEqual(ident, {"userId": "client:7", "userHash": user_hash("s3cret", "client:7"), "name": "Ada", "email": "ada@example.com"})
        self.assertEqual(client.live_chat.using(identity_secret="other").user_hash("u"), user_hash("other", "u"))

    def test_missing_secret_says_where_to_get_it(self):
        client, _ = make_client()
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "NEXUS_LIVE_CHAT_IDENTITY_SECRET"):
                client.live_chat.user_hash("u")
        with self.assertRaises(ValueError):
            user_hash("s", "x" * 129)


class WidgetTest(unittest.TestCase):
    def test_anonymous_is_just_the_script_from_the_client_base_url(self):
        client, _ = make_client()
        self.assertEqual(client.live_chat.widget_script(KEY), '<script src="https://api.test/lc/widget.js" data-widget="%s" async></script>' % KEY)

    def test_values_cannot_break_out_of_the_script(self):
        evil = "</script><script>alert(1)</script>"
        html = widget_script(KEY, identity={"userId": "u", "userHash": "h", "name": evil}, locale="ar", attributes={"plan": "pro' \"x\" & <b>"})
        self.assertNotIn("</script><script>alert", html)
        self.assertEqual(html.count("</script>"), 2)
        data = json.loads(html.split("window.NexusChatSettings = ", 1)[1].split(";</script>", 1)[0])
        self.assertEqual(data["identity"]["name"], evil)
        self.assertEqual(data["attributes"]["plan"], "pro' \"x\" & <b>")
        self.assertEqual(data["locale"], "ar")

    def test_rejects_a_non_widget_key(self):
        with self.assertRaises(ValueError):
            widget_script('nxs_x"><script>')


class ServerCallsTest(unittest.TestCase):
    def test_session_and_threads_use_the_api_field_names(self):
        client, transport = make_client()
        transport.queue({"token": "lcs_x", "expiresAt": "2027-01-01T00:00:00Z"})
        transport.queue({"id": "lct_1"})
        out = client.live_chat.session("client:7", name="Ada", avatar_url="https://cdn/a.png")
        self.assertEqual(out["token"], "lcs_x")
        self.assertEqual((transport.requests[0]["method"], transport.requests[0]["path"]), ("POST", "partner/livechat/server/sessions"))
        self.assertEqual(transport.requests[0]["json"], {"userId": "client:7", "name": "Ada", "avatarUrl": "https://cdn/a.png"})
        client.live_chat.create_thread("group", ["client:7", {"user_id": "pilot:3", "name": "Sam"}], external_ref="order:91", subject="Order #91", metadata={})
        self.assertEqual(
            transport.last["json"],
            {"kind": "group", "members": [{"userId": "client:7"}, {"userId": "pilot:3", "name": "Sam"}], "externalRef": "order:91", "subject": "Order #91", "metadata": {}},
        )

    def test_reads_members_posts_logout_erase(self):
        client, transport = make_client()
        for body in ({"id": "lct_1"}, {"seq": 9, "events": [], "hasMore": False}, {"id": "lct_1"}, {"ok": True}, {"id": "lce_1"}, {"ok": True}, {"ok": True}):
            transport.queue(body)
        chat = client.live_chat
        chat.thread("lct_1")
        self.assertEqual(chat.events("lct/../x", after=4, limit=20)["seq"], 9)
        self.assertEqual(transport.last["path"], "partner/livechat/server/threads/lct%2F..%2Fx/events?after=4&limit=20")
        chat.add_member("lct_1", {"userId": "pilot:4", "name": "Lee"})
        self.assertTrue(chat.remove_member("lct_1", "pilot:3"))
        self.assertEqual((transport.last["method"], transport.last["path"]), ("DELETE", "partner/livechat/server/threads/lct_1/members/pilot%3A3"))
        chat.post("lct_1", "On its way", data={"link": "app://orders/91"})
        self.assertRegex(transport.last["json"]["clientId"], r"^srv_[0-9a-f]{32}$")
        self.assertTrue(chat.logout("client:7"))
        self.assertEqual(transport.last["path"], "partner/livechat/server/users/client%3A7/logout")
        self.assertTrue(chat.erase("client:7"))
        self.assertEqual(transport.last["method"], "DELETE")

    def test_a_separate_server_key_replaces_the_client_key(self):
        client, transport = make_client()
        client.live_chat.using(server_key="nxs_server").thread("lct_1")
        self.assertEqual(transport.last["headers"]["x-api-key"], "nxs_server")
        client.live_chat.thread("lct_1")
        self.assertEqual(transport.last["headers"]["x-api-key"], "nxs_test_secret")

    def test_bad_input_is_refused_before_any_request(self):
        client, transport = make_client()
        with self.assertRaises(ValueError):
            client.live_chat.create_thread("support", ["a", "b"])
        with self.assertRaises(ValueError):
            client.live_chat.create_thread("group", ["a", {"name": "no id"}])
        with self.assertRaises(ValueError):
            client.live_chat.post("lct_1", "")
        self.assertEqual(transport.requests, [])

    def test_switched_off_sends_nothing(self):
        client, transport = make_client(services={"live_chat": False})
        self.assertIsNone(client.live_chat.session("u"))
        self.assertFalse(client.live_chat.erase("u"))
        self.assertEqual(transport.requests, [])

    def test_async_client_matches(self):
        client, transport = make_async_client()
        transport.queue({"token": "lcs_y"})
        transport.queue({"id": "lct_2"})
        out = run(client.live_chat.session("client:8"))
        self.assertEqual(out["token"], "lcs_y")
        run(client.live_chat.direct("a", "b"))
        self.assertEqual(transport.last["json"], {"kind": "direct", "members": [{"userId": "a"}, {"userId": "b"}]})
        self.assertEqual(client.live_chat.using(identity_secret="s3cret").user_hash("client:7"), user_hash("s3cret", "client:7"))


class WebhookTest(unittest.TestCase):
    def test_verifies_and_returns_the_payload(self):
        body, headers = signed('{"id":"evt_1","type":"livechat.message","channel":"livechat","data":{}}')
        event = verify_webhook(body.encode(), headers, "whsec_test")
        self.assertIn(event["type"], WEBHOOK_EVENTS)

    def test_rejects_tampering_wrong_secret_stale_missing_and_no_secret(self):
        body, headers = signed('{"type":"livechat.message"}')
        stale = signed(body, ts=int(time.time()) - 301)
        for attempt in (
            lambda: verify_webhook('{"type":"livechat.rated"}', headers, "whsec_test"),
            lambda: verify_webhook(body, headers, "whsec_other"),
            lambda: verify_webhook(stale[0], stale[1], "whsec_test"),
            lambda: verify_webhook(body, {}, "whsec_test"),
            lambda: verify_webhook(body, headers, ""),
        ):
            with self.assertRaises(LiveChatWebhookError):
                attempt()

    def test_rejects_a_replayed_nonce(self):
        seen = set()

        def check(nonce):
            was = nonce in seen
            seen.add(nonce)
            return was

        body, headers = signed('{"type":"livechat.rated"}')
        verify_webhook(body, headers, "whsec_test", seen_nonce=check)
        with self.assertRaisesRegex(LiveChatWebhookError, "replay"):
            verify_webhook(body, headers, "whsec_test", seen_nonce=check)


if __name__ == "__main__":
    unittest.main()
