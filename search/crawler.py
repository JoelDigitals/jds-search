"""Fills the web index. Respects robots.txt and noindex, and never reaches the internal network."""
import hashlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from django.core.cache import cache
from django.db import connections

from insights.audit import parse_robots
from insights.fetch import FetchError, fetch

from . import metadata
from .models import CrawlLog, DomainVerification, SearchIndex

logger = logging.getLogger(__name__)

AGENT = "Mozilla/5.0 (compatible; JDSCrawler/3.0; +https://jds-search.de)"
CATEGORY_RULES = [
    (["wikipedia.org", "wiki"], "Wissen"),
    (["github.com", "gitlab.com", "stackoverflow.com", "pypi.org", "npmjs.com", "python.org", "django"], "Entwicklung"),
    (["amazon.", "ebay.", "etsy.com", "zalando", "shop", "store"], "Shopping"),
    (["spiegel.de", "zeit.de", "tagesschau.de", "bbc.com", "cnn.com", "news"], "Nachrichten"),
    (["youtube.com", "netflix.com", "spotify.com", "twitch.tv"], "Entertainment"),
    ([".gov", "bundesregierung", "bundestag", "verwaltung"], "Regierung"),
    (["university", "universit", ".edu", "hochschule", "schule"], "Bildung"),
    (["krankenhaus", "klinik", ".med", "gesundheit", "arzt"], "Gesundheit"),
    (["hotel", "restaurant", "gastro", "tourismus", "reise"], "Tourismus"),
    (["microsoft.com", "apple.com", "google.", "meta.com", "openai.com", "tesla"], "Technologie"),
    (["volkswagen", "bmw.de", "mercedes", "audi.de", "auto"], "Automobil"),
    (["bank", "finanz", "versicherung", "sparkasse", "volksbank"], "Finanzen"),
]


def classify(domain, meta=None):
    types = " ".join((meta or {}).get("types", []))
    if "NewsArticle" in types:
        return "Nachrichten"
    if "Product" in types:
        return "Shopping"
    for words, category in CATEGORY_RULES:
        if any(word in domain for word in words):
            return category
    return "Deutschland" if domain.endswith(".de") else "Web"


def _host(url):
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def _verified(host):
    parts = host.split(".")
    names = [".".join(parts[index:]) for index in range(len(parts) - 1)]
    return DomainVerification.objects.filter(domain__in=[*names, "www." + host], status="verified").exists()


def index_page(url):
    """(entry or None, reason, links of the page)"""
    page = fetch(url, AGENT)
    if page.status != 200:
        return None, f"HTTP {page.status}", []
    if not page.is_html:
        return None, "keine HTML-Seite", []
    data = metadata.read(page)
    links = [link for link in (_absolute(page.url, href) for href in data["links"]) if link]
    address = page.url.split("#")[0]
    if data["canonical"] and _host(data["canonical"]) == _host(address):
        address = data["canonical"].split("#")[0]
    if data["noindex"]:
        SearchIndex.objects.filter(url__in=[url, address]).delete()
        return None, "noindex", links
    if len(address) > SearchIndex._meta.get_field("url").max_length:
        return None, "Adresse zu lang", links
    host = _host(address)
    verified = _verified(host)
    if not verified:
        data["meta"].pop("news", None)
    entry, _created = SearchIndex.objects.update_or_create(url=address, defaults={
        "title": data["title"], "description": data["description"], "content": data["text"],
        "keywords": ", ".join(dict.fromkeys(data["keywords"] + data["headings"]))[:2000],
        "meta": data["meta"], "domain": urlsplit(address).netloc.lower(), "category": classify(host, data["meta"]),
        "is_verified": verified,
    })
    return entry, "", links


def _absolute(base, href):
    try:
        url = urljoin(base, href.strip()).split("#")[0]
        return url if urlsplit(url).scheme in ("http", "https") else ""
    except ValueError:
        return ""


def crawl(starts, depth=1, limit=50, delay=1.0, same_site=False, report=lambda text: None):
    """Returns the indexed entries."""
    queue, seen, rules, entries, tried = [(url, 0) for url in starts], set(), {}, [], 0
    hosts = {_host(url) for url in starts}
    while queue and len(entries) < limit and tried < limit * 4:
        url, level = queue.pop(0)
        if url.rstrip("/") in seen or (same_site and _host(url) not in hosts):
            continue
        seen.add(url.rstrip("/"))
        tried += 1
        started, error, entry, links = time.monotonic(), "", None, []
        try:
            root = "{0.scheme}://{0.netloc}".format(urlsplit(url))
            if root not in rules:
                try:
                    rules[root] = parse_robots(fetch(root + "/robots.txt", AGENT))
                except FetchError:
                    rules[root] = parse_robots(None)
            if rules[root].can_fetch("JDSCrawler", url):
                entry, error, links = index_page(url)
            else:
                error = "robots.txt"
        except FetchError as exc:
            error = str(exc)
        except Exception as exc:
            logger.exception("Crawling failed")
            error = type(exc).__name__
        if entry:
            entries.append(entry)
        CrawlLog.objects.create(
            url=url[:2000], status_code=200 if entry else None, pages_indexed=int(bool(entry)), error=error,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        report(f"[{len(entries)}] {entry.title[:70] if entry else error}  {url[:100]}")
        if level < depth:
            queue += [(link, level + 1) for link in list(dict.fromkeys(links))[:25] if link.rstrip("/") not in seen]
        if queue:
            time.sleep(delay)
    return entries


_news_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="news")


def news_ping(url):
    """A website with the news tag reports an article. True if it is going to be read."""
    host = _host(url)
    if urlsplit(url).scheme not in ("http", "https") or len(url) > 2000 or not host or not _verified(host):
        return False
    if not cache.add("news:url:" + hashlib.sha256(url.encode()).hexdigest(), 1, 6 * 3600):
        return False
    hour = f"news:host:{host}"
    cache.add(hour, 0, 3600)
    if cache.incr(hour) > 60:
        return False
    _news_pool.submit(_read_article, url)
    return True


def _read_article(url):
    try:
        index_page(url)
    except FetchError as exc:
        logger.info("News article not readable: %s", exc)
    except Exception:
        logger.exception("Reading a news article failed")
    finally:
        connections.close_all()


def latest_news(limit=12):
    """Newest articles of confirmed websites with the news tag."""
    rows = SearchIndex.objects.filter(meta__news=True, is_verified=True).defer("content").order_by("-indexed_at")[:200]
    return sorted(rows, key=lambda row: row.meta.get("published", ""), reverse=True)[:limit]


def crawl_later(domain):
    """Reads a confirmed website in the background."""
    def run():
        try:
            crawl([f"https://{domain}/"], depth=2, limit=25, delay=0.5, same_site=True)
        except Exception:
            logger.exception("Reading a confirmed website failed")
        finally:
            connections.close_all()

    threading.Thread(target=run, daemon=True).start()
