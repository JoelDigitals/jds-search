import json

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.templatetags.static import static
from django.shortcuts import render, redirect
from django.contrib.auth import logout
from django.contrib import messages
from core import oauth
from core.news_data import NEWS_ARTICLES
from core.seo import FAQ, website_schema


def landing(request):
    return render(request, "core/landing.html", {"schema": website_schema(request), "faq": FAQ})


def app_manifest(request, key):
    """The file of static/apps for a subdomain, where the app has no path of its own."""
    from core.context_processors import WEB_APPS
    from core.middleware import short_path

    prefix = next((prefix for prefix, app in WEB_APPS.items() if app[0] == key), None)
    if prefix is None:
        raise Http404
    data = json.loads((settings.BASE_DIR / "static" / "apps" / f"{key}.json").read_text(encoding="utf-8"))
    if request.jds_sub_only:
        data.update(start_url="/", scope="/")
        for item in data.get("shortcuts", []):
            item["url"] = short_path(item["url"], prefix)
    for icon in data["icons"]:
        icon["src"] = static(f"apps/{icon['src']}")
    return JsonResponse(data, content_type="application/manifest+json")


def legal_view(request, page):
    return render(request, f"core/{page}.html", {"legal": page})


def logout_view(request):
    logout(request)
    return redirect("landing")


def home(request):
    return redirect("landing")


def translate_view(request):
    from jdai.prompts import LANGUAGES

    return render(request, "core/translate.html", {"languages": LANGUAGES.items()})


def news_view(request):
    from search.crawler import latest_news

    return render(request, "core/news.html", {"articles": NEWS_ARTICLES, "latest": latest_news()})


@csrf_exempt
@require_POST
def news_ping(request):
    """Called by static/js/news.js on other websites. Only the address counts; the page itself is read by us."""
    from search.crawler import news_ping as report

    try:
        report(request.body[:2100].decode("utf-8", "replace").strip())
    except ValueError:
        pass  # no valid address
    return HttpResponse(status=204, headers={"Access-Control-Allow-Origin": "*"})


def developer_view(request):
    """Console of the developer portal: API keys and websites with "Mit JDS anmelden"."""
    from api import docs
    from api.models import APIKey, rights_from

    context = {"menu": docs.menu(), "here": "konsole", "limit": docs.RATE_LIMIT_TEXT,
               "fresh": APIKey(rights="mail:read calendar:read notes:read")}
    if request.user.is_authenticated:
        own = APIKey.objects.filter(user=request.user, is_active=True)
        if request.method == "POST":
            action = request.POST.get("action")
            if action == "create_key":
                name = request.POST.get("key_name", "").strip()[:200] or "API-Schlüssel"
                context["new_key"], key_hash, prefix = APIKey.generate()
                APIKey.objects.create(user=request.user, name=name, key_hash=key_hash, prefix=prefix,
                                      rights=rights_from(request.POST))
            elif action == "set_rights" and request.POST.get("key_id", "").isdigit():
                own.filter(pk=request.POST["key_id"]).update(rights=rights_from(request.POST))
                messages.success(request, "Rechte gespeichert.")
                return redirect("developer")
            elif action == "revoke_key" and request.POST.get("key_id", "").isdigit():
                own.filter(pk=request.POST["key_id"]).update(is_active=False)
                messages.success(request, "API-Schlüssel widerrufen.")
                return redirect("developer")
        context["api_keys"] = own.order_by("-created_at")
    return render(request, "core/developer.html", {**context, **oauth.developer_context(request)})
