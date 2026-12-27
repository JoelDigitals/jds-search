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


def seo(request):
    from core.seo import is_indexable, site_url

    return {
        "site_url": site_url(request),
        "canonical_url": site_url(request) + request.path,
        "indexable": is_indexable(request),
        "insights_key": settings.INSIGHTS_SITE_KEY,
        "google_site_verification": settings.GOOGLE_SITE_VERIFICATION,
    }
