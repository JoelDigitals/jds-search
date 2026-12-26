import re

from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, authenticate, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from mail_app.delivery import user_for
from mail_app.models import UserEmail
from core import joel_digitals, oauth
from core.app_views import NEXT_KEY
from core.models import AppLink, AppRequest
from core.news_data import NEWS_ARTICLES
from core.seo import FAQ, website_schema
from core.utils import safe_next


def landing(request):
    return render(request, "core/landing.html", {"schema": website_schema(request), "faq": FAQ})


def login_view(request):
    if request.method == "POST":
        login_id = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        next_url = request.POST.get("next") or request.GET.get("next", "")

        user = authenticate(request, username=login_id, password=password)
        if user is None:
            # Also accept other capitalisation, the contact address and the JDS address.
            owner = user_for(login_id)
            names = User.objects.filter(Q(username__iexact=login_id) | Q(email__iexact=login_id))
            names = [u.username for u in names[:3]] + ([owner.username] if owner else [])
            for name in dict.fromkeys(names):
                user = user or authenticate(request, username=name, password=password)

        error = "Ungültige Anmeldedaten."
        if user is not None:
            link = AppLink.objects.filter(user=user, confirm_login=True).first()
            if not link:
                login(request, user)
                return redirect(safe_next(request, next_url, "search_home"))
            try:
                joel_digitals.start(request, link, AppRequest.LOGIN)
                request.session[NEXT_KEY] = next_url
                return redirect("login_confirm")
            except joel_digitals.AppError as exc:
                error = str(exc)
        return render(request, "core/login.html", {
            "error": error, "login_id": login_id, "next": next_url, "can_reset": joel_digitals.configured(),
        })

    return render(request, "core/login.html", {
        "next": request.GET.get("next", ""), "can_reset": joel_digitals.configured(),
    })


def register_view(request):
    next_url = request.POST.get("next") or request.GET.get("next", "")
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        email_local = request.POST.get("email_local", "").strip().lower()
        password1 = request.POST.get("password1", "")
        password2 = request.POST.get("password2", "")

        errors = []
        if not username or len(username) < 3:
            errors.append("Benutzername muss mindestens 3 Zeichen lang sein.")
        elif not re.fullmatch(r"[\w.-]+", username):
            errors.append("Der Benutzername darf nur Buchstaben, Zahlen, Punkt, Binde- und Unterstrich enthalten.")
        if User.objects.filter(username__iexact=username).exists():
            errors.append("Benutzername bereits vergeben.")
        if not email_local:
            email_local = username.lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", email_local):
            errors.append("Die E-Mail-Adresse darf nur Buchstaben, Zahlen, Punkt, Binde- und Unterstrich enthalten.")
        else:
            address = f"{email_local}@jds-search.de"
            taken = UserEmail.objects.filter(address__iexact=address).exists()
            owner = User.objects.filter(username__iexact=email_local).exclude(username=username).exists()
            if taken or owner:
                errors.append("Diese E-Mail-Adresse ist bereits vergeben.")
        if password1 != password2:
            errors.append("Die Passwörter stimmen nicht überein.")
        if len(password1) < 5:
            errors.append("Passwort muss mindestens 5 Zeichen lang sein.")

        if errors:
            return render(request, "core/register.html", {
                "errors": errors, "username": username, "email_local": email_local, "next": next_url,
            })

        user = User.objects.create_user(username=username, password=password1)
        user.email = f"{email_local}@jds-search.de"
        user.save()

        UserEmail.objects.get_or_create(user=user, defaults={"address": f"{email_local}@jds-search.de"})

        login(request, user)
        return redirect(safe_next(request, next_url, "search_home"))

    return render(request, "core/register.html", {"username": "", "email_local": "", "next": next_url})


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
            if email:
                user.email = email
            if password and len(password) < 5:
                messages.error(request, "Das neue Passwort braucht mindestens 5 Zeichen.")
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
