import base64
import hashlib
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth.models import User
from django.test import TestCase
from oauth2_provider.models import AccessToken, Application

from core.tests import register
from mail_app.models import UserEmail

BACK = "https://shop.example/login/jds"


class OAuthTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="geheim123")
        self.mia = User.objects.create_user("mia", password="geheim123", email="opfer@gmail.com")
        UserEmail.objects.create(user=self.mia, address="mia@jds-search.de")

    def make_app(self, **data):
        self.client.force_login(self.owner)
        self.client.post("/oauth/apps/", {"action": "create", "name": "Shop", "redirect_uris": BACK, **data})
        item = self.client.get("/developer/").context["oauth_apps"][0]
        self.client.force_login(self.mia)
        return item["app"], item["secret"]

    def start(self, app, **extra):
        return "/oauth/authorize/?" + urlencode({
            "response_type": "code", "client_id": app.client_id, "redirect_uri": BACK,
            "scope": "profile email", "state": "xyz", **extra,
        })

    def allow(self, url):
        form = self.client.get(url).context["form"]
        return self.client.post(url, {**{k: v for k, v in form.initial.items() if v}, "allow": "1"})

    def code(self, response):
        self.assertTrue(response["Location"].startswith(BACK + "?"), response["Location"])
        return parse_qs(urlsplit(response["Location"]).query)

    def exchange(self, app, secret, code, **extra):
        return self.client.post("/oauth/token/", {
            "grant_type": "authorization_code", "code": code, "redirect_uri": BACK,
            "client_id": app.client_id, **({"client_secret": secret} if secret else {}), **extra,
        })

    def test_whole_login(self):
        app, secret = self.make_app()
        self.assertNotEqual(app.client_secret, secret)
        self.assertEqual(self.client.get("/developer/").context["oauth_apps"], [])
        url = self.start(app)
        self.assertContains(self.client.get(url), "shop.example")
        answer = self.code(self.allow(url))
        self.assertEqual(answer["state"], ["xyz"])
        token = self.exchange(app, secret, answer["code"][0]).json()
        self.assertEqual(self.exchange(app, secret, answer["code"][0]).status_code, 400)

        self.client.logout()
        auth = {"authorization": f"Bearer {token['access_token']}"}
        response = self.client.get("/oauth/userinfo/", headers=auth)
        self.assertEqual(response.json(), {
            "sub": str(self.mia.pk), "preferred_username": "mia", "name": "mia",
            "email": "mia@jds-search.de", "email_verified": True,
        })
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        User.objects.filter(pk=self.mia.pk).update(is_active=False)
        self.assertEqual(self.client.get("/oauth/userinfo/", headers=auth).status_code, 401)

    def test_asks_once_and_can_be_disconnected(self):
        app, secret = self.make_app()
        url = self.start(app)
        token = self.exchange(app, secret, self.code(self.allow(url))["code"][0]).json()["access_token"]
        self.assertIn("code", self.code(self.client.get(url)))
        self.assertContains(self.client.get("/profile/sicherheit/"), "Verbundene Websites")
        self.client.post("/oauth/disconnect/", {"app": app.pk})
        self.assertNotContains(self.client.get("/profile/sicherheit/"), "Verbundene Websites")
        self.assertEqual(self.client.get("/oauth/userinfo/", headers={"authorization": f"Bearer {token}"}).status_code, 401)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_cancel(self):
        app, _secret = self.make_app()
        url = self.start(app)
        form = self.client.get(url).context["form"]
        response = self.client.post(url, {k: v for k, v in form.initial.items() if v})
        self.assertEqual(self.code(response)["error"], ["access_denied"])

    def test_only_what_was_allowed(self):
        app, secret = self.make_app()
        code = self.code(self.allow(self.start(app, scope="profile")))["code"][0]
        self.assertEqual(self.exchange(app, "falsch", code).status_code, 401)
        token = self.exchange(app, secret, code).json()["access_token"]
        data = self.client.get("/oauth/userinfo/", headers={"authorization": f"Bearer {token}"}).json()
        self.assertNotIn("email", data)

    def test_foreign_address_gets_nothing(self):
        app, _secret = self.make_app()
        response = self.client.get(self.start(app, redirect_uri="https://boese.example/"))
        self.assertContains(response, "Anmeldung nicht möglich", status_code=400)
        self.assertEqual(self.client.get("/oauth/userinfo/").status_code, 401)

    def test_app_without_secret_needs_pkce(self):
        app, secret = self.make_app(kind="public")
        self.assertEqual(secret, "")
        self.assertIn("error", self.code(self.client.get(self.start(app))))
        verifier = "a" * 50
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        url = self.start(app, code_challenge=challenge, code_challenge_method="S256")
        code = self.code(self.allow(url))["code"][0]
        self.assertEqual(self.exchange(app, "", code, code_verifier="b" * 50).status_code, 400)
        code = self.code(self.allow(url))["code"][0]
        self.assertEqual(self.exchange(app, "", code, code_verifier=verifier).status_code, 200)

    def test_login_and_register_lead_back(self):
        app, _secret = self.make_app()
        self.client.logout()
        url = self.start(app)
        login = self.client.get(url)["Location"]
        self.assertTrue(login.startswith("/login/?next="))
        page = self.client.get(login)
        self.assertRedirects(
            self.client.post("/login/", {"username": "mia", "password": "geheim123", "next": page.context["next"]}),
            url, fetch_redirect_response=False)
        self.client.logout()
        self.assertRedirects(register(self.client, url), url, fetch_redirect_response=False)
        self.assertRedirects(register(self.client, "https://boese.example/", email_local="neu2"),
                             "/search/", fetch_redirect_response=False)

    def test_managing_apps(self):
        self.client.force_login(self.owner)
        for uri in ("", "http://shop.example/", "https://*.example/", "javascript:alert(1)", "https://a.de/#x"):
            with self.subTest(uri):
                self.client.post("/oauth/apps/", {"action": "create", "name": "X", "redirect_uris": uri})
                self.assertFalse(Application.objects.exists())
        app, secret = self.make_app(redirect_uris="http://localhost:3000/cb")
        self.assertEqual(self.client.post("/oauth/apps/", {"action": "delete", "app": app.pk}).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post("/oauth/apps/", {"action": "save", "app": app.pk, "redirect_uris": BACK})
        app.refresh_from_db()
        self.assertEqual(app.redirect_uris, BACK)
        self.client.post("/oauth/apps/", {"action": "secret", "app": app.pk})
        new = self.client.get("/developer/").context["oauth_apps"][0]["secret"]
        self.assertTrue(new and new != secret)
        self.client.post("/oauth/apps/", {"action": "delete", "app": app.pk})
        self.assertFalse(Application.objects.exists() or AccessToken.objects.exists())

    def test_metadata(self):
        data = self.client.get("/.well-known/oauth-authorization-server").json()
        self.assertTrue(data["token_endpoint"].endswith("/oauth/token/"))

    def test_tokens_as_documented(self):
        app, secret = self.make_app()
        token = self.exchange(app, secret, self.code(self.allow(self.start(app)))["code"][0]).json()
        self.assertEqual(set(token), {"access_token", "expires_in", "token_type", "scope", "refresh_token"})
        self.assertEqual(token["expires_in"], 3600)
        basic = {"authorization": "Basic " + base64.b64encode(f"{app.client_id}:{secret}".encode()).decode()}

        def renew(value):
            return self.client.post(
                "/oauth/token/", {"grant_type": "refresh_token", "refresh_token": value}, headers=basic)

        new = renew(token["refresh_token"])
        self.assertEqual(new.status_code, 200)
        self.assertNotEqual(new.json()["refresh_token"], token["refresh_token"])
        self.assertEqual(renew(token["refresh_token"]).status_code, 400)
        new = new.json()
        self.client.post("/oauth/revoke/", {"token": new["refresh_token"]}, headers=basic)
        auth = {"authorization": f"Bearer {new['access_token']}"}
        self.assertEqual(self.client.get("/oauth/userinfo/", headers=auth).status_code, 401)
