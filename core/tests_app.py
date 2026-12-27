"""Joel Digitals app: connect, confirm logins, reset the password. The remote API is replaced by FakeApp."""
from unittest.mock import patch

import requests
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from core.models import AppLink, AppRequest


class FakeApp:
    """Behaves like main/login_approval_views.py in the joel_digitals project."""

    def __init__(self):
        self.approvals, self.links, self.down = {}, {}, False

    def post(self, url, data, **kwargs):
        if self.down:
            raise requests.ConnectionError
        path = url.split("/api/")[1].strip("/")
        code, body = 200, {}
        if data["client_secret"] != "geheim":
            code, body = 401, {"error": "invalid_client"}
        elif path == "app-link/create":
            self.links["ABCD-2345"] = {"status": "pending"}
            body = {"code": "ABCD-2345"}
        elif path == "app-link/status":
            body = self.links[data["code"]]
        elif path == "login-approval/create":
            running = [t for t, a in self.approvals.items() if a["status"] == "pending" and a["email"] == data["email"]]
            token = running[0] if running else f"token{len(self.approvals)}"
            self.approvals.setdefault(token, {"status": "pending", **data})
            body = {"token": token, "display_code": "42", "reused": bool(running)}
        elif path == "login-approval/status":
            body = {"status": self.approvals[data["token"]]["status"]}
        response = requests.Response()
        response.status_code = code
        response.json = lambda: body
        return response

    def answer(self, status):
        for approval in self.approvals.values():
            if approval["status"] == "pending":
                approval["status"] = status


@override_settings(JOEL_DIGITALS_CLIENT_ID="jds", JOEL_DIGITALS_CLIENT_SECRET="geheim")
class AppTests(TestCase):
    def setUp(self):
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.app = FakeApp()
        patcher = patch("core.joel_digitals.requests.post", self.app.post)
        patcher.start()
        self.addCleanup(patcher.stop)

    def link(self, confirm_login=False):
        return AppLink.objects.create(user=self.mia, email="mia@web.example", confirm_login=confirm_login)

    def sign_in(self, client=None, **data):
        return (client or self.client).post("/login/", {"username": "mia", "password": "geheim123", **data})

    def user_id(self, client=None):
        return (client or self.client).session.get("_auth_user_id")

    def reset(self, client=None, name="mia"):
        return (client or self.client).post("/password/reset/", {"username": name})

    # Connect
    def test_link(self):
        self.client.force_login(self.mia)
        self.client.post("/profile/app/", {"action": "link", "password": "falsch"})
        self.assertFalse(self.app.links)
        response = self.client.post("/profile/app/", {"action": "link", "password": "geheim123"}, follow=True)
        self.assertContains(response, "ABCD-2345")
        self.client.post("/profile/app/link/")
        self.assertFalse(AppLink.objects.exists())
        self.app.links["ABCD-2345"] = {"status": "confirmed", "email": "mia@web.example"}
        self.assertEqual(self.client.get("/profile/app/link/?status=1").json(), {"status": "confirmed"})
        self.assertContains(self.client.post("/profile/app/link/", follow=True), "Verknüpft mit mia@web.example")
        self.assertFalse(AppLink.objects.get().confirm_login)

    def test_settings_need_the_password(self):
        self.link()
        self.client.force_login(self.mia)
        self.client.post("/profile/app/", {"action": "save", "confirm_login": "on", "password": "falsch"})
        self.assertFalse(AppLink.objects.get().confirm_login)
        self.client.post("/profile/app/", {"action": "save", "confirm_login": "on", "password": "geheim123"})
        self.assertTrue(AppLink.objects.get().confirm_login)
        self.client.post("/profile/app/", {"action": "unlink", "password": "falsch"})
        self.assertTrue(AppLink.objects.exists())
        self.client.post("/profile/app/", {"action": "unlink", "password": "geheim123"})
        self.assertFalse(AppLink.objects.exists())

    # Login
    def test_login_without_confirmation(self):
        self.link()
        self.assertRedirects(self.sign_in(), "/search/", fetch_redirect_response=False)
        self.assertTrue(self.user_id())

    def test_login_waits_for_the_app(self):
        self.link(confirm_login=True)
        self.assertRedirects(self.sign_in(next="/notes/"), "/login/confirm/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/login/confirm/"), "42")
        self.client.post("/login/confirm/")
        self.assertIsNone(self.user_id())
        self.app.answer("approved")
        self.assertEqual(self.client.get("/login/confirm/?status=1").json(), {"status": "approved"})
        self.assertIsNone(self.user_id())
        self.assertRedirects(self.client.post("/login/confirm/"), "/notes/", fetch_redirect_response=False)
        self.assertEqual(self.user_id(), str(self.mia.pk))

    def test_login_denied_or_app_down(self):
        self.link(confirm_login=True)
        self.app.down = True
        self.assertContains(self.sign_in(), "nicht erreichbar")
        self.app.down = False
        self.sign_in()
        self.app.answer("denied")
        self.assertContains(self.client.post("/login/confirm/", follow=True), "abgelehnt")
        self.assertIsNone(self.user_id())

    def test_admin_login_cannot_skip_the_app(self):
        self.assertRedirects(self.client.get("/admin/login/?next=/admin/"), "/login/?next=/admin/")

    def test_login_with_the_app_instead_of_the_password(self):
        self.client.post("/login/", {"username": "mia", "next": "/notes/"})
        self.assertNotContains(self.client.get("/login/password/"), "App bestätigen")
        self.client.post("/login/password/", {"action": "app"})
        self.assertFalse(self.app.approvals)
        self.link()
        self.assertContains(self.client.get("/login/password/"), "App bestätigen")
        self.assertRedirects(self.client.post("/login/password/", {"action": "app"}), "/login/confirm/")
        self.client.post("/login/confirm/")
        self.assertIsNone(self.user_id())
        self.app.answer("approved")
        self.assertRedirects(self.client.post("/login/confirm/"), "/notes/", fetch_redirect_response=False)
        self.assertEqual(self.user_id(), str(self.mia.pk))

    def test_strangers_cannot_flood_the_app(self):
        self.link()
        for number in range(6):
            stranger = Client()
            stranger.post("/login/", {"username": "mia"})
            response = stranger.post("/login/password/", {"action": "app"})
            self.assertEqual(response.status_code, 302 if number < 5 else 200)
            self.app.answer("denied")
        self.assertContains(response, "Zu viele Versuche")

    def test_new_account_can_be_protected(self):
        self.client.post("/register/", {"first_name": "Lena", "next": "/notes/"})
        self.client.post("/register/address/", {"mail_kind": "jds", "email_local": "lena"})
        data = {"password1": "geheim123", "password2": "geheim123"}
        self.assertRedirects(self.client.post("/register/password/", data), "/register/app/")
        self.assertRedirects(
            self.client.post("/register/app/", {"action": "link", "confirm_login": "on"}), "/profile/app/link/")
        self.app.links["ABCD-2345"] = {"status": "confirmed", "email": "lena@web.example"}
        self.assertRedirects(self.client.post("/profile/app/link/"), "/notes/", fetch_redirect_response=False)
        link = AppLink.objects.get()
        self.assertEqual((link.user.username, link.email, link.confirm_login), ("lena", "lena@web.example", True))
        # The offer without a password is only for the moment after creating the account.
        self.assertRedirects(self.client.post("/register/app/", {"action": "link"}), "/profile/")

    # Reset
    def test_reset(self):
        self.link(confirm_login=True)
        other = Client()
        other.force_login(self.mia)
        self.assertRedirects(self.reset(name="MIA"), "/password/reset/confirm/")
        self.assertRedirects(self.client.get("/password/new/"), "/password/reset/")
        self.app.answer("approved")
        self.assertRedirects(self.client.post("/password/reset/confirm/"), "/password/new/")
        for first, second in (("abc", "abc"), ("neues123", "anders123")):
            self.client.post("/password/new/", {"password1": first, "password2": second})
            self.assertTrue(User.objects.get(pk=self.mia.pk).check_password("geheim123"))
        self.client.post("/password/new/", {"password1": "neues123", "password2": "neues123"})
        self.assertTrue(User.objects.get(pk=self.mia.pk).check_password("neues123"))
        self.assertTrue(self.user_id())
        self.assertEqual(other.get("/profile/").status_code, 302)

    def test_reset_needs_a_linked_app(self):
        for name in ("mia", "niemand"):
            self.assertContains(self.reset(name=name), "keine Joel-Digitals-App verknüpft")
        self.assertFalse(self.app.approvals)

    def test_reset_is_limited(self):
        self.link()
        for _ in range(3):
            self.assertEqual(self.reset(Client()).status_code, 302)
            self.app.answer("denied")
        self.assertContains(self.reset(Client()), "Zu viele Versuche")

    def test_approval_only_counts_for_the_browser_that_asked(self):
        """The API hands a running request to anyone, so a stranger must not be able to join it."""
        self.link(confirm_login=True)
        self.sign_in()
        stranger = Client()
        self.assertContains(self.reset(stranger), "wartet schon eine Anfrage")
        self.app.answer("approved")
        self.assertRedirects(stranger.post("/password/reset/confirm/"), "/password/reset/")
        # The approved login is no permission to set a password either.
        self.assertRedirects(self.client.post("/password/reset/confirm/"), "/password/reset/")
        self.client.post("/login/confirm/")
        self.assertTrue(self.user_id())

    def test_same_browser_can_try_again(self):
        self.link(confirm_login=True)
        self.sign_in()
        self.assertRedirects(self.sign_in(), "/login/confirm/")
        self.assertEqual(AppRequest.objects.count(), 1)

    def test_approval_works_once(self):
        self.link(confirm_login=True)
        self.sign_in()
        key = self.client.session["app_request"]
        self.app.answer("approved")
        self.client.post("/login/confirm/")
        again = Client()
        session = again.session
        session["app_request"] = key
        session.save()
        self.assertRedirects(again.post("/login/confirm/"), "/login/")
        self.assertIsNone(self.user_id(again))

    @override_settings(JOEL_DIGITALS_CLIENT_ID="")
    def test_hidden_without_credentials(self):
        self.client.post("/login/", {"username": "mia"})
        self.assertNotContains(self.client.get("/login/password/"), "Passwort vergessen")
        self.client.force_login(self.mia)
        self.assertNotContains(self.client.get("/profile/sicherheit/"), "Joel-Digitals-App")
