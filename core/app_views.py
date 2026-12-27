"""Pages for the Joel Digitals app: connect, confirm a login, reset the password."""
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from mail_app.delivery import user_for

from . import joel_digitals
from .joel_digitals import AppError
from .models import AppLink, AppRequest
from .utils import MIN_PASSWORD, safe_next

LINK_KEY, NEXT_KEY, RESET_KEY = "app_link_code", "app_next", "app_reset"
LINK_NEXT, LINK_CONFIRM = "app_link_next", "app_link_confirm"  # only while creating an account
RESET_SECONDS = 600
ENDED = {
    "denied": "Die Anfrage wurde in der App abgelehnt.",
    "expired": "Die Anfrage ist abgelaufen.",
}


def _poll(get_status):
    try:
        return JsonResponse({"status": get_status()})
    except AppError:
        return JsonResponse({"status": "pending"})


@never_cache
def login_confirm(request):
    return _confirm(request, AppRequest.LOGIN)


@never_cache
def reset_confirm(request):
    return _confirm(request, AppRequest.RESET)


def _confirm(request, kind):
    is_login = kind == AppRequest.LOGIN
    start_page = "login" if is_login else "password_reset"
    item = joel_digitals.current(request, kind)
    if not item:
        messages.error(request, ENDED["expired"])
        return redirect(start_page)
    if request.GET.get("status"):
        return _poll(lambda: joel_digitals.status(item))

    error = ""
    if request.method == "POST":
        try:
            if joel_digitals.finish(request, item):
                if is_login:
                    target = request.session.pop(NEXT_KEY, "")
                    login(request, item.link.user)
                    return redirect(safe_next(request, target, "search_home"))
                request.session[RESET_KEY] = {"user": item.link.user_id, "until": time.time() + RESET_SECONDS}
                return redirect("password_new")
            state = joel_digitals.status(item)
            if state in ENDED:
                request.session.pop(joel_digitals.SESSION_KEY, None)
                messages.error(request, ENDED[state])
                return redirect(start_page)
            error = "Die Anfrage ist in der App noch nicht bestätigt."
        except AppError as exc:
            error = str(exc)
    return render(request, "core/app_confirm.html", {
        "title": "Anmeldung bestätigen" if is_login else "Zurücksetzen bestätigen",
        "code": item.code, "error": error, "back": start_page,
    })


@never_cache
def password_reset(request):
    error, name = "", (request.session.get("signin") or {}).get("login_id", "")
    if request.method == "POST":
        name = request.POST.get("username", "").strip()
        user = (User.objects.filter(username=name).first() or User.objects.filter(username__iexact=name).first()
                or user_for(name))
        if not user and "@" in name:
            same = User.objects.filter(email__iexact=name)[:2]
            user = same[0] if len(same) == 1 else None
        link = AppLink.objects.select_related("user").filter(user=user, user__is_active=True).first() if user else None
        if link:
            try:
                joel_digitals.start(request, link, AppRequest.RESET)
                return redirect("password_reset_confirm")
            except AppError as exc:
                error = str(exc)
        else:
            error = ("Mit diesem Konto ist keine Joel-Digitals-App verknüpft, oder es existiert nicht. "
                     "Hilfe bekommst du unter admin@jds-search.de.")
    return render(request, "core/password_reset.html", {"error": error, "name": name})


@never_cache
def password_new(request):
    allowed = request.session.get(RESET_KEY) or {}
    user = User.objects.filter(pk=allowed.get("user"), is_active=True).first()
    if not user or allowed.get("until", 0) < time.time():
        request.session.pop(RESET_KEY, None)
        messages.error(request, ENDED["expired"])
        return redirect("password_reset")
    error = ""
    if request.method == "POST":
        password = request.POST.get("password1", "")
        if len(password) < MIN_PASSWORD:
            error = f"Das neue Passwort braucht mindestens {MIN_PASSWORD} Zeichen."
        elif password != request.POST.get("password2", ""):
            error = "Die Passwörter stimmen nicht überein."
        else:
            del request.session[RESET_KEY]
            user.set_password(password)  # also ends all other sessions of this account
            user.save(update_fields=["password"])
            login(request, user)
            messages.success(request, "Dein neues Passwort ist gespeichert.")
            return redirect("search_home")
    return render(request, "core/password_new.html", {"error": error, "name": user.username, "minimum": MIN_PASSWORD})


@login_required
@require_POST
def app_settings(request):
    """Every change needs the password, so an unlocked browser is not enough to take over the account."""
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request, "Das Passwort stimmt nicht.")
        return redirect("settings", "sicherheit")
    link = AppLink.objects.filter(user=request.user).first()
    action = request.POST.get("action")
    if action == "link" and not link:
        try:
            request.session[LINK_KEY] = joel_digitals.create_link_code()
            request.session.pop(LINK_NEXT, None)
            request.session.pop(LINK_CONFIRM, None)
            return redirect("app_link")
        except AppError as exc:
            messages.error(request, str(exc))
    elif action == "save" and link:
        link.confirm_login = bool(request.POST.get("confirm_login"))
        link.save(update_fields=["confirm_login"])
        messages.success(request, "Gespeichert.")
    elif action == "unlink" and link:
        link.delete()
        messages.success(request, "Die App ist nicht mehr verknüpft.")
    return redirect("settings", "sicherheit")


@never_cache
@login_required
def app_link(request):
    code = request.session.get(LINK_KEY)
    if not code:
        return redirect("settings", "sicherheit")
    if request.GET.get("status"):
        return _poll(lambda: joel_digitals.link_status(code)[0])
    error = ""
    if request.method == "POST":
        try:
            state, email = joel_digitals.link_status(code)
            if state == "confirmed" and email:
                del request.session[LINK_KEY]
                confirm = request.session.pop(LINK_CONFIRM, False)
                AppLink.objects.update_or_create(user=request.user, defaults={"email": email, "confirm_login": confirm})
                messages.success(request, f"Die App ist jetzt mit {email} verknüpft.")
                return redirect(safe_next(request, request.session.pop(LINK_NEXT, ""), "/profile/sicherheit/"))
            if state == "expired":
                del request.session[LINK_KEY]
                messages.error(request, "Der Code ist abgelaufen. Bitte starte noch einmal.")
                return redirect("settings", "sicherheit")
            error = "Der Code wurde in der App noch nicht eingegeben."
        except AppError as exc:
            error = str(exc)
    return render(request, "core/app_link.html", {
        "code": code, "error": error, "app_url": f"{settings.JOEL_DIGITALS_URL}/de/app/link-device/?code={code}",
    })
