import difflib
import math
import re
import time
from collections import Counter
from decimal import Decimal
from urllib.parse import unquote, urlencode, urlparse
from xml.sax.saxutils import escape as xml_escape

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count, F, Q
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.news_data import NEWS_ARTICLES
from core.seo import DEMO_PREFIX, FAQ, site_url
from core.utils import clean_domain, client_ip, decimal_param, int_param
from insights.fetch import FetchError, fetch
from jdai import llm, prompts
from jdai.views import _rate_limited
from marketplace.models import Product
from present.models import BusinessProfile, BusinessReview, city_from_address
from . import ads as ad_tools
from . import crawler, engine, metadata, reports, snapshot
from .models import AdCampaign, DomainVerification, SearchIndex, SearchQuery, Wallet

PAGE_SIZE = 10
LIVE_COUNT = 20  # web results per call of the search provider
MAX_BATCHES = 3  # every call costs a credit there
MAX_ADS = 2
TYPE_LABELS = [
    ("all", "Alle"),
    ("images", "Bilder"),
    ("video", "Videos"),
    ("short", "Kurze Videos"),
    ("product", "Produkte"),
    ("news", "News"),
    ("web", "Web"),
    ("forum", "Foren"),
    ("business", "Unternehmen"),
    ("place", "Orte"),
]


MORE_TABS = ("product", "forum", "business", "place")  # behind "Mehr"


def normalize_words(query):
    return [w for w in re.split(r"[\s,;./\\-]+", query.lower()) if len(w) > 1]


def score_result(result, query_lower, query_words):
    score = 0
    title_lower = (result.title or "").lower()
    desc_lower = (result.description or "").lower()
    content_lower = (result.content or "")[:2000].lower()

    if query_lower == title_lower:
        score += 100
    elif query_lower in title_lower:
        score += 50

    for word in query_words:
        if len(word) < 2:
            continue
        if word in title_lower:
            score += 8
        if word in desc_lower:
            score += 3
        if word in content_lower:
            score += 1

    if result.is_verified:
        score += 15
    if result.domain and "wikipedia" in result.domain:
        score += 10
    if result.domain and any(tld in result.domain for tld in [".edu", ".gov"]):
        score += 8
    if result.page_rank > 0:
        score += min(result.page_rank, 5)

    return score


def text_score(query_lower, words, title, fields):
    title = (title or "").lower()
    score = 0
    exact = query_lower.strip()

    if exact:
        if title == exact:
            score += 120
        elif title.startswith(exact):
            score += 70
        elif exact in title:
            score += 45

    for word in words:
        if word in title:
            score += 12

    for value, weight in fields:
        value = (value or "").lower()
        if not value:
            continue
        if exact and exact in value:
            score += weight
        for word in words:
            if word in value:
                score += max(1, weight // 3)
    return score


def haversine_km(lat1, lon1, lat2, lon2):
    radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def collect_web_hits(query, query_lower, words):
    rows = SearchIndex.objects.filter(
        Q(title__icontains=query) | Q(description__icontains=query) | Q(content__icontains=query)
    ).only(
        "id", "url", "title", "description", "content", "category", "domain",
        "is_verified", "page_rank", "indexed_at",
    )[:400]

    hits = []
    for row in rows:
        score = score_result(row, query_lower, words)
        hit = {
            "type": "web",
            "title": row.title,
            "url": row.url,
            "description": row.description,
            "category": row.category or "Web",
            "domain": row.domain,
            "verified": row.is_verified,
            "score": max(score, 1),
            "rating": 0,
            "reviews": 0,
            "date": row.indexed_at.strftime("%d.%m.%Y"),
            "sort_ts": row.indexed_at.timestamp(),
            "has_location": False,
        }
        hits.append(hit)
    return hits


def collect_business_hits(query, query_lower, words, user_lat=None, user_lng=None):
    rows = (
        BusinessProfile.objects.filter(is_published=True)
        .select_related("user")
        .annotate(avg_rating=Avg("reviews__rating"), review_total=Count("reviews", distinct=True))
        .filter(
            Q(business_name__icontains=query)
            | Q(description__icontains=query)
            | Q(slogan__icontains=query)
            | Q(category__icontains=query)
            | Q(tags__icontains=query)
            | Q(address__icontains=query)
            | Q(service_area__icontains=query)
            | Q(website__icontains=query)
        )[:200]
    )

    hits = []
    for profile in rows:
        score = text_score(
            query_lower,
            words,
            profile.business_name,
            [
                (profile.slogan, 24),
                (profile.description, 14),
                (profile.category, 20),
                (profile.tags, 16),
                (profile.address, 12),
                (profile.service_area, 10),
                (profile.website, 6),
            ],
        )
        rating = profile.avg_rating or 0
        reviews = profile.review_total or 0
        if rating:
            score += min(rating * 3, 15)
        if reviews:
            score += min(reviews, 5)

        is_open = profile.is_open_now()
        tag_list = [t.strip() for t in re.split(r"[,;]", profile.tags) if t.strip()] if profile.tags else []
        city = city_from_address(profile.address)
        website = profile.website or ""
        hit = {
            "type": "business",
            "title": profile.business_name,
            "url": reverse("present_profile", args=[profile.user.username]),
            "description": profile.description or profile.slogan,
            "category": profile.category or "Unternehmen",
            "domain": website.replace("https://", "").replace("http://", "").strip("/"),
            "verified": False,
            "score": max(score, 1),
            "rating": rating,
            "rating_text": f"{rating:.1f}".replace(".", ",") if rating else "",
            "reviews": reviews,
            "date": profile.updated_at.strftime("%d.%m.%Y"),
            "sort_ts": profile.updated_at.timestamp(),
            "has_location": bool(profile.latitude and profile.longitude),
            "latitude": profile.latitude,
            "longitude": profile.longitude,
            "address": profile.address,
            "city": city,
            "phone": profile.phone,
            "email": profile.email,
            "website": website,
            "hours": profile.opening_hours,
            "special_hours": profile.special_hours,
            "service_area": profile.service_area,
            "open_now": is_open,
            "tag_list": tag_list,
            "logo": profile.logo_url,
            "inquiry_url": profile.inquiry_url,
            "distance_km": None,
            "distance_text": "",
        }
        if hit["has_location"]:
            hit["map_url"] = (
                f"https://www.openstreetmap.org/?mlat={profile.latitude}"
                f"&mlon={profile.longitude}#map=16/{profile.latitude}/{profile.longitude}"
            )
            hit["route_url"] = (
                "https://www.google.com/maps/dir/?api=1&destination="
                f"{profile.latitude},{profile.longitude}"
            )
            if user_lat is not None and user_lng is not None:
                distance = haversine_km(user_lat, user_lng, profile.latitude, profile.longitude)
                hit["distance_km"] = distance
                hit["distance_text"] = f"{distance:.1f} km".replace(".", ",")
        hits.append(hit)
    return hits


def collect_product_hits(query, query_lower, words):
    rows = (
        Product.objects.filter(is_active=True)
        .select_related("category", "seller")
        .filter(
            Q(name__icontains=query)
            | Q(description__icontains=query)
            | Q(category__name__icontains=query)
        )[:150]
    )

    hits = []
    for product in rows:
        category = product.category.name if product.category else "Marktplatz"
        score = text_score(
            query_lower,
            words,
            product.name,
            [(product.description, 14), (category, 10), (product.seller.username, 5)],
        )
        hits.append({
            "type": "product",
            "title": product.name,
            "url": reverse("product_detail", args=[product.pk]),
            "description": product.description,
            "category": category,
            "domain": "Marktplatz",
            "verified": False,
            "score": max(score, 1),
            "rating": 0,
            "reviews": 0,
            "date": product.created_at.strftime("%d.%m.%Y"),
            "sort_ts": product.created_at.timestamp(),
            "has_location": False,
            "price_text": f"{product.price:.2f}".replace(".", ","),
            "seller": product.seller.username,
            "image": product.image_url,
        })
    return hits


def collect_news_hits(query, query_lower, words):
    hits = []
    now_ts = timezone.now().timestamp()
    for index, article in enumerate(NEWS_ARTICLES):
        score = text_score(
            query_lower,
            words,
            article["title"],
            [(article.get("snippet"), 12), (article.get("source"), 8)],
        )
        if score <= 0:
            continue
        hits.append({
            "type": "news",
            "title": article["title"],
            "url": article["url"],
            "description": article["snippet"],
            "category": "News",
            "domain": article["source"],
            "verified": False,
            "score": score,
            "rating": 0,
            "reviews": 0,
            "date": article["time"],
            "sort_ts": now_ts - index * 28800,
            "has_location": False,
            "source": article["source"],
        })
    return hits


def matches_type(hit, active_type):
    if active_type == "all":
        return True
    if active_type == "place":
        return hit["type"] == "business" and hit.get("has_location")
    if active_type in ("video", "short"):
        return bool(hit.get("video")) and hit["video"]["short"] == (active_type == "short")
    return hit["type"] == active_type or hit.get("special") == active_type


def build_ai_answer(query, hits, business_hit):
    if not query or not hits:
        return None

    web_hit = next((h for h in hits if h["type"] == "web"), None)
    parts = []

    if business_hit:
        name = business_hit["title"]
        category = business_hit["category"]
        city = business_hit.get("city")
        sentence = f"{name} ist als {category}"
        if city:
            sentence += f" in {city}"
        sentence += " im JDS-Verzeichnis eingetragen."
        if business_hit["rating"]:
            sentence += (
                f" Die Bewertung liegt bei {business_hit['rating_text']} von 5"
                f" ({business_hit['reviews']} Bewertungen)."
            )
        if business_hit["open_now"] is True:
            sentence += " Laut hinterlegten Öffnungszeiten ist gerade geöffnet."
        elif business_hit["open_now"] is False:
            sentence += " Laut hinterlegten Öffnungszeiten ist derzeit geschlossen."
        parts.append(sentence)
        if business_hit["address"]:
            parts.append(f"Adresse: {business_hit['address']}.")
        if business_hit["phone"]:
            parts.append(f"Telefon: {business_hit['phone']}.")

    if web_hit:
        snippet = (web_hit["description"] or "").strip()[:180]
        if snippet:
            parts.append(f"Im Web findest du dazu: {web_hit['title']} – {snippet}")
        else:
            parts.append(f"Passende Webseite: {web_hit['title']} ({web_hit['domain']}).")
    elif not business_hit:
        top = hits[0]
        parts.append(f"Das relevanteste Ergebnis zu „{query}“ ist {top['title']}.")

    sources = []
    for hit in hits[:3]:
        if hit["url"] and hit["url"] != "#":
            sources.append({
                "title": hit["title"],
                "url": hit["url"],
                "label": hit.get("domain") or hit["category"],
            })

    return {"text": " ".join(parts), "sources": sources}


def build_related_searches(query, category_counter):
    related = []
    seen = {query.lower()}

    def add(term):
        term = (term or "").strip()
        if term and term.lower() not in seen:
            seen.add(term.lower())
            related.append(term)

    for category, _count in category_counter.most_common(4):
        add(category)
        if category.casefold() not in query.casefold():
            add(f"{category} {query}")

    for suffix in ["Bewertungen", "Öffnungszeiten", "in der Nähe", "Erfahrungen", "Angebote"]:
        add(f"{query} {suffix}")

    return related[:8]


def find_correction(query):
    candidates = []
    candidates.extend(SearchIndex.objects.values_list("title", flat=True)[:300])
    candidates.extend(
        BusinessProfile.objects.filter(is_published=True).values_list("business_name", flat=True)[:200]
    )
    candidates.extend(SearchIndex.objects.values_list("category", flat=True).distinct()[:80])

    matches = difflib.get_close_matches(query, candidates, n=1, cutoff=0.72)
    if matches and matches[0].strip().lower() != query.strip().lower():
        return matches[0]
    return None


def _breadcrumb(url):
    """("beispiel.de", "ratgeber › heizung") for the line above a web result."""
    parts = urlparse(url)
    path = [unquote(part).replace("-", " ").replace("_", " ") for part in parts.path.split("/") if part]
    return parts.netloc.removeprefix("www."), " › ".join(part[:40] for part in path[:3])


SECTIONS = [("business", "Unternehmen", 3), ("web", "Web", PAGE_SIZE), ("product", "Produkte", 4), ("news", "News", 3)]


def _sections(hits, make_url):
    sections = []
    for kind, label, limit in SECTIONS:
        own = [hit for hit in hits if hit["type"] == kind]
        if own:
            sections.append({
                "type": kind, "label": label, "hits": own[:limit], "count": len(own),
                "more_url": make_url(type=kind) if len(own) > limit else "", "best": own[0]["score"],
            })
    # Someone looking for "Restaurant" wants places first. News never pushes the actual answers down.
    wanted = {"Titel exakt", "Titel", "Kategorie", "Leistung"}
    sections.sort(key=lambda section: (
        section["type"] == "news",
        section["type"] != "business" or not wanted.intersection(section["hits"][0]["match_reasons"]),
        -section["best"],
    ))
    return sections


def _start_page():
    """Suggestions and numbers shown before anything was searched."""
    popular_rows = (
        SearchQuery.objects.exclude(query="")
        .values("query")
        .annotate(n=Count("id"))
        .filter(n__gte=2)
        .order_by("-n")[:8]
    )
    popular_terms = [row["query"] for row in popular_rows]
    for term in [
        "Restaurant Berlin", "Handwerker", "Friseur", "Hotel",
        "Python", "Datenschutz", "Kaffee", "Versicherung",
    ]:
        if len(popular_terms) >= 8:
            break
        if term.lower() not in {t.lower() for t in popular_terms}:
            popular_terms.append(term)

    new_rows = (
        BusinessProfile.objects.filter(is_published=True)
        .select_related("user")
        .annotate(avg_rating=Avg("reviews__rating"), review_total=Count("reviews", distinct=True))
        .order_by("-created_at")[:4]
    )
    new_businesses = [
        {
            "name": profile.business_name,
            "url": reverse("present_profile", args=[profile.user.username]),
            "category": profile.category or "Unternehmen",
            "city": profile.city,
            "rating_text": f"{profile.avg_rating:.1f}".replace(".", ",") if profile.avg_rating else "",
            "today_hours": profile.today_hours(),
            "open_now": profile.is_open_now(),
        }
        for profile in new_rows
    ]

    city_counter = Counter()
    for profile in BusinessProfile.objects.filter(is_published=True).only("address"):
        city = profile.city
        if city:
            city_counter[city] += 1
    cities = [
        {"name": city, "count": count, "url": "?" + urlencode({"q": city})}
        for city, count in city_counter.most_common(8)
    ]

    top_rows = (
        BusinessProfile.objects.filter(is_published=True)
        .select_related("user")
        .annotate(avg_rating=Avg("reviews__rating"), review_total=Count("reviews", distinct=True))
        .order_by("-avg_rating", "-updated_at")[:6]
    )
    top_businesses = [
        {
            "name": profile.business_name,
            "url": reverse("present_profile", args=[profile.user.username]),
            "category": profile.category or "Unternehmen",
            "city": profile.city,
            "rating": round(profile.avg_rating, 1) if profile.avg_rating else 0,
            "rating_text": f"{profile.avg_rating:.1f}".replace(".", ",") if profile.avg_rating else "",
            "reviews": profile.review_total or 0,
            "open_now": profile.is_open_now(),
        }
        for profile in top_rows
    ]

    category_rows = list(
        BusinessProfile.objects.filter(is_published=True)
        .exclude(category="")
        .values("category")
        .annotate(n=Count("id"))
        .order_by("-n")[:8]
    )
    if not category_rows:
        category_rows = list(
            SearchIndex.objects.exclude(category="")
            .values("category")
            .annotate(n=Count("id"))
            .order_by("-n")[:8]
        )
    top_categories = [
        {
            "name": row["category"],
            "count": row["n"],
            "url": "?" + urlencode({"q": row["category"]}),
        }
        for row in category_rows
    ]

    stats = {
        "web": SearchIndex.objects.count(),
        "businesses": BusinessProfile.objects.filter(is_published=True).count(),
        "places": BusinessProfile.objects.filter(
            is_published=True, latitude__isnull=False, longitude__isnull=False
        ).count(),
        "products": Product.objects.filter(is_active=True).count(),
        "reviews": BusinessReview.objects.count(),
        "categories": BusinessProfile.objects.filter(is_published=True)
        .exclude(category="").values("category").distinct().count(),
        "cities": len(city_counter),
    }
    return {
        "popular_terms": popular_terms,
        "new_businesses": new_businesses,
        "cities": cities,
        "top_businesses": top_businesses,
        "top_categories": top_categories,
        "stats": stats,
    }


def search_home(request):
    started = time.perf_counter()

    query = request.GET.get("q", "").strip()
    active_type = request.GET.get("type", "all")
    if active_type not in dict(TYPE_LABELS):
        active_type = "all"
    active_cat = request.GET.get("cat", "").strip()
    sort = request.GET.get("sort", "relevance")
    if sort not in ("relevance", "newest", "rating", "distance", "reviews"):
        sort = "relevance"
    verified = request.GET.get("verified") == "1"
    open_only = request.GET.get("open") == "1"

    try:
        min_rating = float(request.GET.get("rating", "0") or 0)
    except (TypeError, ValueError):
        min_rating = 0
    if min_rating not in (0, 3, 4, 4.5):
        min_rating = 0

    try:
        radius_km = float(request.GET.get("radius", "0") or 0)
    except (TypeError, ValueError):
        radius_km = 0
    if radius_km not in (0, 5, 10, 25, 50):
        radius_km = 0

    try:
        page = int(request.GET.get("page", 1))
    except (TypeError, ValueError):
        page = 1

    try:
        user_lat = float(request.GET.get("lat"))
        user_lng = float(request.GET.get("lng"))
    except (TypeError, ValueError):
        user_lat = None
        user_lng = None
    if user_lat is None or user_lng is None:
        user_lat = None
        user_lng = None
        radius_km = 0

    lat_value = f"{user_lat:.6f}" if user_lat is not None else ""
    lng_value = f"{user_lng:.6f}" if user_lng is not None else ""

    def make_url(**overrides):
        data = {
            "q": query,
            "type": active_type,
            "cat": active_cat,
            "sort": sort,
            "verified": "1" if verified else "",
            "open": "1" if open_only else "",
            "rating": f"{min_rating:g}" if min_rating else "",
            "radius": f"{radius_km:g}" if radius_km else "",
            "lat": lat_value,
            "lng": lng_value,
        }
        data.update(overrides)
        clean = {k: v for k, v in data.items() if v not in (None, "", "all", "relevance")}
        if str(clean.get("page")) in ("1", "0", "None"):
            clean.pop("page", None)
        return "?" + urlencode(clean)

    results = []
    counts = {key: 0 for key, _label in TYPE_LABELS}
    total = 0
    pages_total = 0
    page_links = []
    prev_url = next_url = ""
    tabs = []
    categories = []
    related_searches = []
    answer = None
    correction = None
    map_points = []
    knowledge = None
    business_hit = None
    category_counter = Counter()

    recent_searches = []
    sections = []

    images = []
    ads = []
    more_images_url = ai_context = live_url = ""
    if query:
        # The overview: best hits of every type on page 1, further web hits on the next pages.
        overview = active_type == "all" and sort == "relevance"
        endless = sort == "relevance" and active_type in ("all", "web", "images")
        batches = 1
        if endless:
            page = max(page, 1)
            needed = page if active_type == "images" else (page - 1) * PAGE_SIZE // LIVE_COUNT + 1
            batches = min(needed, MAX_BATCHES)
        special = active_type if active_type in engine.SPECIAL_SITES else ""
        # The provider of the live results takes seconds. The page therefore starts with the own hits
        # and fetches itself again with live=1, unless the live results are known already.
        # Businesses are never among the live results, so these views do without them.
        asked = max(page, 1)
        own_only = active_type in ("business", "place") or open_only or min_rating or radius_km
        if not own_only and request.GET.get("live") != "1" and engine.query_words(query) and not engine.live_search.is_ready(
            query, batches=1 if special else batches, only=engine.SPECIAL_SITES.get(special, ()),
        ):
            live_url = make_url(page=page, live="1")
        hits = engine.collect_hits(query, user_lat, user_lng, live=not (own_only or live_url), batches=batches, special=special)

        category_counter = Counter(hit["category"] for hit in hits if hit.get("category"))

        if active_cat:
            needle = active_cat.casefold()
            hits = [h for h in hits if needle in h["category"].casefold()]
        if verified:
            hits = [h for h in hits if h["type"] != "web" or h["verified"]]
        if open_only:
            hits = [h for h in hits if h["type"] == "business" and h.get("open_now")]
        if min_rating:
            hits = [h for h in hits if h["type"] == "business" and (h.get("rating") or 0) >= min_rating]
        if radius_km and user_lat is not None:
            hits = [
                h for h in hits
                if h["type"] == "business"
                and h.get("distance_km") is not None
                and h["distance_km"] <= radius_km
            ]

        counts = {
            "all": len(hits),
            "business": sum(1 for h in hits if h["type"] == "business"),
            "place": sum(1 for h in hits if h["type"] == "business" and h.get("has_location")),
            "product": sum(1 for h in hits if h["type"] == "product"),
            "web": sum(1 for h in hits if h["type"] == "web"),
            "news": sum(1 for h in hits if h["type"] == "news"),
        }
        images = engine.collect_images(sorted(hits, key=lambda h: h["score"], reverse=True))
        counts["images"] = len(images)
        live_count = sum(1 for h in hits if h.get("provider"))
        # Another call to the provider is worth trying as long as the last one found something.
        more_live = endless and batches < MAX_BATCHES and live_count > (batches - 1) * LIVE_COUNT

        filtered = [h for h in hits if matches_type(h, active_type)]

        if sort == "newest":
            filtered.sort(key=lambda h: h.get("sort_ts", 0), reverse=True)
        elif sort == "rating":
            filtered.sort(key=lambda h: (h.get("rating", 0), h.get("reviews", 0), h["score"]), reverse=True)
        elif sort == "reviews":
            filtered.sort(key=lambda h: (h.get("reviews", 0), h.get("rating", 0), h["score"]), reverse=True)
        elif sort == "distance" and user_lat is not None:
            filtered.sort(key=lambda h: h.get("distance_km") if h.get("distance_km") is not None else 1e9)
        else:
            filtered.sort(key=lambda h: h["score"], reverse=True)

        for hit in filtered:
            if hit["type"] == "web":
                hit["site"], hit["crumb"] = _breadcrumb(hit["url"])
                hit["site"] = hit.get("site_name") or hit["site"]

        total = len(filtered)
        listed = [h for h in filtered if h["type"] == "web"] if overview else filtered
        pages_total = math.ceil(len(listed) / PAGE_SIZE)
        page = min(max(page, 1), pages_total) if pages_total and active_type != "images" else max(page, 1)
        if active_type == "images":
            total = len(images)
            page = batches
            pages_total = 0
            if more_live:
                more_images_url = make_url(page=page + 1)
        elif overview and (page == 1 or not listed):
            page = 1
            sections = _sections(filtered, make_url)
        start = (page - 1) * PAGE_SIZE
        page_results = [] if sections else listed[start:start + PAGE_SIZE]
        if active_type == "short":
            page_results.sort(key=lambda hit: not hit["video"]["thumb"])  # those with a picture first
        if more_live and pages_total:
            pages_total += LIVE_COUNT // PAGE_SIZE
        if live_url:
            # Which page holds what is only known with the live results.
            pages_total = 0
            more_images_url = ""
            if endless and asked > 1:
                page, sections, page_results = asked, [], []

        if pages_total > 1:
            window_start = max(1, page - 2)
            window_end = min(pages_total, page + 2)
            numbers = []
            if window_start > 1:
                numbers.append(1)
            if window_start > 2:
                numbers.append(None)
            numbers.extend(range(window_start, window_end + 1))
            if window_end < pages_total - 1:
                numbers.append(None)
            if window_end < pages_total:
                numbers.append(pages_total)

            for number in numbers:
                if number is None:
                    page_links.append({"gap": True})
                else:
                    page_links.append({
                        "number": number,
                        "url": make_url(page=number),
                        "current": number == page,
                        "gap": False,
                    })

        if page > 1:
            prev_url = make_url(page=page - 1)
        if page < pages_total:
            next_url = make_url(page=page + 1)

        results = page_results
        if hits and active_type != "images":
            running = snapshot.get("ads", 60, lambda: list(AdCampaign.objects.filter(is_active=True)))
            ads = ad_tools.pick(running, query, MAX_ADS)
            if ads and not live_url:
                AdCampaign.objects.filter(pk__in=[ad.pk for ad in ads]).update(impressions=F("impressions") + 1)

        if not live_url:
            SearchQuery.objects.create(
                user=request.user if request.user.is_authenticated else None,
                query=query,
                ip_address=client_ip(request),
                results_count=total,
            )

        business_candidates = sorted(
            [h for h in hits if h["type"] == "business"],
            key=lambda h: h["score"],
            reverse=True,
        )
        business_hit = business_candidates[0] if business_candidates else None
        if business_hit and business_hit["score"] < 25:
            business_hit = None
        knowledge = business_hit
        if live_url:
            answer = {"text": ""} if active_type == "all" and page == 1 else None
        elif active_type == "all" and page == 1:
            answer = engine.build_ai_answer(query, hits, business_hit, business_candidates) or {"text": ""}
            ai_context = prompts.pack_search(query, sorted(hits, key=lambda h: h["score"], reverse=True)[:8])
        related_searches = engine.build_related_searches(query, category_counter)

        correction = "" if live_url else engine.find_correction(query)

        for hit in sorted(
            [h for h in hits if h["type"] == "business" and h.get("has_location")],
            key=lambda h: h["score"],
            reverse=True,
        )[:25]:
            map_points.append({
                "name": hit["title"],
                "lat": hit["latitude"],
                "lng": hit["longitude"],
                "url": hit["url"],
                "category": hit["category"],
                "address": hit["address"],
                "rating": hit["rating"],
                "rating_text": hit.get("rating_text", ""),
                "open": hit["open_now"],
                "open_text": hit.get("open_text", ""),
                "today_hours": hit.get("today_hours", ""),
            })

    tabs = [
        {
            "key": key,
            "label": label,
            "count": counts.get(key, 0),
            "url": make_url(type="" if key == "all" else key),
            "active": active_type == key,
            "more": key in MORE_TABS,
        }
        for key, label in TYPE_LABELS
    ]
    more_label = next((tab["label"] for tab in tabs if tab["more"] and tab["active"]), "")

    for name, count in category_counter.most_common(10):
        categories.append({
            "name": name,
            "count": count,
            "active": name == active_cat,
            "url": make_url(cat="" if name == active_cat else name),
        })
    if active_cat and not any(item["name"] == active_cat for item in categories):
        categories.append({
            "name": active_cat,
            "count": 0,
            "active": True,
            "url": make_url(cat=""),
        })

    has_filters = bool(
        active_cat or verified or open_only or min_rating or radius_km
        or sort != "relevance" or active_type != "all" or user_lat is not None
    )
    reset_url = make_url(
        type="", cat="", sort="", verified="", open="", rating="", radius="",
        lat="", lng="", page="",
    )
    open_url = make_url(open="" if open_only else "1")
    verified_url = make_url(verified="" if verified else "1")
    cat_all_url = make_url(cat="")

    maps_params = {"q": query}
    if active_cat:
        maps_params["cat"] = active_cat
    if min_rating:
        maps_params["rating"] = f"{min_rating:g}"
    if radius_km:
        maps_params["radius"] = f"{radius_km:g}"
    maps_url = reverse("maps_view") + "?" + urlencode(maps_params)

    start_page = {} if query else snapshot.get("start", 120, _start_page, stale=1800)
    if not query:
        if request.user.is_authenticated:
            recent_searches = list(
                SearchQuery.objects.filter(user=request.user)
                .values_list("query", flat=True)[:5]
            )

    query_time = f"{time.perf_counter() - started:.2f}".replace(".", ",")

    return render(request, "search/search.html", {
        "query": query,
        "live_url": live_url,
        "google_cse_id": settings.GOOGLE_CSE_ID,
        "results": results,
        "sections": sections,
        "ads": ads,
        "images": images,
        "images_url": make_url(type="images"),
        "strip_after": min(3, sum(1 for hit in results if hit["type"] == "web") or 3),
        "more_images_url": more_images_url,
        "ai_context": ai_context,
        "total": total,
        "counts": counts,
        "page": page,
        "pages_total": pages_total,
        "page_links": page_links,
        "prev_url": prev_url,
        "next_url": next_url,
        "query_time": query_time,
        "tabs": tabs,
        "more_label": more_label,
        "categories": categories,
        "cat_all_url": cat_all_url,
        "active_cat": active_cat,
        "active_type": active_type,
        "active_type_label": dict(TYPE_LABELS).get(active_type, "Alle"),
        "sort": sort,
        "open_only": open_only,
        "verified": verified,
        "open_url": open_url,
        "verified_url": verified_url,
        "has_filters": has_filters,
        "reset_url": reset_url,
        "has_location": user_lat is not None,
        "min_rating": min_rating,
        "radius_km": radius_km,
        "show_business_filters": active_type in ("all", "business", "place"),
        "map_user": {"lat": user_lat, "lng": user_lng} if user_lat is not None else None,
        "recent_searches": recent_searches,
        "answer": answer,
        "correction": correction,
        "related_searches": related_searches,
        "map_points": map_points,
        "knowledge": knowledge,
        "maps_url": maps_url,
        **start_page,
    })


def autocomplete(request):
    query = request.GET.get("q", "").strip()
    items = engine.autocomplete_items(query, request.user)
    return JsonResponse({
        "suggestions": [item["text"] for item in items],
        "items": items,
    })


@login_required
def history_view(request):
    history = SearchQuery.objects.filter(user=request.user)[:50]
    return render(request, "search/history.html", {"history": history})


@login_required
@require_POST
def history_delete(request, pk):
    sq = get_object_or_404(SearchQuery, pk=pk, user=request.user)
    sq.delete()
    return redirect("search_history")


# === DOMAIN VERIFICATION ===
@login_required
def verify_domain(request):
    if request.method == "POST":
        domain = clean_domain(request.POST.get("domain"))
        method = request.POST.get("method", "dns")
        if method not in ("dns", "meta", "file"):
            method = "dns"
        # The server fetches this address, so only real public host names are allowed.
        if not domain:
            messages.error(request, "Bitte gib eine gültige Domain ein, zum Beispiel meine-domain.de.")
            return redirect("verify_domain")
        if domain:
            dv, created = DomainVerification.objects.get_or_create(
                domain=domain, defaults={"owner": request.user, "method": method}
            )
            if dv.owner != request.user:
                messages.error(request, "Diese Domain ist bereits von einem anderen Konto angemeldet.")
                return redirect("verify_domain")
            return render(request, "search/verify_detail.html", {"verification": dv})

    verifications = DomainVerification.objects.filter(owner=request.user)
    return render(request, "search/verify_list.html", {"verifications": verifications})


@login_required
def verify_check(request, pk):
    import requests
    dv = get_object_or_404(DomainVerification, pk=pk, owner=request.user)

    verified = False
    if dv.method == "dns":
        try:
            import dns.resolver
            answers = dns.resolver.resolve(dv.domain, "TXT")
            for a in answers:
                if dv.token in a.to_text():
                    verified = True
                    break
        except Exception:
            pass
    elif dv.method == "meta":
        try:
            r = requests.get(f"https://{dv.domain}", timeout=10, headers={"User-Agent": "JDS-Verify/1.0"})
            if dv.token in r.text:
                verified = True
        except Exception:
            pass
    elif dv.method == "file":
        try:
            r = requests.get(f"https://{dv.domain}/jds-verify-{dv.token[:12]}.html", timeout=10, headers={"User-Agent": "JDS-Verify/1.0"})
            if dv.token in r.text:
                verified = True
        except Exception:
            pass

    if verified:
        dv.status = "verified"
        dv.verified_at = timezone.now()
        dv.save()
        _read_website(dv)

    pages = SearchIndex.objects.filter(domain__in=[dv.domain, f"www.{dv.domain}"]).defer("content")
    return render(request, "search/verify_detail.html", {
        "verification": dv, "check_result": verified, "pages": pages[:25] if dv.status == "verified" else [],
    })


def _read_website(verification):
    """Starts reading the website, at most every ten minutes."""
    if cache.add(f"search:crawl:{verification.pk}", 1, 600):
        crawler.crawl_later(verification.domain)
        return True
    return False


@login_required
@require_POST
def verify_read(request, pk):
    dv = get_object_or_404(DomainVerification, pk=pk, owner=request.user, status="verified")
    if _read_website(dv):
        messages.success(request, "Deine Website wird eingelesen. Das dauert etwa eine Minute.")
    else:
        messages.info(request, "Deine Website wurde gerade erst eingelesen. Bitte warte zehn Minuten.")
    return redirect("verify_check", pk=dv.pk)


# === ADMIN (paginated) ===
@staff_member_required(login_url="login")
def admin_index(request):
    page = int_param(request.GET.get("page"), 1, 1, 100000)
    cat = request.GET.get("cat", "")
    q = request.GET.get("q", "")

    qs = SearchIndex.objects.all()
    if cat:
        qs = qs.filter(category=cat)
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(url__icontains=q) | Q(domain__icontains=q))

    total = qs.count()
    pages = qs.order_by("-indexed_at")[(page - 1) * 30:page * 30]
    categories = SearchIndex.objects.values("category").annotate(n=Count("id")).order_by("-n")[:20]

    if request.method == "POST":
        url = request.POST.get("url")
        SearchIndex.objects.update_or_create(url=url, defaults={
            "title": request.POST.get("title", url),
            "description": request.POST.get("description", ""),
            "content": request.POST.get("content", ""),
            "category": request.POST.get("category", "Web"),
        })
        return redirect("search_admin")

    return render(request, "search/admin.html", {
        "pages": pages, "total": total, "page": page,
        "has_next": total > page * 30, "categories": categories,
        "cat": cat, "q": q,
    })


@staff_member_required(login_url="login")
@require_POST
def delete_index(request, pk):
    get_object_or_404(SearchIndex, pk=pk).delete()
    return redirect("search_admin")


@login_required
def ads_home(request):
    campaigns = AdCampaign.objects.filter(advertiser=request.user)
    wallet = Wallet.objects.get_or_create(user=request.user)[0]
    return render(request, "search/ads.html", {"campaigns": campaigns, "wallet": wallet})


def _ad_fields(request):
    """(cleaned fields, error message)"""
    def day(name):
        try:
            return parse_date(request.POST.get(name, ""))
        except ValueError:
            return None

    data = {
        "title": request.POST.get("title", "").strip()[:200],
        "description": request.POST.get("description", "").strip()[:500],
        "target_url": request.POST.get("target_url", "").strip(),
        "keywords": ad_tools.clean_keywords(request.POST.get("keywords")),
        "negative_keywords": ad_tools.clean_keywords(request.POST.get("negative_keywords")),
        "starts_on": day("starts_on"),
        "ends_on": day("ends_on"),
    }
    error = ""
    if not data["title"]:
        error = "Bitte gib einen Titel ein."
    elif not data["target_url"].startswith(("https://", "http://")) or len(data["target_url"]) > 200:
        error = "Die Ziel-URL muss mit https:// beginnen und darf höchstens 200 Zeichen haben."
    elif data["starts_on"] and data["ends_on"] and data["ends_on"] < data["starts_on"]:
        error = "Das Ende liegt vor dem Start."
    site = request.session.get("ad_site") or {}
    if site.get("url") == data["target_url"]:
        data["site_text"] = site["text"]
    return data, error


@login_required
def ads_create(request):
    wallet = Wallet.objects.get_or_create(user=request.user)[0]
    error = ""
    if request.method == "POST":
        data, error = _ad_fields(request)
        budget = decimal_param(request.POST.get("budget"))
        cpc = decimal_param(request.POST.get("cost_per_click", "0.10"))
        if error:
            pass
        elif budget is None or cpc is None or budget < 1 or cpc < Decimal("0.01") or cpc > budget:
            error = "Bitte prüfe Budget und Kosten pro Klick."
        elif not wallet.charge(budget):
            error = "Dein Guthaben reicht nicht aus. Bitte lade zuerst auf."
        else:
            AdCampaign.objects.create(advertiser=request.user, budget=budget, cost_per_click=cpc, **data)
            messages.success(request, f"Die Kampagne „{data['title']}“ läuft.")
            return redirect("ads_home")
    return render(request, "search/ads_form.html", {"wallet": wallet, "error": error, "form": request.POST})


def _change_budget(ad, budget, cpc):
    """Moves the difference between wallet and campaign. Returns an error message or ""."""
    if budget is None or cpc is None or not Decimal("0.01") <= cpc <= budget:
        return "Bitte prüfe Budget und Kosten pro Klick."
    budget, cpc = budget.quantize(Decimal("0.01")), cpc.quantize(Decimal("0.01"))
    with transaction.atomic():
        # Locked, so that clicks and other changes at the same moment are not lost.
        current = AdCampaign.objects.select_for_update().get(pk=ad.pk)
        wallet = Wallet.objects.select_for_update().get_or_create(user=ad.advertiser)[0]
        if budget < current.spent:
            return f"Davon sind schon {current.spent} € ausgegeben. Das Budget kann nicht kleiner sein."
        difference = budget - current.budget
        if difference > wallet.balance:
            return "Dein Guthaben reicht für das höhere Budget nicht aus. Bitte lade zuerst auf."
        wallet.balance -= difference
        wallet.save(update_fields=["balance"])
        # A campaign that stopped because its budget was used up goes on.
        exhausted = current.remaining_budget() < current.cost_per_click
        ad.budget, ad.cost_per_click, ad.spent = budget, cpc, current.spent
        ad.is_active = current.is_active or (exhausted and budget - current.spent >= cpc)
        ad.save(update_fields=["budget", "cost_per_click", "is_active"])
    return ""


@login_required
def ads_edit(request, pk):
    ad = get_object_or_404(AdCampaign, pk=pk, advertiser=request.user)
    error, form = "", ad
    if request.method == "POST":
        data, error = _ad_fields(request)
        error = error or _change_budget(
            ad, decimal_param(request.POST.get("budget")), decimal_param(request.POST.get("cost_per_click")))
        if error:
            form = request.POST
        else:
            if data["target_url"] != ad.target_url:
                data.setdefault("site_text", "")
            for key, value in data.items():
                setattr(ad, key, value)
            ad.save(update_fields=list(data))
            messages.success(request, "Gespeichert.")
            return redirect("ads_home")
    wallet = Wallet.objects.get_or_create(user=request.user)[0]
    return render(request, "search/ads_form.html", {"ad": ad, "wallet": wallet, "error": error, "form": form})


@login_required
@require_POST
def ads_toggle(request, pk):
    ad = get_object_or_404(AdCampaign, pk=pk, advertiser=request.user)
    if not ad.is_active and ad.remaining_budget() < ad.cost_per_click:
        messages.error(request, "Das Budget dieser Kampagne ist aufgebraucht.")
    else:
        ad.is_active = not ad.is_active
        ad.save(update_fields=["is_active"])
    return redirect("ads_home")


@login_required
@require_POST
def ads_suggest(request):
    """Reads the target page and lets the AI write the ad and its keywords."""
    def answer(status=200, **data):
        return JsonResponse(data, status=status, json_dumps_params={"ensure_ascii": False})

    url, hint = request.POST.get("url", "").strip(), request.POST.get("hint", "").strip()[:500]
    if not url.startswith(("https://", "http://")):
        return answer(400, error="Bitte gib zuerst die Ziel-URL mit https:// ein.")
    if _rate_limited(request):
        return answer(429, error="Zu viele Anfragen. Bitte versuche es später noch einmal.")
    try:
        page = fetch(url, crawler.AGENT)
    except FetchError as exc:
        return answer(400, error=str(exc))
    if page.status != 200 or not page.is_html:
        return answer(400, error="Unter dieser Adresse wurde keine Website gefunden.")
    data = metadata.read(page)
    text = metadata.summary(data)
    request.session["ad_site"] = {"url": url, "text": text}
    result, note = None, ""
    try:
        result = ad_tools.parse_suggestion("".join(
            llm.stream_chat(prompts.ad_messages(text, hint), max_tokens=900, temperature=0.4)))
    except llm.AIError as exc:
        note = str(exc)
    if not result:
        result = ad_tools.suggestion_from(data)
        note = f"{note} Die Felder kommen deshalb direkt aus den Metadaten deiner Website.".strip()
    return answer(**result, note=note, image=data["meta"].get("image", ""))


@login_required
def wallet_topup(request):
    """No payment provider is connected yet, so only demo money can be added (DEMO_WALLET)."""
    wallet = Wallet.objects.get_or_create(user=request.user)[0]
    context = {"wallet": wallet, "demo": settings.DEMO_WALLET}
    if request.method == "POST":
        amount = decimal_param(request.POST.get("amount"))
        if not settings.DEMO_WALLET:
            context["error"] = "Zahlungen sind noch nicht eingerichtet."
        elif amount is None or not 10 <= amount <= 1000:
            context["error"] = "Bitte wähle einen Betrag zwischen 10 und 1000 EUR."
        else:
            wallet.balance += amount
            wallet.save()
            context["success"] = f"{amount} EUR Demo-Guthaben hinzugefügt."
    return render(request, "search/wallet_topup.html", context)


def ad_click(request, ad_id):
    ad = get_object_or_404(AdCampaign, pk=ad_id, is_active=True)
    if ad.remaining_budget() < ad.cost_per_click:
        ad.is_active = False
        ad.save()
        return redirect(ad.target_url)
    AdCampaign.objects.filter(pk=ad.pk).update(clicks=F("clicks") + 1, spent=F("spent") + ad.cost_per_click)
    ad.refresh_from_db()
    if ad.remaining_budget() < ad.cost_per_click:
        ad.is_active = False
        ad.save(update_fields=["is_active"])
    return HttpResponseRedirect(ad.target_url)


def map_businesses():
    """All businesses with a position, for the map."""
    rows = sorted(
        (p for p in engine.business_rows() if p.latitude is not None and p.longitude is not None),
        key=lambda p: p.business_name.lower(),
    )

    businesses = []
    for profile in rows:
        rating = profile.avg_rating or 0
        services = list(profile.services.all())
        open_now = profile.is_open_now()
        businesses.append({
            "id": profile.pk,
            "name": profile.business_name,
            "url": reverse("present_profile", args=[profile.user.username]),
            "category": profile.category or "Unternehmen",
            "category_name": profile.category,
            "address": profile.address,
            "city": profile.city,
            "phone": profile.phone,
            "website": profile.website,
            "email": profile.email,
            "logo": profile.logo_url,
            "description": profile.description or profile.slogan,
            "rating": round(rating, 1) if rating else 0,
            "rating_text": f"{rating:.1f}".replace(".", ",") if rating else "",
            "reviews": profile.review_total or 0,
            "open_now": open_now,
            "open_text": "Jetzt geöffnet" if open_now else ("Geschlossen" if open_now is False else ""),
            "hours": profile.opening_hours,
            "today_hours": profile.today_hours(),
            "service_count": len(services),
            "review_snippet": (profile.latest_comment or "").strip()[:150],
            "tags": [t.strip() for t in re.split(r"[,;]", profile.tags) if t.strip()] if profile.tags else [],
            "lat": profile.latitude,
            "lng": profile.longitude,
        })
    return businesses


def map_data(request):
    """The businesses for the Android app, which brings its own page."""
    return JsonResponse({"businesses": map_businesses()})


def maps_view(request):
    query = request.GET.get("q", "").strip()
    category = request.GET.get("cat", "").strip()
    open_only = request.GET.get("open") == "1"

    try:
        min_rating = float(request.GET.get("rating", "0") or 0)
    except (TypeError, ValueError):
        min_rating = 0
    if min_rating not in (0, 3, 4, 4.5):
        min_rating = 0

    sort = request.GET.get("sort", "recommended")
    if sort not in ("recommended", "rating", "distance", "name"):
        sort = "recommended"

    businesses = map_businesses()
    category_counter = Counter(b["category_name"] for b in businesses if b["category_name"])
    categories = [
        {"name": name, "count": count}
        for name, count in category_counter.most_common(20)
    ]

    return render(request, "search/maps.html", {
        "businesses": businesses,
        "categories": categories,
        "initial_q": query,
        "initial_open": open_only,
        "transit_url": settings.TRANSIT_API_URL,
        "initial": {
            "q": query,
            "cat": category,
            "to": request.GET.get("to", ""),
            "at": request.GET.get("at", ""),
            "name": request.GET.get("name", "")[:200],
            "open": open_only,
            "rating": min_rating,
            "sort": sort,
        },
    })


@csrf_exempt  # anonymous and limited per address; the Android app has no token
def map_reports(request):
    """GET ?box=south,west,north,east: the reports there. POST kind, lat, lng, heading: a new one."""
    if request.method == "POST":
        kind = request.POST.get("kind", "")
        lat = reports.number(request.POST.get("lat"), -90, 90)
        lng = reports.number(request.POST.get("lng"), -180, 180)
        heading = reports.number(request.POST.get("heading"), 0, 360)
        if kind not in reports.LIFETIME or lat is None or lng is None:
            return JsonResponse({"error": "Die Meldung ist unvollständig."}, status=400)
        if reports.too_many(request):
            return JsonResponse({"error": "Das waren viele Meldungen. Bitte warte etwas."}, status=429)
        report = reports.add(request, kind, lat, lng, None if heading is None else round(heading) % 360)
        return JsonResponse({"report": reports.as_dict(report)})
    box = [reports.number(value, -180, 180) for value in request.GET.get("box", "").split(",")]
    if len(box) != 4 or None in box:
        return JsonResponse({"error": "Der Kartenausschnitt fehlt."}, status=400)
    return JsonResponse({"reports": reports.inside(*box)})


@csrf_exempt
@require_POST
def map_report_vote(request, pk):
    report = get_object_or_404(reports.active(), pk=pk)
    if reports.too_many(request):
        return JsonResponse({"error": "Das waren viele Meldungen. Bitte warte etwas."}, status=429)
    report = reports.vote(request, report, request.POST.get("there") == "1")
    return JsonResponse({"active": report.expires_at > timezone.now()})


def privacy_view(request):
    return render(request, "core/privacy.html")


def dns_guide(request):
    return render(request, "search/dns_guide.html")


def robots_view(request):
    sitemap_url = site_url(request) + reverse("root_sitemap")
    content = "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /search/admin/",
        "Disallow: /api/v1/",
        # Result pages: not wanted by Google, and every visit would use up the web search quota.
        "Disallow: /search/?",
        "Disallow: /search/autocomplete/",
        "",
        f"Sitemap: {sitemap_url}",
        "",
    ])
    return HttpResponse(content, content_type="text/plain; charset=utf-8")


def llms_view(request):
    """Short overview for AI systems (llmstxt.org)."""
    site = site_url(request)
    pages = [
        ("search_home", "Suche", "Webseiten, Unternehmen, Produkte und News"),
        ("present_home", "Unternehmen", "Profile mit Adresse, Öffnungszeiten und Bewertungen"),
        ("maps_view", "Maps", "Unternehmen auf der Karte"),
        ("marketplace_home", "Marktplatz", "Produkte von Nutzern"),
        ("jdai_home", "JDAI", "KI-Assistent mit Open-Source-Modellen"),
        ("translate", "Übersetzer", "Texte übersetzen"),
        ("insights_home", "Insights", "Besucherstatistik und SEO-Prüfung für Websites"),
        ("api_docs", "API", "Schnittstelle für Entwickler"),
        ("privacy", "Datenschutz und Impressum", "Betreiber und Umgang mit Daten"),
    ]
    lines = ["# JDS Search", "", f"> {FAQ[0][1]}", "", "## Bereiche", ""]
    lines += [f"- [{name}]({site}{reverse(url)}): {text}" for url, name, text in pages]
    lines += ["", "## Fragen und Antworten", ""]
    for question, answer in FAQ:
        lines += [f"### {question}", "", answer, ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def sitemap_view(request):
    host = site_url(request)
    entries = []

    def add(location, lastmod=None):
        if location:
            entries.append((location, lastmod))

    for name in [
        "landing", "search_home", "jdai_home", "maps_view", "present_home", "marketplace_home",
        "translate", "news", "insights_home", "api_docs", "privacy",
    ]:
        add(host + reverse(name))

    profiles = (
        BusinessProfile.objects.filter(is_published=True)
        .exclude(user__username__startswith=DEMO_PREFIX)
        .select_related("user")
        .order_by("business_name")[:5000]
    )
    for profile in profiles:
        add(
            host + reverse("present_profile", args=[profile.user.username]),
            profile.updated_at.strftime("%Y-%m-%d"),
        )

    products = (
        Product.objects.filter(is_active=True)
        .exclude(seller__username__startswith=DEMO_PREFIX)
        .order_by("-created_at")[:5000]
    )
    for product in products:
        add(host + reverse("product_detail", args=[product.pk]), product.created_at.strftime("%Y-%m-%d"))

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for location, lastmod in entries:
        xml += f"  <url><loc>{xml_escape(location)}</loc>"
        if lastmod:
            xml += f"<lastmod>{xml_escape(lastmod)}</lastmod>"
        xml += "</url>\n"
    xml += "</urlset>"
    return HttpResponse(xml, content_type="application/xml")
