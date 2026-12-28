from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from insights.fetch import FetchError, Page
from . import ics
from .models import Calendar, Event


def file(*events, name="Verein"):
    return "\r\n".join(["BEGIN:VCALENDAR", f"X-WR-CALNAME:{name}", *events, "END:VCALENDAR", ""])


def vevent(uid, start, *lines):
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTART{start}", *lines, "END:VEVENT"])


class CalendarCase(TestCase):
    def setUp(self):
        self.mia = User.objects.create_user("mia", password="geheim123")
        self.tom = User.objects.create_user("tom", password="geheim123")
        self.client.force_login(self.mia)
        self.calendar = Calendar.objects.create(user=self.mia, name="Privat", color="#007aff")

    def post(self, path, **data):
        return self.client.post(f"/planner/{path}", data, headers={"accept": "application/json"})

    def create(self, start="2026-03-02T09:00", end="2026-03-02T10:00", **data):
        response = self.post("create/", title="T", start_time=start, end_time=end, **data)
        self.assertEqual(response.status_code, 200, response.content)
        return Event.objects.get(pk=response.json()["id"])

    def starts(self, first="2026-03-01", last="2026-04-01"):
        found = self.client.get(f"/planner/events/?from={first}&to={last}").json()["events"]
        return [event["start"][5:16] for event in found]


class SeriesTests(CalendarCase):
    def weekly(self, **data):
        return self.create(repeat="weekly", repeat_days="0,2", repeat_count="6", **data)

    def change(self, event, scope, occurrence, start, end, **data):
        return self.post(f"edit/{event.pk}/", title="Neu", start_time=start, end_time=end, scope=scope, occurrence=occurrence,
                         repeat=event.repeat, repeat_days=event.repeat_days, repeat_count=event.repeat_count or "", **data)

    def test_days_interval_and_number(self):
        self.weekly()
        self.assertEqual(self.starts(), [f"03-{day}T09:00" for day in ("02", "04", "09", "11", "16", "18")])
        Event.objects.all().delete()
        self.create(repeat="weekly", repeat_days="1", repeat_interval="2")  # starts on a Monday: moved to its Tuesday
        self.assertEqual(self.starts(), ["03-03T09:00", "03-17T09:00", "03-31T09:00"])
        self.assertEqual(self.starts("2030-01-01", "2030-01-20"), ["01-01T09:00", "01-15T09:00"])

    def test_weekday_of_the_month(self):
        self.create("2026-03-30T09:00", "2026-03-30T10:00", repeat="nthday")  # fifth Monday
        self.assertEqual(self.starts("2026-03-01", "2026-09-30"), ["03-30T09:00", "06-29T09:00", "08-31T09:00"])
        Event.objects.all().delete()
        self.create("2026-03-30T09:00", "2026-03-30T10:00", repeat="lastday")
        self.assertEqual(self.starts("2026-03-01", "2026-06-01"), ["03-30T09:00", "04-27T09:00", "05-25T09:00"])

    def test_change_one(self):
        event = self.weekly()
        self.assertEqual(self.change(event, "one", "2026-03-04T09:00", "2026-03-05T12:00", "2026-03-05T13:00").status_code, 200)
        self.assertEqual(self.starts(), ["03-02T09:00", "03-05T12:00", "03-09T09:00", "03-11T09:00", "03-16T09:00", "03-18T09:00"])
        # The event is not at its old place any more.
        self.assertEqual(self.change(event, "one", "2026-03-04T09:00", "2026-03-05T12:00", "2026-03-05T13:00").status_code, 400)

    def test_change_following(self):
        event = self.weekly()
        self.change(event, "following", "2026-03-09T09:00", "2026-03-10T11:00", "2026-03-10T12:00")
        self.assertEqual(self.starts(), ["03-02T09:00", "03-04T09:00", "03-10T11:00", "03-12T11:00", "03-17T11:00", "03-19T11:00"])

    def test_change_all(self):
        event = self.weekly()
        self.post(f"delete/{event.pk}/", scope="one", occurrence="2026-03-04T09:00")
        event.refresh_from_db()
        self.change(event, "all", "2026-03-09T09:00", "2026-03-10T11:00", "2026-03-10T12:30")
        self.assertEqual(self.starts(), ["03-03T11:00", "03-10T11:00", "03-12T11:00", "03-17T11:00", "03-19T11:00"])
        event.refresh_from_db()
        self.assertEqual(event.end_time - event.start_time, timedelta(minutes=90))

    def test_delete(self):
        event = self.weekly()
        self.post(f"delete/{event.pk}/", scope="one", occurrence="2026-03-02T09:00")
        self.post(f"delete/{event.pk}/", scope="following", occurrence="2026-03-11T09:00")
        self.assertEqual(self.starts(), ["03-04T09:00", "03-09T09:00"])
        self.post(f"delete/{event.pk}/", scope="one", occurrence="2026-03-04T09:00")
        self.post(f"delete/{event.pk}/", scope="one", occurrence="2026-03-09T09:00")
        self.assertFalse(Event.objects.exists())

    def test_simple_form_keeps_the_rest(self):
        event = self.weekly(reminder="15")
        self.client.post(f"/planner/edit/{event.pk}/", {
            "title": "X", "start_time": "2026-03-02T09:00", "end_time": "2026-03-02T10:00", "repeat": "weekly"})
        event.refresh_from_db()
        self.assertEqual((event.repeat_days, event.repeat_count, event.reminder), ("0,2", 6, 15))

    def test_strange_values(self):
        for data in ({"start": "9999-12-30T09:00", "end": "9999-12-31T09:00"}, {"start": "0001-01-01T00:00", "end": "0001-01-02T00:00"}):
            response = self.post("create/", title="T", start_time=data["start"], end_time=data["end"], repeat="yearly")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/planner/events/?from=9999-01-01&to=9999-12-31").status_code, 400)
        event = self.create("2028-02-29T09:00", "2028-02-29T10:00", repeat="yearly", repeat_interval="999", repeat_days="x,9")
        self.assertEqual((event.repeat_interval, event.repeat_days), (1, ""))
        self.assertEqual(self.starts("2030-01-01", "2030-12-31"), [])

    def test_search_shows_the_next_event(self):
        start = timezone.localtime() - timedelta(days=70)
        self.create(f"{start:%Y-%m-%dT%H:%M}", f"{start:%Y-%m-%dT%H:%M}", repeat="weekly")
        found = self.client.get("/planner/events/?q=T").json()["events"]
        self.assertGreaterEqual(found[0]["start"][:10], timezone.localdate().isoformat())

    def test_colour_of_the_calendar(self):
        blue, red = self.create(color="#007aff"), self.create(color="#d50000")
        self.post("calendars/", id=self.calendar.pk, name="Privat", color="#0b8043")
        blue.refresh_from_db()
        red.refresh_from_db()
        self.assertEqual((blue.color, red.color), ("#0b8043", "#d50000"))


class FileTests(CalendarCase):
    def upload(self, text):
        return self.client.post("/planner/import/", {
            "calendar": self.calendar.pk, "file": SimpleUploadedFile("a.ics", text.encode())}).json()

    def test_import(self):
        text = file(
            vevent("a", ":20260305T080000Z", "DTEND:20260305T090000Z", "SUMMARY:Arzt\\, Praxis", "DESCRIPTION:eins\\nzwei drei",
                   "  vier", "BEGIN:VALARM", "TRIGGER:-PT1H", "DESCRIPTION:Alarm", "END:VALARM"),
            vevent("b", ";VALUE=DATE:20260310", "DTEND;VALUE=DATE:20260312", "SUMMARY:Reise"),
            vevent("c", ";TZID=America/New_York:20260302T040000", "DURATION:PT30M", "SUMMARY:Serie",
                   "RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4", "EXDATE;TZID=America/New_York:20260309T040000"),
            vevent("c", ":20260317T100000", "RECURRENCE-ID;TZID=America/New_York:20260316T040000", "SUMMARY:Verlegt"),
            vevent("d", ":20260320T100000", "RRULE:FREQ=MONTHLY;BYSETPOS=2;BYDAY=MO", "SUMMARY:Seltsam"),
            vevent("e", ":kaputt"), "BEGIN:VEVENT", "END:VEVENT")
        self.assertEqual(self.upload(text), {"ok": True, "new": 5, "changed": 0, "simplified": 1})
        doctor = Event.objects.get(uid="a")
        self.assertEqual((doctor.title, doctor.description, doctor.reminder), ("Arzt, Praxis", "eins\nzwei drei vier", 60))
        self.assertEqual(self.starts(), ["03-02T10:00", "03-05T09:00", "03-10T00:00", "03-17T10:00", "03-20T10:00", "03-23T10:00"])
        self.assertEqual(timezone.localtime(Event.objects.get(uid="b").end_time).strftime("%d %H:%M"), "11 23:59")
        self.assertEqual(self.upload(text)["new"], 0)
        self.assertEqual(Event.objects.count(), 5)

    def test_wrong_files(self):
        self.assertIn("error", self.upload("PK zip"))
        self.assertIn("error", self.post("import/", calendar=self.calendar.pk).json())
        foreign = Calendar.objects.create(user=self.tom, name="K")
        self.assertEqual(self.post("import/", calendar=foreign.pk).status_code, 404)
        self.assertEqual(self.client.get(f"/planner/export/{foreign.pk}/").status_code, 404)

    def test_export_and_back(self):
        self.create(description="Ä" * 90 + "\nzweite; Zeile", location="Köln, Dom", reminder="10")
        self.create(repeat="weekly", repeat_days="0,2", repeat_until="2026-03-18")
        self.create("2026-03-30T00:00", "2026-03-30T23:59", all_day="on", repeat="lastday", repeat_interval="2", repeat_count="3")
        series = Event.objects.get(repeat="weekly")
        self.post(f"delete/{series.pk}/", scope="one", occurrence="2026-03-04T09:00")
        fields = ("title", "description", "location", "start_time", "end_time", "all_day", "repeat", "repeat_interval",
                  "repeat_days", "repeat_until", "repeat_count", "skipped", "reminder")
        before = list(Event.objects.order_by("pk").values(*fields))
        response = self.client.get(f"/planner/export/{self.calendar.pk}/")
        text = response.content.decode()
        self.assertTrue(all(len(line.encode()) <= 75 for line in text.split("\r\n")))
        self.assertEqual(self.upload(text)["new"], 0)  # its own events are known
        Event.objects.all().delete()
        self.assertEqual(self.upload(text)["new"], 3)
        self.assertEqual(list(Event.objects.order_by("pk").values(*fields)), before)


class ExternalTests(CalendarCase):
    address = "https://calendar.example/a.ics"

    def answer(self, text, status=200):
        return patch("planner.views.fetch", return_value=Page(self.address, status, text=text))

    def subscribe(self, text=None, **data):
        text = text or file(vevent("a", ":20260305T100000", "SUMMARY:Training"), vevent("b", ":20260306T100000", "SUMMARY:Spiel"))
        with self.answer(text) as loaded:
            response = self.post("calendars/", **{"url": "webcal://calendar.example/a.ics", "color": "#8e24aa", **data}).json()
        self.loaded = loaded
        return response

    def test_subscribe_and_sync(self):
        added = self.subscribe()
        self.assertEqual((added["name"], added["url"], added["due"]), ("Verein", self.address, False))
        self.assertEqual(self.starts(), ["03-05T10:00", "03-06T10:00"])
        self.assertIn("schon eingebunden", self.subscribe()["error"])
        Calendar.objects.filter(pk=added["id"]).update(synced_at=timezone.now() - timedelta(hours=1))
        self.assertContains(self.client.get("/planner/"), '"due": true')
        with self.answer(file(vevent("b", ":20260307T100000", "SUMMARY:Spiel"), vevent("c", ":20260308T100000"))):
            self.post("calendars/sync/", id=added["id"])
        self.assertEqual(self.starts(), ["03-07T10:00", "03-08T10:00"])
        self.post("calendars/", id=added["id"], action="delete")
        self.assertFalse(Event.objects.exists())

    def test_problems_keep_the_events(self):
        added = self.subscribe()
        for text, status in (("Fehler", 500), ("<html>", 200), ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT", 200), ("", 404)):
            Calendar.objects.filter(pk=added["id"]).update(synced_at=None)
            with self.answer(text, status):
                self.assertTrue(self.post("calendars/sync/", id=added["id"]).json()["problem"])
            self.assertEqual(len(self.starts()), 2)
        with patch("planner.views.fetch", side_effect=FetchError("Nicht öffentlich")):
            self.assertEqual(self.post("calendars/", url="http://127.0.0.1/a.ics").json(), {"error": "Nicht öffentlich"})
        self.assertIn("error", self.post("calendars/", url="file:///etc/passwd").json())
        self.assertEqual(Calendar.objects.filter(user=self.mia).count(), 2)

    def test_internal_addresses_are_refused(self):
        for address in ("http://127.0.0.1/a.ics", "http://169.254.169.254/latest/", "webcal://localhost/a.ics"):
            self.assertIn("error", self.post("calendars/", url=address).json())

    def test_read_only(self):
        added = self.subscribe()
        event = Event.objects.get(uid="a")
        data = {"title": "X", "start_time": "2026-03-05T10:00", "end_time": "2026-03-05T11:00"}
        self.assertEqual(self.post(f"edit/{event.pk}/", **data).status_code, 404)
        self.assertEqual(self.post(f"delete/{event.pk}/").status_code, 404)
        self.post("create/", **data, calendar=added["id"])
        self.assertEqual(Event.objects.get(title="X").calendar, self.calendar)
        self.assertEqual(self.post("calendars/", id=self.calendar.pk, action="delete").status_code, 400)
        self.assertEqual(self.post("calendars/feed/", id=added["id"]).status_code, 404)
        self.client.force_login(self.tom)
        self.assertEqual(self.post("calendars/sync/", id=added["id"]).status_code, 404)

    def test_secret_link(self):
        self.create()
        link = self.post("calendars/feed/", id=self.calendar.pk, action="on").json()["feed"]
        self.client.logout()
        response = self.client.get(link)
        self.assertContains(response, "SUMMARY:T")
        self.assertEqual(len(ics._components(response.content.decode())), 1)
        self.assertEqual(self.client.get("/planner/feed/falsch.ics").status_code, 404)
        self.client.force_login(self.tom)
        self.assertEqual(self.post("calendars/feed/", id=self.calendar.pk, action="off").status_code, 404)
        self.client.force_login(self.mia)
        self.assertEqual(self.post("calendars/feed/", id=self.calendar.pk, action="off").json()["feed"], "")
        self.assertEqual(self.client.get(link).status_code, 404)

    def test_link_on_the_subdomain(self):
        link = self.client.post("/calendars/feed/", {"id": self.calendar.pk}, headers={"host": "planner.localhost"}).json()["feed"]
        self.assertRegex(link, r"^http://planner\.localhost/feed/[\w-]{43}\.ics$")
        self.client.logout()
        self.assertEqual(self.client.get(link[len("http://planner.localhost"):], headers={"host": "planner.localhost"}).status_code, 200)
