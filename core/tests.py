import json
import re
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from api.models import APIKey
from mail_app.models import Email, UserEmail
from marketplace.models import CartItem, Product
from notes.models import Note
from planner.models import Calendar, Event
from present.models import BusinessProfile, BusinessReview
from search.models import AdCampaign, DomainVerification, SearchIndex, SearchQuery, Wallet

PUBLIC = [
    "/", "/login/", "/register/", "/translate/", "/news/", "/developer/", "/search/", "/search/?q=test",
    "/search/maps/", "/search/privacy/", "/search/dns-guide/", "/jdai/", "/planner/", "/marketplace/",
    "/insights/", "/present/", "/api/", "/robots.txt", "/sitemap.xml", "/api/v1/search/?q=a",
    "/api/v1/search/stats/", "/api/v1/marketplace/products/",
]
PRIVATE = [
    "/profile/", "/mail/", "/mail/compose/", "/mail/folder/starred/", "/planner/create/", "/marketplace/create/",
    "/marketplace/cart/", "/present/my/", "/notes/", "/search/history/", "/search/verify/", "/search/ads/",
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
        response = self.client.get("/", headers={"host": "mail.lvh.me"})
        self.assertRedirects(response, "/mail/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/mail/", headers={"host": "mail.lvh.me"}).status_code, 200)
        self.assertEqual(self.client.get("/jdai/", headers={"host": "jdai.lvh.me"}).status_code, 200)
        response = self.client.get("/notes/?q=a", headers={"host": "mail.lvh.me"})
        self.assertRedirects(response, "http://lvh.me/notes/?q=a", fetch_redirect_response=False)


class MapTests(JDSTestCase):
    def test_map_tiles_get_a_referrer(self):
        """OpenStreetMap answers requests without one with "Access blocked"."""
        response = self.client.get("/search/maps/")
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")


class AccountTests(JDSTestCase):
    def register(self, **data):
        self.client.logout()
        return self.client.post("/register/", {
            "username": "lena", "email_local": "lena.k", "password1": "geheim123", "password2": "geheim123", **data,
        })

    def test_register(self):
        self.assertRedirects(self.register(), "/search/")
        self.assertEqual(UserEmail.objects.get().address, "lena.k@jds-search.de")

    def test_register_cannot_take_over_an_address(self):
        self.assertContains(self.register(email_local="tom"), "bereits vergeben")
        self.assertFalse(User.objects.filter(username="lena").exists())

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

    @override_settings(RESEND_API_KEY="", EMAIL_HOST_USER="")
    def test_without_a_mail_service_nothing_is_called_sent(self):
        self.client.post("/mail/compose/", {"to": "x@gmx.de", "subject": "Hi", "body": "Text"})
        self.assertEqual(Email.objects.get().folder, "draft")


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
        for _ in range(2):
            self.client.get(f"/search/ads/click/{campaign.pk}/")
        campaign.refresh_from_db()
        self.assertFalse(campaign.is_active)

    def test_domain_must_be_public(self):
        for domain in ("127.0.0.1", "localhost", "a.de:80", "x@y.de", "https://"):
            self.client.post("/search/verify/", {"domain": domain})
        self.assertFalse(DomainVerification.objects.exists())
        self.client.post("/search/verify/", {"domain": "https://Beispiel.de/seite"})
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
                response = self.client.get("/search/?q=xyzzy")
                self.assertContains(response, "https://web.example/a")
                self.assertNotContains(response, "javascript:alert")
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
        APIKey.objects.create(user=self.mia, name="k", key_hash=key_hash, prefix=prefix)
        auth = {"authorization": f"Bearer {key}"}
        for path in ("mail/inbox", "calendar/events", "user/profile"):
            self.assertEqual(self.client.get(f"/api/v1/{path}/", headers=auth).status_code, 200)
        response = self.client.post("/api/v1/mail/send/", {"to": "tom@jds-search.de", "subject": "S", "body": "B"},
                                    content_type="application/json", headers=auth)
        self.assertEqual(response.json(), {"status": "sent"})
        self.assertTrue(Email.objects.filter(user=self.tom).exists())
        self.client.post("/developer/", {"action": "revoke_key", "key_id": APIKey.objects.get().pk})
        self.assertEqual(self.client.get("/api/v1/mail/inbox/", headers=auth).status_code, 403)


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
