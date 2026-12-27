import hashlib
import html
import logging
import re
from datetime import timedelta
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

SINCE_DAYS = {"day": 1, "week": 7, "month": 31, "year": 366}


def _clean_snippet(value):
    """Plain text: some providers return HTML, others Markdown."""
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or "")).replace("\\", "")
    value = re.sub(r"\[+\.*\d*\]+(\(\S*\))?", " ", value)  # footnotes such as [1], cut out text as [...]
    value = re.sub(r"!?\[([^\[\]]*)\]\([^()\s]*\)", r"\1", value)  # links and images
    value = re.sub(r"^\s*[-*+>](?=\s)", " ", value, flags=re.M)
    value = re.sub(r"(^|\s)(#{1,6}|\|)(?=\s)", " ", value)
    value = re.sub(r"\|?(\s*:?-{3,}:?\s*\|)+", " ", value)  # line below a table header
    value = re.sub(r"\*\*|__|`", "", value)
    return " ".join(value.split())[:500]


def _date(value):
    """"2026-06-15T00:00:00Z" -> "15.06.2026"; other texts such as "2 days ago" stay."""
    match = re.match(r"(\d{4})-(\d\d)-(\d\d)", value or "")
    return "{2}.{1}.{0}".format(*match.groups()) if match else value or ""


def _readable(result, query):
    """False for pages in another script (such as Japanese) when the query uses Latin letters."""
    foreign = r"[\u0370-\u1fff\u2e80-\ud7ff\uf900-\ufaff]"
    return bool(re.search(foreign, query)) or len(re.findall(foreign, result["title"] + result["description"])) < 20


def _secure(url):
    """Only https: the browser would block or warn about anything else."""
    return url if isinstance(url, str) and url.startswith("https://") and len(url) < 1000 else ""


def _pictures(values):
    """Usable picture addresses of a page, without logos and other decoration."""
    found = {}
    for value in values or []:
        url = _secure(value.get("url") if isinstance(value, dict) else value)
        path = urlparse(url).path.lower()
        if path and not re.search(r"\.(svg|ico)$|logo|icon|sprite|pixel|avatar|badge|banner|placeholder|blank", path):
            found.setdefault(path, url)
    return list(found.values())[:6]


def _brave_search(query, count, batch=0, exclude=(), only=(), since=""):
    params = {
        "q": query + (" " + " OR ".join(f"site:{domain}" for domain in only) if only else ""),
        "count": min(max(count, 1), 20),
        "offset": batch,
        "country": getattr(settings, "BRAVE_SEARCH_COUNTRY", "DE"),
        "search_lang": getattr(settings, "BRAVE_SEARCH_LANG", "de"),
        "ui_lang": "de-DE",
        "safesearch": "moderate",
        "text_decorations": "false",
        **({"freshness": f"p{since[0]}"} if since else {}),
    }
    response = requests.get(
        getattr(settings, "BRAVE_SEARCH_ENDPOINT", "https://api.search.brave.com/res/v1/web/search"),
        params=params,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": settings.BRAVE_SEARCH_API_KEY,
        },
        timeout=getattr(settings, "WEB_SEARCH_TIMEOUT", 8),
    )
    response.raise_for_status()
    payload = response.json()

    results = []
    for item in payload.get("web", {}).get("results", [])[:count]:
        url = item.get("url", "")
        if not url:
            continue
        results.append({
            "title": (item.get("title") or urlparse(url).netloc)[:500],
            "url": url,
            "description": _clean_snippet(item.get("description")),
            "domain": urlparse(url).netloc.lower(),
            "age": _date(item.get("age")),
            "provider": "Brave",
            "images": _pictures([(item.get("thumbnail") or {}).get("src")]),
            "favicon": _secure((item.get("meta_url") or {}).get("favicon")),
        })
    return results


def _exa_search(query, count, batch=0, exclude=(), only=(), since=""):
    response = requests.post(
        getattr(settings, "EXA_SEARCH_ENDPOINT", "https://api.exa.ai/search"),
        json={
            "query": query,
            "numResults": min(max(count, 1), 20),
            "userLocation": "DE",
            **({"excludeDomains": list(exclude)} if exclude else {}),
            **({"includeDomains": list(only)} if only else {}),
            **({"startPublishedDate": (timezone.now() - timedelta(days=SINCE_DAYS[since])).isoformat()} if since else {}),
            "contents": {"text": {"maxCharacters": 500}},
        },
        headers={
            "Content-Type": "application/json",
            "x-api-key": settings.EXA_API_KEY,
        },
        timeout=getattr(settings, "WEB_SEARCH_TIMEOUT", 8),
    )
    response.raise_for_status()
    payload = response.json()

    results = []
    for item in payload.get("results", [])[:count]:
        url = item.get("url", "")
        if not url:
            continue
        results.append({
            "title": (item.get("title") or urlparse(url).netloc)[:500],
            "url": url,
            "description": _clean_snippet(item.get("text") or item.get("summary") or ""),
            "domain": urlparse(url).netloc.lower(),
            "age": _date(item.get("publishedDate")),
            "provider": "Exa",
            "images": _pictures([item.get("image")]),
            "favicon": _secure(item.get("favicon")),
        })
    return results


def _tavily_search(query, count, batch=0, exclude=(), only=(), since=""):
    response = requests.post(
        "https://api.tavily.com/search",
        json={"query": query[:400], "max_results": min(max(count, 1), 20), "search_depth": "basic",
              "country": "germany", "include_images": True, "include_favicon": True,
              **({"exclude_domains": list(exclude)} if exclude else {}),
              **({"include_domains": list(only)} if only else {}),
              **({"time_range": since} if since else {})},
        headers={"Authorization": f"Bearer {settings.TAVILY_API_KEY}"},
        timeout=settings.WEB_SEARCH_TIMEOUT,
    )
    response.raise_for_status()

    results = []
    for item in response.json().get("results", [])[:count]:
        url = item.get("url", "")
        if not url.startswith(("https://", "http://")):
            continue
        results.append({
            "title": (item.get("title") or urlparse(url).netloc)[:500],
            "url": url,
            "description": _clean_snippet(item.get("content")),
            "domain": urlparse(url).netloc.lower(),
            "age": "",
            "provider": "Tavily",
            "images": _pictures(item.get("images")),
            "favicon": _secure(item.get("favicon")),
        })
    return results


def configured():
    """Usable providers, the preferred one (WEB_SEARCH_PROVIDER) first."""
    keys = {
        "brave": settings.BRAVE_SEARCH_API_KEY,
        "tavily": settings.TAVILY_API_KEY,
        "exa": settings.EXA_API_KEY,
    }
    names = [name for name, key in keys.items() if key]
    return sorted(names, key=lambda name: name != settings.WEB_SEARCH_PROVIDER)


def provider_name():
    return next(iter(configured()), "")


def is_configured():
    return bool(configured())


def search_batches(query, count=20, batches=1, **options):
    """Live web results of several calls; every further call leaves out the domains already found."""
    results = []
    for batch in range(batches):
        found = search_web(query, count, batch, sorted({item["domain"] for item in results})[:100], **options)
        if not found:
            break
        results += found
    return results


def _cache_key(query, count, batch, only, since=""):
    return "jds:web-search:" + hashlib.sha256(
        f"{settings.BRAVE_SEARCH_LANG}:{count}:{batch}:{','.join(only)}:{since and since + ':'}{query.lower()}".encode()
    ).hexdigest()


def is_ready(query, count=20, batches=1, only=(), since=""):
    """True when the live results of these calls are known already, so that nobody has to wait for a provider."""
    query = (query or "").strip()
    if not query or not is_configured():
        return True
    for batch in range(batches):
        found = cache.get(_cache_key(query, count, batch, only, since))
        if found is None:
            return False
        if not found:
            break  # no further calls after an empty one
    return True


def search_web(query, count=10, batch=0, exclude=(), only=(), since=""):
    """Return live web results, or [] when no provider is configured or all calls fail.

    only: domains to search in. since: key of SINCE_DAYS, for pages from this time only.
    """
    query = (query or "").strip()
    if not query or not is_configured():
        return []

    cache_key = _cache_key(query, count, batch, only, since)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    search = {"brave": _brave_search, "tavily": _tavily_search, "exa": _exa_search}
    for provider in configured():
        pause = f"jds:web-search:pause:{provider}"
        if cache.get(pause):
            continue
        try:
            results = [item for item in search[provider](query, count, batch, exclude, only, since) if _readable(item, query)]
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as exc:
            # No query in the log: it is personal data.
            code = getattr(getattr(exc, "response", None), "status_code", "")
            logger.warning("Web search with %s failed: %s %s", provider, type(exc).__name__, code)
            cache.set(pause, True, 60)
            continue
        cache.set(cache_key, results, settings.WEB_SEARCH_CACHE_TTL)
        return results
    return []
