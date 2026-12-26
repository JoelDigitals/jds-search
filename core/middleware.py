from django.conf import settings
from django.shortcuts import redirect


SUBDOMAIN_CONFIG = {
    "main": {"name": "JDS Search", "template": "core/landing.html", "url_name": "landing"},
    "search": {"name": "JDS Search", "template": "core/landing.html", "url_name": "landing"},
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
    "api": {"name": "JDS API", "template": "api/docs.html", "url_name": "api_docs", "prefix": "/api/"},
}

# Always reachable regardless of subdomain restriction (auth flow, admin, static).
SHARED_PATHS = (
    "/login/", "/password/", "/register/", "/logout/", "/admin/", "/favicon.ico", "/static/",
    "/oauth/", "/.well-known/", "/news/ping/", "/jdai/assist/", "/jdai/status/", "/insights/collect/",
)

BASE_DOMAINS = ("lvh.me", "jds-search.de")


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


class SubdomainRoutingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":")[0]
        subdomain = get_subdomain(host)

        request.jds_subdomain = subdomain
        request.jds_subdomain_config = SUBDOMAIN_CONFIG.get(subdomain, SUBDOMAIN_CONFIG["main"])

        if subdomain not in ("main", "www") and subdomain in SUBDOMAIN_CONFIG:
            config = SUBDOMAIN_CONFIG[subdomain]
            request.jds_sub_only = True
            request.jds_sub_name = config["name"]

            prefix = config.get("prefix")
            if prefix and not request.path.startswith(prefix) and not request.path.startswith(SHARED_PATHS):
                # Links to other JDS services leave the subdomain instead of looping back to it.
                if request.path != "/" and host.lower().endswith(tuple("." + d for d in BASE_DOMAINS)):
                    main_host = request.get_host()[len(subdomain) + 1:]
                    return redirect(f"{request.scheme}://{main_host}{request.get_full_path()}")
                return redirect(prefix)
        else:
            request.jds_sub_only = False
            request.jds_sub_name = "JDS"

        return self.get_response(request)
