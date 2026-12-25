"""Turns requests of the measuring script into visits and page views."""
import hashlib
import hmac
import re
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlparse

from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone

from core.utils import client_ip
from .models import Hit, Site, Visit

SESSION_GAP = timedelta(minutes=30)
MAX_PER_MINUTE = 120
BOTS = re.compile(r"bot|crawl|spider|slurp|preview|headless|lighthouse|monitor|curl|wget|python|axios|java/", re.I)

SEARCH = {
    "google": "Google", "bing": "Bing", "duckduckgo": "DuckDuckGo", "ecosia": "Ecosia", "yahoo": "Yahoo",
    "startpage": "Startpage", "qwant": "Qwant", "brave": "Brave", "jds-search": "JDS",
}
SOCIAL = {
    "facebook": "Facebook", "instagram": "Instagram", "youtube": "YouTube", "tiktok": "TikTok",
    "linkedin": "LinkedIn", "twitter": "X", "x": "X", "t": "X", "reddit": "Reddit", "pinterest": "Pinterest",
    "whatsapp": "WhatsApp", "telegram": "Telegram", "threads": "Threads", "xing": "Xing",
}
AI = {"chatgpt": "ChatGPT", "openai": "ChatGPT", "perplexity": "Perplexity", "claude": "Claude", "copilot": "Copilot"}


def belongs_to(host, domain):
    return host == domain or host.endswith("." + domain) or domain == "www." + host


def visitor_id(site, request, agent):
    """Cannot be traced back to a person and is different tomorrow, so no cookie is needed."""
    day = timezone.localdate().isoformat()
    text = f"{day}|{site.key}|{client_ip(request)}|{agent}"
    return hmac.new(settings.SECRET_KEY.encode(), text.encode(), hashlib.sha256).hexdigest()[:32]


def origin_of(referrer, params, domain):
    """(channel, source, campaign)"""
    campaign = params.get("utm_campaign", [""])[0][:120]
    tagged = params.get("utm_source", [""])[0].strip()[:120]
    if tagged or campaign:
        return "Kampagne", tagged or "Unbekannt", campaign
    host = (urlparse(referrer).hostname or "").removeprefix("www.")
    if not host or belongs_to(host, domain):
        return "Direkt", "Direkt", ""
    if host.startswith("gemini.google"):
        return "KI-Assistenten", "Gemini", ""
    parts = host.split(".")
    # "google.co.uk" and "search.brave.com": the name is one of the parts before the ending.
    for names, channel in ((AI, "KI-Assistenten"), (SEARCH, "Suche"), (SOCIAL, "Soziale Medien")):
        for part in parts[:-1]:
            if part in names and (len(part) > 1 or len(parts) == 2):
                return channel, names[part], ""
    return "Verweise", host[:120], ""


def first_match(agent, rules):
    return next((name for pattern, name in rules if re.search(pattern, agent)), "Andere")


def read_agent(agent):
    """(device, browser, system)"""
    if re.search(r"iPad|Tablet|Android(?!.*Mobile)", agent):
        device = "Tablet"
    elif re.search(r"Mobi|iPhone", agent):
        device = "Handy"
    else:
        device = "Computer"
    browser = first_match(agent, (
        (r"Edg", "Edge"), (r"OPR/|Opera", "Opera"), (r"SamsungBrowser", "Samsung Internet"),
        (r"Firefox|FxiOS", "Firefox"), (r"Chrome|CriOS", "Chrome"), (r"Safari", "Safari"),
    ))
    system = first_match(agent, (
        (r"Windows", "Windows"), (r"iPhone|iPad", "iOS"), (r"Mac OS", "macOS"), (r"Android", "Android"),
        (r"CrOS", "ChromeOS"), (r"Linux", "Linux"),
    ))
    return device, browser, system


def text_of(data, key, limit):
    value = data.get(key)
    return value.replace("\x00", "").strip()[:limit] if isinstance(value, str) else ""


def record(request, data):
    """Stores one message of the script. Returns False when it is ignored."""
    agent = request.META.get("HTTP_USER_AGENT", "")[:400]
    if not agent or BOTS.search(agent):
        return False
    site = Site.objects.filter(key=text_of(data, "k", 16)).first()
    try:
        url = urlparse(text_of(data, "u", 2000))
        host = (url.hostname or "").lower()
        params = parse_qs(url.query)
    except ValueError:
        return False
    if not site or not belongs_to(host, site.domain):
        return False

    visitor = visitor_id(site, request, agent)
    limit = f"insights:rate:{visitor}"
    cache.add(limit, 0, 60)
    try:
        if cache.incr(limit) > MAX_PER_MINUTE:
            return False
    except ValueError:
        pass

    now = timezone.now()
    kind, token = text_of(data, "t", 10), text_of(data, "p", 16)
    # Only the path: query strings can contain personal data.
    path = (unquote(url.path) or "/").replace("\x00", "")[:300]
    visit = (
        Visit.objects.filter(site=site, visitor=visitor, last_seen__gte=now - SESSION_GAP)
        .order_by("-last_seen").first()
    )

    if kind == "ping":
        return bool(visit) and _add_time(visit, token, data.get("s"), now)

    name = text_of(data, "n", 80) if kind == "event" else ""
    if kind not in ("view", "event") or (kind == "event" and not name):
        return False
    if visit is None:
        channel, source, campaign = origin_of(text_of(data, "r", 2000), params, site.domain)
        device, browser, system = read_agent(agent)
        country = request.META.get("HTTP_CF_IPCOUNTRY", "").upper()
        visit = Visit.objects.create(
            site=site, visitor=visitor, started_at=now, last_seen=now, entry=path, exit=path,
            channel=channel, source=source, campaign=campaign, device=device, browser=browser, system=system,
            language=re.sub(r"[^a-z]", "", text_of(data, "l", 20).split("-")[0].lower())[:8],
            country=country if re.fullmatch(r"[A-Z]{2}", country) and country != "XX" else "",
        )
    Hit.objects.create(
        site=site, visit=visit, at=now, path=path, title=text_of(data, "h", 200), name=name,
        token="" if name else token,
    )
    counted = {"events": F("events") + 1} if name else {"views": F("views") + 1, "exit": path}
    Visit.objects.filter(pk=visit.pk).update(last_seen=now, **counted)
    return True


def _add_time(visit, token, seconds, now):
    """`seconds` is the visible time of this page view so far."""
    if not token or type(seconds) not in (int, float) or not 0 <= seconds <= 86400:
        return False
    hit = Hit.objects.filter(visit=visit, token=token).first()
    if not hit:
        return False
    # Nobody can have looked at a page longer than it has been open.
    seconds = min(int(seconds), int((now - hit.at).total_seconds()) + 1)
    more = seconds - hit.seconds
    if more > 0:
        Hit.objects.filter(pk=hit.pk).update(seconds=seconds)
        Visit.objects.filter(pk=visit.pk).update(seconds=F("seconds") + more, last_seen=now)
    return True
