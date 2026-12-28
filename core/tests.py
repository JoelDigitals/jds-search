import base64
import imaplib
import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from api.models import APIKey
from core.settings_views import SECTIONS
from mail_app import accounts
from mail_app.models import Email, MailAccount, UserEmail
from marketplace.models import CartItem, Product
from notes.models import Note
from planner.models import Calendar, Event
from present.models import BusinessProfile, BusinessReview
from search import ads, ads_manager
from search.models import AdCampaign, DomainVerification, SearchIndex, SearchQuery, Wallet

PUBLIC = [
    "/", "/login/", "/register/", "/translate/", "/news/", "/developer/", "/search/", "/search/?q=test",
    "/search/maps/", "/search/privacy/", "/impressum/", "/nutzungsbedingungen/", "/search/dns-guide/", "/jdai/", "/planner/", "/marketplace/",
    "/insights/", "/present/", "/search/ads/", "/api/", "/api/?q=mail", "/robots.txt", "/sitemap.xml", "/api/v1/search/?q=a",
    "/api/v1/search/stats/", "/api/v1/marketplace/products/",
]
PRIVATE = [
    "/profile/", "/mail/", "/mail/accounts/", "/mail/compose/", "/mail/folder/starred/", "/planner/create/", "/marketplace/create/",
    "/marketplace/cart/", "/present/my/", "/notes/", "/search/history/", "/console/", "/search/ads/campaigns/",
    "/search/ads/keywords/", "/search/ads/terms/", "/search/ads/billing/",
    "/search/ads/create/", "/search/wallet/topup/",
]


@override_settings(AI_ENABLED=False)
class JDSTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.tom = User.objects.create_user("tom", password="geheim123")
        self.client.force_login(self.mia)


class PageTests(JDSTestCase):
    def test_pages_load(self):
        for url in PUBLIC + PRIVATE:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.client.logout()
        for url in PUBLIC:
            with self.subTest(url, user="anonymous"):
                self.assertEqual(self.client.get(url).status_code, 200)
        for url in PRIVATE:
            with self.subTest(url, user="anonymous"):
                self.assertRedirects(self.client.get(url), f"/login/?next={url}", fetch_redirect_response=False)

    def test_broken_parameters(self):
        for url in ("/planner/?month=13", "/planner/?year=abc", "/api/v1/search/?q=a&page=x",
                    "/mail/compose/?reply=" + "9" * 40, "/planner/create/?date=2026-02-31"):
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_subdomains(self):
        def get(host, path, **headers):
            return self.client.get(path, headers={"host": f"{host}.lvh.me", **headers})

        page = get("mail", "/")
        self.assertContains(page, "Posteingang")
        self.assertContains(page, 'href="/compose/"')
        self.assertNotContains(page, 'href="/mail/')
        self.assertContains(page, 'href="/notes/"')  # other services keep their path
        for host, title in (("search", "JDS"), ("maps", "Maps"), ("planner", "Kalender"), ("notes", "Notizen"),
                            ("jdai", "JDAI"), ("ads", "JDS Ads"), ("api", "API"), ("news", "News"),
                            ("marketplace", "Markt"), ("present", "JDS"), ("insights", "Insights"), ("translate", "JDS")):
            with self.subTest(host):
                self.assertContains(get(host, "/"), title)
        for host, path, target in (
            ("mail", "/mail/", "/"), ("mail", "/mail/compose/?to=a@b.de", "/compose/?to=a@b.de"),
            ("mail", "/compose", "/compose/"), ("mail", "/notes/?q=a", "http://lvh.me/notes/?q=a"),
            ("mail", "/gibt/es/nicht/", "http://lvh.me/gibt/es/nicht/"), ("mail", "/mail//evil.example/", "/evil.example/"),
            ("present", "/search/", "http://lvh.me/search/"), ("insights", "/notes/", "http://lvh.me/notes/"),
            ("maps", "/search/maps/", "/"), ("search", "/search/maps/", "/maps/"),
        ):
            with self.subTest(host + path):
                response = get(host, path)
                self.assertIn(response.status_code, (301, 302))
                self.assertEqual(response["Location"], target)
        # Scripts and forms may use both addresses.
        self.assertEqual(get("maps", "/search/maps/data/", **{"sec-fetch-mode": "cors"}).status_code, 200)
        for path in ("/compose/", "/mail/compose/"):
            response = self.client.post(path, {"action": "draft", "to": "", "body": "x"}, headers={"host": "mail.lvh.me"})
            self.assertEqual(response["Location"], "/folder/draft/")
        self.assertContains(get("mail", "/app/mail.json"), '"scope": "/"')
        self.assertContains(get("mail", "/app/mail.json"), '"url": "/compose/"')
        self.assertContains(self.client.get("/mail/"), 'href="/mail/compose/"')
        self.client.logout()
        self.assertIn("/login/?next=/mail/compose/", get("mail", "/compose/")["Location"])

    def test_services_have_a_header_with_search(self):
        for path, brand, action in (
            ("/mail/", "JDS Mail", "/mail/"), ("/mail/folder/sent/", "JDS Mail", "/mail/folder/sent/"),
            ("/notes/", "JDS Notizen", "/notes/"), ("/marketplace/", "JDS Markt", "/marketplace/"),
            ("/present/", "JDS Present", "/present/"), ("/news/", "JDS News", "/search/"),
        ):
            page = self.client.get(path)
            self.assertContains(page, f'aria-label="{brand}"')
            self.assertContains(page, f'action="{action}" class="app-find"')
            self.assertContains(page, 'type="search"', count=1)
        for path in ("/planner/", "/jdai/", "/translate/", "/insights/"):
            self.assertContains(self.client.get(path), 'class="app-brand"')
        self.assertNotContains(self.client.get("/profile/"), 'class="app-brand"')

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_legal_pages_can_be_reached_from_everywhere(self):
        for path in ("/", "/mail/", "/search/", "/search/?q=test", "/search/maps/", "/marketplace/", "/jdai/", "/profile/"):
            with self.subTest(path):
                page = self.client.get(path, follow=True)
                for link in ("/impressum/", "/search/privacy/", "/nutzungsbedingungen/"):
                    self.assertContains(page, f'href="{link}"')
        for host in ("mail", "present", "auth", "maps"):  # /present/<name>/ must not take the address
            answer = self.client.get("/impressum/", headers={"host": f"{host}.jds-search.de"})
            self.assertRedirects(answer, "http://jds-search.de/impressum/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/impressum/"), "Niederwiesstraße 20")

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_searches_are_kept_without_ip_address(self):
        self.client.get("/search/?q=ohne+adresse")
        self.client.get("/api/v1/search/?q=ohne+adresse")
        self.assertEqual({row.ip_address for row in SearchQuery.objects.filter(query="ohne adresse")}, {None})

    @override_settings(ALLOWED_HOSTS=["*"], SUBDOMAIN_LINKS={"*"})
    def test_links_lead_to_the_subdomains(self):
        def get(host, path="/"):
            return self.client.get(path, headers={"host": host})

        names = {"maps", "mail", "planner", "notes", "marketplace", "present", "translate", "news", "jdai", "search",
                 "insights", "ads"}
        for host in ("jds-search.de", "mail.jds-search.de", "maps.jds-search.de"):
            page = get(host)
            for name in names - {host.split(".")[0]}:
                with self.subTest(host, link=name):
                    self.assertContains(page, f'href="http://{name}.jds-search.de/"')
        page = get("jds-search.de")
        self.assertContains(page, 'action="/search/"')  # forms stay
        self.assertContains(page, 'href="/profile/"')
        self.assertContains(get("mail.jds-search.de"), 'href="/compose/"')
        self.assertContains(get("mail.jds-search.de"), 'href="/profile/"')
        self.assertContains(get("mail.lvh.me:8000"), 'href="http://maps.lvh.me:8000/"')
        # Unknown addresses such as onrender.com have no subdomains of ours.
        self.assertContains(get("jds-search.onrender.com"), 'href="/mail/"')
        with override_settings(SUBDOMAIN_LINKS={"maps"}):
            page = get("jds-search.de")
            self.assertContains(page, 'href="http://maps.jds-search.de/"')
            self.assertContains(page, 'href="/mail/"')

    @override_settings(ALLOWED_HOSTS=["*"], SUBDOMAIN_LINKS={"*"}, MAIN_SERVICES={"search"})
    def test_search_lives_on_the_main_domain(self):
        def get(host, path="/", **headers):
            return self.client.get(path, headers={"host": f"{host}jds-search.de", **headers})

        for path, target in (("/", "/search/"), ("/?q=tee&type=news", "/search/?q=tee&type=news"), ("/search/?q=tee", "/search/?q=tee"),
                             ("/history/", "/search/history/"), ("/maps/", "/search/maps/"), ("/mail/", "/mail/")):
            with self.subTest(path):
                self.assertEqual(get("search.", path)["Location"], "http://jds-search.de" + target)
        self.assertEqual(get("search.", "/search/autocomplete/?q=te", **{"sec-fetch-mode": "cors"}).status_code, 200)
        self.assertContains(get("mail."), 'href="http://jds-search.de/search/"')
        self.assertContains(get(""), 'href="/search/"')
        self.assertContains(get(""), 'href="http://mail.jds-search.de/"')
        self.assertEqual(get("", "/search/?q=tee").status_code, 200)

    @override_settings(ALLOWED_HOSTS=["*"], SUBDOMAIN_LINKS={"*"})
    def test_crawlers_stay_on_the_main_domain(self):
        def get(host, path="/"):
            return self.client.get(path, headers={"host": host, "User-Agent": "Googlebot/2.1"})

        self.assertEqual(get("present.jds-search.de", "/tom/")["Location"], "http://jds-search.de/present/tom/")
        self.assertEqual(get("maps.jds-search.de")["Location"], "http://jds-search.de/search/maps/")
        self.assertContains(get("jds-search.de"), 'href="/search/maps/"')
        self.assertNotContains(get("jds-search.de"), "//maps.jds-search.de")

    @override_settings(JDS_PROXY_KEY="k1")
    def test_cloudflare_worker(self):
        def get(key):
            return self.client.get("/", headers={
                "host": "jds-search.onrender.com", "x-jds-key": key, "x-jds-host": "mail.jds-search.de"})

        self.assertContains(get("k1"), "Posteingang")
        for key in ("", "falsch", "ü"):
            self.assertNotContains(get(key), "Posteingang")
        with override_settings(JDS_PROXY_KEY=""):
            self.assertNotContains(get(""), "Posteingang")


class MapTests(JDSTestCase):
    def test_map_tiles_get_a_referrer(self):
        """OpenStreetMap answers requests without one with "Access blocked"."""
        response = self.client.get("/search/maps/")
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")


def register(client, next="", first_name="Lena", last_name="", password1="geheim123", password2="geheim123", **address):
    """All steps up to the first one that shows an error."""
    client.logout()
    response = client.post("/register/", {"first_name": first_name, "last_name": last_name, "next": next})
    if response.status_code == 302:
        response = client.post("/register/address/", {"mail_kind": "jds", "email_local": "lena.k", **address})
    if response.status_code == 302:
        response = client.post("/register/password/", {"password1": password1, "password2": password2})
    return response


class AccountTests(JDSTestCase):
    def register(self, next="", **data):
        return register(self.client, next, **data)

    def test_register(self):
        response = self.register(next="/notes/", first_name="Lena", last_name="Köhler")
        self.assertRedirects(response, "/notes/", fetch_redirect_response=False)
        lena = User.objects.get(username="lena.k")
        self.assertEqual((lena.first_name, lena.last_name), ("Lena", "Köhler"))
        self.assertEqual(UserEmail.objects.get().address, "lena.k@jds-search.de")
        self.assertEqual(self.client.session["_auth_user_id"], str(lena.pk))

    def test_register_suggests_free_addresses(self):
        User.objects.create_user("lena.koehler")
        self.client.logout()
        page = self.client.post("/register/", {"first_name": "Lena", "last_name": "Köhler"}, follow=True)
        self.assertNotIn("lena.koehler", page.context["suggestions"])
        name = page.context["suggestions"][0]
        self.client.post("/register/address/", {"mail_kind": f"jds:{name}"})
        self.client.post("/register/password/", {"password1": "geheim123", "password2": "geheim123"})
        self.assertTrue(User.objects.filter(username=name).exists())

    def test_register_cannot_take_over_an_address(self):
        self.assertContains(self.register(email_local="tom"), "bereits vergeben")
        self.assertEqual(self.client.get("/register/password/").status_code, 302)
        self.register(password2="anders123")
        User.objects.create_user("lena.k")  # taken between two steps
        self.assertContains(self.client.post("/register/password/", {
            "password1": "geheim123", "password2": "geheim123"}), "bereits vergeben")
        self.assertEqual(User.objects.filter(username="lena.k").count(), 1)

    def test_register_password(self):
        self.assertContains(self.register(password1="kurz", password2="kurz"), "mindestens 8 Zeichen")
        self.assertContains(self.register(password2="anders123"), "stimmen nicht überein")
        self.assertFalse(User.objects.filter(username="lena.k").exists())

    def test_login_in_steps(self):
        self.client.logout()
        self.assertEqual(self.client.get("/login/password/").status_code, 302)
        self.assertContains(self.client.post("/login/", {"username": "niemand"}), "gibt es nicht")
        page = self.client.post("/login/", {"username": "Mia", "next": "/notes/"}, follow=True)
        self.assertContains(page, "Willkommen")
        self.assertContains(self.client.post("/login/password/", {"password": "falsch"}), "Falsches Passwort")
        response = self.client.post("/login/password/", {"password": "geheim123"})
        self.assertRedirects(response, "/notes/", fetch_redirect_response=False)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.mia.pk))

    def test_guessing_passwords_is_stopped(self):
        self.client.logout()
        self.client.post("/login/", {"username": "mia"})
        for _ in range(10):
            self.client.post("/login/password/", {"password": "falsch"})
        self.assertContains(self.client.post("/login/password/", {"password": "geheim123"}), "Zu viele falsche")
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(AUTH_HOST="auth.jds-search.de", DEBUG=False)
    def test_auth_subdomain(self):
        def get(host, path):
            return self.client.get(path, headers={"host": host})

        self.client.logout()
        for host, path, target in (
            ("mail.jds-search.de", "/login/?next=/mail/compose/", "https://mail.jds-search.de/compose/"),
            ("mail.jds-search.de", "/register/", "https://mail.jds-search.de/"),
            ("jds-search.de", "/login/?next=/notes/", "https://jds-search.de/notes/"),
        ):
            with self.subTest(host + path):
                there = get(host, path)["Location"]
                self.assertTrue(there.startswith(f"https://auth.jds-search.de{path.split('?')[0]}?"), there)
                self.assertEqual(parse_qs(urlsplit(there).query)["next"], [target])
        page = get("auth.jds-search.de", "/login/?next=https://mail.jds-search.de/")
        self.assertContains(page, "Weiter zu JDS Mail")
        self.assertEqual(get("auth.jds-search.de", "/notes/")["Location"], "http://jds-search.de/notes/")
        self.assertEqual(get("auth.jds-search.de", "/")["Location"], "/profile/")
        self.assertEqual(get("jds-search.onrender.com", "/login/").status_code, 200)
        for target, expected in (
            ("https://mail.jds-search.de/compose/", "https://mail.jds-search.de/compose/"),
            ("https://evil.example/", "/search/"), ("https://jds-search.de.evil.example/", "/search/"),
            ("https://unbekannt.jds-search.de/", "/search/"), ("http://mail.jds-search.de/", "/search/"),
            ("https://mail.jds-search.de@evil.example/", "/search/"), ("https://mail.jds-search.de:8443/", "/search/"),
            ("https://evil.example\\.jds-search.de/", "/search/"),
        ):
            with self.subTest(target):
                response = self.client.post("/login/", {"username": "mia", "password": "geheim123", "next": target},
                                            headers={"host": "auth.jds-search.de"})
                self.assertEqual(response["Location"], expected)

    def test_login_names(self):
        self.mia.email = "mia@web.example"
        self.mia.save()
        for name in ("mia", "Mia", " MIA ", "Mia@Web.example", "mia@jds-search.de"):
            with self.subTest(name):
                self.client.logout()
                self.client.post("/login/", {"username": name, "password": "geheim123"})
                self.assertEqual(self.client.session.get("_auth_user_id"), str(self.mia.pk))
        self.client.logout()
        self.client.post("/login/", {"username": "Mia", "password": "falsch"})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_only_redirects_to_this_site(self):
        data = {"username": "mia", "password": "geheim123"}
        for target, expected in (("/notes/", "/notes/"), ("https://evil.example/", "/search/"),
                                 ("//evil.example/", "/search/"), ("/\\evil.example", "/search/")):
            with self.subTest(target):
                response = self.client.post("/login/", {**data, "next": target})
                self.assertRedirects(response, expected, fetch_redirect_response=False)


class MailTests(JDSTestCase):
    def test_send_between_users(self):
        self.client.post("/mail/compose/", {"to": "tom@jds-search.de", "subject": "Hi", "body": "Text"})
        self.assertEqual(Email.objects.get(user=self.mia).folder, "sent")
        received = Email.objects.get(user=self.tom)
        self.assertEqual((received.folder, received.is_read, received.sender), ("inbox", False, "mia@jds-search.de"))
        self.assertEqual(self.client.get(f"/mail/detail/{received.pk}/").status_code, 404)

    def test_unknown_address_becomes_a_draft(self):
        self.client.post("/mail/compose/", {"to": "niemand@jds-search.de", "subject": "Hi", "body": "Text"})
        self.assertEqual(Email.objects.get().folder, "draft")

    def test_draft_can_be_sent(self):
        self.client.post("/mail/compose/", {"action": "draft", "to": "", "subject": "", "body": "Halb"})
        draft = Email.objects.get()
        self.assertContains(self.client.get(f"/mail/compose/?draft={draft.pk}"), "Halb")
        self.client.post("/mail/compose/", {"draft": draft.pk, "to": "tom@jds-search.de", "subject": "A", "body": "B"})
        self.assertFalse(Email.objects.filter(folder="draft").exists())

    def test_actions(self):
        mail = Email.objects.create(user=self.mia, sender="a@b.de", recipient="mia@jds-search.de", subject="S",
                                    body="B", folder="inbox")
        self.assertEqual(self.client.get(f"/mail/action/{mail.pk}/trash/").status_code, 405)
        self.assertEqual(self.client.post(f"/mail/action/{mail.pk}/delete/").status_code, 404)
        self.client.post(f"/mail/action/{mail.pk}/trash/")
        self.client.post(f"/mail/action/{mail.pk}/delete/")
        self.assertFalse(Email.objects.exists())

    @override_settings(MAIL_WEBHOOK_SECRET="s3")
    def test_webhook(self):
        data = {"from": "a@b.de", "to": "mia@jds-search.de", "subject": "S", "text": "T"}
        self.assertEqual(self.client.post("/mail/webhook/", data).status_code, 403)
        self.assertEqual(self.client.post("/mail/webhook/?secret=s3", data).json(), {"status": "ok"})
        self.assertEqual(Email.objects.get().user, self.mia)

    def test_webhook_is_closed_without_a_secret(self):
        self.assertEqual(self.client.post("/mail/webhook/?secret=", {"to": "mia@jds-search.de"}).status_code, 403)

    @override_settings(MAIL_WEBHOOK_SECRET="s3")
    def test_webhook_of_forward_email(self):
        data = {
            "messageId": "<1@b.de>", "subject": "Hallo", "from": {"value": [{"address": "A@b.de", "name": "A"}]},
            "to": {"value": [{"address": "tom@jds-search.de"}]}, "recipients": ["mia@jds-search.de"],
            "html": "<style>x</style><p>Guten <b>Tag</b></p>",
        }

        def post(**extra):
            return self.client.post("/mail/webhook/?secret=s3", {**data, **extra}, content_type="application/json").json()

        self.assertEqual(post(), {"status": "ok"})
        mail = Email.objects.get()
        self.assertEqual((mail.user, mail.sender, mail.folder), (self.mia, "a@b.de", "inbox"))
        self.assertIn("Tag", mail.body)
        self.assertNotIn("<", mail.body)
        post()  # the provider delivers the same mail again
        self.assertEqual(Email.objects.count(), 1)
        post(messageId="<2@b.de>", dmarc={"status": {"result": "fail"}})
        self.assertEqual(Email.objects.filter(folder="spam").count(), 1)

    @override_settings(RESEND_API_KEY="k", MAIL_DAILY_LIMIT=1)
    def test_mail_to_the_outside(self):
        with patch("mail_app.delivery.requests.post") as post:
            for _ in range(2):
                self.client.post("/mail/compose/", {"to": "x@gmx.de", "subject": "Hi", "body": "Text"})
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["json"]["from"], "mia@jds-search.de")
        self.assertEqual(sorted(Email.objects.values_list("folder", flat=True)), ["draft", "sent"])

    @override_settings(SMTP2GO_API_KEY="k", MAIL_SENDERS={"mia"})
    def test_mail_to_the_outside_with_smtp2go(self):
        def send(succeeded=1):
            with patch("mail_app.delivery.requests.post") as post:
                post.return_value.json.return_value = {"data": {"succeeded": succeeded}}
                self.client.post("/mail/compose/", {"to": "x@gmx.de", "subject": "Hi", "body": "Text"})
            return post

        post = send()
        self.assertEqual(post.call_args.kwargs["json"], {
            "sender": "mia@jds-search.de", "to": ["x@gmx.de"], "subject": "Hi", "text_body": "Text"})
        self.assertEqual(Email.objects.get().folder, "sent")
        send(succeeded=0)  # answered with 200, but refused
        self.assertEqual(Email.objects.filter(folder="draft").count(), 1)
        self.assertNotContains(self.client.get("/mail/compose/"), "verbinde ein eigenes Postfach")
        with override_settings(MAIL_SENDERS={"*"}, MAIL_SHARED_LIMIT=3):  # everyone, but fewer each
            self.assertTrue(send().called)
            self.assertFalse(send().called)
        with override_settings(MAIL_SENDERS=set()):
            self.assertFalse(send().called)
            self.assertContains(self.client.get("/mail/compose/"), "verbinde ein eigenes Postfach")

    @override_settings(RESEND_API_KEY="", EMAIL_HOST_USER="")
    def test_without_a_mail_service_nothing_is_called_sent(self):
        self.client.post("/mail/compose/", {"to": "x@gmx.de", "subject": "Hi", "body": "Text"})
        self.assertEqual(Email.objects.get().folder, "draft")


class SettingsTests(JDSTestCase):
    def post(self, **data):
        return self.client.post("/profile/persoenlich/", data, follow=True)

    def test_every_section_opens(self):
        for section in SECTIONS:
            with self.subTest(section):
                self.assertContains(self.client.get("/profile/"), f'href="/profile/{section}/"')
                self.assertContains(self.client.get(f"/profile/{section}/"), 'aria-current="page"')
        self.assertEqual(self.client.get("/profile/gibtsnicht/").status_code, 404)

    def test_suggestions_can_be_switched_off(self):
        SearchQuery.objects.create(user=self.mia, query="kaffee")
        self.assertTrue(self.client.get("/search/autocomplete/?q=kaf").json()["suggestions"])
        self.client.cookies["jds-suggest"] = "0"
        self.assertEqual(self.client.get("/search/autocomplete/?q=kaf").json()["suggestions"], [])

    def test_mail_address_cannot_be_changed(self):
        User.objects.filter(pk=self.mia.pk).update(email="mia@web.example")
        page = self.post(action="name", first_name="Mia", last_name="Groß", email="neu@web.example", username="neu")
        self.assertContains(page, "mia@web.example")
        self.assertNotContains(page, 'name="email"')
        self.mia.refresh_from_db()
        self.assertEqual((self.mia.email, self.mia.username, self.mia.last_name), ("mia@web.example", "mia", "Groß"))

    def test_password(self):
        new = {"action": "password", "new_password": "neues-pw1", "new_password2": "neues-pw1"}
        self.assertContains(self.post(**new, password="falsch"), "stimmt nicht")
        self.assertContains(self.post(**{**new, "new_password2": "anders"}, password="geheim123"), "nicht überein")
        self.assertContains(self.post(**{**new, "new_password": "kurz"}, password="geheim123"), "mindestens 8")
        other = Client()
        other.force_login(self.mia)
        self.assertContains(self.post(**new, password="geheim123"), "ist geändert")
        self.mia.refresh_from_db()
        self.assertTrue(self.mia.check_password("neues-pw1"))
        self.assertEqual((other.get("/profile/").status_code, self.client.get("/profile/").status_code), (302, 200))

    def test_signing_out_other_devices(self):
        other, tom = Client(), Client()
        other.force_login(self.mia)
        tom.force_login(self.tom)
        self.post(action="sessions")
        self.assertEqual([c.get("/profile/").status_code for c in (other, tom, self.client)], [302, 200, 200])

    def test_history_can_be_switched_off_and_cleared(self):
        SearchQuery.objects.create(user=self.tom, query="bleibt")
        self.client.get("/search/?q=eins")
        self.client.cookies["jds-history"] = "0"
        self.client.get("/search/?q=zwei")
        self.assertEqual([q.query for q in SearchQuery.objects.filter(user=self.mia)], ["eins"])
        self.post(action="history")
        self.assertEqual([q.query for q in SearchQuery.objects.exclude(user=None)], ["bleibt"])

    def test_export_has_own_data_and_no_secrets(self):
        Note.objects.create(user=self.mia, title="Meine")
        Note.objects.create(user=self.tom, title="Fremde")
        BusinessProfile.objects.create(user=self.mia, business_name="Mias Laden")
        MailAccount.objects.create(user=self.mia, address="mia@gmail.example", kind="gmail", secret="streng-geheim")
        text = self.client.get("/profile/data/").content.decode()
        for word in ("Meine", "Mias Laden", "mia@gmail.example"):
            self.assertIn(word, text)
        for word in ("Fremde", "streng-geheim", self.mia.password):
            self.assertNotIn(word, text)
        self.client.logout()
        self.assertEqual(self.client.get("/profile/data/").status_code, 302)

    def test_deleting_the_account(self):
        Note.objects.create(user=self.mia, title="Weg")
        Note.objects.create(user=self.tom, title="Bleibt")
        for data in ({"password": "falsch", "sure": "on"}, {"password": "geheim123"}):
            self.client.post("/profile/delete/", data)
            self.assertTrue(User.objects.filter(username="mia").exists())
        self.assertRedirects(self.client.post("/profile/delete/", {"password": "geheim123", "sure": "on"}), "/")
        self.assertEqual(list(User.objects.values_list("username", flat=True)), ["tom"])
        self.assertEqual(Note.objects.get().title, "Bleibt")
        self.tom.is_staff = True
        self.tom.save()
        self.client.force_login(self.tom)
        self.client.post("/profile/delete/", {"password": "geheim123", "sure": "on"})
        self.assertTrue(User.objects.filter(username="tom").exists())


class NoJDSAddressTests(JDSTestCase):
    def register(self, **data):
        return register(self.client, **{"mail_kind": "other", "email": "Lena@Gmail.example", **data})

    def test_register_with_another_address(self):
        self.assertRedirects(self.register(), "/search/")
        lena = User.objects.get(username="lena")
        self.assertEqual((lena.email, lena.email_address.address), ("lena@gmail.example", None))
        for url in ("/mail/", "/mail/compose/"):
            self.assertContains(self.client.get(url), "noch keine JDS-Mail-Adresse")
        self.client.force_login(self.mia)
        self.client.post("/mail/compose/", {"to": "lena@jds-search.de", "subject": "Hi", "body": "x"})
        self.assertEqual(Email.objects.get().folder, "draft")

    def test_bad_addresses(self):
        self.mia.email = "mia@web.example"
        self.mia.save()
        for address in ("", "kaputt", "tom@jds-search.de", "MIA@web.example"):
            with self.subTest(address):
                self.assertEqual(self.register(email=address).status_code, 200)
                self.assertFalse(User.objects.filter(username="lena").exists())

    def test_address_can_be_added_later(self):
        self.register()
        self.client.post("/mail/address/", {"email_local": "tom"})
        self.assertIsNone(UserEmail.objects.get().address)
        self.client.post("/mail/address/", {"email_local": "lena"})
        self.assertEqual(UserEmail.objects.get().address, "lena@jds-search.de")
        self.client.post("/mail/address/", {"email_local": "zweite"})
        self.assertEqual(UserEmail.objects.get().address, "lena@jds-search.de")
        self.assertContains(self.client.get("/mail/"), "Posteingang")


class FakeIMAP:
    """The answers of a real server for the commands used in accounts.py."""
    password, validity = "app-pass", b"7"
    mails, fetches = {}, 0

    def __init__(self, host, **kwargs):
        self.host = host

    def login(self, user, password):
        if password != self.password:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    def select(self, name, readonly):
        assert readonly

    def response(self, name):
        return name, [self.validity]

    def uid(self, command, *args):
        if command == "search":
            first = 1 if args[1] == "ALL" else int(args[1].split()[1].split(":")[0])
            found = [uid for uid in self.mails if uid >= first] or list(self.mails)[-1:]
            return "OK", [" ".join(map(str, found)).encode()]
        FakeIMAP.fetches += 1
        answer = []
        for number, uid in enumerate(map(int, args[0].split(","))):
            if number % 2:  # flags behind the mail are allowed as well
                answer += [(b"1 (UID %d BODY[]<0> {9}" % uid, self.mails[uid]), b" FLAGS (\\Seen))"]
            else:
                answer += [(b"1 (UID %d FLAGS (\\Seen) BODY[]<0> {9}" % uid, self.mails[uid]), b")"]
        return "OK", answer

    def logout(self):
        pass


def raw_mail(subject):
    return (f"From: Oma <oma@web.example>\r\nTo: mia@gmx.de\r\nSubject: {subject}\r\n"
            "Date: Fri, 25 Dec 2026 10:00:00 +0100\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
            "<p>Frohes <b>Fest</b></p>").encode()


@override_settings(MAIL_ACCOUNT_KEY="k", MAIL_SMTP=True, GOOGLE_CLIENT_ID="id", GOOGLE_CLIENT_SECRET="s")
class MailAccountTests(JDSTestCase):
    def setUp(self):
        super().setUp()
        FakeIMAP.mails, FakeIMAP.validity = {1: raw_mail("Eins"), 2: raw_mail("=?utf-8?q?Gr=C3=BC=C3=9Fe?=")}, b"7"
        patcher = patch("mail_app.accounts.imaplib.IMAP4_SSL", FakeIMAP)
        patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self, **data):
        return self.client.post("/mail/accounts/", {"address": "mia@gmx.de", "password": "app-pass", **data})

    def sync(self):
        MailAccount.objects.update(last_sync=None)
        return self.client.post("/mail/sync/").json()

    def test_connect_and_fetch(self):
        self.assertContains(self.connect(password="falsch"), "App-Passwort")
        refused = self.connect(address="mia@gmail.com", password="falsch")
        self.assertContains(refused, "Dein normales Google-Passwort geht hier nicht")
        self.assertContains(refused, "App-Passwort bei Google erstellen")
        with patch.object(FakeIMAP, "password", "abcdefghijklmnop"):  # pasted with Google's no-break spaces
            self.assertRedirects(self.connect(address="mia@gmail.com", password="abcd\u00a0efgh ijkl mnop "), "/mail/")
        MailAccount.objects.all().delete()
        self.assertFalse(MailAccount.objects.exists())
        self.assertRedirects(self.connect(), "/mail/")
        self.assertNotIn("app-pass", MailAccount.objects.get().secret)
        self.assertEqual(self.sync(), {"new": 2, "more": False})
        mail = Email.objects.get(subject="Grüße")
        self.assertEqual((mail.sender, mail.recipient, mail.is_read), ("oma@web.example", "mia@gmx.de", True))
        self.assertEqual((mail.created_at.day, mail.body), (25, "Frohes\nFest"))
        mail.delete()
        self.assertEqual(self.sync()["new"], 0)
        FakeIMAP.mails[3] = raw_mail("Drei")
        self.assertEqual(self.sync()["new"], 1)
        FakeIMAP.validity = b"8"
        self.assertEqual(self.sync()["new"], 0)
        self.assertEqual(self.client.post("/mail/sync/").json(), {"new": 0, "more": False})
        account = MailAccount.objects.get()
        self.assertEqual(account.cursor, "8:3")
        self.assertContains(self.client.get(f"/mail/?account={account.pk}"), "Drei")
        self.client.force_login(self.tom)
        self.assertEqual(self.client.post(f"/mail/accounts/{account.pk}/disconnect/").status_code, 404)
        self.client.force_login(self.mia)
        self.client.post(f"/mail/accounts/{account.pk}/disconnect/")
        self.assertFalse(Email.objects.exists() or MailAccount.objects.exists())

    def test_a_full_mailbox_arrives_completely(self):
        FakeIMAP.mails = {uid: raw_mail(f"Nr {uid}") for uid in range(1, 41)}
        self.connect()
        FakeIMAP.fetches = 0
        with self.assertNumQueries(25):
            self.assertEqual(self.sync(), {"new": 25, "more": True})  # the newest 25
        self.assertEqual(FakeIMAP.fetches, 3)
        self.assertEqual(self.client.post("/mail/sync/").json(), {"new": 0, "more": False})
        self.assertFalse(Email.objects.filter(is_read=False).exists())
        self.assertTrue(Email.objects.filter(subject="Nr 40", created_at__day=25).exists())
        FakeIMAP.mails.update({uid: raw_mail(f"Nr {uid}") for uid in range(41, 53)})
        with patch("mail_app.accounts.TIME_LIMIT", -1):
            self.assertEqual(self.sync()["new"], 0)
        with patch("mail_app.accounts.time.monotonic", side_effect=[0, 1, 99, 99]):  # too slow after the first ten
            self.assertEqual(self.sync(), {"new": 10, "more": True})
        self.assertEqual(self.client.post("/mail/sync/").json(), {"new": 2, "more": False})
        self.assertEqual(Email.objects.count(), 37)

    def test_only_known_servers(self):
        for data in ({"kind": "10.0.0.1"}, {"address": "x@firma.example"}):
            self.assertContains(self.connect(**data), "wähle einen Anbieter")

    def test_errors_are_shown(self):
        self.connect()
        with patch.object(FakeIMAP, "password", "neu"):
            self.sync()
        self.assertContains(self.client.get("/mail/accounts/"), "Anmeldung abgelehnt")

    def test_send_by_smtp(self):
        self.connect()
        account = MailAccount.objects.get()
        data = {"from": account.pk, "to": "x@web.example", "subject": "Hi", "body": "Text"}
        with patch("mail_app.accounts.smtplib.SMTP") as smtp:
            self.client.post("/mail/compose/", data)
            message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
            self.assertEqual((message["From"], message["To"]), ("mia@gmx.de", "x@web.example"))
            self.client.force_login(self.tom)  # a foreign mailbox is ignored
            self.client.post("/mail/compose/", data)
            self.assertEqual(smtp.call_count, 1)
        self.assertEqual(Email.objects.get(user=self.mia).folder, "sent")
        self.assertEqual(Email.objects.get(user=self.tom).sender, "tom@jds-search.de")

    @override_settings(MAIL_SMTP=False)
    def test_receive_only_without_a_jds_address(self):
        UserEmail.objects.create(user=self.mia, address=None)
        self.connect()
        response = self.client.post("/mail/compose/", {"to": "x@web.example", "subject": "Hi", "body": "Text"})
        self.assertContains(response, "nur empfangen")
        self.assertFalse(Email.objects.exists())

    @override_settings(MAIL_ACCOUNT_KEY="")
    def test_off_without_a_key(self):
        self.assertContains(self.connect(), "noch nicht verbinden")
        self.assertEqual(self.client.post("/mail/google/").status_code, 404)

    def test_google(self):
        url = self.client.post("/mail/google/").url
        state = parse_qs(urlsplit(url).query)["state"][0]
        scope = " ".join(accounts.GOOGLE_SCOPES)
        text = base64.urlsafe_b64encode("Grüße".encode()).decode().rstrip("=")
        sent = []

        def token(url, data=None, **kwargs):
            return Mock(status_code=200, json=lambda: {"access_token": "a", "refresh_token": "geheim", "scope": scope})

        def gmail(method, url, **kwargs):
            if url.endswith("/profile"):
                answer = {"emailAddress": "Mia@gmail.com"}
            elif url.endswith("/send"):
                sent.append(base64.urlsafe_b64decode(kwargs["json"]["raw"]).decode())
                answer = {}
            elif url.endswith("/messages"):
                answer = {"messages": [{"id": "m1"}]}
            else:
                answer = {"internalDate": "1798200000000", "labelIds": ["UNREAD"], "payload": {
                    "mimeType": "multipart/mixed", "headers": [{"name": "From", "value": "Oma <oma@web.example>"},
                                                               {"name": "Subject", "value": "Hallo"}],
                    "parts": [{"mimeType": "text/plain", "body": {"data": text}}]}}
            return Mock(status_code=200, json=lambda: answer)

        with patch("mail_app.accounts.requests.post", token), patch("mail_app.accounts.requests.request", gmail):
            self.client.get("/mail/google/callback/?code=c&state=falsch")
            self.assertFalse(MailAccount.objects.exists())
            state = parse_qs(urlsplit(self.client.post("/mail/google/").url).query)["state"][0]
            self.client.get(f"/mail/google/callback/?code=c&state={state}")
            account = MailAccount.objects.get()
            self.assertEqual((account.address, account.kind), ("mia@gmail.com", "google"))
            self.assertEqual((self.sync()["new"], self.sync()["new"]), (1, 0))
            mail = Email.objects.get()
            self.assertEqual((mail.body, mail.sender, mail.is_read), ("Grüße", "oma@web.example", False))
            with override_settings(MAIL_SMTP=False):
                self.client.post("/mail/compose/", {"from": account.pk, "to": "x@web.example", "subject": "A", "body": "B"})
        self.assertIn("From: mia@gmail.com", sent[0])
        self.assertEqual(Email.objects.filter(folder="sent", account=account).count(), 1)


class PlannerTests(JDSTestCase):
    def test_create_edit_delete(self):
        data = {"title": "Zahnarzt", "start_time": "2026-03-05T09:00", "end_time": "2026-03-05T10:00"}
        self.client.post("/planner/create/", data)
        event = Event.objects.get()
        self.assertContains(self.client.get("/planner/?year=2026&month=3"), "Zahnarzt")
        self.client.post(f"/planner/edit/{event.pk}/", {**data, "title": "Kontrolle"})
        event.refresh_from_db()
        self.assertEqual(event.title, "Kontrolle")
        self.client.post(f"/planner/delete/{event.pk}/")
        self.assertFalse(Event.objects.exists())

    def test_end_before_start(self):
        response = self.client.post("/planner/create/", {
            "title": "X", "start_time": "2026-03-05T09:00", "end_time": "2026-03-05T08:00"})
        self.assertContains(response, "Das Ende liegt vor dem Start.")

    def test_events_are_private(self):
        now = timezone.now()
        event = Event.objects.create(calendar=Calendar.objects.create(user=self.tom, name="K"), title="Geheimtermin",
                                     start_time=now, end_time=now + timedelta(hours=1))
        self.assertNotContains(self.client.get("/planner/"), "Geheimtermin")
        self.assertEqual(self.client.get(f"/planner/edit/{event.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/planner/delete/{event.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/planner/events/?q=geheim").json(), {"events": []})
        self.assertEqual(self.client.post("/planner/calendars/", {"id": event.calendar_id, "name": "X"}).status_code, 404)

    def events(self, first, last):
        return [e["start"] for e in self.client.get(f"/planner/events/?from={first}&to={last}").json()["events"]]

    def create(self, **data):
        return self.client.post("/planner/create/", {
            "title": "T", "start_time": "2026-03-23T09:00", "end_time": "2026-03-23T10:00", **data,
        }, headers={"accept": "application/json"})

    def test_repeating_events(self):
        self.create(repeat="weekly", repeat_until="2026-04-06")
        # Stays at 9 o'clock although summer time starts on 29 March.
        self.assertEqual(self.events("2026-03-01", "2026-05-01"),
                         ["2026-03-23T09:00", "2026-03-30T09:00", "2026-04-06T09:00"])
        Event.objects.all().delete()
        self.create(repeat="monthly", start_time="2026-01-31T09:00", end_time="2026-01-31T10:00")
        self.assertEqual(self.events("2026-02-01", "2026-06-01"), ["2026-03-31T09:00", "2026-05-31T09:00"])
        self.assertEqual(self.events("2040-01-01", "2040-02-01"), ["2040-01-31T09:00"])

    def test_event_over_several_days(self):
        self.create(end_time="2026-03-26T10:00")
        self.assertEqual(len(self.events("2026-03-25", "2026-03-26")), 1)
        self.assertEqual(self.events("2026-03-27", "2026-03-28"), [])
        self.assertEqual(self.client.get("/planner/events/?from=x&to=y").status_code, 400)

    def test_calendars(self):
        self.client.get("/planner/")
        first = Calendar.objects.get(user=self.mia)
        self.assertEqual(self.client.post("/planner/calendars/", {"id": first.pk, "action": "delete"}).status_code, 400)
        new = self.client.post("/planner/calendars/", {"name": "Arbeit", "color": "red"}).json()
        self.assertEqual(new["color"], "#007aff")
        self.create(calendar=new["id"])
        self.assertEqual(Event.objects.get().calendar_id, new["id"])
        foreign = Calendar.objects.create(user=self.tom, name="K")
        self.create(calendar=foreign.pk)
        self.assertFalse(Event.objects.filter(calendar=foreign).exists())
        self.client.post("/planner/calendars/", {"id": new["id"], "action": "delete"})
        self.assertEqual(Event.objects.count(), 1)

    def test_errors_as_json(self):
        self.assertIn("error", self.create(end_time="2026-03-22T10:00").json())

    def test_installable_apps(self):
        for path, app in (("/planner/", "calendar"), ("/search/maps/", "maps"), ("/mail/", "mail")):
            self.assertContains(self.client.get(path), f"apps/{app}.json")


class NoteTests(JDSTestCase):
    def test_note_life(self):
        self.client.post("/notes/create/", {"title": "Idee", "content": "Text"})
        note = Note.objects.get()
        self.assertTrue(self.client.post(f"/notes/update/{note.pk}/", {"content": "Neu"}).json()["ok"])
        self.client.post(f"/notes/archive/{note.pk}/")
        note.refresh_from_db()
        self.assertEqual((note.title, note.content, note.is_archived), ("Idee", "Neu", True))
        self.assertNotContains(self.client.get("/notes/"), "Idee")
        self.assertContains(self.client.get("/notes/?archive=1"), "Idee")
        self.client.force_login(self.tom)
        self.assertEqual(self.client.post(f"/notes/delete/{note.pk}/").status_code, 404)


class MarketTests(JDSTestCase):
    def test_sell_and_cart(self):
        self.client.post("/marketplace/create/", {"name": "Lampe", "price": "12,50"})
        product = Product.objects.get()
        self.assertEqual(product.price, Decimal("12.50"))
        self.client.force_login(self.tom)
        self.client.post(f"/marketplace/cart/add/{product.pk}/")
        self.client.post(f"/marketplace/cart/add/{product.pk}/")
        item = CartItem.objects.get()
        self.assertEqual(item.quantity, 2)
        self.assertContains(self.client.get("/marketplace/cart/"), "25,00")
        self.client.post(f"/marketplace/cart/remove/{item.pk}/")
        self.assertFalse(CartItem.objects.exists())
        self.assertEqual(self.client.post(f"/marketplace/product/{product.pk}/remove/").status_code, 404)

    def test_bad_price(self):
        for price in ("abc", "-1", "NaN", ""):
            self.client.post("/marketplace/create/", {"name": "X", "price": price})
        self.assertFalse(Product.objects.exists())


class PresentTests(JDSTestCase):
    def test_profile_editor(self):
        data = {"business_name": "Mias Café", "category": "Café", "is_published": "on", "hours_0": "09:00-17:00",
                "services": "Kuchen | 3,50 | hausgemacht\nKaffee"}
        self.assertRedirects(self.client.post("/present/my/", data), "/present/mia/")
        profile = BusinessProfile.objects.get()
        self.assertEqual(list(profile.services.order_by("name").values_list("name", "price")),
                         [("Kaffee", None), ("Kuchen", Decimal("3.50"))])
        self.assertContains(self.client.get("/present/my/"), "09:00-17:00")

    def test_script_urls_are_rejected(self):
        self.client.post("/present/my/", {"business_name": "X", "website": "javascript:alert(1)"})
        self.assertFalse(BusinessProfile.objects.exists())

    def test_reviews(self):
        profile = BusinessProfile.objects.create(user=self.tom, business_name="Tom", is_published=True)
        for rating in ("1", "5", "9"):
            self.client.post("/present/tom/", {"rating": rating})
        self.assertEqual(BusinessReview.objects.get().rating, 5)
        self.client.force_login(self.tom)
        self.client.post("/present/tom/", {"rating": "5"})
        self.assertEqual(profile.reviews.count(), 1)


class SearchTests(JDSTestCase):
    def test_search_finds_page(self):
        SearchIndex.objects.create(url="https://beispiel.de/", title="Fahrradladen", description="Räder")
        self.assertContains(self.client.get("/search/?q=Fahrradladen"), "https://beispiel.de/")

    def test_other_searches_stay_private(self):
        SearchQuery.objects.create(user=self.tom, query="geheimsuche")
        self.assertNotContains(self.client.get("/search/autocomplete/?q=geheim"), "geheimsuche")
        self.assertNotContains(self.client.get("/api/v1/search/stats/"), "geheimsuche")

    def test_index_is_staff_only(self):
        page = SearchIndex.objects.create(url="https://beispiel.de/", title="T")
        self.client.post(f"/search/admin/delete/{page.pk}/")
        self.assertTrue(SearchIndex.objects.exists())
        self.tom.is_staff = True
        self.tom.save()
        self.client.force_login(self.tom)
        self.assertEqual(self.client.get("/search/admin/").status_code, 200)
        self.client.post(f"/search/admin/delete/{page.pk}/")
        self.assertFalse(SearchIndex.objects.exists())

    def test_server_starts_with_the_settings_of_render(self):
        env = {**os.environ, "RENDER": "true", "RENDER_GIT_COMMIT": "abc", "DJANGO_DEBUG": "False", "USE_SUPABASE": "False",
               "SQLITE_PATH": ":memory:", "RENDER_EXTERNAL_URL": ""}
        code = ("from jds_search.wsgi import application as app\n"
                "from django.test import Client\n"
                "answer = Client().get('/static/css/style.css', secure=True)\n"
                "print(answer.status_code, answer['Cache-Control'], answer['Access-Control-Allow-Origin'])\n"
                "page = Client().get('/translate/', secure=True, headers={'host': 'jds-search.de'}).content.decode()\n"
                "print('files:', set(__import__('re').findall(r'[^\"]*/static/[^\"?]*', page)))\n"
                "print(Client().get('/login/', secure=True, headers={'host': 'mail.jds-search.de'})['Location'])")
        done = subprocess.run([sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=60)
        self.assertIn("200 public, max-age=86400, stale-while-revalidate", done.stdout, done.stderr[-1500:])
        self.assertIn("'https://jds-search.de/static/css/style.css'", done.stdout, done.stderr[-1500:])
        self.assertNotIn("'/static/", done.stdout)
        self.assertNotIn("https://jds-search.dehttps", done.stdout)
        self.assertIn("https://auth.jds-search.de/login/?next=https%3A%2F%2Fmail.jds-search.de%2F", done.stdout)

    @override_settings(PASSWORD_HASHERS=["core.hashers.SteadyPBKDF2PasswordHasher"])
    def test_login_keeps_other_devices_signed_in(self):
        self.tom.set_password("geheim123")
        self.tom.save()
        self.assertTrue(self.tom.password.startswith("pbkdf2_sha256$1000000$"))
        phone, laptop = Client(), Client()
        phone.force_login(self.tom)
        with patch("django.contrib.auth.hashers.PBKDF2PasswordHasher.iterations", 1_500_000):  # a newer Django
            self.assertTrue(laptop.login(username="tom", password="geheim123"))
        self.assertEqual(phone.get("/profile/").status_code, 200)

    def test_crawlers_and_scanners_are_turned_away(self):
        for agent in ("Mozilla/5.0 (compatible; GPTBot/1.4)", "ClaudeBot/1.0"):
            self.assertEqual(self.client.get("/search/?q=tee", headers={"User-Agent": agent}).status_code, 403)
            self.assertEqual(self.client.get("/search/", headers={"User-Agent": agent}).status_code, 200)
        phone = "Mozilla/5.0 (Linux; Android 13; CUBOT NOTE 50) Chrome/133"
        self.assertEqual(self.client.get("/search/?q=tee", headers={"User-Agent": phone}).status_code, 200)
        for path in ("/.git/config", "/wp-login.php", "/.env"):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertNotEqual(self.client.get("/.well-known/openid-configuration").content, "Nicht gefunden".encode())

    def test_ads_reports(self):
        def ad(**extra):
            return AdCampaign.objects.create(advertiser=self.mia, title="Rad", description="B", target_url="https://a.de/",
                                             budget=50, cost_per_click=1, keywords="fahrrad\n[rad kaufen]", **extra)
        first, limited = ad(), ad(daily_budget=1)
        for _ in range(3):
            ads_manager.shown([first, limited], "Fahrrad")
        ads_manager.shown([first], "mia@example.de")
        Client().get(f"/search/ads/click/{limited.pk}/?for=fahrrad")
        self.assertEqual([item.pk for item in ads.pick(ads_manager.running(), "fahrrad", 5)], [first.pk])
        row = first.stats.get(term="fahrrad")
        self.assertEqual((row.impressions, row.keyword), (3, "fahrrad"))
        page = self.client.get("/search/ads/")
        self.assertEqual([tile["value"] for tile in page.context["tiles"]], ["1", "7", "1,00 €", "14,3 %", "1,00 €"])
        page = self.client.get(f"/search/ads/terms/?campaign={first.pk}")
        self.assertEqual([row["term"] for row in page.context["rows"]], ["fahrrad"])
        self.assertNotContains(page, "mia@example")
        self.assertEqual(self.client.get("/search/ads/keywords/").context["rows"][0]["clicks"], 1)
        self.client.post("/search/ads/terms/", {"campaign": first.pk, "term": "fahrrad gratis", "action": "exclude"})
        first.refresh_from_db()
        self.assertEqual(first.negative_keywords, "fahrrad gratis")
        self.assertEqual(self.client.get("/search/ads/billing/").context["reserved"], 99)
        self.client.force_login(self.tom)
        self.assertEqual(self.client.get("/search/ads/").context["campaigns"], [])
        self.assertEqual(self.client.post(f"/search/ads/{first.pk}/delete/").status_code, 404)
        self.client.force_login(self.mia)
        self.client.post(f"/search/ads/{limited.pk}/delete/")
        self.assertEqual(Wallet.objects.get(user=self.mia).balance, 49)

    def test_wallet_and_ads(self):
        ad = {"title": "A", "target_url": "https://a.de", "budget": "20", "cost_per_click": "10"}
        with override_settings(DEMO_WALLET=False):
            self.client.post("/search/wallet/topup/", {"amount": "50"})
        self.client.post("/search/ads/create/", ad)
        self.assertFalse(AdCampaign.objects.exists())
        with override_settings(DEMO_WALLET=True):
            self.client.post("/search/wallet/topup/", {"amount": "50"})
        self.client.post("/search/ads/create/", ad)
        self.assertEqual(Wallet.objects.get(user=self.mia).balance, 30)
        campaign = AdCampaign.objects.get()
        click = f"/search/ads/click/{campaign.pk}/?for=tee"
        self.client.get(click)  # the own click is free
        for visitor in ("1.1.1.1", "1.1.1.1", "2.2.2.2"):
            Client().get(click, headers={"X-Forwarded-For": visitor})
        campaign.refresh_from_db()
        self.assertFalse(campaign.is_active)
        self.assertEqual((campaign.clicks, campaign.spent), (2, 20))
        stat = campaign.stats.get()
        self.assertEqual((stat.term, stat.clicks, stat.cost), ("tee", 2, 20))

    def test_domain_must_be_public(self):
        for domain in ("127.0.0.1", "localhost", "a.de:80", "x@y.de", "https://"):
            self.client.post("/console/", {"domain": domain})
        self.assertFalse(DomainVerification.objects.exists())
        self.client.post("/console/", {"domain": "https://Beispiel.de/seite"})
        self.assertEqual(DomainVerification.objects.get().domain, "beispiel.de")


class WebSearchTests(JDSTestCase):
    def test_second_provider_takes_over(self):
        answer = Mock(json=lambda: {"results": [
            {"title": "Treffer <b>1</b>", "url": "https://web.example/a", "content": "Text"},
            {"title": "Böse", "url": "javascript:alert(1)", "content": ""},
        ]})
        with override_settings(BRAVE_SEARCH_API_KEY="b", TAVILY_API_KEY="t"), patch(
            "search.web_search.requests.get", side_effect=requests.ConnectionError
        ), patch("search.web_search.requests.post", return_value=answer) as post:
            for _ in range(2):
                response = self.client.get("/search/?q=xyzzy&live=1")
                self.assertContains(response, "https://web.example/a")
                self.assertNotContains(response, "javascript:alert")
            # Known results are shown at once.
            self.assertContains(self.client.get("/search/?q=xyzzy"), "https://web.example/a")
        self.assertEqual(post.call_count, 1)


class GoogleTests(JDSTestCase):
    def schema(self, url):
        page = self.client.get(url).content.decode()
        found = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
        return json.loads(found.group(1)) if found else None

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"])
    def test_public_and_private_pages(self):
        self.assertContains(self.client.get("/news/"), '<link rel="canonical" href="https://jds-search.de/news/">')
        for url in ("/search/?q=test", "/mail/", "/login/", "/notes/"):
            with self.subTest(url):
                self.assertContains(self.client.get(url), '<meta name="robots" content="noindex">')
        self.assertContains(self.client.get("/robots.txt"), "Sitemap: https://jds-search.de/sitemap.xml")

    def test_business_data(self):
        BusinessProfile.objects.create(user=self.tom, business_name="Tom </script><b>", is_published=True)
        BusinessReview.objects.create(profile=BusinessProfile.objects.get(), author=self.mia, rating=4)
        data = self.schema("/present/tom/")
        self.assertEqual((data["name"], data["aggregateRating"]["ratingValue"]), ("Tom </script><b>", 4.0))
        self.assertContains(self.client.get("/sitemap.xml"), "/present/tom/")

    def test_demo_data_stays_out(self):
        demo = User.objects.create_user("demo_laden")
        BusinessProfile.objects.create(user=demo, business_name="Demo", is_published=True)
        product = Product.objects.create(seller=demo, name="Demo", price=1)
        sitemap = self.client.get("/sitemap.xml").content.decode()
        for url in ("/present/demo_laden/", f"/marketplace/product/{product.pk}/"):
            with self.subTest(url):
                self.assertNotIn(url, sitemap)
                self.assertContains(self.client.get(url), "noindex")
                self.assertIsNone(self.schema(url))

    def test_google_results_only_with_id(self):
        self.assertNotContains(self.client.get("/search/?q=xyzzy"), "Google-Ergebnisse")
        with override_settings(GOOGLE_CSE_ID="abc:1", GOOGLE_SITE_VERIFICATION="code1"):
            self.assertContains(self.client.get("/search/?q=xyzzy"), 'data-cx="abc:1"')
            self.assertContains(self.client.get("/"), 'content="code1"')


class ApiTests(JDSTestCase):
    def test_key_access(self):
        self.assertEqual(self.client.get("/api/v1/mail/inbox/").status_code, 401)
        key, key_hash, prefix = APIKey.generate()
        APIKey.objects.create(user=self.mia, name="k", key_hash=key_hash, prefix=prefix,
                              rights="mail:write mail:send calendar:write notes:write marketplace:write")
        auth = {"authorization": f"Bearer {key}"}
        for path in ("mail/inbox", "calendar/events", "user/profile"):
            self.assertEqual(self.client.get(f"/api/v1/{path}/", headers=auth).status_code, 200)
        response = self.client.post("/api/v1/mail/send/", {"to": "tom@jds-search.de", "subject": "S", "body": "B"},
                                    content_type="application/json", headers=auth)
        self.assertEqual(response.json()["status"], "sent")
        self.assertTrue(Email.objects.filter(user=self.tom).exists())
        self.client.post("/developer/", {"action": "revoke_key", "key_id": APIKey.objects.get().pk})
        self.assertEqual(self.client.get("/api/v1/mail/inbox/", headers=auth).status_code, 403)


class DeveloperPortalTests(JDSTestCase):
    def test_every_page(self):
        from api.docs import ENDPOINTS, PAGES

        home = self.client.get("/api/")
        sitemap = self.client.get("/sitemap.xml").content.decode()
        for slug in PAGES:
            with self.subTest(slug):
                self.assertContains(home, f'href="/api/docs/{slug}/"')
                self.assertContains(self.client.get(f"/api/docs/{slug}/"), 'aria-current="page"')
                self.assertIn(f"/api/docs/{slug}/", sitemap)
        self.assertEqual(self.client.get("/api/docs/gibt-es-nicht/").status_code, 404)
        self.assertRedirects(self.client.get("/developers/"), "/api/")
        self.assertLessEqual(set(ENDPOINTS), set(PAGES))

    def test_python_examples_are_valid(self):
        from html import unescape

        from api.docs import PAGES

        found = 0
        for slug in PAGES:
            page = self.client.get(f"/api/docs/{slug}/").content.decode()
            for code in re.findall(r"<pre[^>]*>(.*?)</pre>", page, re.S):
                if code.startswith(("import ", "from ")):
                    found += 1
                    with self.subTest(slug):
                        compile(unescape(code), slug, "exec")
        self.assertGreater(found, 8)

    def test_reference_matches_the_api(self):
        from api.docs import ENDPOINTS

        key, key_hash, prefix = APIKey.generate()
        APIKey.objects.create(user=self.mia, name="k", key_hash=key_hash, prefix=prefix,
                              rights="mail:write mail:send calendar:write notes:write marketplace:write")
        for item in (item for items in ENDPOINTS.values() for item in items):
            with self.subTest(item["path"]):
                path = item["path"].replace("{id}", "1")
                answer = getattr(self.client, item["method"].lower())(path)
                self.assertEqual(answer.status_code, 401 if item["key"] else 404 if "{id}" in item["path"] else 200)

    def test_examples_show_the_real_answers(self):
        """Runs every call of the reference, in the order create, read, change, delete."""
        from api.docs import ENDPOINTS

        key, key_hash, prefix = APIKey.generate()
        APIKey.objects.create(user=self.mia, name="k", key_hash=key_hash, prefix=prefix,
                              rights="mail:write mail:send calendar:write notes:write marketplace:write")
        mail = Email.objects.create(user=self.mia, sender="a@b.de", recipient="c@d.de", subject="S")
        ids, order = {"mail": mail.pk}, ["POST", "GET", "PATCH", "DELETE"]
        for slug, items in ENDPOINTS.items():
            for item in sorted(items, key=lambda item: order.index(item["method"])):
                with self.subTest(slug, item=item["id"]):
                    data = {name: {"true": True}.get(example, example) for name, _kind, _needed, _text, example
                            in item["params"] if example and name != "id"}
                    if item["id"] == "send":
                        data["to"] = "tom@jds-search.de"
                    path = item["path"].replace("{id}", str(ids.get(slug)))
                    extra = {} if item["method"] in ("GET", "DELETE") else {"content_type": "application/json"}
                    answer = getattr(self.client, item["method"].lower())(
                        path, data, headers={"authorization": f"Bearer {key}"}, **extra)
                    self.assertIn(answer.status_code, (200, 201), answer.content)
                    self.assertEqual(set(answer.json()), set(item["answer"]))
                    if item["id"] == "create":
                        ids[slug] = answer.json()["id"]

    def test_search(self):
        def names(query):
            return [page["slug"] for page in self.client.get("/api/", {"q": query}).context["hits"]]

        self.assertEqual(names("pkce"), ["anmelden", "anmelden-app"])
        self.assertEqual(names("mail senden")[0], "mail")
        self.assertContains(self.client.get("/api/?q=xyzzy"), "keine Seite")

    def test_new_key_is_shown_once(self):
        page = self.client.post("/developer/", {"action": "create_key", "key_name": "x" * 300})
        self.assertContains(page, page.context["new_key"])
        self.assertEqual(len(APIKey.objects.get().name), 200)
        self.assertNotIn("new_key", self.client.get("/developer/").context)


class ResultListTests(JDSTestCase):
    def test_snippets_are_plain_text(self):
        from search.web_search import _clean_snippet, _date, _readable

        text = "# Titel ## Was ist [das](https://a.de/b)? **Fett**\\. <b>C#</b> kostet 5 - 10 €.[1](#n) A \\[2\\] [...] Ende"
        self.assertEqual(_clean_snippet(text), "Titel Was ist das? Fett. C# kostet 5 - 10 €. A Ende")
        self.assertEqual(_clean_snippet("Thema | Fakt |\n|---|---|\n Höhe"), "Thema Fakt Höhe")
        self.assertEqual(_date("2026-06-15T00:00:00Z"), "15.06.2026")
        self.assertEqual(_date(None), "")
        page = {"title": "Pythonとは", "description": "プログラミング言語の中でも近年特に注目を集めている"}
        self.assertFalse(_readable(page, "python"))
        self.assertTrue(_readable(page, "プログラミング"))

    def test_overview_is_grouped(self):
        BusinessProfile.objects.create(
            user=self.tom, business_name="Bistro Tom", category="Restaurant", is_published=True)
        SearchIndex.objects.create(
            title="Restaurant", url="https://www.beispiel.de/essen/gute-restaurants", description="Restaurant finden")
        page = self.client.get("/search/?q=restaurant")
        self.assertEqual(page.context["sections"][0]["type"], "business")
        self.assertContains(page, "essen › gute restaurants")
        self.assertContains(self.client.get("/search/?q=restaurant&type=web"), "beispiel.de")
        self.assertEqual(self.client.get("/search/?q=restaurant&sort=newest").context["sections"], [])
