"""JDS Ads: numbers and reports about campaigns, and counting what they achieve."""
import logging
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.utils import int_param
from insights import reports

from . import ads as ad_tools
from .console import _query_text
from .models import AdCampaign, AdStat, Wallet

logger = logging.getLogger(__name__)

MENU = [
    ("ads_home", "Übersicht", "home"),
    ("ads_campaigns", "Kampagnen", "ads"),
    ("ads_keywords", "Keywords", "code"),
    ("ads_terms", "Suchbegriffe", "search"),
    ("ads_billing", "Abrechnung", "cart"),
]
REPEAT_SECONDS = 3600  # further clicks of the same visitor cost nothing for this long
MIN_SHOWN = 3  # rarer search terms could point to a person
SUMS = {"impressions": Sum("impressions", default=0), "clicks": Sum("clicks", default=0),
        "cost": Sum("cost", default=Decimal(0))}


# === COUNTING ===
def running():
    """The active campaigns with what they have cost today."""
    today = Sum("stats__cost", filter=Q(stats__day=timezone.localdate()), default=Decimal(0))
    return list(AdCampaign.objects.filter(is_active=True).annotate(spent_today=today))


def shown(ads, query):
    """Counts one impression for each of these ads. Never stops a search."""
    try:
        day, term, ids = timezone.localdate(), _query_text(query), [ad.pk for ad in ads]
        AdCampaign.objects.filter(pk__in=ids).update(impressions=F("impressions") + 1)
        AdStat.objects.bulk_create([
            AdStat(campaign=ad, day=day, term=term, keyword=ad_tools.matching_keyword(ad, query)) for ad in ads
        ], ignore_conflicts=True)
        AdStat.objects.filter(campaign__in=ids, day=day, term=term).update(impressions=F("impressions") + 1)
    except Exception:
        logger.exception("Counting the ads failed")


def _is_valid(request, ad):
    """Own clicks and repeated ones are free, as advertisers know it from elsewhere."""
    if request.user.is_authenticated and request.user.pk == ad.advertiser_id:
        return False
    visitor = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
    return cache.add(f"ads:click:{ad.pk}:{visitor}", 1, REPEAT_SECONDS)


def click(request, ad_id):
    ad = get_object_or_404(AdCampaign, pk=ad_id)
    if ad.is_running and _is_valid(request, ad):
        with transaction.atomic():
            # Only while the budget lasts, also with several clicks at the same moment.
            paid = AdCampaign.objects.filter(pk=ad.pk, budget__gte=F("spent") + F("cost_per_click")).update(
                clicks=F("clicks") + 1, spent=F("spent") + F("cost_per_click"))
            if paid:
                day, term = timezone.localdate(), _query_text(request.GET.get("for", ""))
                AdStat.objects.get_or_create(campaign=ad, day=day, term=term)
                AdStat.objects.filter(campaign=ad, day=day, term=term).update(
                    clicks=F("clicks") + 1, cost=F("cost") + ad.cost_per_click)
        ad.refresh_from_db()
        if ad.remaining_budget() < ad.cost_per_click:
            ad.is_active = False
            ad.save(update_fields=["is_active"])
    return HttpResponseRedirect(ad.target_url)


# === REPORTS ===
def _money(value):
    return f"{value:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def _rates(row):
    row["ctr"] = round(row["clicks"] * 100 / row["impressions"], 1) if row["impressions"] else None
    row["cpc"] = row["cost"] / row["clicks"] if row["clicks"] else None
    return row


def _tiles(now, old):
    def whole(value):
        return f"{value:,}".replace(",", ".")

    tiles = []
    for key, label, text in (
        ("clicks", "Klicks", whole), ("impressions", "Impressionen", whole), ("cost", "Kosten", _money),
        ("ctr", "Klickrate", lambda value: f"{value:.1f} %".replace(".", ",")), ("cpc", "Ø Kosten pro Klick", _money),
    ):
        delta = reports.change(float(now[key]) if now[key] is not None else None, float(old[key]) if old[key] is not None else None)
        tiles.append({"key": key, "label": label, "value": "–" if now[key] is None else text(now[key]), "delta": delta,
                      # More spending is neither good nor bad.
                      "good": None if not delta or key == "cost" else (delta > 0) == (key != "cpc")})
    return tiles


class Report:
    """Campaigns, period and the filter from the address."""

    def __init__(self, request):
        self.request = request
        self.campaigns = list(AdCampaign.objects.filter(advertiser=request.user))
        wanted = int_param(request.GET.get("campaign"), 0, 0, 2 ** 31)
        self.campaign = next((ad for ad in self.campaigns if ad.pk == wanted), None)
        self.period = reports.Period({"period": request.GET.get("period", "30").replace("today", "30")})
        stats = AdStat.objects.filter(campaign__advertiser=request.user)
        self.stats = stats.filter(campaign=self.campaign) if self.campaign else stats
        self.now = self.stats.filter(day__gte=self.period.first, day__lte=self.period.last)
        self.before = self.stats.filter(day__gte=self.period.before_first, day__lt=self.period.first)

    def link(self, **changes):
        values = {"period": self.period.key, "campaign": self.campaign.pk if self.campaign else "", **changes}
        return "?" + urlencode({key: value for key, value in values.items() if value})

    def show(self, name, **context):
        return render(self.request, f"search/ads/{name}.html", {
            "menu": MENU, "here": self.request.resolver_match.url_name, "campaigns": self.campaigns, "chosen": self.campaign,
            "period": self.period, "query_string": self.link(),
            "periods": [{"label": label, "active": key == self.period.key, "url": self.link(period=key)}
                        for key, label, _ in reports.PERIODS if key != "today"],
            **context})

    def series(self, rows, first):
        days = {row["day"]: row for row in rows.values("day").annotate(**SUMS)}
        for number in range(self.period.days):
            day = first + timedelta(days=number)
            row = days.get(day, {"clicks": 0, "impressions": 0, "cost": 0})
            yield {"label": day.isoformat(), "clicks": row["clicks"], "impressions": row["impressions"], "cost": float(row["cost"])}

    def with_numbers(self):
        """The campaigns, each with its numbers in this period."""
        found = {row["campaign"]: row for row in self.now.values("campaign").annotate(**SUMS)}
        for ad in self.campaigns:
            ad.numbers = _rates(found.get(ad.pk) or {"impressions": 0, "clicks": 0, "cost": Decimal(0)})
        return self.campaigns


def _advice(campaigns):
    """[(campaign, title, what to do)], most important first."""
    found = []
    for ad in campaigns:
        kind, _label = ad.status
        if kind == "bad":
            found.append((0, ad, "Budget aufgebraucht", "Erhöhe das Budget, damit die Anzeige wieder erscheint."))
        if kind != "good":
            continue
        if ad.remaining_budget() < ad.budget / 10:
            found.append((1, ad, "Budget fast aufgebraucht", f"Es sind noch {_money(ad.remaining_budget())} übrig."))
        if not ad.keywords.strip():
            found.append((2, ad, "Keine Keywords", "Mit Keywords bestimmst du, bei welchen Suchen die Anzeige erscheint."))
        elif len(ad.keywords.splitlines()) < 5:
            found.append((4, ad, "Wenige Keywords", "Mit 5 bis 20 passenden Keywords erreichst du mehr Menschen."))
        if ad.impressions >= 100 and ad.clicks * 100 < ad.impressions:
            found.append((3, ad, "Niedrige Klickrate", "Weniger als 1 % klicken. Mach Titel und Beschreibung konkreter."))
        if len(ad.title) > 60:
            found.append((5, ad, "Titel ist lang", "Kürze ihn auf höchstens 60 Zeichen, damit er in eine Zeile passt."))
        if not ad.negative_keywords.strip():
            found.append((6, ad, "Nichts ausgeschlossen", "Schließe unpassende Suchen aus, zum Beispiel „gratis“ oder „gebraucht“."))
    return [item[1:] for item in sorted(found, key=lambda item: item[0])[:5]]


def home(request):
    if not request.user.is_authenticated:
        return render(request, "search/ads/landing.html")
    report = Report(request)
    chart = {"hourly": False, "until": None, "now": list(report.series(report.now, report.period.first)),
             "before": list(report.series(report.before, report.period.before_first)),
             "names": {"clicks": "Klicks", "impressions": "Impressionen", "cost": "Kosten in €"}}
    top = sorted(report.with_numbers(), key=lambda ad: (-ad.numbers["clicks"], -ad.numbers["impressions"]))[:5]
    return report.show(
        "overview", tiles=_tiles(_rates(report.now.aggregate(**SUMS)), _rates(report.before.aggregate(**SUMS))),
        chart=chart, top=top, advice=_advice([report.campaign] if report.campaign else report.campaigns))


@login_required
def campaigns(request):
    report = Report(request)
    return report.show("campaigns", rows=report.with_numbers())


def match_type(keyword):
    return "Genau" if keyword.startswith("[") else "Wortgruppe" if keyword.startswith('"') else "Weitgehend"


@login_required
def keywords(request):
    report = Report(request)
    found = {(row["campaign"], row["keyword"]): row for row in report.now.values("campaign", "keyword").annotate(**SUMS)}
    empty = {"impressions": 0, "clicks": 0, "cost": Decimal(0)}
    rows = [
        {"campaign": ad, "text": keyword.strip('[]"'), "match": match_type(keyword), **_rates({**empty, **found.get((ad.pk, keyword), {}), "campaign": ad})}
        for ad in ([report.campaign] if report.campaign else report.campaigns) for keyword in ad.keywords.splitlines()
    ]
    rows.sort(key=lambda row: (-row["clicks"], -row["impressions"]))
    return report.show("keywords", rows=rows[:500])


def _add_term(request):
    """Turns a search term into a keyword of its campaign or excludes it."""
    ad = get_object_or_404(AdCampaign, pk=int_param(request.POST.get("campaign"), 0, 0, 2 ** 31), advertiser=request.user)
    term = " ".join(request.POST.get("term", "").split())[:78]
    field = "negative_keywords" if request.POST.get("action") == "exclude" else "keywords"
    before = getattr(ad, field)
    after = ad_tools.clean_keywords(f"{before}\n{term}")
    if after == before:
        messages.info(request, "Mehr passt nicht dazu, oder das Wort steht schon in der Liste.")
        return
    setattr(ad, field, after)
    ad.save(update_fields=[field])
    messages.success(request, f"„{term}“ ist {'ausgeschlossen' if field == 'negative_keywords' else 'jetzt ein Keyword'} ({ad.title}).")


@login_required
def terms(request):
    if request.method == "POST":
        _add_term(request)
        return redirect(request.get_full_path())
    report = Report(request)
    names = {ad.pk: ad for ad in report.campaigns}
    rows, rare = [], {"impressions": 0, "clicks": 0, "cost": Decimal(0)}
    for row in report.now.values("campaign", "term").annotate(keyword=Max("keyword"), **SUMS).order_by("-clicks", "-impressions", "term"):
        if row["term"] and row["impressions"] >= MIN_SHOWN:
            ad = names[row["campaign"]]
            row["known"] = row["term"] in (word.strip('[]"').lower() for word in ad.keywords.splitlines())
            row["excluded"] = row["term"] in (word.lower() for word in ad.negative_keywords.splitlines())
            rows.append({**_rates(row), "campaign": ad})
        else:
            for key in rare:
                rare[key] += row[key]
    return report.show("terms", rows=rows[:300], rare=_rates(rare) if rare["impressions"] or rare["clicks"] else None, least=MIN_SHOWN)


@login_required
def billing(request):
    report = Report(request)
    wallet = Wallet.objects.get_or_create(user=request.user)[0]
    own = AdStat.objects.filter(campaign__advertiser=request.user)
    months = own.annotate(month=TruncMonth("day")).values("month").annotate(
        campaigns=Count("campaign", distinct=True, filter=Q(cost__gt=0)), clicks=Sum("clicks"), cost=Sum("cost")).order_by("-month")[:12]
    return report.show(
        "billing", wallet=wallet, months=months,
        reserved=sum((ad.remaining_budget() for ad in report.campaigns), Decimal(0)),
        spent=sum((ad.spent for ad in report.campaigns), Decimal(0)))


@login_required
@require_POST
def delete(request, pk):
    with transaction.atomic():
        ad = get_object_or_404(AdCampaign.objects.select_for_update(), pk=pk, advertiser=request.user)
        rest, title = ad.remaining_budget(), ad.title
        Wallet.objects.get_or_create(user=request.user)
        Wallet.objects.filter(user=request.user).update(balance=F("balance") + rest)
        ad.delete()
    messages.success(request, f"„{title}“ ist entfernt. {_money(rest)} sind zurück auf deinem Guthaben.")
    return redirect("ads_campaigns")
