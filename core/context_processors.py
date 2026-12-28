from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse


def jds_domain(request):
    host = request.get_host().split(":")[0]
    port = request.get_port()
    scheme = "https" if request.is_secure() else "http"

    # Detect base domain from current host
    from core.middleware import get_subdomain
    subdomain = get_subdomain(host)

    if "lvh.me" in host:
        base = "lvh.me"
    elif "localhost" in host or "127.0.0.1" in host:
        base = f"localhost:{port}"
    else:
        base = settings.BASE_DOMAIN

    port_suffix = f":{port}" if port not in ("80", "443") and base == "lvh.me" else ""
    if "localhost" in base:
        port_suffix = f":{port}"

    base_url = f"{scheme}://{base}{port_suffix}" if port_suffix else f"{scheme}://{base}"

    def sub_url(sub):
        if "lvh.me" in base:
            return f"{scheme}://{sub}.lvh.me{port_suffix}"
        if "localhost" in base or "127.0.0.1" in base:
            return f"{scheme}://{base}"
        return f"{scheme}://{sub}.{base}"

    return {
        "jds_subdomain": subdomain,
        "jds_domain_root": base_url,
        "jds_url_search": sub_url("search"),
        "jds_url_mail": sub_url("mail"),
        "jds_url_planner": sub_url("planner"),
        "jds_url_marketplace": sub_url("marketplace"),
        "jds_url_jdai": sub_url("jdai"),
        "jds_url_insights": sub_url("insights"),
        "jds_url_present": sub_url("present"),
        "jds_url_translate": sub_url("translate"),
        "jds_url_news": sub_url("news"),
        "jds_url_notes": sub_url("notes"),
        "jds_url_maps": sub_url("maps"),
        "jds_url_ads": "/search/ads/",
    }


# Parts of JDS that can be installed as an app of their own: static/apps/<key>.json
WEB_APPS = {
    "/search/maps/": ("maps", "Maps"), "/planner/": ("calendar", "Kalender"), "/mail/": ("mail", "Mail"),
    "/notes/": ("notes", "Notizen"), "/jdai/": ("jdai", "JDAI"),
}


def web_app(request):
    key, name = next((app for prefix, app in WEB_APPS.items() if request.path.startswith(prefix)), ("", "JDS"))
    manifest = static(f"apps/{key}.json" if key else "manifest.json")
    if key and getattr(request, "jds_sub_only", False):
        manifest = reverse("app_manifest", args=[key])
    icon = f"apps/{key}-192.png" if key else "icon-192.png"
    return {"web_app": {"name": name, "manifest": manifest, "icon": icon}}


# Services with a header of their own, built like the one of Gmail: prefix, name, icon, start page, menu, search field.
APP_BARS = (
    ("/mail/", "Mail", "i-mail", "mail_home", "sideMenu", "E-Mails durchsuchen"),
    ("/planner/", "Kalender", "i-calendar", "planner_home", "calMenu", ""),
    ("/notes/", "Notizen", "i-note", "notes_home", "", "Notizen durchsuchen"),
    ("/marketplace/", "Markt", "i-cart", "marketplace_home", "", "Produkte suchen"),
    ("/present/", "Present", "i-store", "present_home", "", "Name, Kategorie, Leistung oder Ort suchen"),
    ("/jdai/", "JDAI", "i-ai", "jdai_home", "sideMenu", ""),
    ("/news/", "News", "i-news", "news", "", "Nachrichten suchen"),
    ("/translate/", "Übersetzer", "i-translate", "translate", "", ""),
    ("/insights/", "Insights", "i-chart", "insights_home", "", ""),
    ("/console/", "Search Console", "i-globe", "console_home", "", ""),
    ("/search/ads/", "Ads", "i-ads", "ads_home", "", ""),
    ("/api/", "Developers", "i-code", "api_docs", "", "Dokumentation durchsuchen"),
    ("/developer/", "Developers", "i-code", "api_docs", "", "Dokumentation durchsuchen"),
)


def app_bar(request):
    for prefix, name, icon, home, menu, placeholder in APP_BARS:
        if request.path.startswith(prefix):
            search = reverse("search_home" if home == "news" else home)
            if home == "mail_home" and getattr(request.resolver_match, "url_name", "") == "mail_folder":
                search = request.path  # stay in the open folder
            return {"app_bar": {
                "name": name, "icon": icon, "home": reverse(home), "menu": menu, "placeholder": placeholder,
                "search": search, "news": home == "news", "settings": reverse("mail_accounts" if home == "mail_home" else "profile"),
            }}
    return {"app_bar": None}


def seo(request):
    from urllib.parse import urljoin

    from core.seo import is_indexable, site_url

    return {
        "site_url": site_url(request),
        "canonical_url": site_url(request) + request.path,
        "og_icon": urljoin(site_url(request), static("icon-512.png")),
        "indexable": is_indexable(request),
        "insights_key": settings.INSIGHTS_SITE_KEY,
        "google_site_verification": settings.GOOGLE_SITE_VERIFICATION,
    }
