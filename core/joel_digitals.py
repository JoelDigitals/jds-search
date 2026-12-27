"""Confirming logins and password resets in the Joel Digitals app.

Uses the server API in main/login_approval_views.py of the joel_digitals project.
"""
from datetime import timedelta

import requests
from django.conf import settings
from django.utils import timezone

from .models import AppRequest
from .utils import client_ip

LIFETIME = timedelta(minutes=5)
RESETS_PER_HOUR = 3
LOGINS_PER_HOUR = 5  # without a password; strangers must not flood the phone
SESSION_KEY = "app_request"


class AppError(Exception):
    """The text is meant for the user."""


def configured():
    return bool(settings.JOEL_DIGITALS_CLIENT_ID and settings.JOEL_DIGITALS_CLIENT_SECRET)


def _call(path, **data):
    unavailable = "Die Joel-Digitals-App ist gerade nicht erreichbar. Bitte versuche es später noch einmal."
    if not configured():
        raise AppError(unavailable)
    data.update(client_id=settings.JOEL_DIGITALS_CLIENT_ID, client_secret=settings.JOEL_DIGITALS_CLIENT_SECRET)
    try:
        response = requests.post(f"{settings.JOEL_DIGITALS_URL}/api/{path}/", data=data, timeout=8,
                                 allow_redirects=False)
        body = response.json()
    except (requests.RequestException, ValueError):
        raise AppError(unavailable) from None
    if response.status_code == 200 and isinstance(body, dict):
        return body
    error = body.get("error") if isinstance(body, dict) else ""
    raise AppError({
        "rate_limited": "Bitte warte 30 Sekunden und versuche es dann noch einmal.",
        "no_joel_digitals_account": "Das verknüpfte Joel-Digitals-Konto gibt es nicht mehr. "
                                    "Schreib an admin@jds-search.de.",
    }.get(error, unavailable))


def create_link_code():
    return _call("app-link/create")["code"]


def link_status(code):
    """(status, e-mail): pending, confirmed or expired."""
    body = _call("app-link/status", code=code)
    return body.get("status"), body.get("email", "")


def start(request, link, kind, without_password=False):
    """Sends a request to the app and remembers it in this browser session."""
    now = timezone.now()
    link.requests.filter(created_at__lt=now - timedelta(days=1)).delete()
    if kind == AppRequest.RESET or without_password:
        recent = link.requests.filter(kind=kind, created_at__gt=now - timedelta(hours=1)).count()
        if recent >= (LOGINS_PER_HOUR if without_password else RESETS_PER_HOUR) and not current(request, kind):
            raise AppError("Zu viele Versuche. Bitte warte eine Stunde.")
    name = link.user.username
    context = f"Anmeldung als {name}" if kind == AppRequest.LOGIN else f"NEUES PASSWORT für {name} festlegen"
    body = _call("login-approval/create", email=link.email, purpose="login", context=context, ip=client_ip(request))

    if body.get("reused"):
        # The API returns a running request to everyone who asks. Accepting it from another browser would
        # let a stranger profit from the approval the owner is about to give.
        running = current(request, kind)
        if running and running.link_id == link.pk and running.token == body["token"]:
            return running
        raise AppError("Für dieses Konto wartet schon eine Anfrage in der App. Lehne sie dort ab, wenn sie nicht "
                       "von dir ist, und versuche es in 5 Minuten noch einmal.")
    item = AppRequest.objects.create(link=link, kind=kind, token=body["token"], code=body["display_code"])
    request.session[SESSION_KEY] = item.pk
    return item


def current(request, kind):
    return AppRequest.objects.select_related("link__user").filter(
        pk=request.session.get(SESSION_KEY), kind=kind, used=False, created_at__gt=timezone.now() - LIFETIME,
    ).first()


def status(item):
    return _call("login-approval/status", token=item.token).get("status")


def finish(request, item):
    """True exactly once, and only if the owner approved the request in the app."""
    if status(item) != "approved":
        return False
    request.session.pop(SESSION_KEY, None)
    return AppRequest.objects.filter(pk=item.pk, used=False).update(used=True) == 1
