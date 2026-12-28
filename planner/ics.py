"""Calendar files (.ics, RFC 5545): the format Google, Apple and Outlook export and import."""
import re
from calendar import monthrange
from datetime import datetime, timedelta, timezone as utc_zone
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from .models import Event

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
MAX_EVENTS = 5000
BERLIN = """BEGIN:VTIMEZONE
TZID:Europe/Berlin
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
TZNAME:CEST
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
TZNAME:CET
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE""".split("\n")


def _local(value):
    return timezone.localtime(value).replace(tzinfo=None)


# --- writing ---

def _escape(text):
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"\r\n|\r|\n", r"\\n", text)


def _fold(line):
    """At most 75 bytes a line, without cutting a character in two."""
    parts, size = [""], 0
    for char in line:
        width = len(char.encode())
        if size + width > 74:
            parts.append(" ")
            size = 1
        parts[-1] += char
        size += width
    return "\r\n".join(parts)


def _rule(event, start):
    repeat, step = event.repeat, event.repeat_interval
    if repeat == "biweekly":
        repeat, step = "weekly", step * 2
    parts = ["FREQ=" + ("MONTHLY" if repeat in ("nthday", "lastday") else repeat.upper())]
    if step > 1:
        parts.append(f"INTERVAL={step}")
    if event.repeat_days:
        parts.append("BYDAY=" + ",".join(DAYS[int(day)] for day in event.repeat_days.split(",")))
    if repeat == "nthday":
        parts.append(f"BYDAY={(start.day - 1) // 7 + 1}{DAYS[start.weekday()]}")
    if repeat == "lastday":
        parts.append(f"BYDAY=-1{DAYS[start.weekday()]}")
    if event.repeat_until:
        if event.all_day:
            parts.append(f"UNTIL={event.repeat_until:%Y%m%d}")
        else:
            end = timezone.make_aware(datetime.combine(event.repeat_until, datetime.max.time()))
            parts.append(f"UNTIL={end.astimezone(utc_zone.utc):%Y%m%dT%H%M%SZ}")
    elif event.repeat_count:  # only one of the two is allowed
        parts.append(f"COUNT={event.repeat_count}")
    return ";".join(parts)


def write(calendar):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JDS//Kalender//DE", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:" + _escape(calendar.name), "X-WR-TIMEZONE:Europe/Berlin",
             "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H", *BERLIN]
    for event in calendar.events.all():
        start, end = _local(event.start_time), _local(event.end_time)
        lines += ["BEGIN:VEVENT", f"UID:{event.uid or f'jds-{event.pk}@jds-search.de'}",
                  f"DTSTAMP:{event.created_at.astimezone(utc_zone.utc):%Y%m%dT%H%M%SZ}"]
        if event.all_day:
            kind, form = ";VALUE=DATE", "%Y%m%d"
            end = datetime.combine(end.date(), datetime.min.time()) + timedelta(days=1)  # the end does not belong to it
        else:
            kind, form = ";TZID=Europe/Berlin", "%Y%m%dT%H%M%S"
        lines += [f"DTSTART{kind}:{start:{form}}", f"DTEND{kind}:{end:{form}}", "SUMMARY:" + _escape(event.title)]
        if event.repeat:
            lines.append("RRULE:" + _rule(event, start))
            for day in filter(None, event.skipped.split(",")):
                gone = datetime.combine(datetime.fromisoformat(day), start.time())
                lines.append(f"EXDATE{kind}:{gone:{form}}")
        if event.location:
            lines.append("LOCATION:" + _escape(event.location))
        if event.description:
            lines.append("DESCRIPTION:" + _escape(event.description))
        if event.reminder is not None:
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + _escape(event.title),
                      f"TRIGGER:-PT{event.reminder}M", "END:VALARM"]
        lines.append("END:VEVENT")
    return "\r\n".join(_fold(line) for line in [*lines, "END:VCALENDAR", ""])


# --- reading ---

def _unescape(text):
    return re.sub(r"\\(.)", lambda found: "\n" if found[1] in "nN" else found[1], text)


def name(text):
    """The name a calendar file gives itself."""
    found = re.search(r"^X-WR-CALNAME[^:\r\n]*:(.*)$", re.sub(r"\r?\n[ \t]", "", text[:20000]), re.M)
    return " ".join(_unescape(found[1]).split()) if found else ""


def _components(text):
    """Every VEVENT as {name: [(parameters, value), ...]}."""
    found, event, inner = [], None, ""
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        match = re.match(r'([A-Za-z0-9-]+)((?:;[^=;:]+=(?:"[^"]*"|[^;:"]*)+)*):(.*)$', line)
        if not match:
            continue
        name, value = match[1].upper(), match[3].strip()
        if name == "BEGIN":
            if value.upper() == "VEVENT":
                event, inner = {}, ""
            elif event is not None:
                inner = value.upper()
        elif name == "END":
            if value.upper() == "VEVENT" and event is not None:
                found.append(event)
                event = None
                if len(found) == MAX_EVENTS:
                    break
            inner = ""
        elif event is not None and inner in ("", "VALARM"):
            if inner:
                if name != "TRIGGER":
                    continue  # the alarm has a description of its own
            params = {key.upper(): val.strip('"') for key, val in re.findall(r';([^=;:]+)=("[^"]*"|[^;:]*)', match[2])}
            event.setdefault(name, []).append((params, value))
    return found


def _moment(params, value):
    """(local wall time, is it only a day)"""
    if re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value, "%Y%m%d"), True
    moment = datetime.strptime(value.rstrip("Zz")[:15], "%Y%m%dT%H%M%S")
    zone = utc_zone.utc if value[-1:] in "Zz" else None
    if not zone and params.get("TZID"):
        try:
            zone = ZoneInfo(params["TZID"])
        except (KeyError, ValueError, OSError):
            pass  # Outlook writes names of its own: taken as our time
    return (_local(moment.replace(tzinfo=zone)) if zone else moment), False


def _duration(value):
    match = re.fullmatch(r"([+-]?)P(?:(\d{1,5})W)?(?:(\d{1,5})D)?(?:T(?:(\d{1,6})H)?(?:(\d{1,6})M)?(?:(\d{1,8})S)?)?", value)
    if not match:
        return None
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups()[1:])
    length = timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)
    return -length if match[1] == "-" else length


def _read_rule(value, start):
    """The fields for a repetition, or None if the calendar cannot show this rule."""
    rule = dict(part.upper().split("=", 1) for part in value.split(";") if "=" in part)
    freq, days = rule.get("FREQ", "").lower(), [day for day in rule.get("BYDAY", "").split(",") if day]
    known = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "WKST", "BYMONTHDAY", "BYMONTH"}
    if set(rule) - known or freq not in ("daily", "weekly", "monthly", "yearly"):
        return None
    if rule.get("BYMONTHDAY", str(start.day)) != str(start.day) or rule.get("BYMONTH", str(start.month)) != str(start.month):
        return None
    if ("BYMONTH" in rule and freq != "yearly") or ("BYMONTHDAY" in rule and (freq not in ("monthly", "yearly") or days)):
        return None
    step = int(rule.get("INTERVAL", 1))
    data = {"repeat": freq, "repeat_interval": step}
    if days:
        if freq == "daily" and step == 1:
            data["repeat"] = freq = "weekly"
        if freq == "weekly" and set(days) <= set(DAYS):
            data["repeat_days"] = ",".join(sorted(str(DAYS.index(day)) for day in set(days)))
            if str(start.weekday()) not in data["repeat_days"]:
                return None
        elif freq == "monthly" and days == [f"{(start.day - 1) // 7 + 1}{DAYS[start.weekday()]}"]:
            data["repeat"] = "nthday"
        elif freq == "monthly" and days == ["-1" + DAYS[start.weekday()]] and start.day > monthrange(start.year, start.month)[1] - 7:
            data["repeat"] = "lastday"
        else:
            return None
    if "COUNT" in rule:
        data["repeat_count"] = int(rule["COUNT"])
    if "UNTIL" in rule:
        until, only_day = _moment({}, rule["UNTIL"])
        # An end before the time of day of the event leaves that day out.
        data["repeat_until"] = until.date() - timedelta(days=0 if only_day or until.time() >= start.time() else 1)
    if not 1 <= step <= 99 or not 1 <= data.get("repeat_count", 1) <= 999:
        return None
    return data


def _read_event(item):
    """(fields, start, end, could the repetition be kept) of a VEVENT. ValueError: not usable."""
    start, all_day = _moment(*item["DTSTART"][0])
    if "DTEND" in item:
        end = _moment(*item["DTEND"][0])[0]
    else:
        length = _duration(item["DURATION"][0][1]) if "DURATION" in item else None
        end = start + (length if length is not None else timedelta(days=1 if all_day else 0))
    if all_day:
        end = max(end, start + timedelta(days=1)) - timedelta(minutes=1)
    if not 1900 < start.year <= end.year < 2300 or end < start:
        raise ValueError

    def text(name):
        return _unescape(item[name][0][1]).replace("\x00", "").strip() if name in item else ""

    data = {
        "title": text("SUMMARY")[:300] or "Ohne Titel", "description": text("DESCRIPTION")[:20000],
        "location": text("LOCATION")[:500], "all_day": all_day,
        "repeat": "", "repeat_interval": 1, "repeat_days": "", "repeat_count": None, "repeat_until": None,
        "skipped": "", "reminder": None,
    }
    for _params, value in item.get("TRIGGER", []):
        before = _duration(value)
        if before is not None and timedelta(0) <= -before <= timedelta(minutes=40320):
            data["reminder"] = int(-before.total_seconds() // 60)
            break
    kept = True
    if "RRULE" in item:
        try:
            rule = _read_rule(item["RRULE"][0][1], start)
        except ValueError:
            rule = None
        kept = rule is not None
        data.update(rule or {})
        data["skipped"] = ",".join(sorted({
            _moment(params, day)[0].date().isoformat() for params, days in item.get("EXDATE", []) for day in days.split(",")}))
    return data, start, end, kept


@transaction.atomic
def read(calendar, text, replace=False):
    """Put the events of the file into the calendar: (new, changed, series kept as a single event).

    An event that was imported before is changed, not added again. With replace, events missing in the file go.
    """
    events, moved, simplified = {}, {}, 0
    for number, item in enumerate(_components(text)):
        try:
            uid = item["UID"][0][1][:200] if "UID" in item else ""
            cancelled = item.get("STATUS", [({}, "")])[0][1].upper() == "CANCELLED"
            if "RECURRENCE-ID" in item:  # one event of a series that was changed on its own
                day = _moment(*item["RECURRENCE-ID"][0])[0].date().isoformat()
                moved.setdefault(uid, set()).add(day)
                uid += "#" + day
            if cancelled:
                continue
            data, start, end, kept = _read_event(item)
        except (KeyError, ValueError, OverflowError, IndexError):
            continue
        simplified += not kept
        events[uid or f"?{number}"] = {
            **data, "uid": uid, "start_time": timezone.make_aware(start), "end_time": timezone.make_aware(end)}
    for uid, days in moved.items():
        if uid in events and events[uid]["repeat"]:
            events[uid]["skipped"] = ",".join(sorted(days | set(filter(None, events[uid]["skipped"].split(",")))))
    old = {event.uid: event for event in calendar.events.exclude(uid="")}
    # A file from this calendar, read again: its events have no uid of their own yet.
    own = {f"jds-{event.pk}@jds-search.de": event for event in calendar.events.filter(uid="")}
    new, changed = [], []
    for uid, data in events.items():
        event = old.get(uid) or own.get(uid)
        if not event:
            new.append(Event(calendar=calendar, color=calendar.color, **data))
        elif any(getattr(event, key) != value for key, value in data.items()):
            changed.append(event)
            for key, value in data.items():
                setattr(event, key, value)
    if replace:
        kept = {event.pk for uid, event in old.items() if uid in events}
        gone = [pk for pk in calendar.events.values_list("pk", flat=True) if pk not in kept]
        for at in range(0, len(gone), 500):
            Event.objects.filter(pk__in=gone[at:at + 500]).delete()
    Event.objects.bulk_create(new, batch_size=500)
    if changed:
        Event.objects.bulk_update(changed, list(next(iter(events.values()))), batch_size=200)
    return len(new), len(changed), simplified
