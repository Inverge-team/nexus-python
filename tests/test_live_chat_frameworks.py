"""Live Chat framework helpers: Django tag + webhook decorator, Flask Jinja
global + webhook decorator, FastAPI webhook dependency. Skipped when the
framework isn't installed."""

import hashlib
import hmac
import json
import time
import unittest

from nexus.resources.live_chat import user_hash

KEY = "lcw_abcdefghij0123456789"


def _has(mod):
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


def signed(body, secret="whsec_test", nonce="n1", ts=None):
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), ("%d.%s." % (ts, nonce)).encode() + body.encode(), hashlib.sha256).hexdigest()
    return {"X-Nexus-Signature": sig, "X-Nexus-Timestamp": str(ts), "X-Nexus-Nonce": nonce}


def settings_of(html):
    if "NexusChatSettings" not in html:
        return {}
    return json.loads(html.split("window.NexusChatSettings = ", 1)[1].split(";</script>", 1)[0])


@unittest.skipUnless(_has("django"), "django is not installed")
class DjangoLiveChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import django
        from django.conf import settings

        if not settings.configured:
            settings.configure(
                SECRET_KEY="test",
                ALLOWED_HOSTS=["*"],
                INSTALLED_APPS=["django.contrib.contenttypes", "django.contrib.auth"],
                DATABASES={},
                NEXUS={"API_KEY": "nxs_test_secret"},
            )
            django.setup()

    def render(self, source, user=None, **nexus):
        from django.template import Context, Engine
        from django.test import RequestFactory, override_settings

        engine = Engine(libraries={"nexus_live_chat": "nexus.integrations.django.templatetags.nexus_live_chat"})
        request = RequestFactory().get("/")
        if user is not None:
            request.user = user
        conf = {"API_KEY": "nxs_test_secret", "BASE_URL": "https://api.test", "LIVE_CHAT_WIDGET_KEY": KEY}
        conf.update(nexus)
        with override_settings(NEXUS=conf):
            return engine.from_string("{% load nexus_live_chat %}" + source).render(Context({"request": request}))

    class User:
        is_authenticated = True
        pk = 42
        email = "ada@example.com"

        def get_full_name(self):
            return "Ada <Lovelace>"

        def get_username(self):
            return "ada"

    def test_guest_is_anonymous_signed_in_user_is_verified(self):
        html = self.render("{% nexus_live_chat %}", LIVE_CHAT_IDENTITY_SECRET="s3cret")
        self.assertIn('<script src="https://api.test/lc/widget.js" data-widget="%s" async></script>' % KEY, html)
        self.assertNotIn("identity", settings_of(html))
        html = self.render('{% nexus_live_chat locale="ar" plan="pro" %}', user=self.User(), LIVE_CHAT_IDENTITY_SECRET="s3cret", LIVE_CHAT_USER_ID_PREFIX="client:")
        s = settings_of(html)
        self.assertEqual(s["identity"]["userId"], "client:42")
        self.assertEqual(s["identity"]["userHash"], user_hash("s3cret", "client:42"))
        self.assertEqual(s["identity"]["name"], "Ada <Lovelace>")
        self.assertNotIn("<Lovelace>", html)
        self.assertEqual((s["locale"], s["attributes"]), ("ar", {"plan": "pro"}))

    def test_without_secret_or_key(self):
        self.assertNotIn("identity", settings_of(self.render("{% nexus_live_chat %}", user=self.User())))
        self.assertEqual(self.render("{% nexus_live_chat %}", LIVE_CHAT_WIDGET_KEY=None).strip(), "")

    def test_webhook_decorator(self):
        from django.http import HttpResponse
        from django.test import RequestFactory, override_settings

        from nexus.integrations.django.live_chat import live_chat_webhook

        got = []

        @live_chat_webhook
        def view(request):
            got.append(request.nexus_webhook["type"])
            return HttpResponse(status=204)

        body = '{"id":"evt_1","type":"livechat.message","channel":"livechat","data":{}}'
        rf = RequestFactory()

        def post(headers, data=body):
            req = rf.post("/hooks", data=data, content_type="application/json", **{"HTTP_" + k.upper().replace("-", "_"): v for k, v in headers.items()})
            return view(req)

        with override_settings(NEXUS={"LIVE_CHAT_WEBHOOK_SECRET": "whsec_test"}):
            self.assertEqual(post(signed(body, nonce="dj-1")).status_code, 204)
            self.assertEqual(post(signed(body, nonce="dj-1")).status_code, 401)  # replay
            self.assertEqual(post(signed(body, "whsec_wrong", nonce="dj-2")).status_code, 401)
            self.assertEqual(post(signed(body, nonce="dj-3"), data=body.replace("evt_1", "evt_2")).status_code, 401)
            self.assertEqual(view(rf.get("/hooks")).status_code, 405)
        self.assertEqual(got, ["livechat.message"])


@unittest.skipUnless(_has("flask") and _has("flask_login"), "flask / flask-login is not installed")
class FlaskLiveChatTest(unittest.TestCase):
    def make(self, **config):
        from flask import Flask
        from flask_login import LoginManager, UserMixin, login_user

        from nexus.integrations.flask import NexusFlask
        from support import make_client

        app = Flask(__name__)
        app.secret_key = "x"
        app.config.update(NEXUS_BASE_URL="https://api.test", NEXUS_LIVE_CHAT_WIDGET_KEY=KEY, NEXUS_TRACK_REQUESTS=False, **config)
        client, _ = make_client()
        ext = NexusFlask(app, client=client)
        lm = LoginManager(app)

        class U(UserMixin):
            id = "7"
            name = "Ada"
            email = "ada@example.com"

        lm.user_loader(lambda uid: U())

        @app.get("/page")
        def page():
            from flask import render_template_string, request

            if request.args.get("login"):
                login_user(U())
            return render_template_string("{{ nexus_live_chat(locale='ar') }}")

        return app, ext

    def test_jinja_global_signs_in_the_current_user(self):
        app, _ = self.make(NEXUS_LIVE_CHAT_IDENTITY_SECRET="s3cret", NEXUS_LIVE_CHAT_USER_ID_PREFIX="client:")
        c = app.test_client()
        self.assertNotIn("identity", settings_of(c.get("/page").get_data(as_text=True)))
        s = settings_of(c.get("/page?login=1").get_data(as_text=True))
        self.assertEqual(s["identity"]["userId"], "client:7")
        self.assertEqual(s["identity"]["userHash"], user_hash("s3cret", "client:7"))
        self.assertEqual(s["locale"], "ar")

    def test_webhook_decorator(self):
        app, ext = self.make(NEXUS_LIVE_CHAT_WEBHOOK_SECRET="whsec_test")

        @app.post("/hooks")
        @ext.live_chat_webhook
        def hooks():
            from flask import g

            return {"got": g.nexus_webhook["type"]}

        body = '{"type":"livechat.message"}'
        c = app.test_client()
        self.assertEqual(c.post("/hooks", data=body, headers=signed(body, nonce="fl-1")).get_json(), {"got": "livechat.message"})
        self.assertEqual(c.post("/hooks", data=body, headers=signed(body, nonce="fl-1")).status_code, 401)
        self.assertEqual(c.post("/hooks", data=body, headers=signed(body, "whsec_x", nonce="fl-2")).status_code, 401)


@unittest.skipUnless(_has("fastapi") and _has("httpx"), "fastapi / httpx is not installed")
class FastAPILiveChatTest(unittest.TestCase):
    def test_dependency(self):
        from fastapi import Depends, FastAPI
        from fastapi.testclient import TestClient

        from nexus.integrations.fastapi import live_chat_webhook

        app = FastAPI()
        verified = live_chat_webhook("whsec_test")

        @app.post("/hooks")
        async def hooks(event: dict = Depends(verified)):
            return {"got": event["type"]}

        body = '{"type":"livechat.rated"}'
        c = TestClient(app)
        self.assertEqual(c.post("/hooks", content=body, headers=signed(body, nonce="fa-1")).json(), {"got": "livechat.rated"})
        self.assertEqual(c.post("/hooks", content=body, headers=signed(body, nonce="fa-1")).status_code, 401)
        self.assertEqual(c.post("/hooks", content=body, headers=signed(body, "whsec_x", nonce="fa-2")).status_code, 401)


if __name__ == "__main__":
    unittest.main()
