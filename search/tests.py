import difflib
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from present.models import BusinessProfile, BusinessReview
from . import engine, snapshot
from .models import AdCampaign, SearchIndex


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
        return self.client.get("/search/?q=xyzzy" + params)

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
