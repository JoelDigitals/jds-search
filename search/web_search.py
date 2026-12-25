import html
import logging
import re
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


def _clean_snippet(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(html.unescape(value).split())[:500]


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
            "age": item.get("age", ""),
            "provider": "Brave",
        })
    return results


def _exa_search(query, count):
    response = requests.post(
        getattr(settings, "EXA_SEARCH_ENDPOINT", "https://api.exa.ai/search"),
        json={
            "query": query,
            "numResults": min(max(count, 1), 20),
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
            "age": item.get("publishedDate", ""),
            "provider": "Exa",
        })
    return results


def provider_name():
    preferred = getattr(settings, "WEB_SEARCH_PROVIDER", "brave").lower()
    brave = bool(getattr(settings, "BRAVE_SEARCH_API_KEY", ""))
    exa = bool(getattr(settings, "EXA_API_KEY", ""))

    if preferred == "exa" and exa:
        return "exa"
    if preferred == "brave" and brave:
        return "brave"
    if brave:
        return "brave"
    if exa:
        return "exa"
    return ""


def is_configured():
    return bool(provider_name())


def search_web(query, count=10):
    """Return live web results, or [] when no provider is configured or the call fails."""
    query = (query or "").strip()
    if not query or not is_configured():
        return []

    provider = provider_name()
    cache_key = f"jds:web-search:{provider}:{getattr(settings, 'BRAVE_SEARCH_LANG', 'de')}:{count}:{query.lower()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        if provider == "exa":
            results = _exa_search(query, count)
        else:
            results = _brave_search(query, count)
    except requests.RequestException:
        logger.exception("Live web search failed for query=%r provider=%s", query, provider)
        return []
    except (ValueError, KeyError):
        logger.exception("Live web search returned an invalid payload for query=%r", query)
        return []

    cache.set(cache_key, results, getattr(settings, "WEB_SEARCH_CACHE_TTL", 600))
    return results
