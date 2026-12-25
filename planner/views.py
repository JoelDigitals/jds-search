import calendar as cal_mod
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_POST

from core.utils import int_param
from .models import Calendar, Event

MONTHS = [
    "", "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]


def planner_home(request):
    now = timezone.localtime()
    year = int_param(request.GET.get("year"), now.year, 1970, 2200)
    month = int_param(request.GET.get("month"), now.month, 1, 12)
    zone = timezone.get_current_timezone()
    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
    first_day = datetime(year, month, 1, tzinfo=zone)
    last_day = datetime(next_year, next_month, 1, tzinfo=zone)

    events, upcoming = [], []
    if request.user.is_authenticated:
        own = Event.objects.filter(calendar__user=request.user)
        events = list(own.filter(start_time__lt=last_day, end_time__gte=first_day))
        upcoming = own.filter(end_time__gte=now)[:8]

    by_day = {}
    for event in events:
        start = max(timezone.localtime(event.start_time).date(), first_day.date())
        end = min(timezone.localtime(event.end_time).date(), last_day.date() - timedelta(days=1))
        while start <= end:
            by_day.setdefault(start, []).append(event)
            start += timedelta(days=1)

    weeks = []
    for week in cal_mod.monthcalendar(year, month):
        days = []
        for day in week:
            if day == 0:
                days.append(None)
                continue
            date = datetime(year, month, day).date()
            day_events = by_day.get(date, [])
            days.append({"day": day, "date": date, "events": day_events[:3], "more": max(len(day_events) - 3, 0)})
        weeks.append(days)

    return render(request, "planner/planner.html", {
        "weeks": weeks, "month_name": MONTHS[month], "year": year, "month": month,
        "prev_month": prev_month, "prev_year": prev_year, "next_month": next_month, "next_year": next_year,
        "today": now.date(), "upcoming": upcoming,
    })


def _parse(value):
    try:
        parsed = parse_datetime(value or "")
    except ValueError:
        return None
    if parsed and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _event_form(request, event=None):
    if request.method == "POST":
        start, end = _parse(request.POST.get("start_time")), _parse(request.POST.get("end_time"))
        color = request.POST.get("color", "#007aff")
        data = {
            "title": request.POST.get("title", "").strip()[:300],
            "description": request.POST.get("description", "").strip(),
            "location": request.POST.get("location", "").strip()[:500],
            "all_day": request.POST.get("all_day") == "on",
            "color": color if len(color) == 7 and color.startswith("#") else "#007aff",
        }
        error = ""
        if not data["title"]:
            error = "Bitte gib einen Titel ein."
        elif not start or not end:
            error = "Bitte gib Start und Ende an."
        elif end < start:
            error = "Das Ende liegt vor dem Start."
        if not error:
            if event is None:
                calendar = Calendar.objects.filter(user=request.user).first() or Calendar.objects.create(
                    user=request.user, name="Mein Kalender"
                )
                event = Event(calendar=calendar)
            for key, value in {**data, "start_time": start, "end_time": end}.items():
                setattr(event, key, value)
            event.save()
            messages.success(request, "Termin gespeichert.")
            local = timezone.localtime(start)
            return redirect(f"/planner/?year={local.year}&month={local.month}")
        form = {**data, "start": request.POST.get("start_time", ""), "end": request.POST.get("end_time", "")}
    else:
        error = ""
        if event:
            start, end = timezone.localtime(event.start_time), timezone.localtime(event.end_time)
            form = {key: getattr(event, key) for key in ("title", "description", "location", "all_day", "color")}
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
    return render(request, "planner/event_form.html", {"form": form, "event": event, "error": error})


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
    messages.success(request, "Termin gelöscht.")
    return redirect("planner_home")
