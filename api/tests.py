from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from api.models import OLD_RIGHTS, APIKey, APIRateLimit
from mail_app.models import Email
from marketplace.models import Category, Product
from notes.models import Note
from planner.models import Calendar, Event

ALL = "mail:write mail:send calendar:write notes:write marketplace:write"


class ServiceApiTests(TestCase):
    def setUp(self):
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.tom = User.objects.create_user("tom", password="geheim123")
        self.keys = {}
        for user in (self.mia, self.tom):
            key, key_hash, prefix = APIKey.generate()
            APIKey.objects.create(user=user, name="k", key_hash=key_hash, prefix=prefix, rights=ALL)
            self.keys[user.username] = key

    def call(self, method, path, data=None, who="mia"):
        extra = {"content_type": "application/json", "data": data} if data is not None else {}
        headers = {"authorization": f"Bearer {self.keys[who]}"} if who else {}
        response = getattr(self.client, method)(f"/api/v1/{path}", headers=headers, **extra)
        return response.status_code, response.json()

    def test_events(self):
        status, event = self.call("post", "calendar/events/", {"title": "Zahnarzt", "start_time": "2027-01-11T09:30"})
        self.assertEqual((status, event["start_time"], event["end_time"]),
                         (201, "2027-01-11T09:30:00+01:00", "2027-01-11T10:30:00+01:00"))
        path = f"calendar/events/{event['id']}/"
        status, changed = self.call("patch", path, {"start_time": "2027-07-01T12:00:00Z", "location": "Praxis"})
        self.assertEqual((changed["start_time"], changed["end_time"], changed["title"]),
                         ("2027-07-01T14:00:00+02:00", "2027-07-01T15:00:00+02:00", "Zahnarzt"))
        self.assertEqual(self.call("get", path)[1], changed)
        for method, data in (("get", None), ("patch", {"title": "x"}), ("delete", None)):
            self.assertEqual(self.call(method, path, data, "tom")[0], 404)
        self.assertEqual(self.call("delete", path), (200, {"status": "deleted"}))
        self.assertFalse(Event.objects.exists())

    def test_event_mistakes(self):
        good = {"title": "A", "start_time": "2027-01-11T09:30"}
        foreign = Calendar.objects.create(user=self.tom, name="Tom")
        for wrong in ({"title": ""}, {"title": 5}, {"title": "x" * 301}, {"start_time": "morgen"}, {"start_time": None},
                      {"start_time": "2027-02-31T09:00"}, {"end_time": "2027-01-10T09:00"}, {"all_day": "ja"},
                      {"repeat": "hourly"}, {"repeat_until": "2027-03-01"}, {"color": "rot"}, {"titel": "A"},
                      {"calendar": foreign.pk}, {"repeat": "daily", "repeat_until": "2026-01-01"}):
            with self.subTest(wrong):
                status, answer = self.call("post", "calendar/events/", {**good, **wrong})
                self.assertEqual(status, 400, answer)
        self.assertEqual(self.call("post", "calendar/events/", ["A"])[0], 400)
        self.assertFalse(Event.objects.exists())

    def test_period_contains_every_event_of_a_series(self):
        self.call("post", "calendar/events/", {
            "title": "Training", "start_time": "2027-01-04T18:00", "repeat": "weekly", "repeat_until": "2027-01-20"})
        status, trip = self.call("post", "calendar/events/", {
            "title": "Reise", "start_time": "2027-01-12T10:00", "end_time": "2027-01-13T10:00", "all_day": True})
        self.assertEqual((trip["start_time"][:16], trip["end_time"][:16]), ("2027-01-12T00:00", "2027-01-13T23:59"))
        found = self.call("get", "calendar/events/?from=2027-01-05&to=2027-02-01")[1]
        self.assertEqual([event["start_time"][:10] for event in found["events"]], ["2027-01-11", "2027-01-12", "2027-01-18"])
        self.assertEqual(self.call("get", "calendar/events/")[1]["total"], 2)
        self.assertEqual(self.call("get", "calendar/events/?q=reise")[1]["count"], 1)
        for query in ("from=x", "from=2027-01-05&to=2027-01-05", "from=2027-01-01&to=2029-01-01"):
            self.assertEqual(self.call("get", f"calendar/events/?{query}")[0], 400)
        path = f"calendar/events/{Event.objects.get(title='Training').pk}/"
        self.assertEqual(self.call("patch", path, {"start_time": "2027-01-05T18:00"})[0], 409)
        self.assertEqual(self.call("patch", path, {"title": "Sport"})[1]["repeat"], "weekly")

    def test_calendars_of_other_providers_are_read_only(self):
        if not hasattr(Calendar, "url"):
            self.skipTest("no calendars of other providers yet")
        far = Calendar.objects.create(user=self.mia, name="Google", url="https://calendar.example/a.ics")
        now = timezone.now()
        event = Event.objects.create(calendar=far, title="Fern", start_time=now, end_time=now + timedelta(hours=1))
        path = f"calendar/events/{event.pk}/"
        self.assertEqual(self.call("get", path)[0], 200)
        self.assertEqual(self.call("patch", path, {"title": "x"})[0], 409)
        self.assertEqual(self.call("delete", path)[0], 409)
        self.assertEqual(self.call("post", "calendar/events/", {
            "title": "A", "start_time": "2027-01-11T09:30", "calendar": far.pk})[0], 400)
        listed = {row["name"]: row["read_only"] for row in self.call("get", "calendar/calendars/")[1]["calendars"]}
        self.assertEqual(listed, {"Google": True, "Mein Kalender": False})

    def test_mail(self):
        mail = Email.objects.create(user=self.mia, sender="tom@jds-search.de", recipient="mia@jds-search.de",
                                    subject="Hallo", body="Passt 10 Uhr?")
        path = f"mail/messages/{mail.pk}/"
        listed = self.call("get", "mail/inbox/?unread=true")[1]
        self.assertEqual(listed["total"], 1)
        self.assertNotIn("body", listed["messages"][0])
        self.assertEqual(self.call("get", path)[1]["body"], "Passt 10 Uhr?")
        mail.refresh_from_db()
        self.assertFalse(mail.is_read)
        changed = self.call("patch", path, {"is_read": True, "folder": "archive"})[1]
        self.assertEqual((changed["is_read"], changed["folder"]), (True, "archive"))
        for wrong in ({"folder": "sent"}, {"folder": ["inbox"]}, {"is_read": 1}, {"body": "x"}, {}):
            self.assertEqual(self.call("patch", path, wrong)[0], 400)
        for method, data in (("get", None), ("patch", {"is_read": False}), ("delete", None)):
            self.assertEqual(self.call(method, path, data, "tom")[0], 404)
        self.assertEqual(self.call("delete", path)[1], {"status": "trashed"})
        self.assertEqual(self.call("delete", path)[1], {"status": "trashed"})
        self.assertEqual(Email.objects.get().folder, "trash")
        self.assertEqual(self.call("get", "mail/inbox/?folder=gibtesnicht")[0], 400)

    def test_notes(self):
        status, note = self.call("post", "notes/", {"title": "Einkauf", "content": "Milch", "is_pinned": True})
        self.assertEqual((status, note["is_pinned"]), (201, True))
        path = f"notes/{note['id']}/"
        self.assertEqual(self.call("patch", path, {"content": "Brot"})[1]["title"], "Einkauf")
        self.assertEqual(self.call("patch", path, {"title": "", "content": ""})[0], 400)
        self.assertEqual(self.call("patch", path, {"title": "a\x00b"})[0], 400)
        self.assertEqual(self.call("get", "notes/?q=brot")[1]["total"], 1)
        self.assertEqual(self.call("get", "notes/", who="tom")[1]["total"], 0)
        self.assertEqual(self.call("delete", path, who="tom")[0], 404)
        self.call("patch", path, {"is_archived": True})
        self.assertEqual([self.call("get", f"notes/?archived={x}")[1]["total"] for x in ("true", "false")], [1, 0])
        self.assertEqual(self.call("delete", path)[0], 200)
        self.assertEqual(self.call("get", path)[0], 404)
        self.assertEqual(self.call("get", "notes/" + "9" * 40 + "/")[0], 404)

    def test_pages(self):
        Note.objects.bulk_create(Note(user=self.mia, title=str(number)) for number in range(60))
        first, second = (self.call("get", f"notes/?page={page}")[1] for page in (1, 2))
        self.assertEqual((first["count"], second["count"], second["total"]), (50, 10, 60))
        self.assertEqual(len({note["id"] for note in first["notes"] + second["notes"]}), 60)

    def test_products(self):
        Category.objects.create(name="Möbel", slug="moebel")
        good = {"name": "Regal", "price": "49,90", "category": "moebel"}
        self.assertEqual(self.call("post", "marketplace/products/", good, None)[0], 401)
        status, product = self.call("post", "marketplace/products/", good)
        self.assertEqual((status, product["price"], product["category__name"]), (201, "49.90", "Möbel"))
        path = f"marketplace/products/{product['id']}/"
        self.assertEqual(self.call("get", path, who=None)[1]["name"], "Regal")
        self.assertEqual(self.call("patch", path, {"price": 39})[1]["price"], "39.00")
        self.assertEqual(self.call("patch", path, {"price": "1"}, "tom")[0], 404)
        for wrong in ({"price": "-1"}, {"price": "viel"}, {"price": None}, {"price": True}, {"name": ""},
                      {"category": "x"}, {"image_url": "http://a.de/b.png"}, {"image_url": 'https://a.de/"x'}):
            with self.subTest(wrong):
                self.assertEqual(self.call("post", "marketplace/products/", {**good, **wrong})[0], 400)
        self.assertEqual(self.call("post", "marketplace/products/", {"name": "Ohne Preis"})[0], 400)
        self.assertEqual(self.call("get", "marketplace/products/?category=moebel", who=None)[1]["total"], 1)
        self.assertEqual(self.call("delete", path)[1], {"status": "removed"})
        self.assertEqual(self.call("get", path, who=None)[0], 404)
        self.assertFalse(Product.objects.get().is_active)

    def test_limit_counts_all_entries_together(self):
        for number in (1, 2, 3):
            self.call("get", f"notes/{number}/")
        limit = APIRateLimit.objects.get()
        self.assertEqual(limit.count, 3)
        APIRateLimit.objects.update(count=100)
        self.assertEqual(self.call("get", "notes/4/")[0], 429)

    def test_every_call_needs_its_right(self):
        from api.docs import ENDPOINTS, right

        def allowed(rights):
            APIKey.objects.filter(user=self.mia).update(rights=rights)
            APIRateLimit.objects.all().delete()
            found = set()
            for slug, items in ENDPOINTS.items():
                for item in items:
                    data = {} if item["method"] in ("POST", "PATCH") else None
                    path = item["path"].removeprefix("/api/v1/").replace("{id}", "1")
                    status, answer = self.call(item["method"].lower(), path, data)
                    if status == 403:
                        self.assertEqual(answer["right"], right(item))
                    elif right(item):
                        found.add(f"{slug}/{item['id']}")
            return found

        everything = {f"{slug}/{item['id']}" for slug, items in ENDPOINTS.items() for item in items if right(item)}
        self.assertEqual(len(everything), 19)
        self.assertEqual(allowed(ALL), everything)
        self.assertEqual(allowed(""), set())
        self.assertEqual(allowed("mail:send"), {"mail/send"})
        self.assertEqual(allowed("mail:list"), {"mail/inbox"})
        self.assertEqual(allowed("mail:read"), {"mail/inbox", "mail/message"})
        self.assertEqual(allowed("mail:write"), {"mail/inbox", "mail/message", "mail/change", "mail/trash"})
        self.assertEqual(allowed("notes:read"), {"notizen/list", "notizen/note"})
        self.assertEqual(allowed(OLD_RIGHTS),
                         {"mail/inbox", "mail/send", "kalender/events", "kalender/event", "kalender/calendars"})

    def test_search_does_not_give_away_the_text(self):
        Email.objects.create(user=self.mia, sender="a@b.de", recipient="c@d.de", subject="Hallo", body="Geheimwort")
        for rights, number in (("mail:list", 0), ("mail:read", 1)):
            APIKey.objects.filter(user=self.mia).update(rights=rights)
            self.assertEqual(self.call("get", "mail/inbox/?q=geheimwort")[1]["total"], number)

    def test_console(self):
        self.client.force_login(self.mia)
        page = self.client.post("/developer/", {
            "action": "create_key", "key_name": "Formular", "send": "1", "notes": "read", "calendar": "alles", "mail": ""})
        key = APIKey.objects.get(name="Formular")
        self.assertEqual(key.rights, "notes:read mail:send")
        self.assertContains(page, "Notizen: Lesen · Mails senden")
        self.client.post("/developer/", {"action": "set_rights", "key_id": key.pk, "calendar": "write"})
        key.refresh_from_db()
        self.assertEqual(key.rights, "calendar:write")
        toms = APIKey.objects.get(user=self.tom)
        self.client.post("/developer/", {"action": "set_rights", "key_id": toms.pk})
        toms.refresh_from_db()
        self.assertEqual(toms.rights, ALL)

    def test_wrong_method(self):
        response = self.client.put("/api/v1/notes/", headers={"authorization": f"Bearer {self.keys['mia']}"})
        self.assertEqual((response.status_code, response["Allow"]), (405, "GET, POST"))
        self.assertEqual(self.client.head("/api/v1/marketplace/products/").status_code, 200)
