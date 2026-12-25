import re
from decimal import Decimal, InvalidOperation

from django.shortcuts import resolve_url
from django.utils.http import url_has_allowed_host_and_scheme

MAX_ID = 2**63 - 1


def int_param(value, default, minimum=None, maximum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if minimum is not None and number < minimum:
        return default
    if maximum is not None and number > maximum:
        return default
    return number


def decimal_param(value):
    """Decimal from user input ("12,50" or "12.50"), or None."""
    try:
        number = Decimal(str(value or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def safe_next(request, target, default):
    """Only allows redirects that stay on this host."""
    if target and target.startswith("/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return resolve_url(default)


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


DOMAIN_RE = re.compile(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")


def clean_domain(text):
    """"https://Beispiel.de/seite" -> "beispiel.de"; "" if it is no public host name."""
    domain = re.sub(r"^https?://", "", (text or "").strip().lower()).split("/")[0]
    return domain if len(domain) <= 253 and DOMAIN_RE.fullmatch(domain) else ""
