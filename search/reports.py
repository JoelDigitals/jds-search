"""Traffic reports of the users in JDS Maps: jams, accidents, closures and the like.

Nobody has to sign in. A report holds only its kind, place and time; who sent it is known
for a short time in the cache, as a hash, so that nobody reports or votes over and over.
"""
import hashlib
import math
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone

from core.utils import client_ip

from .models import RoadReport

# How long a report stays without being confirmed again
LIFETIME = {
    "jam": timedelta(minutes=45),
    "accident": timedelta(hours=2),
    "closure": timedelta(days=1),
    "roadwork": timedelta(days=7),
    "hazard": timedelta(hours=2),
    "weather": timedelta(hours=3),
}
SAME_PLACE = 200  # metres: a second report of the same kind confirms the first one
REPORTS_PER_HOUR = 12


def _sender(request):
    return hashlib.sha256(f"{settings.SECRET_KEY}:road:{client_ip(request)}".encode()).hexdigest()[:24]


def number(value, low, high):
    """The number in the text, or None when it is missing or out of range."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if low <= value <= high else None


def _metres(lat1, lng1, lat2, lng2):
    x = math.radians(lng2 - lng1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371000 * math.hypot(x, math.radians(lat2 - lat1))


def _turned(a, b):
    return abs((a - b + 180) % 360 - 180)


def active():
    return RoadReport.objects.filter(expires_at__gt=timezone.now())


def as_dict(report):
    return {
        "id": report.pk, "kind": report.kind, "lat": report.latitude, "lng": report.longitude,
        "heading": report.heading, "at": report.seen_at.isoformat(), "confirmations": report.confirmations,
    }


def inside(south, west, north, east):
    rows = active().filter(latitude__range=(south, north), longitude__range=(west, east))
    return [as_dict(row) for row in rows.order_by("-seen_at")[:300]]


def too_many(request):
    key = f"road:rate:{_sender(request)}"
    cache.add(key, 0, 3600)
    try:
        return cache.incr(key) > REPORTS_PER_HOUR
    except ValueError:
        return False


def confirm(report):
    now = timezone.now()
    RoadReport.objects.filter(pk=report.pk).update(
        confirmations=F("confirmations") + 1, seen_at=now, expires_at=now + LIFETIME[report.kind])
    report.refresh_from_db()
    return report


def add(request, kind, lat, lng, heading=None):
    """Stores the report, or confirms the one that is already there."""
    around = SAME_PLACE / 111000
    wide = around / max(math.cos(math.radians(lat)), 0.01)
    for report in active().filter(
        kind=kind, latitude__range=(lat - around, lat + around), longitude__range=(lng - wide, lng + wide)
    ):
        same_way = heading is None or report.heading is None or _turned(heading, report.heading) < 90
        if same_way and _metres(lat, lng, report.latitude, report.longitude) <= SAME_PLACE:
            # Sending it twice does not make it more certain.
            return confirm(report) if _first_vote(request, report) else report
    now = timezone.now()
    report = RoadReport.objects.create(
        kind=kind, latitude=round(lat, 5), longitude=round(lng, 5), heading=heading,
        seen_at=now, expires_at=now + LIFETIME[kind])
    _first_vote(request, report)
    cache.set(f"road:own:{report.pk}:{_sender(request)}", 1, 86400)
    return report


def _first_vote(request, report):
    return cache.add(f"road:vote:{report.pk}:{_sender(request)}", 1, 3600)


def vote(request, report, there):
    """Still there or gone. A report ends when as many people deny it as have confirmed it, at least two.

    Whoever sent it can take it back alone, as long as nobody else has confirmed it.
    """
    if not there and report.confirmations <= 1 and cache.get(f"road:own:{report.pk}:{_sender(request)}"):
        report.expires_at = timezone.now()
        report.save(update_fields=["expires_at"])
        return report
    if not _first_vote(request, report):
        return report
    if there:
        return confirm(report)
    RoadReport.objects.filter(pk=report.pk).update(denials=F("denials") + 1)
    report.refresh_from_db()
    if report.denials >= max(report.confirmations, 2):
        report.expires_at = timezone.now()
        report.save(update_fields=["expires_at"])
    return report
