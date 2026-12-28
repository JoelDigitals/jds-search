import difflib
from unittest import mock
from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import DatabaseError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from insights.fetch import Page
from present.models import BusinessProfile, BusinessReview
from . import console, engine, instant, snapshot
from .models import (
    AdCampaign, DomainVerification, RoadReport, SearchAppearance, SearchIndex, SearchQuery, Sitemap,
)


@override_settings(SEARCH_SNAPSHOTS=True)
class SnapshotTests(TestCase):
    def setUp(self):
        snapshot.clear()
        self.addCleanup(snapshot.clear)
        self.user = User.objects.create_user("laden", password="x")
        self.profile = BusinessProfile.objects.create(
            user=self.user, business_name="Radhaus", category="Fahrrad", address="Weg 1, 10115 Berlin",
            latitude=52.5, longitude=13.4, is_published=True,
        )
        SearchIndex.objects.create(url="https://a.de/", title="Fahrradladen", content="Reifen " * 2000)

    def test_second_search_only_writes_the_history(self):
        self.client.get("/search/?q=fahrrad")
        with self.assertNumQueries(1):
            page = self.client.get("/search/?q=reifen")
        self.assertContains(page, "Fahrradladen")

    def test_other_pages_need_no_query(self):
        for url in ("/search/maps/", "/search/autocomplete/?q=rad"):
            self.client.get(url)
            with self.assertNumQueries(0):
                self.assertContains(self.client.get(url), "Radhaus")

    def test_changes_show_up_at_once(self):
        self.assertContains(self.client.get("/search/autocomplete/?q=rad"), "Radhaus")
        self.profile.is_published = False
        self.profile.save()
        self.assertNotContains(self.client.get("/search/autocomplete/?q=rad"), "Radhaus")
        self.client.get("/search/?q=fahrrad")
        row = SearchIndex.objects.get()
        with mock.patch.object(engine, "_load_web_index") as load:
            row.title = "Pizzaladen"
            row.save()
            SearchIndex.objects.create(url="https://b.de/", title="Teeladen")
            self.assertEqual([page.title for page, _document in engine.web_index()[0]], ["Teeladen", "Pizzaladen"])
            self.assertEqual([hit["title"] for hit in engine.collect_hits("pizzaladen", live=False)], ["Pizzaladen"])
            row.delete()
            self.assertEqual(engine.collect_hits("pizzaladen", live=False), [])
            load.assert_not_called()

    def test_map_shows_the_latest_review(self):
        for text in ("Alt", "Neueste"):
            BusinessReview.objects.create(profile=self.profile, author=self.user, rating=5, comment=text)
        self.assertContains(self.client.get("/search/maps/"), "Neueste")

    def test_timetables_only_with_a_server(self):
        with override_settings(TRANSIT_API_URL=""):
            self.assertContains(self.client.get("/search/maps/"), 'data-transit=""')
        with override_settings(TRANSIT_API_URL="https://motis.example"):
            self.assertContains(self.client.get("/search/maps/"), 'data-transit="https://motis.example"')

    def test_shown_ads_are_counted(self):
        ad = AdCampaign.objects.create(
            advertiser=self.user, title="Fahrrad", description="B", target_url="https://a.de/", budget=5)
        for number in range(5):
            SearchIndex.objects.create(url=f"https://b.de/{number}", title="Fahrrad")
        self.client.get("/search/?q=fahrrad")
        ad.refresh_from_db()
        self.assertEqual(ad.impressions, 1)

    def test_live_results_are_included(self):
        item = {"url": "https://live.de/", "title": "Live", "domain": "live.de"}
        with mock.patch.object(engine.live_search, "is_configured", return_value=True), \
                mock.patch.object(engine.live_search, "search_web", return_value=[item]):
            urls = [hit["url"] for hit in engine.collect_hits("fahrrad")]
        self.assertIn("https://live.de/", urls)


class StoreTests(SimpleTestCase):
    def test_change_while_loading_is_not_kept(self):
        with override_settings(SEARCH_SNAPSHOTS=True):
            self.addCleanup(snapshot.clear, "t")

            def build():
                snapshot.clear("t")
                return "old"

            self.assertEqual(snapshot.get("t", 60, build), "old")
            self.assertEqual(snapshot.get("t", 60, lambda: "new"), "new")
            self.assertEqual(snapshot.get("t", 60, lambda: "newer"), "new")

    def test_modified_data_is_not_loaded_again(self):
        with override_settings(SEARCH_SNAPSHOTS=True):
            self.addCleanup(snapshot.clear, "m")
            snapshot.get("m", 60, lambda: [1])
            snapshot.modify("m", lambda value: value + [2])
            self.assertEqual(snapshot.get("m", 60, lambda: "loaded"), [1, 2])

    def test_accents_are_removed(self):
        self.assertEqual(engine.normalize_text("Crème BRÛLÉE Größe Żółw ﬁt 東京 a\u0301"), "creme brulee groesse zołw fit 東京 a")

    def test_a_search_does_not_wait_for_a_loader_that_hangs(self):
        with override_settings(SEARCH_SNAPSHOTS=True), mock.patch.object(snapshot, "LOCK_WAIT", 0.05):
            self.addCleanup(snapshot.clear, "h")
            lock = snapshot._build_locks.setdefault("h", snapshot.threading.Lock())
            lock.acquire()
            self.addCleanup(lock.release)
            with self.assertLogs("search.snapshot", "ERROR"):
                self.assertEqual(snapshot.get("h", 60, lambda: "loaded"), "loaded")

    def test_shortcut_finds_the_same_misspellings(self):
        tokens = ["fahrrad", "fahrad", "farrad", "fahrraeder", "pizzeria", "pizeria", "restaurant", "resturant", "ab"]
        for word in ("fahrrad", "pizzeria", "restaurnat"):
            slow = {
                t for t in tokens if abs(len(t) - len(word)) <= 2
                and difflib.SequenceMatcher(None, word, t).ratio() >= 0.82
            }
            self.assertEqual(engine.similar_tokens(word, tokens), slow)

    def test_static_files_carry_the_version(self):
        from django.templatetags.static import static

        from core.static_storage import file_version
        with override_settings(STATIC_VERSION="abc"):
            self.assertEqual(static("css/style.css"), "/static/css/style.css?v=" + file_version("css/style.css"))


def web_item(number, **extra):
    return {"url": f"https://s{number}.de/", "title": f"Seite {number}", "domain": f"s{number}.de", "provider": "Tavily",
            "description": "Text", **extra}


class ResultPageTests(TestCase):
    def setUp(self):
        self.calls = []

        def search_web(query, count=10, batch=0, exclude=(), **_options):
            self.calls.append((batch, len(exclude)))
            return [web_item(batch * 20 + n, images=[f"https://s{n}.de/{batch}.jpg"]) for n in range(20)]

        for name, value in (("search_web", search_web), ("is_configured", lambda: True)):
            patcher = mock.patch.object(engine.live_search, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def page(self, params=""):
        return self.client.get("/search/?q=xyzzy&live=1" + params)

    def test_own_hits_do_not_wait_for_the_web(self):
        user = User.objects.create_user("w")
        ad = AdCampaign.objects.create(advertiser=user, title="A", description="B", target_url="https://a.de/",
                                       keywords="xyzzy", budget=5)
        SearchIndex.objects.create(url="https://eigen.de/", title="Xyzzy")
        page = self.client.get("/search/?q=xyzzy")
        self.assertContains(page, "https://eigen.de/")
        self.assertContains(page, 'data-url="?q=xyzzy&amp;live=1"')
        self.assertNotContains(page, "Keine Ergebnisse")
        self.assertNotContains(page, 'id="serpQuery"')  # the answer needs the web hits
        self.assertEqual((self.calls, SearchQuery.objects.count()), ([], 0))
        page = self.page()
        self.assertContains(page, "https://s0.de/")
        self.assertContains(page, 'id="serpQuery"')
        self.assertNotContains(page, 'id="serpLive"')
        self.assertNotContains(page, "live=1")
        ad.refresh_from_db()
        self.assertEqual((SearchQuery.objects.count(), ad.impressions), (1, 1))

    def test_later_page_waits_for_its_hits(self):
        page = self.client.get("/search/?q=xyzzy&page=3")
        self.assertContains(page, "page=3&amp;live=1")
        self.assertEqual((page.context["page"], page.context["results"], self.calls), (3, [], []))

    def test_businesses_need_no_web_search(self):
        for params in ("&type=business", "&type=place", "&rating=4", "&open=1"):
            with self.subTest(params):
                self.assertNotContains(self.client.get("/search/?q=xyzzy" + params), 'id="serpLive"')
        self.assertEqual(self.calls, [])

    def test_pages(self):
        seen = []
        for number in range(1, 7):
            page = self.page(f"&page={number}")
            hits = page.context["results"] or page.context["sections"][0]["hits"]
            seen += [hit["url"] for hit in hits]
        self.assertEqual((len(seen), len(set(seen))), (60, 60))
        self.assertEqual(page.context["next_url"], "")
        self.assertEqual(self.page("&page=99").context["page"], 6)

    def test_first_page_searches_once(self):
        self.assertContains(self.page(), "page=2")
        self.assertEqual(self.calls, [(0, 0)])
        self.page("&page=3")
        self.assertEqual(self.calls[1:], [(0, 0), (1, 20)])

    def test_images(self):
        self.assertContains(self.page(), 'class="strip"')
        page = self.page("&type=images")
        self.assertContains(page, "https://s3.de/0.jpg")
        self.assertContains(page, "Mehr Bilder")
        self.assertEqual(len(self.page("&type=images&page=3").context["images"]), 60)

    def test_ads_are_on_top(self):
        user = User.objects.create_user("w")
        for title, keywords in (("Etwas", ""), ("Breit", "xyzzy kaufen\nxyzzy"), ("Genau", "[xyzzy]")):
            AdCampaign.objects.create(advertiser=user, title=title, description="B", target_url="https://a.de/",
                                      keywords=keywords, budget=5)
        page = self.page()
        self.assertEqual([ad.title for ad in page.context["ads"]], ["Genau", "Breit"])
        text = page.content.decode()
        self.assertLess(text.index("hit-ad"), text.index("https://s0.de/"))

    def test_ai_answer_is_prepared(self):
        from jdai import prompts
        packed = self.page().context["ai_context"]
        self.assertIn("Seite 0", prompts.unpack_search("xyzzy", packed)["text"])
        self.assertIsNone(prompts.unpack_search("other", packed))
        self.assertIsNone(prompts.unpack_search("xyzzy", packed + "x"))
        self.assertIsNone(self.page("&page=2").context["answer"])

    def test_pictures(self):
        from .web_search import _pictures
        good = "https://a.de/foto.jpg?w=1"
        self.assertEqual(
            _pictures([good, {"url": "https://a.de/foto.jpg"}, "http://a.de/b.jpg", "https://a.de/logo.png", None, 5]),
            [good],
        )


class RoadReportTests(TestCase):
    def setUp(self):
        cache.clear()

    def send(self, ip="1.1.1.1", **data):
        data = {"kind": "accident", "lat": "50.9384", "lng": "6.9599", **data}
        return self.client.post("/search/maps/reports/", data, HTTP_X_FORWARDED_FOR=ip)

    def near(self):
        return self.client.get("/search/maps/reports/?box=50.9,6.9,51,7").json()["reports"]

    def test_own_report_can_be_taken_back(self):
        for ip, left in (("1.1.1.1", 0), ("2.2.2.2", 1)):
            pk = self.send().json()["report"]["id"]
            self.client.post(f"/search/maps/reports/{pk}/", {"there": "0"}, HTTP_X_FORWARDED_FOR=ip)
            self.assertEqual(len(self.near()), left)

    def test_reports_show_up_where_they_are(self):
        self.assertEqual(self.send(heading="359.8").status_code, 200)
        self.assertEqual([(r["kind"], r["heading"]) for r in self.near()], [("accident", 0)])
        self.assertEqual(self.client.get("/search/maps/reports/?box=48,11,49,12").json()["reports"], [])

    def test_wrong_reports_are_refused(self):
        for data in ({"kind": "party"}, {"lat": "x"}, {"lat": "nan"}, {"lng": "500"}):
            self.assertEqual(self.send(**data).status_code, 400)
        self.assertEqual(self.client.get("/search/maps/reports/?box=1,2").status_code, 400)

    def test_same_place_confirms_once_per_person(self):
        self.send(); self.send(); self.send(ip="2.2.2.2", lat="50.9390")
        self.assertEqual([r["confirmations"] for r in self.near()], [2])
        self.send(kind="jam"); self.send(ip="3.3.3.3", lat="50.9500")
        self.assertEqual(len(self.near()), 3)

    def test_other_direction_is_another_report(self):
        self.send(heading="10"); self.send(ip="2.2.2.2", heading="190")
        self.assertEqual(len(self.near()), 2)

    def test_two_people_end_a_report(self):
        pk = self.send().json()["report"]["id"]
        for ip, active in (("2.2.2.2", True), ("2.2.2.2", True), ("3.3.3.3", False)):
            answer = self.client.post(f"/search/maps/reports/{pk}/", {"there": "0"}, HTTP_X_FORWARDED_FOR=ip)
            self.assertEqual(answer.json()["active"], active)
        self.assertEqual(self.near(), [])

    def test_reports_expire_and_are_limited(self):
        self.send()
        RoadReport.objects.update(expires_at=timezone.now())
        self.assertEqual(self.near(), [])
        codes = [self.send(lat=str(40 + i)).status_code for i in range(13)]
        self.assertEqual((codes[0], codes[-1]), (200, 429))

    def test_the_app_reports_without_a_token(self):
        from django.test import Client
        app = Client(enforce_csrf_checks=True)
        self.assertEqual(app.post("/search/maps/reports/", {"kind": "jam", "lat": "50", "lng": "7"}).status_code, 200)
        self.assertIn("businesses", app.get("/search/maps/data/").json())


class ConsoleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.tom = User.objects.create_user("tom", password="geheim123")
        self.site = DomainVerification.objects.create(domain="mia.de", owner=self.mia, status="verified")
        self.page = SearchIndex.objects.create(url="https://mia.de/tee", title="Tee kaufen", description="Tee", content="Tee")
        self.client.force_login(self.mia)
        self.url = f"/console/{self.site.pk}/"

    def search(self, query="tee", **headers):
        hits = [{"type": "web", "url": "https://fremd.de/"}, {"type": "business"}, {"type": "web", "url": self.page.url}]
        request = RequestFactory().get("/search/", headers={"User-Agent": "Mozilla/5.0", **headers})
        console.record(request, query, hits)

    def test_impressions_and_clicks_are_counted(self):
        self.client.post("/search/click/", {"q": "Tee", "url": self.page.url})
        self.search("Tee ")
        self.search("tee")
        self.search("tee", **{"User-Agent": "Googlebot"})
        for _ in range(3):
            self.client.post("/search/click/", {"q": "Tee", "url": self.page.url})
        row = SearchAppearance.objects.get()
        self.assertEqual((row.query, row.impressions, row.clicks, row.positions), ("tee", 2, 2, 4))

    def test_a_search_is_counted(self):
        response = self.client.get("/search/?q=tee&live=1", headers={"User-Agent": "Mozilla/5.0"})
        self.assertContains(response, "data-counted")
        self.assertEqual(SearchAppearance.objects.get().url, self.page.url)

    def test_personal_queries_are_hidden(self):
        self.search("tom@web.de")
        self.search("0171 2345678")
        self.assertEqual(set(SearchAppearance.objects.values_list("query", flat=True)), {""})

    def test_search_works_without_the_tables(self):
        with patch.object(SearchAppearance.objects, "filter", side_effect=DatabaseError), self.assertLogs("search.console"):
            self.search()

    def test_every_report_opens_only_for_the_owner(self):
        self.search()
        SearchAppearance.objects.update(query="=1+1")
        for name, _label, _icon in console.MENU:
            with self.subTest(name):
                self.client.force_login(self.mia)
                self.assertContains(self.client.get(reverse(name, args=[self.site.pk])), 'aria-current="page"')
                self.client.force_login(self.tom)
                self.assertEqual(self.client.get(reverse(name, args=[self.site.pk])).status_code, 404)
        self.client.force_login(self.mia)
        self.assertContains(self.client.get(self.url + "performance/?format=csv"), "'=1+1;0;1;0,0;2,0")
        for query in ("view=url", "view=day&period=90", "query=tee", "period=custom&from=2020-01-01&to=2020-01-01"):
            self.assertEqual(self.client.get(self.url + "performance/?" + query).status_code, 200)

    def test_confirming(self):
        self.client.post("/console/", {"domain": "https://www.neu.de/x"})
        site = DomainVerification.objects.get(domain="neu.de")
        self.assertRedirects(self.client.get(f"/console/{site.pk}/pages/"), f"/console/{site.pk}/settings/")
        answer = Mock(json=lambda: {"Answer": [{"data": f'"{site.dns_record}"'}]})
        with patch("search.console.requests.get", return_value=answer), patch("search.crawler.read_website_later") as read:
            self.client.post(f"/console/{site.pk}/settings/", {"action": "check"})
        site.refresh_from_db()
        self.assertEqual(site.status, "verified")
        read.assert_called_once()
        self.client.force_login(self.tom)
        self.client.post("/console/", {"domain": "neu.de"})
        site.refresh_from_db()
        self.assertEqual(site.owner, self.mia)

    def test_sitemap(self):
        xml = "<urlset><url><loc>https://mia.de/tee</loc></url><url><loc>https://mia.de/neu?a=1&amp;b=2</loc></url>" \
              "<url><loc>https://fremd.de/</loc></url></urlset>"
        with patch("search.crawler.fetch", return_value=Page("", 200, text=xml)), patch("search.crawler.crawl_later") as later:
            self.client.post(self.url + "sitemaps/", {"url": "https://mia.de/sitemap.xml"})
        later.assert_called_once_with(["https://mia.de/neu?a=1&b=2", "https://mia.de/tee"])
        self.assertEqual(Sitemap.objects.get().found, 2)
        self.client.post(self.url + "sitemaps/", {"url": "https://fremd.de/sitemap.xml"})
        self.assertEqual(Sitemap.objects.count(), 1)

    def test_inspection_reads_only_the_own_website(self):
        with patch("search.crawler.fetch", return_value=Page("https://mia.de/neu", 200, text="<title>Neu</title>")) as fetched:
            self.client.post(self.url + "inspect/", {"url": "https://fremd.de/"})
            fetched.assert_not_called()
            self.client.post(self.url + "inspect/", {"url": "mia.de/neu"})
        self.assertContains(self.client.get(self.url + "inspect/?url=/neu"), "Die Seite steht in der Suche")


class GoogleLikeTests(TestCase):
    def setUp(self):
        cache.clear()
        for url, title in (("https://a.de/x", "Kaffee kochen"), ("https://b.de/kaffee.pdf", "Kaffee rösten")):
            SearchIndex.objects.create(url=url, title=title, description=title)

    def titles(self, query, **params):
        response = self.client.get("/search/", {"q": query, "live": 1, **params})
        return {hit["title"] for section in response.context["sections"] for hit in section["hits"] if hit["type"] == "web"}

    def test_commands(self):
        both = {"Kaffee kochen", "Kaffee rösten"}
        for query, wanted in {
            "kaffee": both, "kaffee site:a.de": {"Kaffee kochen"}, "site:a.de": {"Kaffee kochen"}, "kaffee -site:a.de": {"Kaffee rösten"},
            "kaffee -kochen": {"Kaffee rösten"}, '"kaffee kochen"': {"Kaffee kochen"}, "kaffee filetype:pdf": {"Kaffee rösten"},
        }.items():
            with self.subTest(query):
                self.assertEqual(self.titles(query), wanted)

    def test_period(self):
        SearchIndex.objects.filter(url="https://a.de/x").update(indexed_at=timezone.now() - timezone.timedelta(days=60))
        self.assertEqual(self.titles("kaffee", since="month"), {"Kaffee rösten"})

    def test_lucky_only_from_own_pages(self):
        url = "/search/?q=kochen&lucky=1"
        self.assertRedirects(self.client.get(url, headers={"Sec-Fetch-Site": "same-origin"}), "https://a.de/x", fetch_redirect_response=False)
        self.assertEqual(self.client.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)

    def test_enter_starts_the_search(self):
        for url in ("/", "/search/"):
            with self.subTest(url):
                first = self.client.get(url).content.decode().split('id="serpForm"')[1].split('type="submit"')[1]
                self.assertNotIn("formaction", first.split(">")[0])

    def test_calculator_and_units(self):
        for query, value in {
            "12*7": "84", "1.234,5 + 1": "1.235,5", "was ist 2 hoch 10": "1.024", "10 / 4": "2,5", "20 % von 80": "16", "3 x 4": "12",
            "wurzel aus 81": "9", "5/0": "Nicht definiert", "10 km in meilen": "6,213712 meilen", "100 celsius in fahrenheit": "212 °F",
            "2 stunden in minuten": "120 minuten",
        }.items():
            with self.subTest(query):
                self.assertEqual(instant.answer(query)["value"], value)
        for query in ("24/7", "0681-12345", "24-12-2026", "kaffee", "9**9**9**9", "iphone 15", "hotel in berlin", "__import__('os')"):
            with self.subTest(query):
                with patch("search.instant.requests.get", side_effect=requests.ConnectionError):
                    self.assertIsNone(instant.answer(query))

    def test_currency_weather_and_failure(self):
        rate = Mock(json=lambda: {"date": "2026-12-24", "rates": {"USD": 1.0695}})
        with patch("search.instant.requests.get", return_value=rate):
            self.assertEqual(instant.answer("100 euro in dollar")["value"], "106,95 USD")
        with patch("search.instant.requests.get", side_effect=requests.ConnectionError), self.assertLogs("search.instant"):
            self.assertIsNone(instant.answer("wetter lebach"))
            self.assertEqual(self.client.get("/search/extra/?q=lebach").status_code, 200)

    def test_no_ai_answer_beside_a_direct_one(self):
        for query, wanted in {"wetter lebach": False, "12*7": False, "100 euro in dollar": False, "kaffee": True}.items():
            with self.subTest(query):
                self.assertEqual(self.client.get("/search/", {"q": query, "live": 1}).context["answer"] is not None, wanted)

    def test_knowledge_needs_the_exact_title(self):
        page = {"title": "Kaffee", "extract": "Ein Getränk.", "fullurl": "https://de.wikipedia.org/wiki/Kaffee", "pageprops": {}}
        with patch("search.instant.requests.get", return_value=Mock(json=lambda: {"query": {"pages": [page]}})):
            self.assertContains(self.client.get("/search/extra/?q=kaffee"), "Ein Getränk.")
            self.assertIsNone(instant.knowledge("kaffee kochen"))
