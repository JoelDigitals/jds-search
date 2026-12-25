import csv
import json
from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.seo import site_url
from core.utils import clean_domain
from jdai.models import ChatSession
from mail_app.models import Email
from marketplace.models import Product
from planner.models import Event
from search.models import SearchIndex, SearchQuery
from . import audit, reports, tracking
from .fetch import FetchError
from .models import Hit, Site

MAX_SITES = 20


@staff_member_required(login_url="login")
def jds_overview(request):
    today = timezone.localdate()
    days = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    stats = {
        "pages": SearchIndex.objects.count(),
        "categories": SearchIndex.objects.values("category").annotate(n=Count("id")).order_by("-n")[:10],
        "mails": Email.objects.count(),
        "events": Event.objects.count(),
        "products": Product.objects.count(),
        "chats": ChatSession.objects.count(),
        "searches_today": SearchQuery.objects.filter(searched_at__date=today).count(),
        "searches_total": SearchQuery.objects.count(),
    }

    labels = []
    counts = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        labels.append(f"{days[d.weekday()]} {d.day}.")
        counts.append(SearchQuery.objects.filter(searched_at__date=d).count())

    return render(request, "insights/jds.html", {
        "stats": stats,
        "chart": [
            {"label": label, "count": count, "height": round(count / max(max(counts), 1) * 100)}
            for label, count in zip(labels, counts)
        ],
    })


def insights_home(request):
    """The user's domains; without login an explanation."""
    if not request.user.is_authenticated:
        return render(request, "insights/start.html")
    if request.method == "POST":
        domain = clean_domain(request.POST.get("domain")).removeprefix("www.")
        if not domain:
            messages.error(request, "Bitte gib eine gültige Domain ein, zum Beispiel meine-domain.de.")
        elif request.user.sites.count() >= MAX_SITES:
            messages.error(request, f"Du kannst höchstens {MAX_SITES} Domains anlegen.")
        else:
            site, _ = Site.objects.get_or_create(owner=request.user, domain=domain)
            return redirect("insights_site", site.key)
        return redirect("insights_home")

    since = reports.Period({}).start
    sites = request.user.sites.annotate(
        visitors=Count("visits__visitor", distinct=True, filter=Q(visits__started_at__gte=since))
    )
    return render(request, "insights/sites.html", {"sites": sites})


@csrf_exempt
def collect(request):
    """Receives page views. Always answers 204, so foreign pages never show errors."""
    if request.method == "POST":
        try:
            body = request.body if int(request.META.get("CONTENT_LENGTH") or 0) <= 8000 else b""
            data = json.loads(body)
        except (ValueError, RecursionError):
            data = None
        if isinstance(data, dict):
            tracking.record(request, data)
    return HttpResponse(status=204)


def _own_site(request, key):
    return get_object_or_404(Site, key=key, owner=request.user)


@login_required
def site_dashboard(request, key):
    site = _own_site(request, key)
    period = reports.Period(request.GET)
    filters = reports.active_filters(request.GET)
    base = {"period": period.key}
    if period.key == "custom":
        base.update({"from": period.first.isoformat(), "to": period.last.isoformat()})

    visits = reports.visits_of(site, period.start, period.end, filters)
    before = reports.visits_of(site, period.before_start, period.before_end, filters)
    now, old = reports.totals(visits), reports.totals(before)
    cards = reports.panels(visits)
    for card in cards:
        for tab in card["tabs"]:
            for row in tab["rows"]:
                if tab["key"]:
                    row["url"] = "?" + urlencode({**base, **filters, tab["key"]: row["value"]})

    def tile(name, label, value, good_up=True):
        delta = reports.change(now[name], old[name])
        return {
            "key": name, "label": label, "value": f"{value:,}".replace(",", ".") if isinstance(value, int) else value, "delta": delta,
            "good": None if not delta else (delta > 0) == good_up,
        }

    return render(request, "insights/site.html", {
        "site": site,
        "period": period,
        "periods": [
            {"label": label, "url": "?" + urlencode({"period": name, **filters}), "active": name == period.key}
            for name, label, _ in reports.PERIODS
        ],
        "filters": [
            {"label": reports.FILTERS[name][1], "key": name, "value": value,
             "url": "?" + urlencode({**base, **{k: v for k, v in filters.items() if k != name}})}
            for name, value in filters.items()
        ],
        "filter_params": filters,
        "query": urlencode({**base, **filters}),
        "tiles": [
            tile("visitors", "Besucher", now["visitors"]),
            tile("visits", "Sitzungen", now["visits"]),
            tile("views", "Seitenaufrufe", now["views"]),
        ],
        "facts": [
            tile("bounce", "Absprungrate", "–" if now["bounce"] is None else f"{now['bounce']} %", good_up=False),
            tile("seconds", "Ø Dauer", reports.duration(now["seconds"])),
        ],
        "chart": {
            "hourly": period.hourly,
            "now": reports.series(visits, period, period.first),
            "before": reports.series(before, period, period.before_first),
            "until": timezone.localtime().hour if period.hourly and period.last == timezone.localdate() else None,
        },
        "panels": cards,
        "live": reports.live(site),
        "script_url": f"{site_url(request)}/static/js/insights.js",
    })


@login_required
def site_check(request, key):
    """SEO, GEO and AEO of the website."""
    site = _own_site(request, key)
    if request.method == "POST":
        # Per account, so nobody can flood other websites with checks.
        if not cache.add(f"insights:check:{request.user.pk}", True, 20):
            messages.error(request, "Bitte warte kurz bis zur nächsten Prüfung.")
            return redirect("insights_check", site.key)
        visited = Hit.objects.filter(site=site, name="", at__gte=timezone.now() - timedelta(days=30))
        wanted = visited.values_list("path").annotate(n=Count("pk")).order_by("-n")[:5]
        try:
            data = audit.run(site.domain, [path for path, _ in wanted])
        except FetchError as exc:
            messages.error(request, str(exc))
        else:
            site.audits.create(data=data)
            old = site.audits.values_list("pk", flat=True)[10:]
            site.audits.filter(pk__in=list(old)).delete()
        return redirect("insights_check", site.key)

    latest, before = [*site.audits.all()[:2], None, None][:2]
    areas = []
    if latest:
        order = {"bad": 0, "warn": 1}
        for name, label, text in audit.AREAS:
            checks = [check for check in latest.data["checks"] if check["area"] == name]
            score = latest.data["scores"][name]
            areas.append({
                "key": name, "label": label, "text": text, "score": score,
                "level": "ok" if score >= 80 else "warn" if score >= 50 else "bad",
                "change": score - before.data["scores"][name] if before else 0,
                "todo": sorted((c for c in checks if c["state"] in order), key=lambda c: (order[c["state"]], -c["weight"])),
                "fine": [c for c in checks if c["state"] == "ok"],
                "notes": [c for c in checks if c["state"] == "info"],
            })
    return render(request, "insights/check.html", {"site": site, "audit": latest, "areas": areas})


@login_required
def site_live(request, key):
    return JsonResponse(reports.live(_own_site(request, key)))


@login_required
def site_export(request, key):
    site = _own_site(request, key)
    period = reports.Period(request.GET)
    visits = reports.visits_of(site, period.start, period.end, reports.active_filters(request.GET))
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{site.domain}-{period.first}-{period.last}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Zeit", "Besucher", "Sitzungen", "Seitenaufrufe"])
    for row in reports.series(visits, period, period.first):
        writer.writerow([row["label"], row["visitors"], row["visits"], row["views"]])
    return response


@login_required
@require_POST
def site_delete(request, key):
    site = _own_site(request, key)
    site.delete()
    messages.success(request, f"{site.domain} und alle Statistiken sind gelöscht.")
    return redirect("insights_home")
