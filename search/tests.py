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

    def test_shown_ads_are_counted(self):
        ad = AdCampaign.objects.create(advertiser=self.user, title="A", description="B", target_url="https://a.de/")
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
