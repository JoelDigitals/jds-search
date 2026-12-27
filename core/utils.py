import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.conf import settings
from django.shortcuts import resolve_url
from django.utils.http import url_has_allowed_host_and_scheme

MAX_ID = 2**63 - 1
MIN_PASSWORD = 8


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


def own_url(target):
    """An address of JDS itself, including its subdomains."""
    from core.middleware import SUBDOMAIN_CONFIG

    try:
        parts = urlsplit(target)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return False
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={parts.netloc}, require_https=not settings.DEBUG):
        return False
    bases = (settings.BASE_DOMAIN, "localhost", "lvh.me") if settings.DEBUG else (settings.BASE_DOMAIN,)
    if parts.username is not None or (port and not settings.DEBUG):
        return False
    return host in bases or any(host.endswith("." + base) and host[: -len(base) - 1] in SUBDOMAIN_CONFIG for base in bases)


def safe_next(request, target, default):
    """Only allows redirects that stay at JDS."""
    if target and target.startswith("/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    if target and target.startswith(("https://", "http://")) and own_url(target):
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
