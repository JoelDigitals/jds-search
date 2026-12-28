import re

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import Resolver404, resolve
from django.utils.crypto import constant_time_compare


SUBDOMAIN_CONFIG = {
    "main": {"name": "JDS Search", "template": "core/landing.html", "url_name": "landing"},
    "search": {"name": "JDS Search", "template": "search/search.html", "url_name": "search_home", "prefix": "/search/"},
    "mail": {"name": "JDS Mail", "template": "mail_app/mail_subdomain.html", "url_name": "mail_home", "prefix": "/mail/"},
    "planner": {"name": "JDS Planer", "template": "planner/planner.html", "url_name": "planner_home", "prefix": "/planner/"},
    "marketplace": {"name": "JDS Marketplace", "template": "marketplace/marketplace.html", "url_name": "marketplace_home", "prefix": "/marketplace/"},
    "jdai": {"name": "JDAI", "template": "jdai/chat_subdomain.html", "url_name": "jdai_home", "prefix": "/jdai/"},
    "insights": {"name": "JDS Insights", "template": "insights/start.html", "url_name": "insights_home", "prefix": "/insights/"},
    "present": {"name": "JDS Present", "template": "present/present_home.html", "url_name": "present_home", "prefix": "/present/"},
    "translate": {"name": "JDS Translate", "template": "core/translate.html", "url_name": "translate", "prefix": "/translate/"},
    "news": {"name": "JDS News", "template": "core/news.html", "url_name": "news", "prefix": "/news/"},
    "notes": {"name": "JDS Notizen", "template": "notes/notes.html", "url_name": "notes_home", "prefix": "/notes/"},
    "maps": {"name": "JDS Maps", "template": "search/maps.html", "url_name": "maps_view", "prefix": "/search/maps/"},
    "ads": {"name": "JDS Ads", "template": "search/ads.html", "url_name": "ads_home", "prefix": "/search/ads/"},
    "auth": {"name": "JDS Konto", "template": "core/login.html", "url_name": "login"},
    "api": {"name": "JDS Developers", "template": "api/home.html", "url_name": "api_docs", "prefix": "/api/"},
}

# Always reachable regardless of subdomain restriction (auth flow, admin, static).
SHARED_PATHS = (
    "/login/", "/app/", "/password/", "/register/", "/logout/", "/admin/", "/favicon.ico", "/static/",
    "/oauth/", "/.well-known/", "/news/ping/", "/jdai/assist/", "/jdai/status/", "/insights/collect/",
)

BASE_DOMAINS = ("lvh.me", "jds-search.de", "localhost")  # mail.localhost:8000 works without any setup


def get_subdomain(host):
    host = host.lower().split(":")[0]
    for known in BASE_DOMAINS:
        if host == known:
            return "main"
        if host.endswith("." + known):
            return host[: -len("." + known)]
    if host in ("localhost", "127.0.0.1"):
        return "main"
    parts = host.split(".")
    return parts[0] if len(parts) > 1 else "main"


# These paths belong to the whole site, even where a service could read them as a name (/present/<name>/).
RESERVED = {config["prefix"].split("/")[1] for config in SUBDOMAIN_CONFIG.values() if "prefix" in config} | {
    "", "admin", "app", "console", "developer", "developers", "favicon.ico", "home", "impressum", "login", "logout", "nutzungsbedingungen", "oauth", "password", "profile", "register",
    "static", ".well-known", "robots.txt", "sitemap.xml", "llms.txt",
}
# Shown on settings.AUTH_HOST, whatever page asked for them.
AUTH_PATHS = ("/login/", "/register/", "/password/", "/oauth/authorize/")
LINKS = re.compile(r'((?:href|action|data-post|data-next)=")(/[^"]*)')
# Links a visitor clicks. Forms and scripts stay on the page's own address.
ANCHORS = re.compile(r'(<a\s(?:[^>]*?\s)?href=")(/[^"]*)')
# /search/maps/ belongs to Maps, not to the search: the longest path decides.
SERVICES = sorted(((config["prefix"], name) for name, config in SUBDOMAIN_CONFIG.items() if "prefix" in config),
                  key=lambda service: -len(service[0]))


def _exists(path):
    for candidate in (path, path + "/"):  # CommonMiddleware adds a missing slash
        try:
            resolve(candidate)
            return True
        except Resolver404:
            pass
    return False


def short_path(path, prefix):
    """/mail/compose/ -> /compose/ on mail.jds-search.de. Other addresses stay as they are."""
    if not path.startswith(prefix) or path.startswith(SHARED_PATHS):
        return path
    rest = path[len(prefix):]
    name = re.split(r"[/?#]", rest, maxsplit=1)[0]
    return path if name and name in RESERVED else "/" + rest


def service_address(path, request, subdomain):
    """/mail/compose/ -> https://mail.jds-search.de/compose/, for links from one JDS service to another."""
    for prefix, name in SERVICES:
        if path.startswith(prefix):
            short = short_path(path, prefix)
            on_main = name in settings.MAIN_SERVICES
            if name == subdomain or on_main and subdomain == "main" \
                    or not on_main and (short == path or not {name, "*"} & settings.SUBDOMAIN_LINKS):
                break
            host = request.get_host().lower()
            base = next((known for known in BASE_DOMAINS if re.search(rf"(^|\.){re.escape(known)}(:\d+)?$", host)), None)
            if not base:
                break
            if on_main:
                return f"{request.scheme}://{host[host.rindex(base):]}{path}"
            return f"{request.scheme}://{name}.{host[host.rindex(base):]}/{short.lstrip('/')}"
    return path


def auth_address(request, prefix):
    """The sign-in page on the auth subdomain, leading back to the page the visitor came from."""
    query = request.GET.copy()
    if not request.path.startswith("/oauth/"):
        target = query.get("next") or ("/" if prefix else "")
        if target.startswith("/") and not target.startswith("//"):
            query["next"] = f"https://{request.get_host()}{short_path(target, prefix) if prefix else target}"
    return f"https://{settings.AUTH_HOST}{request.path}" + (f"?{query.urlencode()}" if query else "")


CRAWLER = re.compile(r"(?<!cu)bot\b|crawler|spider|slurp|meta-externalagent", re.I)  # Cubot makes phones
PROBE = re.compile(r"/\.(?!well-known/)|\.(php\d?|aspx?|jsp|cgi|env|sql|bak)$|/wp-(admin|includes|content|login)", re.I)


def is_crawler(request):
    return bool(CRAWLER.search(request.headers.get("User-Agent", "")))


class CrawlerMiddleware:
    """Turns away crawlers from searches and scanners looking for security holes, before they cost any time.

    Every search page links to dozens of others, so crawlers never come to an end there. robots.txt says the same.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if PROBE.search(request.path):
            return HttpResponse("Nicht gefunden", status=404, content_type="text/plain; charset=utf-8")
        if ("q" in request.GET or "/ads/click/" in request.path or request.path.startswith("/click/")) \
                and is_crawler(request):
            return HttpResponse("Suchergebnisse sind laut robots.txt nicht für Crawler gedacht.", status=403,
                                content_type="text/plain; charset=utf-8")
        return self.get_response(request)


class CloudflareMiddleware:
    """The worker calls the address of Render; the page the visitor opened is in its headers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = request.headers.get("X-JDS-Key", "")
        if settings.JDS_PROXY_KEY and constant_time_compare(key, settings.JDS_PROXY_KEY):
            request.META["HTTP_HOST"] = request.headers.get("X-JDS-Host", "")
            request.META["HTTP_X_FORWARDED_FOR"] = request.headers.get("X-JDS-IP", "")
        return self.get_response(request)


class SubdomainRoutingMiddleware:
    """Shows a service on its subdomain without its path: mail.jds-search.de/compose/ is /mail/compose/.

    Inside, everything keeps working with the long path. Only the browser sees the short one.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":")[0].lower()
        subdomain = get_subdomain(host)
        config = SUBDOMAIN_CONFIG.get(subdomain, SUBDOMAIN_CONFIG["main"])
        prefix = config.get("prefix", "") if host.endswith(tuple("." + domain for domain in BASE_DOMAINS)) else ""

        request.jds_subdomain = subdomain
        request.jds_subdomain_config = config
        request.jds_sub_only = bool(prefix)
        request.jds_sub_name = config["name"] if prefix else "JDS"

        ours = host == settings.BASE_DOMAIN or host.endswith("." + settings.BASE_DOMAIN)
        if settings.AUTH_HOST and ours and host != settings.AUTH_HOST and request.method == "GET" \
                and request.path.startswith(AUTH_PATHS):
            return redirect(auth_address(request, prefix))
        if subdomain == "auth" and host.endswith(tuple("." + domain for domain in BASE_DOMAINS)):
            if request.path == "/":
                return redirect("/profile/")
            if not request.path.startswith((*SHARED_PATHS, "/profile/")):
                return redirect(f"{request.scheme}://{request.get_host()[len('auth.'):]}{request.get_full_path()}")
        if not prefix or request.path.startswith(SHARED_PATHS):
            return self.shorten(self.get_response(request), prefix, request)

        # Scripts may use the long path; a detour would only cost them time.
        opened = request.headers.get("Sec-Fetch-Mode", "navigate") == "navigate" and request.method in ("GET", "HEAD")
        moved = subdomain in settings.MAIN_SERVICES
        if opened and (moved or is_crawler(request)):
            # Crawlers find the same pages on the main domain, the canonical address, without using up the worker.
            path = request.get_full_path()
            if not path.startswith(prefix) and (request.path == "/" or (
                    request.path.split("/")[1] not in RESERVED and _exists(prefix + request.path[1:]))):
                path = prefix + path[1:]
            answer = redirect(f"{request.scheme}://{request.get_host()[len(subdomain) + 1:]}/{path.lstrip('/')}")
            if moved:
                answer["Cache-Control"] = "private, max-age=86400"  # the next time without asking
            return answer

        if request.path.startswith(prefix):
            short = short_path(request.get_full_path(), prefix)
            if opened and short != request.get_full_path():
                return HttpResponseRedirect("/" + short.lstrip("/"))
        else:
            inside = prefix + request.path[1:]
            if request.path != "/" and (request.path.split("/")[1] in RESERVED or not _exists(inside)):
                # Links to other JDS services leave the subdomain.
                main_host = request.get_host()[len(subdomain) + 1:]
                return redirect(f"{request.scheme}://{main_host}{request.get_full_path()}")
            request.path = request.path_info = inside
        return self.shorten(self.get_response(request), prefix, request)

    @staticmethod
    def shorten(response, prefix, request):
        if prefix and "Location" in response:
            response["Location"] = short_path(response["Location"], prefix)
        to_subdomains = settings.SUBDOMAIN_LINKS and not is_crawler(request)
        if not (prefix or to_subdomains) or response.streaming \
                or not response.get("Content-Type", "").startswith("text/html"):
            return response
        text = response.content.decode(response.charset)
        if to_subdomains:
            text = ANCHORS.sub(lambda m: m[1] + service_address(m[2], request, request.jds_subdomain), text)
        if prefix:
            text = LINKS.sub(lambda m: m[1] + short_path(m[2], prefix), text)
        response.content = text.encode(response.charset)
        if "Content-Length" in response:
            response["Content-Length"] = str(len(response.content))
        return response
