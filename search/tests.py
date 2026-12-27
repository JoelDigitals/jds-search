import difflib
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from present.models import BusinessProfile, BusinessReview
from . import engine, snapshot
from .models import AdCampaign, RoadReport, SearchIndex, SearchQuery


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
        for url in ("/search/", "/search/maps/", "/search/autocomplete/?q=rad"):
            self.client.get(url)
            with self.assertNumQueries(0):
                self.assertContains(self.client.get(url), "Radhaus")

    def test_changes_show_up_at_once(self):
        self.assertContains(self.client.get("/search/autocomplete/?q=rad"), "Radhaus")
        self.profile.is_published = False
        self.profile.save()
        self.assertNotContains(self.client.get("/search/autocomplete/?q=rad"), "Radhaus")
        self.client.get("/search/?q=fahrrad")
        SearchIndex.objects.all().first().delete()
        self.assertEqual(engine.collect_hits("fahrradladen", live=False), [])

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
        with override_settings(STATIC_VERSION="abc"):
            self.assertEqual(static("css/style.css"), "/static/css/style.css?v=abc")


def web_item(number, **extra):
    return {"url": f"https://s{number}.de/", "title": f"Seite {number}", "domain": f"s{number}.de", "provider": "Tavily",
            "description": "Text", **extra}


class ResultPageTests(TestCase):
    def setUp(self):
        self.calls = []

        def search_web(query, count=10, batch=0, exclude=()):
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
        for ip, active in (("1.1.1.1", True), ("2.2.2.2", True), ("2.2.2.2", True), ("3.3.3.3", False)):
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
