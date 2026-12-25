import difflib
import math
import re
import unicodedata
from collections import Counter
from datetime import timedelta

from django.db.models import Avg, Count, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone

from core.news_data import NEWS_ARTICLES
from marketplace.models import Product
from present.models import BusinessProfile, BusinessReview, BusinessService, city_from_address
from . import web_search as live_search
from .models import SearchIndex, SearchQuery

SEARCH_SYNONYMS = {
    "restaurant": {"pizzeria", "bistro", "gaststaette", "essen", "italiener", "kueche", "lokal"},
    "pizza": {"pizzeria", "italiener", "steinofen"},
    "cafe": {"kaffee", "fruehstueck", "kuchen", "baeckerei", "roesterei"},
    "kaffee": {"cafe", "roesterei", "bohnen"},
    "baeckerei": {"brot", "broetchen", "backwaren", "cafe", "sauerteig"},
    "brot": {"baeckerei", "sauerteig", "broetchen"},
    "arzt": {"praxis", "hausarzt", "medizin", "sprechstunde", "gesundheit"},
    "praxis": {"arzt", "therapie", "sprechstunde", "gesundheit"},
    "friseur": {"salon", "haarschnitt", "frisur", "styling", "coloration"},
    "handwerker": {"elektriker", "werkstatt", "installateur", "monteur", "reparatur", "service"},
    "werkstatt": {"handwerker", "kfz", "auto", "reparatur", "inspektion"},
    "auto": {"kfz", "werkstatt", "autohaus", "fahrzeug"},
    "hotel": {"uebernachtung", "zimmer", "unterkunft", "rezeption"},
    "anwalt": {"kanzlei", "rechtsanwalt", "beratung", "recht"},
    "software": {"agentur", "webentwicklung", "programmierung", "it", "cloud", "api"},
    "fitness": {"yoga", "pilates", "training", "studio", "sport", "ruecken"},
    "yoga": {"fitness", "pilates", "entspannung", "atempause"},
    "blumen": {"floristik", "strauss", "pflanzen", "geschenk"},
    "apotheke": {"medikamente", "gesundheit", "beratung"},
    "physiotherapie": {"therapie", "gesundheit", "bewegung", "ruecken"},
    "steuer": {"steuerberater", "buchhaltung", "finanzen", "beratung"},
    "foto": {"fotograf", "fotostudio", "fotos", "portrait"},
    "werbung": {"marketing", "agentur", "branding", "social"},
    "fahrrad": {"rad", "velo", "fahrradwerkstatt", "reifen"},
    "reise": {"reisebuero", "urlaub", "staedtereise", "beratung"},
    "it": {"software", "support", "netzwerk", "computer"},
}


def normalize_text(value):
    value = str(value or "").lower()
    value = value.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    value = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def tokenize(value):
    return [token for token in re.split(r"[^a-z0-9]+", normalize_text(value)) if len(token) > 1]


STOPWORDS = {
    "in", "im", "der", "die", "das", "und", "am", "an", "auf", "fuer", "mit",
    "von", "zu", "bei", "the", "and", "of", "near", "me", "mir", "ich",
}


def query_words(query):
    return [
        token for token in dict.fromkeys(tokenize(query))
        if token not in STOPWORDS
    ]


def _build_synonyms():
    mapping = {}
    for key, values in SEARCH_SYNONYMS.items():
        key = normalize_text(key)
        mapping.setdefault(key, set()).add(key)
        for value in values:
            value = normalize_text(value)
            mapping[key].add(value)
            mapping.setdefault(value, set()).add(key)
    return mapping


SYNONYMS = _build_synonyms()


def word_variants(word):
    base = normalize_text(word)
    variants = set(SYNONYMS.get(base, set()))
    variants.add(base)
    if base.endswith("s") and base[:-1] in SYNONYMS:
        variants.update(SYNONYMS[base[:-1]])
    return variants


def haversine_km(lat1, lon1, lat2, lon2):
    radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _fuzzy_token(word, tokens):
    if len(word) < 5:
        return None
    for token in tokens:
        if abs(len(token) - len(word)) > 2:
            continue
        if difflib.SequenceMatcher(None, word, token).ratio() >= 0.82:
            return token
    return None


def score_document(title, fields, query_lower, words):
    title_norm = normalize_text(title)
    joined = " ".join([str(title or "")] + [str(value or "") for value, _weight, _label in fields])
    tokens = set(tokenize(joined))
    exact = normalize_text(query_lower).strip()

    score = 0
    matched = set()
    reasons = []

    if exact:
        if title_norm == exact:
            score += 120
            reasons.append("Titel exakt")
        elif title_norm.startswith(exact):
            score += 70
            reasons.append("Titel")
        elif exact in title_norm:
            score += 45
            reasons.append("Titel")

    normalized_fields = [(normalize_text(value), weight, label) for value, weight, label in fields]

    for word in words:
        variants = word_variants(word)
        hit = False

        if any(variant in title_norm for variant in variants):
            score += 18
            matched.add(word)
            hit = True
            if "Titel" not in reasons:
                reasons.append("Titel")

        for value_norm, weight, label in normalized_fields:
            if value_norm and any(variant in value_norm for variant in variants):
                score += weight
                matched.add(word)
                hit = True
                if label not in reasons:
                    reasons.append(label)
                break

        if not hit:
            token = _fuzzy_token(normalize_text(word), tokens)
            if token:
                score += 5
                matched.add(word)
                if "Ähnlich" not in reasons:
                    reasons.append("Ähnlich")

    coverage = len(matched) / max(1, len(words))
    if len(words) == 1:
        if coverage < 1:
            return 0, set(), []
    elif coverage < 0.75:
        return 0, set(), []

    score += int(coverage * 34)
    return score, matched, reasons


def _service_matches(services, words):
    matches = []
    for service in services:
        haystack = normalize_text(f"{service.name} {service.description}")
        if any(any(variant in haystack for variant in word_variants(word)) for word in words):
            matches.append(service.name)
    return matches[:3]


def collect_business_hits(query_lower, words, user_lat=None, user_lng=None):
    latest_review = BusinessReview.objects.filter(profile=OuterRef("pk")).order_by("-created_at")
    rows = (
        BusinessProfile.objects.filter(is_published=True)
        .select_related("user")
        .prefetch_related("services")
        .annotate(
            avg_rating=Avg("reviews__rating"),
            review_total=Count("reviews", distinct=True),
            latest_comment=Subquery(latest_review.values("comment")[:1]),
            latest_author=Subquery(latest_review.values("author__username")[:1]),
        )
        .order_by("-updated_at")[:500]
    )

    hits = []
    now = timezone.now()
    for profile in rows:
        services = list(profile.services.all())
        fields = [
            (profile.slogan, 22, "Slogan"),
            (profile.description, 10, "Beschreibung"),
            (profile.category, 26, "Kategorie"),
            (profile.tags, 20, "Tags"),
            (profile.address, 12, "Adresse"),
            (profile.service_area, 10, "Gebiet"),
            (profile.website, 6, "Website"),
        ]
        for service in services:
            fields.append((service.name, 26, "Leistung"))
            fields.append((service.description, 8, "Leistung"))

        score, matched, reasons = score_document(
            profile.business_name, fields, query_lower, words
        )
        if score <= 0:
            continue

        rating = profile.avg_rating or 0
        reviews = profile.review_total or 0
        if rating:
            score += min(int(rating * 4), 20)
        if reviews:
            score += min(reviews, 6)

        has_location = profile.latitude is not None and profile.longitude is not None
        city = profile.city
        tag_list = (
            [tag.strip() for tag in re.split(r"[,;]", profile.tags) if tag.strip()]
            if profile.tags
            else []
        )
        service_matches = _service_matches(services, words)
        today_hours = profile.today_hours()
        open_now = profile.is_open_now()
        badges = []
        if rating >= 4.5 and reviews >= 2:
            badges.append("Top bewertet")
        if profile.created_at >= now - timedelta(days=45):
            badges.append("Neu")
        tags_lower = profile.tags.lower()
        if "notdienst" in tags_lower or "24h" in tags_lower:
            badges.append("Notdienst")
        if profile.inquiry_url:
            badges.append("Anfrage möglich")

        hit = {
            "type": "business",
            "title": profile.business_name,
            "url": reverse("present_profile", args=[profile.user.username]),
            "description": profile.description or profile.slogan,
            "category": profile.category or "Unternehmen",
            "domain": (profile.website or "").replace("https://", "").replace("http://", "").strip("/"),
            "verified": False,
            "score": max(score, 1),
            "rating": rating,
            "rating_text": f"{rating:.1f}".replace(".", ",") if rating else "",
            "reviews": reviews,
            "date": profile.updated_at.strftime("%d.%m.%Y"),
            "sort_ts": profile.updated_at.timestamp(),
            "created_ts": profile.created_at.timestamp(),
            "has_location": has_location,
            "latitude": profile.latitude,
            "longitude": profile.longitude,
            "address": profile.address,
            "city": city,
            "phone": profile.phone,
            "email": profile.email,
            "website": profile.website,
            "hours": profile.opening_hours,
            "special_hours": profile.special_hours,
            "today_hours": today_hours,
            "service_area": profile.service_area,
            "open_now": open_now,
            "open_text": "Jetzt geöffnet" if open_now else ("Geschlossen" if open_now is False else ""),
            "tag_list": tag_list,
            "logo": profile.logo_url,
            "inquiry_url": profile.inquiry_url,
            "distance_km": None,
            "distance_text": "",
            "service_count": len(services),
            "service_matches": service_matches,
            "review_snippet": (profile.latest_comment or "").strip()[:180],
            "review_author": profile.latest_author or "",
            "badges": badges,
            "match_reasons": reasons[:3],
            "matched_terms": sorted(matched),
        }

        if has_location:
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


def collect_web_hits(query, query_lower, words, live=True):
    rows = SearchIndex.objects.only(
        "id", "url", "title", "description", "content", "category", "domain",
        "is_verified", "page_rank", "indexed_at",
    ).order_by("-indexed_at")[:500]

    hits = []
    seen_urls = set()
    for row in rows:
        fields = [
            (row.description, 14, "Beschreibung"),
            ((row.content or "")[:4000], 3, "Inhalt"),
            (row.category, 18, "Kategorie"),
            (row.domain, 8, "Domain"),
        ]
        score, matched, reasons = score_document(row.title, fields, query_lower, words)
        if score <= 0:
            continue
        if row.is_verified:
            score += 12
        if row.page_rank:
            score += min(row.page_rank, 5)

        seen_urls.add(row.url)
        hits.append({
            "type": "web",
            "title": row.title,
            "url": row.url,
            "description": row.description or (row.content or "")[:220],
            "category": row.category or "Web",
            "domain": row.domain,
            "verified": row.is_verified,
            "score": max(score, 1),
            "rating": 0,
            "reviews": 0,
            "date": row.indexed_at.strftime("%d.%m.%Y"),
            "sort_ts": row.indexed_at.timestamp(),
            "has_location": False,
            "matched_terms": sorted(matched),
            "match_reasons": reasons[:3],
        })

    for index, item in enumerate(live_search.search_web(query, count=10) if live else []):
        url = (item.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        hits.append({
            "type": "web",
            "title": item.get("title") or item.get("domain") or url,
            "url": url,
            "description": item.get("description") or "",
            "category": "Web",
            "domain": item.get("domain") or "",
            "verified": False,
            "score": 95 - index * 2,
            "rating": 0,
            "reviews": 0,
            "date": item.get("age") or "Live",
            "sort_ts": timezone.now().timestamp() - index,
            "has_location": False,
            "provider": item.get("provider") or "Live-Web",
            "matched_terms": [],
            "match_reasons": ["Live-Websuche"],
        })

    return hits


def collect_product_hits(query_lower, words):
    rows = (
        Product.objects.filter(is_active=True)
        .select_related("category", "seller")
        .order_by("-created_at")[:300]
    )

    hits = []
    for product in rows:
        category = product.category.name if product.category else "Marktplatz"
        fields = [
            (product.description, 14, "Beschreibung"),
            (category, 10, "Kategorie"),
            (product.seller.username, 5, "Verkäufer"),
        ]
        score, matched, reasons = score_document(product.name, fields, query_lower, words)
        if score <= 0:
            continue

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
            "matched_terms": sorted(matched),
            "match_reasons": reasons[:3],
        })
    return hits


def collect_news_hits(query_lower, words):
    hits = []
    now_ts = timezone.now().timestamp()
    for index, article in enumerate(NEWS_ARTICLES):
        fields = [
            (article.get("snippet"), 12, "Beschreibung"),
            (article.get("source"), 8, "Quelle"),
        ]
        score, matched, reasons = score_document(article["title"], fields, query_lower, words)
        if score <= 0:
            continue
        hits.append({
            "type": "news",
            "title": article["title"],
            "url": article["url"],
            "description": article["snippet"],
            "category": article.get("category") or "News",
            "domain": article["source"],
            "verified": False,
            "score": score,
            "rating": 0,
            "reviews": 0,
            "date": article["time"],
            "sort_ts": now_ts - index * 28800,
            "has_location": False,
            "source": article["source"],
            "matched_terms": sorted(matched),
            "match_reasons": reasons[:3],
        })
    return hits


def collect_hits(query, user_lat=None, user_lng=None, live=True):
    query_lower = normalize_text(query)
    words = query_words(query)
    if not words:
        return []
    hits = []
    hits.extend(collect_web_hits(query, query_lower, words, live))
    hits.extend(collect_business_hits(query_lower, words, user_lat, user_lng))
    hits.extend(collect_product_hits(query_lower, words))
    hits.extend(collect_news_hits(query_lower, words))
    return hits


def build_ai_answer(query, hits, business_hit, business_hits=None):
    if not query or not hits:
        return None

    parts = []
    facts = []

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
        if business_hit.get("today_hours"):
            sentence += f" Heute: {business_hit['today_hours']}."
        if business_hit.get("distance_text"):
            sentence += f" Entfernung: {business_hit['distance_text']}."
        parts.append(sentence)

        if business_hit.get("address"):
            parts.append(f"Adresse: {business_hit['address']}.")
        if business_hit.get("phone"):
            parts.append(f"Telefon: {business_hit['phone']}.")

        if business_hit.get("today_hours"):
            facts.append(f"Heute {business_hit['today_hours']}")
        if business_hit["rating"]:
            facts.append(f"{business_hit['rating_text']} von 5 ({business_hit['reviews']} Bewertungen)")
        if business_hit.get("service_matches"):
            facts.append("Leistung: " + ", ".join(business_hit["service_matches"]))
        if business_hit.get("distance_text"):
            facts.append(business_hit["distance_text"])

        others = [
            hit for hit in (business_hits or [])
            if hit.get("title") != name
        ][:2]
        if others:
            parts.append(
                "Weitere passende Unternehmen: "
                + ", ".join(f"{hit['title']} ({hit['category']})" for hit in others)
                + "."
            )

    web_hit = next((hit for hit in hits if hit["type"] == "web"), None)
    if web_hit and not business_hit:
        snippet = (web_hit["description"] or "").strip()[:180]
        if snippet:
            parts.append(f"Im Web findest du dazu: {web_hit['title']} – {snippet}")
        else:
            parts.append(f"Passende Webseite: {web_hit['title']} ({web_hit['domain']}).")
    elif not business_hit:
        top = hits[0]
        parts.append(f"Das relevanteste Ergebnis zu „{query}“ ist {top['title']}.")

    sources = []
    for hit in hits:
        if len(sources) >= 3:
            break
        if hit.get("url") and hit["url"] != "#":
            sources.append({
                "title": hit["title"],
                "url": hit["url"],
                "label": hit.get("domain") or hit.get("category") or "",
            })

    return {"text": " ".join(parts), "facts": facts[:4], "sources": sources}


def build_related_searches(query, category_counter):
    related = []
    seen = {normalize_text(query)}

    def add(term):
        term = (term or "").strip()
        key = normalize_text(term)
        if term and key not in seen:
            seen.add(key)
            related.append(term)

    for category, _count in category_counter.most_common(4):
        if category in ("Web", "News", "Unternehmen"):
            continue
        add(category)
        if normalize_text(category) not in normalize_text(query):
            add(f"{category} {query}")

    for suffix in ["Bewertungen", "Öffnungszeiten", "in der Nähe", "Erfahrungen", "Angebote"]:
        add(f"{query} {suffix}")

    return related[:8]


def find_correction(query):
    query = query.strip()
    if not query:
        return None

    candidates = set()
    for title in SearchIndex.objects.values_list("title", flat=True)[:300]:
        candidates.update(tokenize(title))
    for name in BusinessProfile.objects.filter(is_published=True).values_list("business_name", flat=True)[:200]:
        candidates.update(tokenize(name))
    for category in BusinessProfile.objects.exclude(category="").values_list("category", flat=True)[:120]:
        candidates.update(tokenize(category))
    for tags in BusinessProfile.objects.exclude(tags="").values_list("tags", flat=True)[:200]:
        candidates.update(tokenize(tags))
    for service in BusinessService.objects.values_list("name", flat=True)[:300]:
        candidates.update(tokenize(service))

    candidates.discard("")
    corrected = []
    for word in query.split():
        base = normalize_text(word)
        if len(base) < 4 or base in candidates:
            corrected.append(word)
            continue
        matches = difflib.get_close_matches(base, candidates, n=1, cutoff=0.8)
        if matches:
            replacement = matches[0]
            if word[:1].isupper():
                replacement = replacement.capitalize()
            corrected.append(replacement)
        else:
            corrected.append(word)

    result = " ".join(corrected)
    if normalize_text(result) != normalize_text(query):
        return result
    return None


def autocomplete_items(query, user=None):
    query = query.strip()
    items = []
    seen = set()

    def add(text, kind, meta=""):
        text = (text or "").strip()
        key = normalize_text(text)
        if not text or key in seen:
            return
        seen.add(key)
        items.append({"text": text, "type": kind, "meta": meta})

    if len(query) < 2:
        return items

    for profile in (
        BusinessProfile.objects.filter(is_published=True)
        .filter(
            Q(business_name__icontains=query)
            | Q(category__icontains=query)
            | Q(tags__icontains=query)
            | Q(address__icontains=query)
        )
        .select_related("user")[:6]
    ):
        meta = " · ".join(part for part in [profile.category, profile.city] if part)
        add(profile.business_name, "Unternehmen", meta)

    for service in (
        BusinessService.objects.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )
        .select_related("profile")[:4]
    ):
        add(service.name, "Leistung", service.profile.business_name)

    for product in (
        Product.objects.filter(is_active=True)
        .filter(Q(name__icontains=query) | Q(description__icontains=query))
        .select_related("category")[:4]
    ):
        category = product.category.name if product.category else "Marktplatz"
        add(product.name, "Produkt", f"{category} · {product.price:.2f} €".replace(".", ","))

    for category in (
        BusinessProfile.objects.filter(is_published=True, category__icontains=query)
        .values_list("category", flat=True)
        .distinct()[:4]
    ):
        add(category, "Kategorie")

    city_counter = Counter()
    needle = normalize_text(query)
    for address in BusinessProfile.objects.filter(is_published=True).values_list("address", flat=True):
        city = city_from_address(address)
        if city and needle in normalize_text(city):
            city_counter[city] += 1
    for city, count in city_counter.most_common(3):
        add(city, "Ort", f"{count} Unternehmen")

    if user is not None and user.is_authenticated:
        own = SearchQuery.objects.filter(user=user, query__icontains=query)
        for past in own.values_list("query", flat=True)[:4]:
            add(past, "Verlauf")

    return items[:10]
