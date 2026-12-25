import hashlib
import html
import logging
import re
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


def _clean_snippet(value):
    """Plain text: some providers return HTML, others Markdown."""
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or "")).replace("\\", "")
    value = re.sub(r"\[+\.*\d*\]+(\(\S*\))?", " ", value)  # footnotes such as [1], cut out text as [...]
    value = re.sub(r"!?\[([^\[\]]*)\]\([^()\s]*\)", r"\1", value)  # links and images
    value = re.sub(r"^\s*[-*+>](?=\s)", " ", value, flags=re.M)
    value = re.sub(r"(^|\s)(#{1,6}|\|)(?=\s)", " ", value)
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


def _brave_search(query, count):
    params = {
        "q": query,
        "count": min(max(count, 1), 20),
        "country": getattr(settings, "BRAVE_SEARCH_COUNTRY", "DE"),
        "search_lang": getattr(settings, "BRAVE_SEARCH_LANG", "de"),
        "ui_lang": "de-DE",
        "safesearch": "moderate",
        "text_decorations": "false",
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
        })
    return results


def _exa_search(query, count):
    response = requests.post(
        getattr(settings, "EXA_SEARCH_ENDPOINT", "https://api.exa.ai/search"),
        json={
            "query": query,
            "numResults": min(max(count, 1), 20),
            "userLocation": "DE",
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
        })
    return results


def _tavily_search(query, count):
    response = requests.post(
        "https://api.tavily.com/search",
        json={"query": query[:400], "max_results": min(max(count, 1), 20), "search_depth": "basic",
              "country": "germany"},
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


def search_web(query, count=10):
    """Return live web results, or [] when no provider is configured or all calls fail."""
    query = (query or "").strip()
    if not query or not is_configured():
        return []

    cache_key = "jds:web-search:" + hashlib.sha256(
        f"{settings.BRAVE_SEARCH_LANG}:{count}:{query.lower()}".encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    search = {"brave": _brave_search, "tavily": _tavily_search, "exa": _exa_search}
    for provider in configured():
        pause = f"jds:web-search:pause:{provider}"
        if cache.get(pause):
            continue
        try:
            results = [item for item in search[provider](query, count) if _readable(item, query)]
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as exc:
            # No query in the log: it is personal data.
            code = getattr(getattr(exc, "response", None), "status_code", "")
            logger.warning("Web search with %s failed: %s %s", provider, type(exc).__name__, code)
            cache.set(pause, True, 60)
            continue
        cache.set(cache_key, results, settings.WEB_SEARCH_CACHE_TTL)
        return results
    return []
