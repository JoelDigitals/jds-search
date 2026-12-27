import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import audit
from .fetch import FetchError, Page, fetch
from .models import Hit, Site, Visit
from .tracking import belongs_to, origin_of, read_agent

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1"


class InsightsTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.tom = User.objects.create_user("tom", password="geheim123")
        self.site = Site.objects.create(owner=self.mia, domain="mia.de")
        self.client.force_login(self.mia)
        self.url = f"/insights/{self.site.key}/"

    def send(self, agent=CHROME, ip="1.2.3.4", **data):
        message = {"k": self.site.key, "t": "view", "u": "https://www.mia.de/", "p": "abc", **data}
        # Foreign pages have neither a login nor a CSRF token.
        return Client(enforce_csrf_checks=True).post(
            "/insights/collect/", json.dumps(message), content_type="text/plain",
            headers={"user-agent": agent}, REMOTE_ADDR=ip,
        )


class CollectTests(InsightsTestCase):
    def test_session(self):
        self.assertEqual(self.send(r="https://www.google.de/", l="de-DE").status_code, 204)
        self.send(u="https://mia.de/preise?mail=a@b.de", p="def", r="https://www.mia.de/")
        self.send(t="event", n="Anruf angetippt")
        visit = Visit.objects.get()
        self.assertEqual((visit.views, visit.events, visit.entry, visit.exit), (2, 1, "/", "/preise"))
        self.assertEqual((visit.channel, visit.source, visit.language, visit.device), ("Suche", "Google", "de", "Computer"))
        self.assertFalse(Hit.objects.filter(path__contains="mail").exists())
        self.assertNotIn("1.2.3.4", json.dumps(list(Visit.objects.values()), default=str))

    def test_visitors_and_new_session(self):
        self.send()
        self.send(ip="5.6.7.8")
        self.assertEqual(Visit.objects.values("visitor").distinct().count(), 2)
        Visit.objects.update(last_seen=timezone.now() - timedelta(minutes=31))
        self.send()
        self.assertEqual(Visit.objects.count(), 3)
        self.assertEqual(Visit.objects.values("visitor").distinct().count(), 2)

    def test_time_on_page(self):
        self.send()
        Hit.objects.update(at=timezone.now() - timedelta(seconds=60))
        for seconds in (20, 45, 30, 99999999, "x", True, None):
            self.send(t="ping", s=seconds)
        self.assertEqual(Visit.objects.get().seconds, 45)
        self.send(t="ping", s=5000)
        self.assertLessEqual(Visit.objects.get().seconds, 62)

    def test_ignored(self):
        self.send(u="https://fremd.de/")
        self.send(u="https://bösemia.de/")
        self.send(u="http://[")
        self.send(k="falsch")
        self.send(k=["liste"])
        self.send(agent="Googlebot/2.1")
        self.send(agent="")
        self.send(t="ping", s=3)
        self.send(t="event", n="")
        self.send(t="quatsch")
        for body in ("", "[]", "kein json", "\xff", "[" * 5000):
            self.assertEqual(self.client.post("/insights/collect/", body, content_type="text/plain").status_code, 204)
        self.assertEqual(self.client.get("/insights/collect/").status_code, 204)
        self.assertEqual(Visit.objects.count(), 0)

    def test_rate_limit(self):
        for _ in range(125):
            self.send()
        self.assertEqual(Hit.objects.count(), 120)

    @override_settings(ALLOWED_HOSTS=["*"])
    def test_works_on_every_subdomain(self):
        response = self.client.post("/insights/collect/", "{}", content_type="text/plain", headers={"host": "mail.lvh.me"})
        self.assertEqual(response.status_code, 204)


class ReadingTests(SimpleTestCase):
    def test_origin(self):
        for referrer, expected in (
            ("", ("Direkt", "Direkt")), ("https://shop.mia.de/", ("Direkt", "Direkt")),
            ("https://www.google.co.uk/", ("Suche", "Google")), ("https://duckduckgo.com/", ("Suche", "DuckDuckGo")),
            ("https://l.instagram.com/", ("Soziale Medien", "Instagram")), ("https://t.co/x", ("Soziale Medien", "X")),
            ("https://chatgpt.com/", ("KI-Assistenten", "ChatGPT")), ("https://blog.example.org/a", ("Verweise", "blog.example.org")),
        ):
            with self.subTest(referrer):
                self.assertEqual(origin_of(referrer, {}, "mia.de")[:2], expected)
        params = {"utm_source": ["newsletter"], "utm_campaign": ["mai"]}
        self.assertEqual(origin_of("https://google.de/", params, "mia.de"), ("Kampagne", "newsletter", "mai"))

    def test_agent(self):
        self.assertEqual(read_agent(CHROME), ("Computer", "Chrome", "Windows"))
        self.assertEqual(read_agent(IPHONE), ("Handy", "Safari", "iOS"))
        self.assertEqual(read_agent("Mozilla/5.0 (Linux; Android 15; SM-X) Chrome/140.0 Safari/537.36")[0], "Tablet")

    def test_host(self):
        self.assertTrue(belongs_to("www.mia.de", "mia.de"))
        self.assertFalse(belongs_to("notmia.de", "mia.de"))


class DashboardTests(InsightsTestCase):
    def test_numbers(self):
        self.send(r="https://www.google.de/")
        self.send(u="https://mia.de/preise", p="def")
        self.send(agent=IPHONE)
        page = self.client.get(self.url)
        values = [tile["value"] for tile in page.context["tiles"] + page.context["facts"]]
        self.assertEqual(values[:4], ["2", "2", "3", "50 %"])
        self.assertEqual(page.context["live"]["now"], 2)
        self.assertEqual(sum(row["views"] for row in page.context["chart"]["now"]), 3)
        self.assertNotContains(page, "Noch keine Besuche")
        for query, visitors in (("page=/preise", "1"), ("device=Handy", "1"), ("source=Google&device=Handy", "0"), ("entry=/", "2")):
            with self.subTest(query):
                self.assertEqual(self.client.get(f"{self.url}?{query}").context["tiles"][0]["value"], visitors)

    def test_comparison(self):
        self.send()
        for days, name in ((8, "a"), (9, "b")):
            when = timezone.now() - timedelta(days=days)
            Visit.objects.create(site=self.site, visitor=name, started_at=when, last_seen=when, channel="Direkt",
                                 source="Direkt", device="Handy", browser="Safari", system="iOS", views=1)
        tile = self.client.get(self.url + "?period=7").context["tiles"][0]
        self.assertEqual((tile["value"], tile["delta"], tile["good"]), ("1", -50, False))

    def test_periods(self):
        self.send()
        for query, slots in (("today", 24), ("7", 7), ("90", 90), ("365", 365), ("quatsch", 30),
                             ("custom&from=2026-01-01&to=2026-01-10", 10), ("custom&from=2026-02-31&to=x", 30),
                             ("custom&from=2026-05-02&to=2026-05-01", 30), ("custom&from=0001-01-01&to=2026-01-01", 30)):
            with self.subTest(query):
                page = self.client.get(f"{self.url}?period={query}")
                self.assertEqual(len(page.context["chart"]["now"]), slots)
                self.assertEqual(len(page.context["chart"]["before"]), slots)

    def test_only_for_the_owner(self):
        self.client.force_login(self.tom)
        for path in ("", "live/", "export.csv"):
            self.assertEqual(self.client.get(self.url + path).status_code, 404)
        self.assertEqual(self.client.post(self.url + "delete/").status_code, 404)
        self.assertEqual(self.client.get("/insights/jds/").status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertContains(self.client.get("/insights/"), "Anmelden und Domain")

    def test_add_export_delete(self):
        response = self.client.post("/insights/", {"domain": "https://www.Neu.de/start"})
        site = Site.objects.get(domain="neu.de")
        self.assertRedirects(response, f"/insights/{site.key}/")
        self.assertContains(self.client.get(f"/insights/{site.key}/"), f'data-site="{site.key}"', html=False)
        for bad in ("", "localhost", "a b.de", "<script>"):
            self.client.post("/insights/", {"domain": bad})
        self.assertEqual(self.mia.sites.count(), 2)
        self.assertIn("Besucher;Sitzungen", self.client.get(self.url + "export.csv").content.decode())
        self.assertEqual(self.client.get(self.url + "delete/").status_code, 405)
        self.client.post(self.url + "delete/")
        self.assertFalse(Site.objects.filter(pk=self.site.pk).exists())

    def test_foreign_text_is_escaped(self):
        self.send(u="https://mia.de/<img src=x onerror=alert(1)>", r="https://example.org/")
        self.assertNotContains(self.client.get(self.url), "<img src=x")

    def test_staff_overview(self):
        User.objects.filter(pk=self.mia.pk).update(is_staff=True)
        self.assertEqual(self.client.get("/insights/jds/").status_code, 200)


def page(body="", head="", url="https://mia.de/", status=200, seconds=0.2, **headers):
    return Page(url, status, {key.replace("_", "-"): value for key, value in headers.items()},
                f"<!doctype html><html lang='de'><head>{head}</head><body>{body}</body></html>", seconds)


GOOD_HEAD = """<title>Heizung reparieren in Oldenburg – Mia</title><link rel="canonical" href="/">
<meta name="description" content="Wir reparieren Heizungen in Oldenburg, meist noch am selben Tag und zum festen Preis.">
<meta name="viewport" content="width=device-width"><meta property="og:image" content="/a.jpg">
<script type="application/ld+json">{"@graph":[{"@type":"HVACBusiness","name":"Mia","url":"https://mia.de","sameAs":["https://x.de"],
"address":"Weg 1","telephone":"1","openingHours":"Mo 8-16","dateModified":"2026-01-01"}]}</script>"""
GOOD_BODY = "<h1>Heizung</h1><h2>Preise</h2>" + "".join(
    f"<h2>Was kostet Teil {n}?</h2><p>Das kostet etwa fünfzig Euro inklusive Anfahrt.</p>" for n in range(4)
) + "<ul><li>eins</li></ul><p>" + "Wörter helfen " * 90 + "</p><a href='/impressum'>Impressum</a><a href='/kontakt'>Kontakt</a>"


class AuditTests(SimpleTestCase):
    def states(self, home, **parts):
        checks = audit.evaluate(audit.Site("mia.de", home, **parts))
        return {f"{c['area']}:{c['title']}": c["state"] for c in checks}, audit.scores(checks)

    def test_good_site(self):
        sitemap = Page("https://mia.de/sitemap.xml", 200, {}, "<urlset><url><loc>https://mia.de/</loc></url></urlset>")
        states, scores = self.states(page(GOOD_BODY, GOOD_HEAD), sitemap=sitemap)
        self.assertEqual({k: v for k, v in states.items() if v in ("warn", "bad")}, {})
        self.assertEqual(scores, {"seo": 100, "geo": 100, "aeo": 100})

    def test_empty_site(self):
        states, scores = self.states(page("<div id=root></div><script>render()</script>", url="http://mia.de/", seconds=3))
        for name in ("seo:Verschlüsselung", "seo:Seitentitel", "seo:Antwortzeit", "geo:Text ohne JavaScript", "geo:Wer steckt dahinter?"):
            self.assertEqual(states[name], "bad", name)
        self.assertLess(max(scores["seo"], scores["geo"], scores["aeo"]), 60)

    def test_blocked(self):
        robots = Page("", 200, {}, "User-agent: PerplexityBot\nDisallow: /\n\nUser-agent: GPTBot\nDisallow: /")
        states, _ = self.states(page(GOOD_BODY, GOOD_HEAD), robots=robots)
        self.assertEqual((states["geo:Zugang für KI-Suchen"], states["seo:Für Google sichtbar"]), ("warn", "ok"))
        robots = Page("", 200, {}, "User-agent: *\nDisallow: /")
        states, _ = self.states(page(GOOD_BODY, GOOD_HEAD), robots=robots)
        self.assertEqual((states["geo:Zugang für KI-Suchen"], states["seo:Für Google sichtbar"]), ("bad", "bad"))
        states, _ = self.states(page(GOOD_BODY, GOOD_HEAD, x_robots_tag="noindex, nosnippet"))
        self.assertEqual((states["seo:Für Google sichtbar"], states["aeo:Auszüge erlaubt"]), ("bad", "bad"))

    def test_strange_pages(self):
        for text in ("", "<", "<a href='http://['>x</a>", '<script type="application/ld+json">{kaputt</script>',
                     '<script type="application/ld+json">[1,{"@type":null},{"@type":["A",3]}]</script>'):
            with self.subTest(text):
                states, _ = self.states(Page("https://mia.de/", 200, {}, text))
                self.assertTrue(states)

    def test_internal_network_is_out_of_reach(self):
        for address in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "::1", "::ffff:127.0.0.1", "0.0.0.0"):
            with self.subTest(address), patch(
                "insights.fetch.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("93.184.216.34", 80)), (0, 0, 0, "", (address, 80))]
            ), patch("urllib3.HTTPConnectionPool.urlopen") as call:
                with self.assertRaises(FetchError):
                    fetch("http://mia.de/")
                call.assert_not_called()
        for url in ("http://mia.de:8000/", "file:///etc/passwd", "gopher://mia.de/", "http://"):
            with self.subTest(url), self.assertRaises(FetchError):
                fetch(url)

    def test_redirect_is_checked_again(self):
        answers = [(302, {"location": "http://intern.mia.de/"}, b"", 0.1)]
        with patch("insights.fetch._request", side_effect=[*answers, FetchError("nein")]) as call, self.assertRaises(FetchError):
            fetch("https://mia.de/")
        self.assertEqual(call.call_count, 2)


class CheckPageTests(InsightsTestCase):
    def test_check(self):
        url = self.url + "check/"
        self.assertContains(self.client.get(url), "Website prüfen")
        answers = {
            "https://mia.de/": page(GOOD_BODY + "<a href='/kontakt'>K</a><a href='https://fremd.de/'>F</a>", GOOD_HEAD),
            "http://mia.de/": page(),
            "https://mia.de/kontakt": page("<h1>K</h1>", "<title><img src=x onerror=1></title>", url="https://mia.de/kontakt"),
        }
        asked = []

        def answer(address):
            asked.append(address)
            return answers.get(address) or Page(address, 404)

        with patch("insights.audit.fetch", side_effect=answer):
            shown = self.client.post(url, follow=True)
            self.assertContains(self.client.post(url, follow=True), "Bitte warte kurz")
        self.assertEqual(self.site.audits.count(), 1)
        self.assertNotIn("https://fremd.de/", asked)
        self.assertContains(shown, "Seitentitel")
        self.assertNotContains(shown, "<img src=x")
        self.assertEqual(len(shown.context["audit"].data["pages"]), 3)

    def test_errors_and_owner(self):
        url = self.url + "check/"
        with patch("insights.audit.fetch", side_effect=FetchError("Die Website antwortet nicht.")):
            self.assertContains(self.client.post(url, follow=True), "antwortet nicht")
        cache.clear()
        with patch("insights.audit.fetch", return_value=page(url="https://fremd.de/")):
            self.assertContains(self.client.post(url, follow=True), "leitet auf fremd.de weiter")
        self.client.force_login(self.tom)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"], AI_ENABLED=False)
    def test_jds_passes_its_own_check(self):
        self.client.logout()
        for path in ("/", "/search/", "/search/maps/", "/jdai/", "/present/", "/marketplace/", "/translate/", "/news/", "/insights/", "/api/", "/search/privacy/", "/impressum/", "/nutzungsbedingungen/"):
            with self.subTest(path):
                data = audit.read_page(Page("https://jds-search.de" + path, 200, {}, self.client.get(path).content.decode()))
                self.assertTrue(10 <= len(data["title"]) <= 65, data["title"])
                self.assertTrue(50 <= len(data["description"]) <= 170, data["description"])
                self.assertEqual((len(data["h1"]), data["no_alt"], data["broken_schemas"]), (1, 0, 0))
                self.assertNotIn("noindex", data["robots"])
        self.assertContains(self.client.get("/llms.txt"), "# JDS Search")
        self.assertNotContains(self.client.get("/insights/" + self.site.key + "/"), "index", status_code=302)
