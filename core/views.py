import json

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.templatetags.static import static
from django.shortcuts import render, redirect
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from core import joel_digitals, oauth
from core.models import AppLink
from core.utils import MIN_PASSWORD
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


@login_required
def profile_view(request):
    from search.models import SearchQuery
    from mail_app.models import Email
    from planner.models import Event
    from jdai.models import ChatSession
    from api.models import APIKey

    api_keys = []
    search_count = mail_count = event_count = chat_count = 0

    if request.user.is_authenticated:
        api_keys = APIKey.objects.filter(user=request.user, is_active=True)

        if request.method == "POST":
            email = request.POST.get("email", "").strip()
            password = request.POST.get("password", "")
            user = request.user
            if email and User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
                messages.error(request, "Diese E-Mail-Adresse gehört schon zu einem anderen Konto.")
                return redirect("profile")
            if email:
                user.email = email
            if password and len(password) < MIN_PASSWORD:
                messages.error(request, f"Das neue Passwort braucht mindestens {MIN_PASSWORD} Zeichen.")
                return redirect("profile")
            if password:
                user.set_password(password)
                update_session_auth_hash(request, user)
            user.save()
            messages.success(request, "Gespeichert.")
            return redirect("profile")

        search_count = SearchQuery.objects.filter(user=request.user).count()
        mail_count = Email.objects.filter(user=request.user).count()
        event_count = Event.objects.filter(calendar__user=request.user).count()
        chat_count = ChatSession.objects.filter(user=request.user).count()

    return render(request, "core/profile.html", {
        "api_keys": api_keys,
        "app_link": AppLink.objects.filter(user=request.user).first(),
        "app_ready": joel_digitals.configured(),
        "connected": oauth.connected_apps(request.user),
        "search_count": search_count,
        "mail_count": mail_count,
        "event_count": event_count,
        "chat_count": chat_count,
    })


def developer_view(request):
    from api.models import APIKey
    api_keys = []
    if request.user.is_authenticated:
        api_keys = APIKey.objects.filter(user=request.user, is_active=True)

        if request.method == "POST":
            action = request.POST.get("action")
            if action == "create_key":
                name = request.POST.get("key_name", "API Key")
                key, key_hash, prefix = APIKey.generate()
                APIKey.objects.create(user=request.user, name=name, key_hash=key_hash, prefix=prefix)
                return render(request, "core/developer.html", {
                    "api_keys": APIKey.objects.filter(user=request.user, is_active=True),
                    "new_key": key,
                    "new_prefix": prefix,
                    **oauth.developer_context(request),
                })
            if action == "revoke_key" and request.POST.get("key_id", "").isdigit():
                APIKey.objects.filter(user=request.user, pk=request.POST["key_id"]).update(is_active=False)
                messages.success(request, "API-Key widerrufen.")
                return redirect("developer")

    return render(request, "core/developer.html", {"api_keys": api_keys, **oauth.developer_context(request)})
