import re
import secrets
from calendar import monthrange
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from core.middleware import short_path
from core.utils import MAX_ID, int_param
from insights.fetch import FetchError, fetch
from . import ics
from .models import Calendar, Event

SYNC_EVERY = timedelta(minutes=30)
MONTHS = [
    "", "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]


def _local(value):
    return timezone.localtime(value).replace(tzinfo=None)


def _aware(value):
    return timezone.make_aware(value)


def _days(event):
    return sorted(int(day) for day in event.repeat_days.split(",") if day)


def _in_month(start, year, month, repeat):
    """Start of a monthly or yearly repetition, or None (there is no 31 February and not always a fifth Monday)."""
    last = monthrange(year, month)[1]
    day = start.day
    if repeat in ("nthday", "lastday"):
        day = 1 + (start.weekday() - datetime(year, month, 1).weekday()) % 7 + (start.day - 1) // 7 * 7
        if repeat == "lastday":
            day = last - (datetime(year, month, last).weekday() - start.weekday()) % 7
    return start.replace(year=year, month=month, day=day) if day <= last else None


def starts(event, first, last):
    """Every start before last in order, as local wall time. Those long before first may be left out."""
    start, repeat, left = _local(event.start_time), event.repeat, event.repeat_count
    if not repeat:
        if start < last:
            yield start
        return
    step = max(1, event.repeat_interval) * (2 if repeat == "biweekly" else 1)
    days = {"daily": 1, "weekly": 7, "biweekly": 7, "yearly": 366}.get(repeat, 31) * step
    # A series with a number of repetitions has to be counted from its start.
    number = 0 if left else max(0, (first - start).days // days - 1)
    while True:
        if repeat == "daily":
            found = [start + timedelta(days=number * days)]
        elif days % 7 == 0 and repeat in ("weekly", "biweekly"):
            monday = start + timedelta(days=number * days - start.weekday())
            found = [monday + timedelta(days=day) for day in _days(event) or [start.weekday()]]
        else:
            months = start.month - 1 + number * step * (12 if repeat == "yearly" else 1)
            year, month = start.year + months // 12, months % 12 + 1
            if (year, month) > (last.year, last.month):
                return
            found = [_in_month(start, year, month, repeat)]
        number += 1
        for moment in found:
            if moment is None or moment < start:
                continue
            if moment >= last or (event.repeat_until and moment.date() > event.repeat_until):
                return
            yield moment
            if left:
                left -= 1
                if not left:
                    return


def occurrences(event, first, last):
    """(start, end) as local wall time for every time the event touches the days from first to before last."""
    length = _local(event.end_time) - _local(event.start_time)
    skipped = set(event.skipped.split(","))
    found = []
    for moment in starts(event, first - length, last):
        if moment + length >= first and moment.date().isoformat() not in skipped:
            found.append((moment, moment + length))
            if len(found) == 750:
                break
    return found


def _as_json(event, start, end):
    return {
        "id": event.pk, "title": event.title, "description": event.description, "location": event.location,
        "start": start.strftime("%Y-%m-%dT%H:%M"), "end": end.strftime("%Y-%m-%dT%H:%M"),
        "all_day": event.all_day, "color": event.color, "calendar": event.calendar_id,
        "repeat": "weekly" if event.repeat == "biweekly" else event.repeat,
        "interval": event.repeat_interval * (2 if event.repeat == "biweekly" else 1),
        "days": _days(event), "count": event.repeat_count,
        "until": event.repeat_until.isoformat() if event.repeat_until else "", "reminder": event.reminder,
    }


def _events(user, first, last):
    zone = timezone.get_current_timezone()
    rows = Event.objects.filter(calendar__user=user, start_time__lt=last.replace(tzinfo=zone)).filter(
        Q(end_time__gte=first.replace(tzinfo=zone)) | ~Q(repeat=""))
    found = [_as_json(event, start, end) for event in rows for start, end in occurrences(event, first, last)]
    return sorted(found, key=lambda item: item["start"])


def _calendars(user):
    """The user's own calendars, without those from elsewhere: they are read only."""
    rows = list(Calendar.objects.filter(user=user, url="").order_by("pk"))
    return rows or [Calendar.objects.create(user=user, name="Mein Kalender", color="#007aff")]


def _feed_address(request, calendar):
    if not calendar.feed_token:
        return ""
    path = reverse("calendar_feed", args=[calendar.feed_token])
    return request.build_absolute_uri(short_path(path, "/planner/") if getattr(request, "jds_sub_only", False) else path)


def _calendar_json(request, calendar):
    due = calendar.url and (not calendar.synced_at or calendar.synced_at < timezone.now() - SYNC_EVERY)
    return {
        "id": calendar.pk, "name": calendar.name, "color": calendar.color, "url": calendar.url, "due": bool(due),
        "synced": _local(calendar.synced_at).strftime("%Y-%m-%dT%H:%M") if calendar.synced_at else "",
        "problem": calendar.sync_error, "feed": _feed_address(request, calendar),
    }


@ensure_csrf_cookie
def planner_home(request):
    today = timezone.localdate()
    year = int_param(request.GET.get("year"), today.year, 1970, 2200)
    month = int_param(request.GET.get("month"), today.month, 1, 12)
    day = today if (year, month) == (today.year, today.month) else datetime(year, month, 1).date()
    data = {"day": day.isoformat(), "today": today.isoformat(), "events": [], "calendars": [],
            "loggedIn": request.user.is_authenticated}
    if request.user.is_authenticated:
        first = datetime(year, month, 1) - timedelta(days=7)
        data.update(
            events=_events(request.user, first, first + timedelta(days=49)),
            calendars=[_calendar_json(request, c) for c in [
                *_calendars(request.user), *Calendar.objects.filter(user=request.user).exclude(url="").order_by("pk")]],
            loaded=[first.date().isoformat(), (first + timedelta(days=49)).date().isoformat()],
        )
    return render(request, "planner/planner.html", {"data": data, "month_name": MONTHS[month], "year": year})


@login_required
def event_list(request):
    """JSON for the calendar app: ?from=&to= (days) or ?q= (search)."""
    query = request.GET.get("q", "").strip()
    if query:
        rows = Event.objects.filter(calendar__user=request.user).filter(
            Q(title__icontains=query) | Q(description__icontains=query) | Q(location__icontains=query)
        ).order_by("-start_time")[:50]
        # Of a series the next event, or its first one when it is over.
        today = datetime.combine(timezone.localdate(), datetime.min.time())
        found = []
        for event in rows:
            start = _local(event.start_time)
            times = (event.repeat and occurrences(event, today, today + timedelta(days=400))
                     or occurrences(event, start, start + timedelta(days=400)))
            found += [_as_json(event, *moment) for moment in times[:1]]
        return JsonResponse({"events": sorted(found, key=lambda item: item["start"], reverse=True)})
    try:
        first, last = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    except ValueError:
        first = last = None
    if not first or not last or not 0 < (last - first).days <= 400 or not 1900 < first.year < 2300:
        return JsonResponse({"error": "Ungültiger Zeitraum."}, status=400)
    midnight = datetime.min.time()
    return JsonResponse({
        "events": _events(request.user, datetime.combine(first, midnight), datetime.combine(last, midnight))})


@login_required
@require_POST
def calendar_action(request):
    name = " ".join(request.POST.get("name", "").split())[:200]
    color = _color(request.POST.get("color"))
    own = Calendar.objects.filter(user=request.user)
    pk = int_param(request.POST.get("id"), 0, 1, MAX_ID)
    calendar = get_object_or_404(own, pk=pk) if pk else None
    if request.POST.get("action") == "delete" and calendar:
        if not calendar.url and own.filter(url="").count() < 2:
            return JsonResponse({"error": "Dein letzter Kalender kann nicht gelöscht werden."}, status=400)
        calendar.delete()
        return JsonResponse({"ok": True})
    address = request.POST.get("url", "").strip()
    if address and not calendar:
        return _subscribe(request, address, name, color)
    if not name:
        return JsonResponse({"error": "Bitte gib einen Namen ein."}, status=400)
    if not calendar and own.count() >= 30:
        return JsonResponse({"error": "Mehr als 30 Kalender sind nicht möglich."}, status=400)
    if calendar:
        calendar.events.filter(color=calendar.color).update(color=color)  # events without a colour of their own
    calendar = calendar or Calendar(user=request.user)
    calendar.name, calendar.color = name, color
    calendar.save()
    return JsonResponse({"ok": True, **_calendar_json(request, calendar)})


def _sync(calendar):
    """Copy the events from the address of the calendar. What was there stays if that fails."""
    calendar.synced_at, calendar.sync_error = timezone.now(), ""
    try:
        page = fetch(calendar.url, agent="Mozilla/5.0 (compatible; CalendarSync/1.0)")
        text = page.text.lstrip("\ufeff")
        if page.status in (401, 403, 404, 410):
            raise FetchError("Unter diesem Link gibt es keinen Kalender (mehr), oder er ist nicht freigegeben.")
        if page.status != 200:
            raise FetchError(f"Der andere Anbieter antwortet mit Fehler {page.status}.")
        if "BEGIN:VCALENDAR" not in text[:2000].upper():
            raise FetchError("Unter diesem Link liegt keine Kalenderdatei. Du brauchst den Link im iCal-Format.")
        if "END:VCALENDAR" not in text[-2000:].upper():
            raise FetchError("Der Kalender ist zu groß (mehr als 2 MB) oder wurde nicht vollständig übertragen.")
        if not calendar.pk:
            calendar.name = calendar.name or ics.name(text)[:200] or "Externer Kalender"
            calendar.save()
        ics.read(calendar, text, replace=True)
    except FetchError as problem:
        calendar.sync_error = str(problem)[:300]
    if calendar.pk:
        calendar.save(update_fields=["synced_at", "sync_error"])
    return calendar.sync_error


def _subscribe(request, address, name, color):
    address = re.sub(r"^webcals?://", "https://", address, flags=re.I)
    if not re.match(r"https?://", address, re.I) or len(address) > 1000:
        return JsonResponse({"error": "Bitte gib den Link mit https:// oder webcal:// ein."}, status=400)
    rows = Calendar.objects.filter(user=request.user)
    if rows.filter(url=address).exists():
        return JsonResponse({"error": "Diesen Kalender hast du schon eingebunden."}, status=400)
    if rows.count() >= 30:
        return JsonResponse({"error": "Mehr als 30 Kalender sind nicht möglich."}, status=400)
    calendar = Calendar(user=request.user, name=name, color=color, url=address)
    problem = _sync(calendar)
    if problem:
        return JsonResponse({"error": problem}, status=400)
    return JsonResponse({"ok": True, **_calendar_json(request, calendar)})


@login_required
@require_POST
def calendar_sync(request):
    """Bring a calendar from elsewhere up to date. The calendar page asks for it when half an hour has passed."""
    calendar = get_object_or_404(Calendar.objects.exclude(url=""), user=request.user,
                                 pk=int_param(request.POST.get("id"), 0, 1, MAX_ID))
    if not calendar.synced_at or calendar.synced_at < timezone.now() - timedelta(seconds=20):
        _sync(calendar)
    return JsonResponse({"ok": True, **_calendar_json(request, calendar)})


@login_required
@require_POST
def calendar_feed_link(request):
    """Create a new secret link to the calendar, or take it back. An older link stops working in both cases."""
    calendar = get_object_or_404(Calendar, user=request.user, url="", pk=int_param(request.POST.get("id"), 0, 1, MAX_ID))
    calendar.feed_token = None if request.POST.get("action") == "off" else secrets.token_urlsafe(32)
    calendar.save(update_fields=["feed_token"])
    return JsonResponse({"ok": True, **_calendar_json(request, calendar)})


def calendar_feed(request, token):
    """The calendar for other calendar apps, which cannot sign in: the secret in the address is the key."""
    calendar = Calendar.objects.filter(feed_token=token).first()
    if not calendar:
        raise Http404
    response = HttpResponse(ics.write(calendar), content_type="text/calendar; charset=utf-8")
    response["Cache-Control"] = "private, max-age=300"
    response["X-Robots-Tag"] = "noindex"
    return response


def _color(value, default="#007aff"):
    return value if re.fullmatch(r"#[0-9a-fA-F]{6}", value or "") else default


def _parse(value):
    try:
        parsed = parse_datetime(value or "")
    except ValueError:
        return None
    if parsed and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _wants_json(request):
    return request.headers.get("Accept") == "application/json"


def _posted(request, event):
    """The fields of an event from the form. The simple form page has fewer fields: the rest stays as it is."""
    post = request.POST
    old = event or Event()
    repeat = post.get("repeat", "")
    if repeat not in dict(Event._meta.get_field("repeat").choices):
        repeat = ""
    data = {
        "title": post.get("title", "").strip()[:300],
        "description": post.get("description", "").strip(),
        "location": post.get("location", "").strip()[:500],
        "all_day": post.get("all_day") == "on",
        "color": _color(post.get("color")),
        "repeat": repeat, "repeat_until": None, "repeat_interval": 1, "repeat_days": "", "repeat_count": None,
        "reminder": int_param(post["reminder"], None, 0, 40320) if "reminder" in post else old.reminder,
    }
    if repeat:
        try:
            data["repeat_until"] = parse_date(post.get("repeat_until", ""))
        except ValueError:
            pass
        same = old.repeat == repeat
        data["repeat_interval"] = int_param(
            post.get("repeat_interval"), old.repeat_interval if same else 1, 1, 99)
        data["repeat_count"] = int_param(post["repeat_count"], None, 1, 999) if "repeat_count" in post else (
            old.repeat_count if same else None)
        if repeat in ("weekly", "biweekly"):
            days = {day for day in post["repeat_days"].split(",") if day in list("0123456")} if "repeat_days" in post \
                else (old.repeat_days.split(",") if same and old.repeat_days else ())
            data["repeat_days"] = ",".join(sorted(days))
    return data


def _put(event, data, start, end):
    """Save the event with start and end as local wall time."""
    for key, value in data.items():
        setattr(event, key, value)
    if event.repeat_days and start.weekday() not in _days(event):
        # A series starts on the first of its days.
        wait = min((day - start.weekday()) % 7 for day in _days(event))
        start, end = start + timedelta(days=wait), end + timedelta(days=wait)
    event.start_time, event.end_time = _aware(start), _aware(end)
    event.save()
    return event


def _occurrence(event, value):
    """The posted start of one event of a series, or None if the series has no such event."""
    moment = _parse(value)
    if not moment or not event.repeat:
        return None
    moment = _local(moment)
    day = datetime.combine(moment.date(), datetime.min.time())
    return moment if any(start == moment for start, _end in occurrences(event, day, day + timedelta(days=1))) else None


def _skip(event, moment):
    event.skipped = ",".join(filter(None, [event.skipped, moment.date().isoformat()]))
    if event.repeat_until or event.repeat_count:
        gone, far = set(event.skipped.split(",")), datetime(2300, 1, 1)
        if all(start.date().isoformat() in gone for start in starts(event, _local(event.start_time), far)):
            event.delete()  # nothing left of the series
            return
    event.save()


def _cut(event, moment):
    """End the series before the given event."""
    event.repeat_until = moment.date() - timedelta(days=1)
    event.save()


def _shifted(days, by):
    return ",".join(str(day) for day in sorted((day + by) % 7 for day in days))


@transaction.atomic
def _save_series(event, data, calendar, moment, start, end, scope):
    """Change one event of a series, it and the following ones, or all of them."""
    if scope == "one":
        single = {**data, "repeat": "", "repeat_until": None, "repeat_interval": 1, "repeat_days": "", "repeat_count": None}
        _skip(event, moment)
        return _put(Event(calendar=calendar), single, start, end)
    by = (start.date() - moment.date()).days
    if by and data["repeat_days"] and data["repeat_days"] == event.repeat_days:
        data["repeat_days"] = _shifted(_days(event), by)
    skipped = [day for day in event.skipped.split(",") if day]
    first = _local(event.start_time)
    if scope == "following" and moment > first:
        before = sum(1 for _ in starts(event, first, moment)) if event.repeat_count else 0
        if before and data["repeat_count"] == event.repeat_count:
            data["repeat_count"] -= before
        skipped = [day for day in skipped if day > moment.date().isoformat()]
        _cut(event, moment)
        event = Event()
    else:
        length = end - start
        start = first + (start - moment)
        end = start + length
    event.calendar = calendar
    data["skipped"] = ",".join((parse_date(day) + timedelta(days=by)).isoformat() for day in skipped)
    return _put(event, data, start, end)


def _event_form(request, event=None):
    if request.method == "POST":
        start, end = _parse(request.POST.get("start_time")), _parse(request.POST.get("end_time"))
        data = _posted(request, event)
        moment = None
        error = ""
        if not data["title"]:
            error = "Bitte gib einen Titel ein."
        elif not start or not end:
            error = "Bitte gib Start und Ende an."
        elif end < start:
            error = "Das Ende liegt vor dem Start."
        elif not 1900 < start.year <= end.year < 2300:
            error = "Bitte gib ein Jahr zwischen 1901 und 2299 an."
        elif event and request.POST.get("occurrence"):
            moment = _occurrence(event, request.POST["occurrence"])
            if not moment:
                error = "Diesen Termin der Serie gibt es nicht mehr. Bitte lade die Seite neu."
        if not error:
            calendars = _calendars(request.user)
            chosen = int_param(request.POST.get("calendar"), 0, 1, MAX_ID)
            calendar = next((c for c in calendars if c.pk == chosen), event.calendar if event else calendars[0])
            local, until = _local(start), _local(end)
            if moment:
                event = _save_series(event, data, calendar, moment, local, until, request.POST.get("scope"))
            else:
                event = event or Event()
                event.calendar = calendar
                _put(event, data, local, until)
            if _wants_json(request):
                return JsonResponse({"ok": True, "id": event.pk})
            messages.success(request, "Termin gespeichert.")
            return redirect(f"/planner/?year={local.year}&month={local.month}")
        if _wants_json(request):
            return JsonResponse({"error": error}, status=400)
        form = {**data, "start": request.POST.get("start_time", ""), "end": request.POST.get("end_time", "")}
    else:
        error = ""
        if event:
            start, end = timezone.localtime(event.start_time), timezone.localtime(event.end_time)
            form = {key: getattr(event, key) for key in (
                "title", "description", "location", "all_day", "color", "repeat", "repeat_until")}
        else:
            start = (timezone.localtime() + timedelta(hours=1)).replace(minute=0)
            try:
                day = parse_date(request.GET.get("date", ""))
            except ValueError:
                day = None
            if day:
                start = start.replace(year=day.year, month=day.month, day=day.day, hour=9)
            end = start + timedelta(hours=1)
            form = {"color": "#007aff"}
        form.update(start=start.strftime("%Y-%m-%dT%H:%M"), end=end.strftime("%Y-%m-%dT%H:%M"))
    return render(request, "planner/event_form.html", {
        "form": form, "event": event, "error": error, "repeats": Event._meta.get_field("repeat").choices,
    })


@login_required
def event_create(request):
    return _event_form(request)


@login_required
def event_edit(request, pk):
    return _event_form(request, get_object_or_404(Event, pk=pk, calendar__user=request.user, calendar__url=""))


@login_required
@require_POST
def event_delete(request, pk):
    event = get_object_or_404(Event, pk=pk, calendar__user=request.user, calendar__url="")
    scope = request.POST.get("scope")
    if scope in ("one", "following"):
        moment = _occurrence(event, request.POST.get("occurrence"))
        if not moment:
            return JsonResponse(
                {"error": "Diesen Termin der Serie gibt es nicht mehr. Bitte lade die Seite neu."}, status=400)
        if scope == "one":
            _skip(event, moment)
        elif moment > _local(event.start_time):
            _cut(event, moment)
        else:
            event.delete()
    else:
        event.delete()
    if _wants_json(request):
        return JsonResponse({"ok": True})
    messages.success(request, "Termin gelöscht.")
    return redirect("planner_home")


@login_required
def calendar_export(request, pk):
    """The calendar as an .ics file, for Google, Apple, Outlook and others."""
    calendar = get_object_or_404(Calendar, pk=pk, user=request.user)
    response = HttpResponse(ics.write(calendar), content_type="text/calendar; charset=utf-8")
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", calendar.name).strip("-") or "kalender"
    response["Content-Disposition"] = f'attachment; filename="{name}.ics"'
    return response


@login_required
@require_POST
def calendar_import(request):
    calendar = get_object_or_404(
        Calendar, pk=int_param(request.POST.get("calendar"), 0, 1, MAX_ID), user=request.user, url="")
    file = request.FILES.get("file")
    if not file:
        return JsonResponse({"error": "Bitte wähle eine Datei aus."}, status=400)
    if file.size > 3 * 1024 * 1024:
        return JsonResponse({"error": "Die Datei ist größer als 3 MB."}, status=400)
    text = file.read().decode("utf-8-sig", "replace")
    if "BEGIN:VCALENDAR" not in text.upper():
        return JsonResponse({"error": "Das ist keine Kalenderdatei (.ics). Eine ZIP-Datei musst du vorher entpacken."},
                            status=400)
    new, changed, simplified = ics.read(calendar, text)
    return JsonResponse({"ok": True, "new": new, "changed": changed, "simplified": simplified})
