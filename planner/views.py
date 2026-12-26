import re
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from core.utils import MAX_ID, int_param
from .models import Calendar, Event

MONTHS = [
    "", "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]


def _moved(start, repeat, number):
    """Start of the given repetition as local wall time, or None (there is no 31 February)."""
    if repeat in ("daily", "weekly", "biweekly"):
        return start + timedelta(days=number * {"daily": 1, "weekly": 7, "biweekly": 14}[repeat])
    months = start.month - 1 + number * (12 if repeat == "yearly" else 1)
    try:
        return start.replace(year=start.year + months // 12, month=months % 12 + 1)
    except ValueError:
        return None


def _local(value):
    return timezone.localtime(value).replace(tzinfo=None)


def occurrences(event, first, last):
    """(start, end) as local wall time for every time the event touches the days from first to before last."""
    start, end = _local(event.start_time), _local(event.end_time)
    if not event.repeat:
        return [(start, end)] if start < last and end >= first else []
    length = end - start
    step = {"daily": 1, "weekly": 7, "biweekly": 14, "monthly": 31, "yearly": 366}[event.repeat]
    number = max(0, (first - length - start).days // step)
    found = []
    while len(found) < 750:
        moment = _moved(start, event.repeat, number)
        number += 1
        if moment is None:
            continue
        if moment >= last or (event.repeat_until and moment.date() > event.repeat_until):
            break
        if moment + length >= first:
            found.append((moment, moment + length))
    return found


def _as_json(event, start, end):
    return {
        "id": event.pk, "title": event.title, "description": event.description, "location": event.location,
        "start": start.strftime("%Y-%m-%dT%H:%M"), "end": end.strftime("%Y-%m-%dT%H:%M"),
        "first": _local(event.start_time).strftime("%Y-%m-%dT%H:%M"),
        "last": _local(event.end_time).strftime("%Y-%m-%dT%H:%M"),
        "all_day": event.all_day, "color": event.color, "calendar": event.calendar_id, "repeat": event.repeat,
        "until": event.repeat_until.isoformat() if event.repeat_until else "",
    }


def _events(user, first, last):
    zone = timezone.get_current_timezone()
    rows = Event.objects.filter(calendar__user=user, start_time__lt=last.replace(tzinfo=zone)).filter(
        Q(end_time__gte=first.replace(tzinfo=zone)) | ~Q(repeat=""))
    found = [_as_json(event, start, end) for event in rows for start, end in occurrences(event, first, last)]
    return sorted(found, key=lambda item: item["start"])


def _calendars(user):
    rows = list(Calendar.objects.filter(user=user).order_by("pk"))
    return rows or [Calendar.objects.create(user=user, name="Mein Kalender", color="#007aff")]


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
            calendars=[{"id": c.pk, "name": c.name, "color": c.color} for c in _calendars(request.user)],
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
        return JsonResponse({"events": [_as_json(e, _local(e.start_time), _local(e.end_time)) for e in rows]})
    try:
        first, last = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    except ValueError:
        first = last = None
    if not first or not last or not 0 < (last - first).days <= 400:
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
        if own.count() < 2:
            return JsonResponse({"error": "Dein letzter Kalender kann nicht gelöscht werden."}, status=400)
        calendar.delete()
        return JsonResponse({"ok": True})
    if not name:
        return JsonResponse({"error": "Bitte gib einen Namen ein."}, status=400)
    if not calendar and own.count() >= 30:
        return JsonResponse({"error": "Mehr als 30 Kalender sind nicht möglich."}, status=400)
    calendar = calendar or Calendar(user=request.user)
    calendar.name, calendar.color = name, color
    calendar.save()
    return JsonResponse({"ok": True, "id": calendar.pk, "name": name, "color": color})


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


def _event_form(request, event=None):
    if request.method == "POST":
        start, end = _parse(request.POST.get("start_time")), _parse(request.POST.get("end_time"))
        repeat = request.POST.get("repeat", "")
        try:
            until = parse_date(request.POST.get("repeat_until", ""))
        except ValueError:
            until = None
        data = {
            "title": request.POST.get("title", "").strip()[:300],
            "description": request.POST.get("description", "").strip(),
            "location": request.POST.get("location", "").strip()[:500],
            "all_day": request.POST.get("all_day") == "on",
            "color": _color(request.POST.get("color")),
            "repeat": repeat if repeat in dict(Event._meta.get_field("repeat").choices) else "",
            "repeat_until": until if repeat else None,
        }
        error = ""
        if not data["title"]:
            error = "Bitte gib einen Titel ein."
        elif not start or not end:
            error = "Bitte gib Start und Ende an."
        elif end < start:
            error = "Das Ende liegt vor dem Start."
        if not error:
            calendars = _calendars(request.user)
            chosen = int_param(request.POST.get("calendar"), 0, 1, MAX_ID)
            calendar = next((c for c in calendars if c.pk == chosen), None)
            if event is None:
                event = Event(calendar=calendar or calendars[0])
            elif calendar:
                event.calendar = calendar
            for key, value in {**data, "start_time": start, "end_time": end}.items():
                setattr(event, key, value)
            event.save()
            if _wants_json(request):
                return JsonResponse({"ok": True, "id": event.pk})
            messages.success(request, "Termin gespeichert.")
            local = timezone.localtime(start)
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
    return _event_form(request, get_object_or_404(Event, pk=pk, calendar__user=request.user))


@login_required
@require_POST
def event_delete(request, pk):
    get_object_or_404(Event, pk=pk, calendar__user=request.user).delete()
    if _wants_json(request):
        return JsonResponse({"ok": True})
    messages.success(request, "Termin gelöscht.")
    return redirect("planner_home")
