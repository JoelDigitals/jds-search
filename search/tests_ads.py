from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from insights.fetch import FetchError, Page
from jdai import llm
from . import ads, crawler, engine, metadata
from .models import AdCampaign, DomainVerification, SearchIndex, Wallet

HTML = """<html lang="de"><head><title>Radhaus Berlin</title><meta name="description" content="Fahrräder und Reparatur">
<meta name="keywords" content="Fahrrad, E-Bike"><meta property="og:type" content="article">
<meta property="og:image" content="/bild.jpg"><meta property="article:published_time" content="2026-12-01T10:00:00Z">
<script type="application/ld+json">{"@type":"Product","offers":{"price":"499","priceCurrency":"EUR"}}</script>
<script defer src="https://jds-search.de/static/js/news.js"></script></head>
<body><h1>Neue Räder</h1><p>Text der Seite</p><a href="/b">B</a></body></html>"""


def page(html=HTML, url="https://rad.de/a", status=200):
    return Page(url=url, status=status, text=html)


class MatchTests(SimpleTestCase):
    def level(self, query, keywords="", negative="", **extra):
        return ads.relevance(AdCampaign(title="Radhaus", description="Räder kaufen", keywords=keywords,
                                        negative_keywords=negative, **extra), query)

    def test_kinds_of_keywords(self):
        self.assertEqual(self.level("rotes fahrrad", "[fahrrad]"), 0)
        self.assertEqual(self.level("fahrrad", "[fahrrad]"), 100)
        self.assertEqual(self.level("fahrrad kaufen berlin", '"fahrrad kaufen"'), 90)
        self.assertEqual(self.level("kaufen fahrrad", '"fahrrad kaufen"'), 0)
        self.assertGreater(self.level("fahrräder kaufen", "fahrrad"), 0)
        self.assertEqual(self.level("pizza", "fahrrad"), 0)

    def test_negative_keywords(self):
        self.assertEqual(self.level("fahrrad gebraucht", "fahrrad", "gebraucht"), 0)

    def test_without_keywords_the_ad_and_the_website_decide(self):
        self.assertGreater(self.level("radhaus"), 0)
        self.assertEqual(self.level("lastenrad"), 0)
        self.assertGreater(self.level("lastenrad", site_text="Lastenrad Werkstatt"), 0)

    def test_budget_and_dates(self):
        today = timezone.localdate()
        fields = {"title": "x", "keywords": "fahrrad", "budget": Decimal(5), "cost_per_click": Decimal("0.10")}
        good = AdCampaign(**fields)
        rows = [AdCampaign(**{**fields, **extra}) for extra in (
            {"spent": Decimal("4.95")}, {"starts_on": today + timedelta(days=1)}, {"ends_on": today - timedelta(days=1)})]
        self.assertEqual(ads.pick([*rows, good], "fahrrad", 5), [good])

    def test_answer_of_the_ai(self):
        self.assertIsNone(ads.parse_suggestion("Leider nein"))
        self.assertIsNone(ads.parse_suggestion('{"title": 5'))
        found = ads.parse_suggestion('Hier: {"title":"Rad","keywords":["fahrrad","fahrrad","e-bike"]}')
        self.assertEqual((found["title"], found["keywords"]), ("Rad", "fahrrad\ne-bike"))


class CampaignTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("w", password="x")
        self.wallet = Wallet.objects.create(user=self.user, balance=Decimal(20))
        self.client.force_login(self.user)
        self.ad = AdCampaign.objects.create(
            advertiser=self.user, title="Rad", description="D", target_url="https://a.de/", budget=Decimal(10),
            cost_per_click=Decimal("1.00"), spent=Decimal(4), keywords="fahrrad")

    def edit(self, **data):
        page = self.client.post(f"/search/ads/{self.ad.pk}/", {
            "title": "Neu", "description": "D", "target_url": "https://a.de/", "budget": "10", "cost_per_click": "1",
            "keywords": "fahrrad", **data})
        self.ad.refresh_from_db()
        self.wallet.refresh_from_db()
        return page

    def test_budget_moves_between_wallet_and_campaign(self):
        self.assertEqual(self.edit(budget="25", cost_per_click="0.50").status_code, 302)
        self.assertEqual((self.ad.title, self.ad.budget, self.ad.cost_per_click, self.wallet.balance),
                         ("Neu", 25, Decimal("0.50"), 5))
        self.edit(budget="4")
        self.assertEqual((self.ad.budget, self.wallet.balance), (4, 26))

    def test_wrong_budgets_change_nothing(self):
        for budget in ("3", "31", "-5", "abc", "NaN"):
            self.assertEqual(self.edit(budget=budget).status_code, 200, budget)
            self.assertEqual((self.ad.title, self.ad.budget, self.wallet.balance), ("Rad", 10, 20))

    def test_price_change_keeps_what_was_spent(self):
        self.edit(cost_per_click="0.10")
        self.client_class().get(f"/search/ads/click/{self.ad.pk}/")
        self.ad.refresh_from_db()
        self.assertEqual((self.ad.spent, self.ad.clicks), (Decimal("4.10"), 1))

    def test_other_users_and_pausing(self):
        self.client.post(f"/search/ads/{self.ad.pk}/toggle/")
        self.ad.refresh_from_db()
        self.assertFalse(self.ad.is_active)
        self.client.force_login(User.objects.create_user("x"))
        self.assertEqual(self.client.get(f"/search/ads/{self.ad.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"/search/ads/{self.ad.pk}/toggle/").status_code, 404)

    def test_suggestion_with_and_without_ai(self):
        with mock.patch("search.views.fetch", return_value=page()), mock.patch("search.views.llm.stream_chat") as chat:
            chat.return_value = iter(['{"title":"KI","description":"d","keywords":["rad"]}'])
            self.assertEqual(self.client.post("/search/ads/suggest/", {"url": "https://rad.de/"}).json()["title"], "KI")
            chat.side_effect = llm.AIError("aus")
            data = self.client.post("/search/ads/suggest/", {"url": "https://rad.de/"}).json()
            self.assertEqual(data["title"], "Radhaus Berlin")
            self.assertIn("E-Bike", data["keywords"])
        with mock.patch("search.views.fetch", side_effect=FetchError("nein")):
            self.assertEqual(self.client.post("/search/ads/suggest/", {"url": "http://127.0.0.1/"}).status_code, 400)


class CrawlerTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_metadata(self):
        data = metadata.read(page())
        self.assertEqual((data["title"], data["description"]), ("Radhaus Berlin", "Fahrräder und Reparatur"))
        self.assertIn("E-Bike", data["keywords"])
        self.assertEqual(data["meta"]["image"], "https://rad.de/bild.jpg")
        self.assertEqual(str(data["meta"]["price"]), "499.0")
        self.assertTrue(data["meta"]["news"])

    def test_news_only_from_confirmed_websites(self):
        self.assertFalse(crawler.news_ping("https://rad.de/a"))
        with mock.patch.object(crawler, "fetch", return_value=page()):
            self.assertNotIn("news", crawler.index_page("https://rad.de/a")[0].meta)
            DomainVerification.objects.create(
                owner=User.objects.create_user("v"), token="t", domain="rad.de", status="verified")
            crawler.index_page("https://rad.de/a")
        self.assertEqual([row.title for row in crawler.latest_news()], ["Radhaus Berlin"])
        self.assertContains(self.client.get("/news/"), "Radhaus Berlin")
        with mock.patch.object(crawler._news_pool, "submit") as submit:
            for _ in range(2):
                response = self.client.post("/news/ping/", "https://www.rad.de/neu", content_type="text/plain")
                self.assertLess(response.status_code, 300)
            self.assertEqual(submit.call_count, 1)

    def test_noindex_removes_the_page(self):
        SearchIndex.objects.create(url="https://rad.de/a", title="Alt")
        with mock.patch.object(crawler, "fetch", return_value=page('<meta name="robots" content="noindex">')):
            self.assertEqual(crawler.index_page("https://rad.de/a")[:2], (None, "noindex"))
        self.assertFalse(SearchIndex.objects.exists())


class TabTests(TestCase):
    def test_every_tab(self):
        def found(query, count=10, batch=0, exclude=(), only=()):
            return [{"url": f"https://www.youtube.com/watch?v=abcdefghij{n}", "title": f"Film {n}", "description": "",
                     "domain": "youtube.com", "provider": "Tavily"} for n in range(3)]
        with mock.patch.object(engine.live_search, "is_configured", return_value=True), \
                mock.patch.object(engine.live_search, "search_web", side_effect=found):
            for kind in ("all", "images", "video", "short", "product", "news", "web", "forum", "business", "place"):
                page = self.client.get("/search/", {"q": "film", "type": kind})
                self.assertEqual((page.status_code, page.context["active_type"]), (200, kind))
