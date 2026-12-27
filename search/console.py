"""Search Console: how a confirmed website is found in the JDS search."""
import csv
import hashlib
import logging
import re
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.db.models.functions import Left
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.utils import clean_domain
from insights import reports
from insights.fetch import FetchError, fetch

from . import crawler, snapshot
from .models import CrawlLog, DomainVerification, SearchAppearance, SearchIndex, Sitemap

logger = logging.getLogger(__name__)

DNS_URL = "https://cloudflare-dns.com/dns-query"  # needs no extra package
MAX_SITES = 20
MAX_SITEMAPS = 10
KEEP_DAYS = 490  # 16 months
CLAIM_DAYS = 2  # an unconfirmed claim blocks a domain for others no longer than this
ROBOTS = re.compile(r"bot|crawl|spider|slurp|curl|python|headless", re.I)
PRIVATE = re.compile(r"@|\d[\d\s/-]{5,}\d")  # mail addresses and phone numbers

MENU = [
    ("console_site", "Übersicht", "home"),
    ("console_performance", "Leistung", "chart"),
    ("console_inspect", "URL-Prüfung", "search"),
    ("console_pages", "Seiten", "copy"),
    ("console_sitemaps", "Sitemaps", "grid"),
    ("console_improve", "Verbesserungen", "up"),
    ("console_news", "News", "news"),
    ("console_settings", "Einstellungen", "gear"),
]


# === COUNTING ===
def _sites_of(url):
    """Ids of the confirmed websites this address belongs to."""
    known = snapshot.get("console", 60, lambda: {
        domain.removeprefix("www."): pk
        for pk, domain in DomainVerification.objects.filter(status="verified").values_list("pk", "domain")
    })
    parts = crawler._host(url).split(".")
    names = (".".join(parts[index:]) for index in range(len(parts) - 1))
    return [known[name] for name in names if name in known]


def _query_text(query):
    """What the owner of a website gets to see. Empty for anything that could point to a person."""
    text = " ".join(query.lower().split())[:200]
    return "" if PRIVATE.search(text) else text


def _key(site, day, query, url):
    return hashlib.sha256(f"{site}|{day}|{query}|{url}".encode()).hexdigest()[:40]


def record(request, query, hits, start=0):
    """Counts the shown web hits of confirmed websites. Never stops a search."""
    if ROBOTS.search(request.headers.get("User-Agent", "")):
        return
    try:
        day, text = timezone.localdate(), _query_text(query)
        for position, hit in enumerate((hit for hit in hits if hit["type"] == "web"), start + 1):
            for site in _sites_of(hit["url"]):
                hit["counted"] = True
                url = hit["url"][:500]
                key = _key(site, day, text, url)
                seen = SearchAppearance.objects.filter(key=key)
                more = {"impressions": F("impressions") + 1, "positions": F("positions") + position}
                if not seen.update(**more):
                    try:
                        with transaction.atomic():
                            SearchAppearance.objects.create(
                                site_id=site, day=day, query=text, url=url, key=key, impressions=1, positions=position)
                    except IntegrityError:  # someone else was faster
                        seen.update(**more)
        if cache.add("console:clean", 1, 86400):
            SearchAppearance.objects.filter(day__lt=day - timedelta(days=KEEP_DAYS)).delete()
    except Exception:
        logger.exception("Counting for the Search Console failed")


@csrf_exempt  # sent while the visitor leaves the page; can never count more clicks than impressions
@require_POST
def click(request):
    query, url = _query_text(request.POST.get("q", "")), request.POST.get("url", "")[:500]
    try:
        for site in _sites_of(url):
            SearchAppearance.objects.filter(
                key=_key(site, timezone.localdate(), query, url), clicks__lt=F("impressions"),
            ).update(clicks=F("clicks") + 1)
    except Exception:
        logger.exception("Counting a click failed")
    return HttpResponse(status=204)


# === PAGES ===
def _site(request, pk):
    return get_object_or_404(DomainVerification, pk=pk, owner=request.user)


def _show(request, site, name, **context):
    return render(request, f"search/console/{name}.html", {
        "site": site, "menu": MENU, "here": request.resolver_match.url_name, **context})


def confirmed(view):
    """Everything but the settings needs a confirmed domain."""
    @login_required
    def inner(request, pk):
        site = _site(request, pk)
        return view(request, site) if site.status == "verified" else redirect("console_settings", site.pk)
    return inner


@login_required
def home(request):
    if request.method == "POST":
        domain = clean_domain(request.POST.get("domain")).removeprefix("www.")
        if not domain:
            messages.error(request, "Bitte gib eine gültige Domain ein, zum Beispiel meine-domain.de.")
        elif request.user.verified_domains.count() >= MAX_SITES:
            messages.error(request, f"Du kannst höchstens {MAX_SITES} Websites anlegen.")
        else:
            DomainVerification.objects.filter(
                domain=domain, status="pending", created_at__lt=timezone.now() - timedelta(days=CLAIM_DAYS),
            ).exclude(owner=request.user).delete()
            site, _ = DomainVerification.objects.get_or_create(domain=domain, defaults={"owner": request.user})
            if site.owner == request.user:
                return redirect("console_site", site.pk)
            messages.error(request, "Diese Domain ist bereits von einem anderen Konto angemeldet.")
        return redirect("console_home")
    since = timezone.localdate() - timedelta(days=29)
    sites = request.user.verified_domains.order_by("domain").annotate(
        clicks=Sum("appearances__clicks", filter=Q(appearances__day__gte=since), default=0))
    return render(request, "search/console/home.html", {"sites": sites})


def _pages(site):
    host = site.host
    return SearchIndex.objects.filter(Q(domain__in=[host, "www." + host]) | Q(domain__endswith="." + host))


def _logs(site):
    starts = Q()
    for scheme in ("https://", "http://"):
        for name in (site.host, "www." + site.host):
            starts |= Q(url__startswith=f"{scheme}{name}/")
    return CrawlLog.objects.filter(starts)


def _problems(site):
    """Pages that could not be read the last time, newest first."""
    latest = {}
    for log in _logs(site)[:2000]:
        latest.setdefault(log.url, log)
    return [log for log in latest.values() if log.error]


REASONS = {
    "noindex": "Durch „noindex“ ausgeschlossen",
    "robots.txt": "Durch robots.txt gesperrt",
    "keine HTML-Seite": "Keine HTML-Seite",
    "Adresse zu lang": "Adresse ist zu lang",
    "HTTP 404": "Nicht gefunden (404)",
    "HTTP 403": "Zugriff verweigert (403)",
}


def _reason(error):
    return REASONS.get(error) or (f"Server antwortet mit {error}" if error.startswith("HTTP ") else error)


def _totals(rows):
    data = rows.aggregate(clicks=Sum("clicks", default=0), impressions=Sum("impressions", default=0),
                          positions=Sum("positions", default=0))
    return _rates(data)


def _rates(data):
    shown = data["impressions"]
    data["ctr"] = round(data["clicks"] * 100 / shown, 1) if shown else None
    data["position"] = round(data["positions"] / shown, 1) if shown else None
    return data


def _tiles(now, old):
    def german(value, unit=""):
        return "–" if value is None else (f"{value:,}" if isinstance(value, int) else f"{value:.1f}").translate(
            str.maketrans(",.", ".,")) + unit

    tiles = []
    for key, label, unit in (("clicks", "Klicks", ""), ("impressions", "Impressionen", ""),
                             ("ctr", "Klickrate", " %"), ("position", "Ø Position", "")):
        delta = reports.change(now[key], old[key])
        tiles.append({"key": key, "label": label, "value": german(now[key], unit), "delta": delta,
                      "good": None if not delta else (delta > 0) == (key != "position")})
    return tiles


@confirmed
def overview(request, site):
    period = reports.Period({})
    rows = site.appearances.filter(day__gte=period.first)
    before = site.appearances.filter(day__gte=period.before_first, day__lt=period.first)
    return _show(
        request, site, "overview", tiles=_tiles(_totals(rows), _totals(before)), indexed=_pages(site).count(),
        problems=len(_problems(site)), sitemaps=site.sitemaps.count(), improvements=len(_improvements(site)),
        queries=rows.exclude(query="").values("query").annotate(n=Sum("clicks"), shown=Sum("impressions"))
        .order_by("-n", "-shown")[:5],
        insights=request.user.sites.filter(domain=site.host).first(),
    )


VIEWS = {"query": "Suchanfragen", "url": "Seiten", "day": "Tage"}


@confirmed
def performance(request, site):
    period = reports.Period({**request.GET.dict(), "period": request.GET.get("period", "30").replace("today", "30")})
    view = request.GET.get("view") if request.GET.get("view") in VIEWS else "query"
    filters = {key: request.GET[key][:500] for key in ("query", "url") if request.GET.get(key)}
    rows = site.appearances.filter(**filters)
    now = rows.filter(day__gte=period.first, day__lte=period.last)
    before = rows.filter(day__gte=period.before_first, day__lt=period.first)

    table = [_rates(row) for row in now.values(view).annotate(
        clicks=Sum("clicks"), impressions=Sum("impressions"), positions=Sum("positions"),
    ).order_by(*(["-day"] if view == "day" else ["-clicks", "-impressions", view]))[:1000]]
    base = {"period": period.key}
    if period.key == "custom":
        base.update({"from": period.first.isoformat(), "to": period.last.isoformat()})
    if request.GET.get("format") == "csv":
        return _csv(site, period, view, table)

    def series(found, first):
        days = {row["day"]: row for row in found.values("day").annotate(
            clicks=Sum("clicks"), impressions=Sum("impressions"))}
        for number in range(period.days):
            day = first + timedelta(days=number)
            row = days.get(day, {"clicks": 0, "impressions": 0})
            yield {"label": day.isoformat(), "clicks": row["clicks"], "impressions": row["impressions"]}

    def link(**changes):
        return "?" + urlencode({key: value for key, value in {**base, **filters, "view": view, **changes}.items() if value})

    for row in table:
        row["value"] = row[view]
        if view != "day" and row["value"]:
            row["link"] = link(**{view: row["value"], "view": "url" if view == "query" else "query"})
    return _show(
        request, site, "performance", period=period, tiles=_tiles(_totals(now), _totals(before)), rows=table[:200],
        view=view, view_name=VIEWS[view], csv=link(format="csv"),
        views=[(label, link(view=key), key == view) for key, label in VIEWS.items()],
        periods=[{"label": label, "active": key == period.key, "url": "?" + urlencode({**filters, "view": view, "period": key})}
                 for key, label, _ in reports.PERIODS if key != "today"],
        filters=[(VIEWS[key], value, link(**{key: ""})) for key, value in filters.items()],
        chart={"hourly": False, "until": None, "now": list(series(now, period.first)),
               "before": list(series(before, period.before_first)),
               "names": {"clicks": "Klicks", "impressions": "Impressionen"}},
    )


def _csv(site, period, view, table):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{site.host}-suche-{period.first}-{period.last}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow([VIEWS[view], "Klicks", "Impressionen", "Klickrate in %", "Position"])
    for row in table:
        value = str(row[view]) or "(ausgeblendet)"
        # Strangers write the queries: a spreadsheet must not run them as a formula.
        value = "'" + value if value[0] in "=+-@\t" else value
        writer.writerow([value, row["clicks"], row["impressions"], *(str(row[key]).replace(".", ",") for key in ("ctr", "position"))])
    return response


def _own_url(site, text):
    """The full address if it belongs to the website, else an empty text."""
    text = (text or "").strip()
    if text.startswith("/") or not text:
        text = f"https://{site.host}{text or '/'}"
    elif "://" not in text:
        text = "https://" + text
    text = text.split("#")[0]
    host = crawler._host(text)
    if not urlsplit(text).path:
        text += "/"
    return text if len(text) <= 2000 and (host == site.host or host.endswith("." + site.host)) else ""


@confirmed
def inspect(request, site):
    asked = request.POST.get("url") or request.GET.get("url")
    if not asked:
        return _show(request, site, "inspect")
    url = _own_url(site, asked)
    if not url:
        messages.error(request, f"Die Adresse gehört nicht zu {site.host}.")
        return redirect("console_inspect", site.pk)
    if request.method == "POST":
        if not cache.add(f"console:inspect:{request.user.pk}", 1, 5):
            messages.info(request, "Bitte warte ein paar Sekunden bis zur nächsten Prüfung.")
        else:
            entry, error, _links = crawler.read_url(url, {})
            if entry:
                messages.success(request, "Die Seite ist gelesen und steht in der JDS-Suche.")
                url = entry.url
            else:
                messages.error(request, f"Die Seite wurde nicht aufgenommen: {_reason(error)}")
        return redirect(f"{request.path}?{urlencode({'url': url})}")
    same = [url, url.rstrip("/") if url.endswith("/") else url + "/"]
    page = _pages(site).filter(url__in=same).defer("content").first()
    log = _logs(site).filter(url__in=same).first()
    since = timezone.localdate() - timedelta(days=29)
    return _show(request, site, "inspect", url=url, page=page, log=log, reason=_reason(log.error) if log and log.error else "",
                 numbers=_totals(site.appearances.filter(url__in=same, day__gte=since)))


@confirmed
def pages(request, site):
    if request.method == "POST":
        if read_site(site):
            messages.success(request, "Deine Website wird eingelesen. Das dauert etwa eine Minute.")
        else:
            messages.info(request, "Deine Website wurde gerade erst eingelesen. Bitte warte zehn Minuten.")
        return redirect("console_pages", site.pk)
    problems = {}
    for log in _problems(site):
        problems.setdefault(_reason(log.error), []).append(log)
    indexed = _pages(site).defer("content")
    return _show(request, site, "pages", indexed=indexed.count(), entries=indexed[:200],
                 count=sum(map(len, problems.values())), problems=sorted(problems.items(), key=lambda item: -len(item[1])))


@confirmed
def sitemaps(request, site):
    if request.method == "POST":
        if request.POST.get("delete"):
            site.sitemaps.filter(pk=request.POST["delete"] if request.POST["delete"].isdecimal() else 0).delete()
            return redirect("console_sitemaps", site.pk)
        url = _own_url(site, request.POST.get("url") or "/sitemap.xml")
        if not url or len(url) > 500:
            messages.error(request, f"Die Sitemap muss auf {site.host} liegen.")
        elif site.sitemaps.count() >= MAX_SITEMAPS and not site.sitemaps.filter(url=url).exists():
            messages.error(request, f"Du kannst höchstens {MAX_SITEMAPS} Sitemaps einreichen.")
        elif not cache.add(f"console:sitemap:{site.pk}", 1, 30):
            messages.info(request, "Bitte warte eine halbe Minute bis zur nächsten Sitemap.")
        else:
            sitemap, _ = Sitemap.objects.get_or_create(site=site, url=url)
            addresses = crawler.read_sitemap(sitemap)
            if sitemap.error:
                messages.error(request, sitemap.error)
            else:
                crawler.crawl_later(addresses)
                messages.success(request, f"{sitemap.found} Adressen gefunden. Neue Seiten werden jetzt eingelesen.")
        return redirect("console_sitemaps", site.pk)
    return _show(request, site, "sitemaps", sitemaps=site.sitemaps.all())


def _improvements(site):
    """[(title, advice, pages)] for everything the pages could tell the search better."""
    rows = list(_pages(site).annotate(start=Left("content", 200)).defer("content")[:500])
    titles = {}
    for row in rows:
        titles.setdefault(row.title, []).append(row)
    checks = [
        ("Beschreibung fehlt", "Setze <meta name=\"description\"> mit einem Satz über die Seite.",
         [row for row in rows if not row.description or row.description == row.start]),
        ("Gleicher Titel auf mehreren Seiten", "Gib jeder Seite einen eigenen <title>.",
         [row for same in titles.values() if len(same) > 1 for row in same]),
        ("Titel ist zu lang", "Titel über 65 Zeichen werden oft abgeschnitten.",
         [row for row in rows if len(row.title) > 65]),
        ("Vorschaubild fehlt", "Setze og:image, dann erscheint ein Bild neben dem Treffer.",
         [row for row in rows if not row.meta.get("image")]),
        ("Strukturierte Daten fehlen", "Mit schema.org zeigt JDS zum Beispiel Preise, Bewertungen und Autoren.",
         [row for row in rows if not row.meta.get("types")]),
        ("Sprache fehlt", "Setze die Sprache, zum Beispiel <html lang=\"de\">.",
         [row for row in rows if not row.meta.get("language")]),
    ]
    return [check for check in checks if check[2]]


@confirmed
def improve(request, site):
    return _show(request, site, "improve", checks=_improvements(site), indexed=_pages(site).count())


@confirmed
def news(request, site):
    return _show(request, site, "news", articles=_pages(site).filter(meta__news=True).defer("content")[:50])


# === CONFIRMING ===
def read_site(site):
    """Starts reading the website, at most every ten minutes."""
    if cache.add(f"search:crawl:{site.pk}", 1, 600):
        crawler.read_website_later(site)
        return True
    return False


def _is_confirmed(site):
    try:
        if site.method == "dns":
            answer = requests.get(DNS_URL, params={"name": site.domain, "type": "TXT"},
                                  headers={"Accept": "application/dns-json"}, timeout=10)
            return any(site.token in record.get("data", "") for record in answer.json().get("Answer", []))
        path = site.file_name if site.method == "file" else ""
        return site.token in fetch(f"https://{site.domain}/{path}", "JDS-Verify/1.0").text
    except (requests.RequestException, ValueError, FetchError):
        return False


@login_required
def settings_view(request, pk):
    site = _site(request, pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete":
            site.delete()
            messages.success(request, f"{site.host} ist aus der Search Console entfernt.")
            return redirect("console_home")
        if site.status != "verified" and request.POST.get("method") in dict(DomainVerification.METHOD_CHOICES):
            site.method = request.POST["method"]
            site.save(update_fields=["method"])
        if action == "check" and site.status != "verified":
            if _is_confirmed(site):
                site.status, site.verified_at = "verified", timezone.now()
                site.save()
                _pages(site).update(is_verified=True)
                read_site(site)
                messages.success(request, f"{site.host} ist bestätigt. Deine Seiten werden jetzt eingelesen.")
                return redirect("console_site", site.pk)
            messages.error(request, "Der Nachweis wurde noch nicht gefunden. DNS-Änderungen können bis zu 48 Stunden dauern.")
        return redirect("console_settings", site.pk)
    return _show(request, site, "settings", methods=DomainVerification.METHOD_CHOICES)
