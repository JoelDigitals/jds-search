"""REST API of calendar, mail, notes and marketplace. What each call expects is described in docs.py."""
import json
import re
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from core.utils import MAX_ID, decimal_param, int_param
from .decorators import api_auth, json_response

PAGE = 50
REPEATS = ("", "daily", "weekly", "biweekly", "monthly", "yearly")


class Problem(Exception):
    """Ends a call with an explanation for the caller."""

    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


def endpoint(**methods):
    """One address: endpoint(GET=(function, right), ...). Without a right the call is open to everyone."""
    free = [method for method, (_function, right) in methods.items() if not right]

    def view(request, **kwargs):
        handler, right = methods.get("GET" if request.method == "HEAD" else request.method, (None, None))
        if not handler:
            response = json_response({"error": f"Möglich sind hier: {', '.join(methods)}"}, 405)
            response["Allow"] = ", ".join(methods)
            return response
        if right and not request.api_key.allows(right):
            return json_response({
                "error": f"Diesem Schlüssel fehlt das Recht {right}. Ändern kannst du es in der Konsole.", "right": right,
            }, 403)
        try:
            answer = handler(request, **kwargs)
        except Problem as problem:
            return json_response({"error": str(problem)}, problem.status)
        return json_response(*answer) if isinstance(answer, tuple) else json_response(answer)

    view.rights = {method: right for method, (_function, right) in methods.items()}
    return api_auth(require_key=lambda request: request.method.replace("HEAD", "GET") not in free)(view)


# --- reading what was sent ---

def body(request):
    if request.method == "POST" and request.content_type != "application/json" and request.POST:
        return request.POST.dict()
    try:
        data = json.loads(request.body)
    except ValueError:  # also text that is not UTF-8
        data = None
    if not isinstance(data, dict):
        raise Problem("Sende die Angaben als JSON-Objekt, zum Beispiel {\"title\": \"Test\"}")
    return data


def text(data, name, limit=100_000):
    value = data[name]
    if value is None:
        return ""
    if not isinstance(value, str) or "\x00" in value:
        raise Problem(f"'{name}' muss Text sein")
    if len(value) > limit:
        raise Problem(f"'{name}' darf höchstens {limit} Zeichen haben")
    return value.strip()


def flag(data, name):
    value = {"true": True, "false": False}.get(data[name], data[name]) if isinstance(data[name], str) else data[name]
    if not isinstance(value, bool):
        raise Problem(f"'{name}' muss true oder false sein")
    return value


def color(data):
    value = text(data, "color")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise Problem("'color' muss eine Farbe wie #1f63d6 sein")
    return value


def known(data, *names):
    """Catches typing errors: a misspelled field would otherwise be ignored without a word."""
    wrong = [str(name) for name in data if name not in names]
    if wrong:
        raise Problem(f"Unbekannte Angabe: {', '.join(wrong)[:200]}. Möglich sind: {', '.join(names)}")
    if not data:
        raise Problem(f"Es fehlt eine Angabe. Möglich sind: {', '.join(names)}")


def paged(request, rows):
    """(entries of the page, {"count", "page", "total"})"""
    page, total = int_param(request.GET.get("page"), 1, 1, 10000), rows.count()
    found = list(rows[(page - 1) * PAGE:page * PAGE])
    return found, {"count": len(found), "page": page, "total": total}


def one(rows, pk, name):
    found = rows.filter(pk=pk).first() if pk <= MAX_ID else None
    if not found:
        raise Problem(f"{name} {pk} gibt es nicht oder gehört dir nicht", 404)
    return found


# --- calendar ---

def _event(event, start=None, end=None):
    return {
        "id": event.pk, "title": event.title, "description": event.description, "location": event.location,
        "start_time": timezone.localtime(start or event.start_time).isoformat(),
        "end_time": timezone.localtime(end or event.end_time).isoformat(),
        "all_day": event.all_day, "color": event.color, "calendar": event.calendar_id,
        "repeat": event.repeat, "repeat_until": event.repeat_until,
    }


def _day(value, name):
    try:
        day = parse_date(value) if isinstance(value, str) else None
    except ValueError:
        day = None
    if not day or not 1900 < day.year < 2300:
        raise Problem(f"'{name}' muss ein Tag wie 2027-01-31 sein")
    return day


def _moment(data, name):
    value = data[name]
    try:
        moment = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        moment = None
    if not moment or not 1900 < moment.year < 2300:
        raise Problem(f"'{name}' muss ein Zeitpunkt wie 2027-01-31T14:00 sein")
    return timezone.make_aware(moment) if timezone.is_naive(moment) else moment


def events_list(request):
    from planner.models import Event
    from planner.views import occurrences

    rows = Event.objects.filter(calendar__user=request.api_key.user).order_by("start_time", "pk")
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(Q(title__icontains=query) | Q(description__icontains=query) | Q(location__icontains=query))
    if "from" not in request.GET and "to" not in request.GET:
        found, info = paged(request, rows)
        return {**info, "events": [_event(event) for event in found]}

    first = _day(request.GET["from"], "from") if "from" in request.GET else timezone.localdate()
    last = _day(request.GET["to"], "to") if "to" in request.GET else first + timedelta(days=30)
    if not 0 < (last - first).days <= 400:
        raise Problem("'to' muss nach 'from' liegen, höchstens 400 Tage später")
    first, last = datetime.combine(first, time.min), datetime.combine(last, time.min)
    rows = rows.filter(start_time__lt=timezone.make_aware(last)).filter(
        Q(end_time__gte=timezone.make_aware(first)) | ~Q(repeat=""))
    found = sorted(((start, end, event) for event in rows for start, end in occurrences(event, first, last)),
                   key=lambda item: (item[0], item[2].pk))
    return {"count": len(found), "events": [
        _event(event, timezone.make_aware(start), timezone.make_aware(end)) for start, end, event in found]}


EVENT_FIELDS = ("title", "start_time", "end_time", "all_day", "description", "location", "color", "calendar",
                "repeat", "repeat_until")


def _save_event(request, event, data):
    from planner.views import _calendars

    known(data, *EVENT_FIELDS)
    # A changed rhythm would need the rules of the calendar page for its days and exceptions.
    if event.pk and event.repeat and {"start_time", "end_time", "all_day", "repeat", "repeat_until"} & set(data):
        raise Problem("Zeiten und Wiederholung einer Serie änderst du im JDS Kalender", 409)
    if "title" in data:
        event.title = text(data, "title", 300)
    if not event.title:
        raise Problem("'title' fehlt")
    for name, limit in (("description", 100_000), ("location", 500)):
        if name in data:
            setattr(event, name, text(data, name, limit))

    calendars = _calendars(request.api_key.user)  # only those that can be written to
    if "calendar" in data:
        chosen = next((c for c in calendars if str(c.pk) == str(data["calendar"])), None)
        if not chosen:
            raise Problem("Diesen Kalender gibt es nicht, oder er kann nur gelesen werden")
        event.calendar = chosen
    elif not event.pk:
        event.calendar = calendars[0]
    if "color" in data:
        event.color = color(data)
    elif not event.pk:
        event.color = event.calendar.color

    if "all_day" in data:
        event.all_day = flag(data, "all_day")
    if "start_time" in data:
        start = _moment(data, "start_time")
        length = event.end_time - event.start_time if event.pk else timedelta(hours=1)
        event.start_time, event.end_time = start, start + length
    if not event.start_time:
        raise Problem("'start_time' fehlt")
    if "end_time" in data:
        event.end_time = _moment(data, "end_time")
    if event.all_day:
        first, last = timezone.localtime(event.start_time).date(), timezone.localtime(event.end_time).date()
        event.start_time = timezone.make_aware(datetime.combine(first, time.min))
        event.end_time = timezone.make_aware(datetime.combine(last, time(23, 59)))
    if event.end_time < event.start_time:
        raise Problem("'end_time' liegt vor 'start_time'")

    if "repeat" in data:
        event.repeat = text(data, "repeat")
        if event.repeat not in REPEATS:
            raise Problem(f"'repeat' muss leer sein oder eines von: {', '.join(REPEATS[1:])}")
    if data.get("repeat_until"):
        event.repeat_until = _day(data["repeat_until"], "repeat_until")
        if not event.repeat:
            raise Problem("'repeat_until' geht nur zusammen mit 'repeat'")
        if event.repeat_until < timezone.localtime(event.start_time).date():
            raise Problem("'repeat_until' liegt vor 'start_time'")
    event.save()
    return _event(event)


def _own_event(request, pk, change=False):
    from planner.models import Event
    from planner.views import _calendars

    event = one(Event.objects.filter(calendar__user=request.api_key.user), pk, "Den Termin")
    if change and event.calendar_id not in [calendar.pk for calendar in _calendars(request.api_key.user)]:
        raise Problem("Dieser Kalender kommt von einem anderen Anbieter und kann nur gelesen werden", 409)
    return event


def event_create(request):
    from planner.models import Event
    return _save_event(request, Event(), body(request)), 201


def event_get(request, pk):
    return _event(_own_event(request, pk))


def event_change(request, pk):
    return _save_event(request, _own_event(request, pk, change=True), body(request))


def event_delete(request, pk):
    _own_event(request, pk, change=True).delete()
    return {"status": "deleted"}


def calendars_list(request):
    from planner.models import Calendar
    from planner.views import _calendars

    own = {calendar.pk for calendar in _calendars(request.api_key.user)}
    rows = Calendar.objects.filter(user=request.api_key.user).order_by("pk")
    return {"calendars": [
        {"id": row.pk, "name": row.name, "color": row.color, "read_only": row.pk not in own} for row in rows]}


# --- mail ---

FOLDERS = ("inbox", "sent", "draft", "archive", "spam", "trash")


def _mail(mail, full=False):
    names = ("id", "sender", "recipient", "subject", "folder", "is_read", "is_starred", "created_at")
    return {**{name: getattr(mail, name) for name in names}, **({"body": mail.body} if full else {})}


def mail_list(request):
    from mail_app.models import Email

    folder = request.GET.get("folder", "inbox")
    if folder not in FOLDERS:
        raise Problem(f"'folder' muss eines sein von: {', '.join(FOLDERS)}")
    rows = Email.objects.filter(user=request.api_key.user, folder=folder).order_by("-created_at", "-pk")
    if request.GET.get("unread") in ("1", "true"):
        rows = rows.filter(is_read=False)
    query = request.GET.get("q", "").strip()
    if query:
        match = Q(subject__icontains=query) | Q(sender__icontains=query) | Q(recipient__icontains=query)
        if request.api_key.allows("mail:read"):  # otherwise the hits would give away what is in the text
            match |= Q(body__icontains=query)
        rows = rows.filter(match)
    found, info = paged(request, rows.defer("body"))
    return {"folder": folder, **info, "messages": [_mail(mail) for mail in found]}


def _own_mail(request, pk):
    from mail_app.models import Email
    return one(Email.objects.filter(user=request.api_key.user), pk, "Die Mail")


def mail_get(request, pk):
    return _mail(_own_mail(request, pk), full=True)


def mail_change(request, pk):
    mail, data = _own_mail(request, pk), body(request)
    known(data, "is_read", "is_starred", "folder")
    for name in ("is_read", "is_starred"):
        if name in data:
            setattr(mail, name, flag(data, name))
    if "folder" in data:
        if data["folder"] not in ("inbox", "archive", "spam", "trash"):
            raise Problem("'folder' muss eines sein von: inbox, archive, spam, trash")
        mail.folder = data["folder"]
    mail.save(update_fields=["is_read", "is_starred", "folder"])
    return _mail(mail, full=True)


def mail_delete(request, pk):
    """Only moves it to the trash. A program with a mistake must not destroy mails for good."""
    mail = _own_mail(request, pk)
    mail.folder = "trash"
    mail.save(update_fields=["folder"])
    return {"status": "trashed"}


def mail_send(request):
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    from mail_app import delivery

    data = body(request)
    recipient = text(data, "to") if "to" in data else ""
    try:
        validate_email(recipient)
    except ValidationError:
        raise Problem("Ungültiger Empfänger (Feld 'to')")
    mail, problem = delivery.send(
        request.api_key.user, recipient, text(data, "subject") if "subject" in data else "",
        text(data, "body") if "body" in data else "")
    if problem:
        raise Problem(problem, 502)
    return {"status": "sent", "id": mail.pk}


# --- notes ---

def _note(note):
    names = ("id", "title", "content", "color", "is_pinned", "is_archived", "created_at", "updated_at")
    return {name: getattr(note, name) for name in names}


def notes_list(request):
    from notes.models import Note

    rows = Note.objects.filter(user=request.api_key.user, is_archived=request.GET.get("archived") in ("1", "true"))
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(Q(title__icontains=query) | Q(content__icontains=query))
    found, info = paged(request, rows.order_by("-is_pinned", "-updated_at", "-pk"))
    return {**info, "notes": [_note(note) for note in found]}


def _save_note(note, data):
    known(data, "title", "content", "color", "is_pinned", "is_archived")
    if "title" in data:
        note.title = text(data, "title", 300)
    if "content" in data:
        note.content = text(data, "content")
    if "color" in data:
        note.color = color(data)
    for name in ("is_pinned", "is_archived"):
        if name in data:
            setattr(note, name, flag(data, name))
    if not note.title and not note.content:
        raise Problem("Eine Notiz braucht 'title' oder 'content'")
    note.save()
    return _note(note)


def _own_note(request, pk):
    from notes.models import Note
    return one(Note.objects.filter(user=request.api_key.user), pk, "Die Notiz")


def note_create(request):
    from notes.models import Note
    return _save_note(Note(user=request.api_key.user), body(request)), 201


def note_get(request, pk):
    return _note(_own_note(request, pk))


def note_change(request, pk):
    return _save_note(_own_note(request, pk), body(request))


def note_delete(request, pk):
    _own_note(request, pk).delete()
    return {"status": "deleted"}


# --- marketplace ---

def _product(product):
    return {
        "id": product.pk, "name": product.name, "description": product.description, "price": product.price,
        "image_url": product.image_url, "category__name": product.category.name if product.category else None,
        "created_at": product.created_at,
    }


def products_list(request):
    from marketplace.models import Category, Product

    rows = Product.objects.filter(is_active=True).select_related("category").order_by("-created_at", "-pk")
    query, category = request.GET.get("q", "").strip(), request.GET.get("category", "").strip()
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if category:
        rows = rows.filter(category__slug=category)
    found, info = paged(request, rows)
    return {**info, "products": [_product(product) for product in found],
            "categories": list(Category.objects.values("id", "name", "slug"))}


def _save_product(product, data):
    from marketplace.models import Category

    known(data, "name", "price", "description", "image_url", "category")
    if "name" in data:
        product.name = text(data, "name", 500)
    if not product.name:
        raise Problem("'name' fehlt")
    if "price" in data:
        price = decimal_param(data["price"]) if not isinstance(data["price"], bool) else None
        if data["price"] in ("", None) or price is None or not 0 <= price < 100_000_000:
            raise Problem("'price' muss ein Preis wie 12.50 sein")
        product.price = round(price, 2)
    if product.price is None:
        raise Problem("'price' fehlt")
    if "description" in data:
        product.description = text(data, "description")
    if "image_url" in data:
        product.image_url = text(data, "image_url", 200)
        if product.image_url and not re.fullmatch(r"https://[^\s\"'<>]+", product.image_url):
            raise Problem("'image_url' muss mit https:// beginnen")
    if "category" in data:
        slug = text(data, "category")
        product.category = Category.objects.filter(slug=slug).first() if slug else None
        if slug and not product.category:
            raise Problem("Diese Kategorie gibt es nicht")
    product.save()
    return _product(product)


def _own_product(request, pk):
    from marketplace.models import Product
    return one(Product.objects.filter(seller=request.api_key.user, is_active=True), pk, "Das Produkt")


def product_create(request):
    from marketplace.models import Product
    return _save_product(Product(seller=request.api_key.user), body(request)), 201


def product_get(request, pk):
    from marketplace.models import Product
    return _product(one(Product.objects.filter(is_active=True).select_related("category"), pk, "Das Produkt"))


def product_change(request, pk):
    return _save_product(_own_product(request, pk), body(request))


def product_delete(request, pk):
    product = _own_product(request, pk)
    product.is_active = False
    product.save(update_fields=["is_active"])
    return {"status": "removed"}


events_api = endpoint(GET=(events_list, "calendar:read"), POST=(event_create, "calendar:write"))
event_api = endpoint(GET=(event_get, "calendar:read"), PATCH=(event_change, "calendar:write"),
                     DELETE=(event_delete, "calendar:write"))
calendars_api = endpoint(GET=(calendars_list, "calendar:read"))
mails_api = endpoint(GET=(mail_list, "mail:list"))
mail_api = endpoint(GET=(mail_get, "mail:read"), PATCH=(mail_change, "mail:write"), DELETE=(mail_delete, "mail:write"))
send_api = endpoint(POST=(mail_send, "mail:send"))
notes_api = endpoint(GET=(notes_list, "notes:read"), POST=(note_create, "notes:write"))
note_api = endpoint(GET=(note_get, "notes:read"), PATCH=(note_change, "notes:write"), DELETE=(note_delete, "notes:write"))
products_api = endpoint(GET=(products_list, None), POST=(product_create, "marketplace:write"))
product_api = endpoint(GET=(product_get, None), PATCH=(product_change, "marketplace:write"),
                       DELETE=(product_delete, "marketplace:write"))
