"""Reads everything a website says about itself: meta tags, Open Graph, Twitter, schema.org, links and headings."""
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from insights.audit import _schemas, types_of

DECORATION = ["script", "style", "nav", "footer", "header", "noscript", "template", "svg", "form"]


def _clean(value, limit=300):
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value") or value.get("url") or ""
    if isinstance(value, list):
        value = ", ".join(filter(None, (_clean(item, limit) for item in value)))
    return " ".join(str(value if value is not None else "").split())[:limit]


def _link(base, value):
    """https addresses only: browsers block or warn about anything else."""
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl") or ""
    try:
        url = urljoin(base, str(value or "").strip())
    except ValueError:
        return ""
    return url if url.startswith("https://") and len(url) < 1000 else ""


def _number(value):
    match = re.search(r"\d+(?:[.,]\d+)?", str(value or ""))
    return float(match.group().replace(",", ".")) if match else None


def _day(value):
    match = re.match(r"\d{4}-\d\d-\d\d", str(value or ""))
    return match.group() if match else ""


def _address(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    if not isinstance(value, dict):
        return _clean(value, 200)
    place = f"{_clean(value.get('postalCode'))} {_clean(value.get('addressLocality'))}".strip()
    return ", ".join(part for part in (_clean(value.get("streetAddress")), place) if part)[:200]


def split_keywords(text):
    return [part for part in (" ".join(p.split()) for p in re.split(r"[,;\n]", text or "")) if part]


def read(page):
    """page: insights.fetch.Page. Returns a dict; empty values are left out of data["meta"]."""
    soup = BeautifulSoup(page.text, "html.parser")
    metas, tags = {}, []
    for tag in soup.find_all("meta"):
        name = (tag.get("name") or tag.get("property") or tag.get("itemprop") or tag.get("http-equiv") or "").lower()
        content = _clean(tag.get("content"), 1000)
        if not name or not content:
            continue
        metas.setdefault(name, content)
        if name in ("article:tag", "video:tag", "book:tag"):
            tags.append(content)
    schemas, _broken = _schemas(soup)

    def meta(*names):
        return next((metas[name] for name in names if metas.get(name)), "")

    def schema(*keys, kinds=""):
        for item in schemas:
            if kinds and not any(re.search(kinds, kind) for kind in types_of(item)):
                continue
            for key in keys:
                if item.get(key):
                    return item[key]
        return ""

    icons = {}
    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        if rel in ("icon", "shortcut icon", "apple-touch-icon"):
            icons.setdefault(rel, _link(page.url, link["href"]))
    canonical = soup.find("link", rel="canonical", href=True)
    news_tag = soup.find("script", src=re.compile(r"/static/js/news\.js(\?|$)"))
    robots = ",".join([metas.get("robots", ""), metas.get("jdscrawler", ""), page.headers.get("x-robots-tag", "")]).lower()
    links = [a["href"] for a in soup.find_all("a", href=True) if "nofollow" not in (a.get("rel") or [])]
    title = _clean(soup.title.get_text() if soup.title else "", 500)
    language = _clean(soup.html.get("lang") if soup.html else "") or meta("og:locale", "content-language")
    headings = [_clean(tag.get_text(" "), 120) for tag in soup.find_all(["h1", "h2"])]

    # Many shops leave out the type of the offer inside the product.
    offers = schema("offers")
    offers = offers[0] if isinstance(offers, list) and offers else offers
    offers = offers if isinstance(offers, dict) else {}
    offer = (schema("price", "lowPrice", kinds="Offer") or offers.get("price") or offers.get("lowPrice")
             or meta("product:price:amount", "og:price:amount"))
    ratings = "AggregateRating"
    rating, best = _number(schema("ratingValue", kinds=ratings)), _number(schema("bestRating", kinds=ratings)) or 5
    details = {
        "site_name": meta("og:site_name", "application-name") or _clean(schema("name", kinds="^WebSite$")),
        "image": _link(page.url, meta("og:image:secure_url", "og:image", "twitter:image", "twitter:image:src")
                       or schema("image", "thumbnailUrl")),
        "image_alt": meta("og:image:alt", "twitter:image:alt"),
        "favicon": next(filter(None, icons.values()), ""),
        "language": language[:2].lower(),
        "author": _clean(meta("author", "article:author")) or _clean(schema("author")),
        "published": _day(meta("article:published_time", "date", "datepublished", "dc.date") or schema("datePublished")),
        "modified": _day(meta("article:modified_time", "og:updated_time", "last-modified") or schema("dateModified")),
        "section": meta("article:section"),
        "kind": meta("og:type"),
        "types": sorted({kind for item in schemas for kind in types_of(item)})[:20],
        "price": _number(offer),
        "currency": _clean(schema("priceCurrency", kinds="Offer") or offers.get("priceCurrency")
                           or meta("product:price:currency"), 3),
        "rating": round(rating / best * 5, 1) if rating and best else None,
        "reviews": int(_number(schema("reviewCount", "ratingCount", kinds=ratings)) or 0),
        "phone": _clean(schema("telephone"), 60),
        "address": _address(schema("address")),
        "theme": meta("theme-color")[:30],
        "questions": [_clean(item.get("name"), 200) for item in schemas if "Question" in types_of(item)][:8],
    }

    # The website carries the news tag of JDS, and this page is an article.
    article = details["kind"] == "article" or details["published"] or re.search(
        r"(Article|BlogPosting)\b", " ".join(details["types"]))
    if news_tag and article:
        details["news"] = True

    for tag in soup(DECORATION):
        tag.decompose()
    text = _clean((soup.body or soup).get_text(" "), 10000)
    keywords = split_keywords(", ".join([
        meta("keywords"), meta("news_keywords"), *tags, _clean(schema("keywords"), 500), details["section"],
    ]))
    return {
        "title": title or meta("og:title", "twitter:title") or _clean(schema("headline", "name"), 500)
        or next(iter(headings), "") or urlsplit(page.url).hostname,
        "description": meta("description", "og:description", "twitter:description")
        or _clean(schema("description"), 1000) or text[:200],
        "keywords": list(dict.fromkeys(word[:80] for word in keywords))[:40],
        "headings": [heading for heading in headings if heading][:20],
        "text": text,
        "canonical": _link(page.url, canonical["href"]) if canonical else "",
        "noindex": "noindex" in robots or "none" in robots.split(","),
        "links": [] if "nofollow" in robots or "none" in robots.split(",") else links,
        "meta": {key: value for key, value in details.items() if value},
    }


def summary(data):
    """Short text about a page, for the AI and for matching ads."""
    meta = data["meta"]
    parts = [
        ("Titel", data["title"]), ("Beschreibung", data["description"]), ("Schlagwörter", ", ".join(data["keywords"])),
        ("Website", meta.get("site_name")), ("Art", ", ".join(meta.get("types", []))),
        ("Adresse", meta.get("address")), ("Überschriften", "; ".join(data["headings"])),
        ("Text", data["text"][:1500]),
    ]
    return "\n".join(f"{label}: {value}" for label, value in parts if value)[:4000]
