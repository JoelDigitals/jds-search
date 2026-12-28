import difflib
import logging
import math
import re
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.db import connections
from django.db.models import Avg, Count, OuterRef, Subquery
from django.db.models.functions import Left
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from core.news_data import NEWS_ARTICLES
from marketplace.models import Product
from present.models import BusinessProfile, BusinessReview
from . import snapshot
from . import web_search as live_search
from .models import SearchIndex, SearchQuery

logger = logging.getLogger(__name__)

# Live web results are fetched while the database is being searched.
_live_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="live-search")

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
    if value.isascii():
        return value
    value = unicodedata.normalize("NFKD", value)
    # Looking at every different character once is much faster than at every character.
    for char in set(value):
        if unicodedata.combining(char):
            value = value.replace(char, "")
    return value


def _tokens(normalized):
    return [token for token in re.split(r"[^a-z0-9]+", normalized) if len(token) > 1]


def tokenize(value):
    return _tokens(normalize_text(value))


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


def _similar(word, token):
    if abs(len(token) - len(word)) > 2:
        return False
    # Cheap upper limit of the ratio; it spares most tokens the slow comparison.
    if 2 * sum(char in word for char in token) < 0.82 * (len(word) + len(token)):
        return False
    return difflib.SequenceMatcher(None, word, token).ratio() >= 0.82


def similar_tokens(word, tokens):
    """The tokens that could be a misspelling of the word."""
    if len(word) < 5:
        return frozenset()
    return frozenset(token for token in tokens if _similar(word, token))


def prepare_document(title, fields):
    """The part of the scoring that does not depend on the query: (title, fields, tokens)."""
    title = normalize_text(title)
    fields = [(normalize_text(value), weight, label) for value, weight, label in fields]
    return title, fields, frozenset(_tokens(" ".join([title, *(value for value, _weight, _label in fields)])))


def score_document(title, fields, query_lower, words):
    return score_prepared(prepare_document(title, fields), query_lower, words)


def score_prepared(document, query_lower, words, similar=None):
    """similar: {word: similar tokens of all documents}, to compare every token only once."""
    title_norm, normalized_fields, tokens = document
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
            candidates = similar[word] if similar is not None else similar_tokens(normalize_text(word), tokens)
            if not tokens.isdisjoint(candidates):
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


# Tabs that search certain websites only.
SPECIAL_SITES = {
    "video": ("youtube.com", "vimeo.com", "dailymotion.com", "ardmediathek.de", "zdf.de"),
    "short": ("youtube.com/shorts", "tiktok.com", "instagram.com/reel"),
    "news": ("tagesschau.de", "spiegel.de", "zeit.de", "faz.net", "sueddeutsche.de", "n-tv.de", "welt.de",
             "zdfheute.de", "heise.de", "dw.com", "stern.de", "t-online.de"),
    "product": ("amazon.de", "otto.de", "ebay.de", "idealo.de", "kaufland.de", "mediamarkt.de", "etsy.com",
                "zalando.de", "galaxus.de", "ikea.com", "lidl.de", "thomann.de"),
    "forum": ("reddit.com", "gutefrage.net", "stackoverflow.com", "computerbase.de", "motor-talk.de",
              "chefkoch.de/forum", "quora.com", "hardwareluxx.de/community"),
}


def video_info(url):
    """{"thumb", "short"} if the address belongs to a single video, else None."""
    match = re.search(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)([\w-]{11})", url)
    if match:
        return {"thumb": f"https://i.ytimg.com/vi/{match.group(1)}/hqdefault.jpg", "short": "/shorts/" in url}
    if re.search(r"tiktok\.com/@[^/]+/video/\d|instagram\.com/(?:[^/]+/)?reels?/[\w-]{5}", url):
        return {"thumb": "", "short": True}
    if re.search(r"vimeo\.com/(?:channels/\w+/)?\d+|dailymotion\.com/video/|ardmediathek\.de/video/|zdf\.de/(?:play|video)", url):
        return {"thumb": "", "short": False}
    return None


def business_rows():
    """Published businesses with services, rating and latest review."""
    return snapshot.get("businesses", 60, _load_businesses)


def _load_businesses():
    latest_review = BusinessReview.objects.filter(profile=OuterRef("pk")).order_by("-created_at")
    return list(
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


def collect_business_hits(query_lower, words, user_lat=None, user_lng=None):
    hits = []
    now = timezone.now()
    for profile in business_rows():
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
                reverse("maps_view") + f"?to={profile.latitude},{profile.longitude}&"
                + urlencode({"name": profile.business_name})
            )
            if user_lat is not None and user_lng is not None:
                distance = haversine_km(user_lat, user_lng, profile.latitude, profile.longitude)
                hit["distance_km"] = distance
                hit["distance_text"] = f"{distance:.1f} km".replace(".", ",")

        hits.append(hit)
    return hits


def web_index():
    """([(page, prepared document)], all tokens) of the local web index."""
    return snapshot.get("web", 3600, _load_web_index, stale=86400)


def _load_web_index():
    rows = (
        SearchIndex.objects.annotate(text=Left("content", 4000))
        .defer("content")
        .order_by("-indexed_at")[:5000]
    )
    pages = [_indexed(row) for row in rows]
    return pages, set().union(*(document[2] for _row, document in pages))


def _indexed(row):
    """(page, prepared document)"""
    document = prepare_document(row.title, [
        (row.description, 14, "Beschreibung"),
        (row.text, 3, "Inhalt"),
        (row.keywords, 16, "Schlagwörter"),
        (row.category, 18, "Kategorie"),
        (row.domain, 8, "Domain"),
        (row.meta.get("site_name"), 8, "Website"),
        (row.meta.get("address"), 8, "Adresse"),
        (row.meta.get("author"), 6, "Autor"),
        (" ".join(row.meta.get("questions", [])), 6, "Fragen"),
    ])
    row.text = (row.text or "")[:220]
    return row, document


@receiver([post_save, post_delete], sender=SearchIndex, dispatch_uid="search_page_changed")
def page_changed(sender, instance, signal, **kwargs):
    """Puts one changed page into the index in memory. The crawler changes many in a row."""
    if not settings.SEARCH_SNAPSHOTS:
        return
    if not snapshot.has("web"):
        snapshot.clear("web")  # it may be loading right now, without this change
        return
    new = None
    if signal is post_save:
        page = SearchIndex.objects.annotate(text=Left("content", 4000)).defer("content").filter(pk=instance.pk).first()
        new = page and _indexed(page)

    def change(value):
        pages, tokens = value
        place = next((number for number, (row, _document) in enumerate(pages) if row.pk == instance.pk), None)
        rest = [entry for number, entry in enumerate(pages) if number != place]
        if new:
            rest.insert(place or 0, new)  # new pages come first
            tokens = tokens | new[1][2]
        return rest, tokens

    snapshot.modify("web", change)


def collect_web_hits(query, query_lower, words, live_results=()):
    pages, tokens = web_index()
    similar = {word: similar_tokens(normalize_text(word), tokens) for word in words}

    hits = []
    by_url = {}
    for row, document in pages:
        score, matched, reasons = score_prepared(document, query_lower, words, similar)
        if score <= 0:
            continue
        if row.is_verified:
            score += 12
        if row.page_rank:
            score += min(row.page_rank, 5)

        meta = row.meta
        day = meta.get("modified") or meta.get("published")
        by_url[row.url] = hit = {
            "type": "web",
            "title": row.title,
            "url": row.url,
            "description": row.description or row.text,
            "category": row.category or "Web",
            "domain": row.domain,
            "verified": row.is_verified,
            "score": max(score, 1),
            "rating": meta.get("rating") or 0,
            "rating_text": f"{meta['rating']:.1f}".replace(".", ",") if meta.get("rating") else "",
            "reviews": meta.get("reviews") or 0,
            "price_text": f"{meta['price']:.2f}".replace(".", ",") if meta.get("price") else "",
            "currency": {"EUR": "€", "USD": "$"}.get(meta.get("currency"), meta.get("currency", "")),
            "site_name": meta.get("site_name", ""),
            "author": meta.get("author", ""),
            "date": "{2}.{1}.{0}".format(*day.split("-")) if day else row.indexed_at.strftime("%d.%m.%Y"),
            "sort_ts": row.indexed_at.timestamp(),
            "has_location": False,
            "matched_terms": sorted(matched),
            "match_reasons": reasons[:3],
            "special": "news" if meta.get("news") else "",
            "images": [meta["image"]] if meta.get("image") else [],
            "favicon": meta.get("favicon") or (f"https://{row.domain}/favicon.ico" if row.domain else ""),
        }
        hits.append(hit)

    for index, item in enumerate(live_results):
        url = (item.get("url") or "").strip()
        if not url:
            continue
        if url in by_url:
            by_url[url]["images"] = by_url[url]["images"] or item.get("images") or []
            continue
        by_url[url] = hit = {
            "type": "web",
            "title": item.get("title") or item.get("domain") or url,
            "url": url,
            "description": item.get("description") or "",
            "category": "Web",
            "domain": item.get("domain") or "",
            "verified": False,
            "score": max(95 - index * 1.5, 1),
            "rating": 0,
            "reviews": 0,
            "date": item.get("age") or "Live",
            "sort_ts": timezone.now().timestamp() - index,
            "has_location": False,
            "provider": item.get("provider") or "Live-Web",
            "matched_terms": [],
            "match_reasons": ["Live-Websuche"],
            "images": item.get("images") or [],
            "favicon": item.get("favicon") or "",
        }
        hits.append(hit)

    for hit in hits:
        hit["video"] = video_info(hit["url"])
        thumb = hit["video"] and (hit["video"]["thumb"] or next(iter(hit["images"]), ""))
        if thumb:
            hit["video"]["thumb"] = thumb
    return hits


def product_rows():
    return snapshot.get("products", 60, lambda: list(
        Product.objects.filter(is_active=True)
        .select_related("category", "seller")
        .order_by("-created_at")[:300]
    ))


def collect_product_hits(query_lower, words):
    hits = []
    for product in product_rows():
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


class Search:
    """What was typed, split into words and commands: "exact text", -without, site:, -site:, filetype:"""

    COMMAND = re.compile(r'(-?)"([^"]+)"|(-?)(site|filetype|ext):(\S+)|(?<!\S)-([^\s"-]\S*)', re.I)

    def __init__(self, query):
        self.phrases, self.without, self.sites, self.not_sites, self.filetype = [], [], [], [], ""

        def take(match):
            minus, phrase, no, command, value, word = match.groups()
            if phrase:
                (self.without if minus else self.phrases).append(normalize_text(phrase))
                return " " if minus else f" {phrase} "
            if word:
                self.without.append(normalize_text(word))
            elif command.lower() == "site":
                host = re.sub(r"^https?://|^www\.|/.*$", "", value.lower())
                (self.not_sites if no else self.sites).append(host)
            else:
                self.filetype = value.lower().lstrip(".")
            return " "

        words = self.COMMAND.sub(take, query)
        self.text = " ".join(words.split()) or " ".join(self.sites) or query
        self.commands = bool(self.phrases or self.without or self.sites or self.not_sites or self.filetype)
        # The provider understands quotes; the websites are handed over separately.
        self.web = " ".join([self.text if not self.phrases else re.sub(r"-?\b(site|filetype|ext):\S+", "", query, flags=re.I),
                             f"filetype:{self.filetype}" if self.filetype else ""]).strip()

    def fits(self, hit):
        if not self.commands:
            return True
        text = normalize_text(f"{hit['title']} {hit['description']}")
        host = (hit.get("domain") or "").lower().removeprefix("www.")

        def among(sites):
            return any(host == site or host.endswith("." + site) for site in sites)

        return not (
            any(re.search(rf"\b{re.escape(word)}", text) for word in self.without if word)
            or (self.sites and (hit["type"] != "web" or not among(self.sites))) or among(self.not_sites)
            or (self.filetype and not hit["url"].lower().split("?")[0].endswith("." + self.filetype))
            # The provider has checked the whole page, here is only a part of it.
            or (not hit.get("provider") and any(phrase not in text for phrase in self.phrases))
        )


def collect_hits(query, user_lat=None, user_lng=None, live=True, batches=1, special="", only=(), since="", web_query=""):
    """special: key of SPECIAL_SITES; the live results then come from these websites only.

    only, since: see web_search.search_web. web_query: text for the provider if it differs.
    """
    query_lower = normalize_text(query)
    words = query_words(query)
    if not words:
        return []
    pending = None
    if live and live_search.is_configured():
        options = {"since": since} if since else {}
        asked = web_query or query
        if special or only:
            pending = _live_pool.submit(live_search.search_web, asked, 20, only=only or SPECIAL_SITES[special], **options)
        else:
            pending = _live_pool.submit(live_search.search_batches, asked, batches=batches, **options)
    business_hits = collect_business_hits(query_lower, words, user_lat, user_lng)
    product_hits = collect_product_hits(query_lower, words)
    hits = collect_web_hits(query, query_lower, words, pending.result() if pending else [])
    for hit in hits:
        if special and hit.get("provider"):
            hit["special"] = special
    hits.extend(business_hits)
    hits.extend(product_hits)
    hits.extend(collect_news_hits(query_lower, words))
    return hits


def collect_images(hits):
    """Pictures of the web hits: first one per page, then the second ones and so on."""
    images = []
    seen = set()
    web = [hit for hit in hits if hit.get("images")]
    for position in range(max((len(hit["images"]) for hit in web), default=0)):
        for hit in web:
            url = hit["images"][position] if position < len(hit["images"]) else ""
            if url and url not in seen:
                seen.add(url)
                images.append({"src": url, "title": hit["title"], "page": hit["url"], "domain": hit["domain"]})
    return images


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


def _load_vocabulary():
    """Words that a misspelled query may be corrected to."""
    words = set()
    for row, _document in web_index()[0][:300]:
        words.update(tokenize(row.title))
    for profile in business_rows()[:200]:
        for text in (profile.business_name, profile.category, profile.tags):
            words.update(tokenize(text))
        for service in profile.services.all():
            words.update(tokenize(service.name))
    return words


def find_correction(query):
    query = query.strip()
    if not query:
        return None

    candidates = snapshot.get("vocabulary", 600, _load_vocabulary)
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

    if not query and user is not None and user.is_authenticated:
        for past in SearchQuery.objects.filter(user=user).values_list("query", flat=True)[:30]:
            add(past, "Verlauf")
        return items[:8]
    if len(query) < 2:
        return items

    needle = query.lower()

    def contains(*texts):
        return any(needle in (text or "").lower() for text in texts)

    businesses = business_rows()
    found = [p for p in businesses if contains(p.business_name, p.category, p.tags, p.address)]
    for profile in found[:6]:
        meta = " · ".join(part for part in [profile.category, profile.city] if part)
        add(profile.business_name, "Unternehmen", meta)

    services = [
        (service.name, profile.business_name)
        for profile in businesses for service in profile.services.all()
        if contains(service.name, service.description)
    ]
    for name, business_name in services[:4]:
        add(name, "Leistung", business_name)

    for product in [p for p in product_rows() if contains(p.name, p.description)][:4]:
        category = product.category.name if product.category else "Marktplatz"
        add(product.name, "Produkt", f"{category} · {product.price:.2f} €".replace(".", ","))

    for category in list(dict.fromkeys(p.category for p in businesses if contains(p.category)))[:4]:
        add(category, "Kategorie")

    needle_norm = normalize_text(query)
    city_counter = Counter(p.city for p in businesses if p.city and needle_norm in normalize_text(p.city))
    for city, count in city_counter.most_common(3):
        add(city, "Ort", f"{count} Unternehmen")

    titles = (re.split(r" [–—|·•:-] ", row.title)[0] for row, _document in web_index()[0] if needle in row.title.lower())
    for title in list(dict.fromkeys(title for title in titles if needle in title.lower() and len(title) <= 60))[:5]:
        add(title, "")

    if user is not None and user.is_authenticated:
        own = SearchQuery.objects.filter(user=user, query__icontains=query)
        past = [text for text in dict.fromkeys(own.values_list("query", flat=True)[:20])][:4]
        items = [item for item in items if item["text"] not in past]
        items[:0] = [{"text": text, "type": "Verlauf", "meta": ""} for text in past]

    return items[:10]


def warm_up():
    """Load the search data in advance, so the first visitor after a start does not wait."""
    try:
        web_index()
        business_rows()
        product_rows()
    except Exception:
        logger.exception("Loading the search data in advance failed")
    finally:
        connections.close_all()
