"""Numbers for the dashboard of one site."""
from datetime import datetime, time, timedelta

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate, TruncHour
from django.utils import timezone
from django.utils.dateparse import parse_date

from .models import Hit, Visit

PERIODS = [
    ("today", "Heute", 1), ("7", "7 Tage", 7), ("30", "30 Tage", 30), ("90", "90 Tage", 90), ("365", "12 Monate", 365),
]
# URL parameter -> (field of Visit, label). "page" is special: it filters by viewed pages.
FILTERS = {
    "page": ("", "Seite"), "channel": ("channel", "Kanal"), "source": ("source", "Quelle"),
    "campaign": ("campaign", "Kampagne"), "entry": ("entry", "Einstieg"), "exit": ("exit", "Ausstieg"),
    "device": ("device", "Gerät"), "browser": ("browser", "Browser"), "system": ("system", "System"),
    "language": ("language", "Sprache"), "country": ("country", "Land"),
}
# Like Google Analytics: at least 10 seconds, a second page or an event.
ENGAGED = Q(seconds__gte=10) | Q(views__gte=2) | Q(events__gte=1)


class Period:
    def __init__(self, params):
        now = timezone.localtime()
        today = now.date()
        self.key = params.get("period", "30")
        first, last = _dates(params, today) if self.key == "custom" else (None, None)
        if not first:
            days = {key: days for key, _, days in PERIODS}
            if self.key not in days:
                self.key = "30"
            first, last = today - timedelta(days=days[self.key] - 1), today
        self.first, self.last = first, last
        self.days = (last - first).days + 1
        self.hourly = self.days == 1
        self.start = _midnight(first)
        self.end = min(now, _midnight(last + timedelta(days=1)))
        # Compare with the same stretch of time directly before, also when today is not over yet.
        self.before_first = first - timedelta(days=self.days)
        self.before_start = _midnight(self.before_first)
        self.before_end = self.before_start + (self.end - self.start)


def _midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def _dates(params, today):
    try:
        first, last = parse_date(params.get("from", "")), parse_date(params.get("to", ""))
    except ValueError:
        return None, None
    if not first or not last or first > last or first > today or first.year < 2000:
        return None, None
    last = min(last, today)
    return max(first, last - timedelta(days=730)), last


def active_filters(params):
    return {key: params[key][:300] for key in FILTERS if params.get(key)}


def visits_of(site, start, end, filters):
    visits = Visit.objects.filter(site=site, started_at__gte=start, started_at__lt=end)
    for key, value in filters.items():
        if key == "page":
            visits = visits.filter(pk__in=Hit.objects.filter(site=site, name="", path=value).values("visit"))
        else:
            visits = visits.filter(**{FILTERS[key][0]: value})
    return visits


def totals(visits):
    data = visits.aggregate(
        visitors=Count("visitor", distinct=True), visits=Count("pk"), pages=Sum("views"),
        engaged=Count("pk", filter=ENGAGED), average=Avg("seconds"),
    )
    count = data["visits"]
    return {
        "visitors": data["visitors"], "visits": count, "views": data["pages"] or 0,
        "bounce": round((count - data["engaged"]) * 100 / count) if count else None,
        "seconds": round(data["average"]) if count else None,
    }


def series(visits, period, first):
    """One entry per hour or day, also for those without visits."""
    trunc = TruncHour("started_at") if period.hourly else TruncDate("started_at")
    rows = {
        row["slot"]: {**row, "views": row["pages"]} for row in visits.annotate(slot=trunc).values("slot").annotate(
            visitors=Count("visitor", distinct=True), visits=Count("pk"), pages=Sum("views"),
        ).order_by()
    }
    if period.hourly:
        rows = {timezone.localtime(slot).hour: row for slot, row in rows.items()}
        slots = [(hour, f"{hour:02d}:00") for hour in range(24)]
    else:
        slots = [first + timedelta(days=number) for number in range(period.days)]
        slots = [(day, day.isoformat()) for day in slots]
    empty = {"visitors": 0, "visits": 0, "views": 0}
    return [
        {"label": label, **{key: rows.get(slot, empty)[key] for key in empty}} for slot, label in slots
    ]


def change(new, old):
    if new is None or not old:
        return None
    return round((new - old) * 100 / old)


def duration(seconds):
    return "–" if seconds is None else f"{seconds // 60}:{seconds % 60:02d} Min."


def top(visits, field, limit=8):
    rows = visits.exclude(**{field: ""}).values(field).annotate(n=Count("visitor", distinct=True))
    return _with_share([{"value": row[field], "n": row["n"]} for row in rows.order_by("-n", field)[:limit]])


def top_hits(visits, field, limit=8, **where):
    rows = Hit.objects.filter(visit__in=visits, **where).values(field).annotate(n=Count("pk"))
    return _with_share([{"value": row[field], "n": row["n"]} for row in rows.order_by("-n", field)[:limit]])


def _with_share(rows):
    highest = max((row["n"] for row in rows), default=1)
    for row in rows:
        row["share"] = round(row["n"] * 100 / highest)
    return rows


def panels(visits):
    """Cards with one or more tabs. key = URL parameter for filtering, "" = not clickable."""
    cards = [
        ("Woher Besucher kommen", "Besucher", [
            ("Kanäle", "channel", top(visits, "channel")), ("Quellen", "source", top(visits, "source")),
            ("Kampagnen", "campaign", top(visits, "campaign")),
        ]),
        ("Seiten", "Aufrufe", [
            ("Meistbesucht", "page", top_hits(visits, "path", name="")),
        ]),
        ("Einstieg und Ausstieg", "Besucher", [
            ("Erste Seite", "entry", top(visits, "entry")), ("Letzte Seite", "exit", top(visits, "exit")),
        ]),
        ("Technik", "Besucher", [
            ("Geräte", "device", top(visits, "device")), ("Browser", "browser", top(visits, "browser")),
            ("Systeme", "system", top(visits, "system")),
        ]),
        ("Publikum", "Besucher", [
            ("Sprachen", "language", top(visits, "language")), ("Länder", "country", top(visits, "country")),
        ]),
        ("Ereignisse", "Anzahl", [
            ("Alle", "", _events(visits)),
        ]),
    ]
    return [
        {"title": title, "unit": unit, "tabs": [{"label": a, "key": b, "rows": c} for a, b, c in tabs]}
        for title, unit, tabs in cards
    ]


def _events(visits):
    rows = Hit.objects.filter(visit__in=visits).exclude(name="").values("name").annotate(n=Count("pk"))
    return _with_share([{"value": row["name"], "n": row["n"]} for row in rows.order_by("-n", "name")[:8]])


def live(site):
    now = timezone.now()
    active = Visit.objects.filter(site=site, last_seen__gte=now - timedelta(minutes=5))
    return {
        "now": active.values("visitor").distinct().count(),
        "pages": [
            {"path": row["exit"], "n": row["n"]}
            for row in active.values("exit").annotate(n=Count("visitor", distinct=True)).order_by("-n", "exit")[:3]
        ],
        "any": site.hits.exists(),
    }
