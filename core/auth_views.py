"""Sign in and create an account, one question per page. Runs on auth.jds-search.de (settings.AUTH_HOST)."""
import re
import time
from urllib.parse import urlsplit

from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from mail_app.delivery import DOMAIN, address_problem, user_for
from mail_app.models import UserEmail

from . import joel_digitals
from .app_views import LINK_CONFIRM, LINK_KEY, LINK_NEXT, NEXT_KEY
from .middleware import SUBDOMAIN_CONFIG, get_subdomain
from .models import AppLink, AppRequest
from .utils import MIN_PASSWORD, client_ip, safe_next

SIGNIN, SIGNUP, SIGNUP_APP = "signin", "signup", "signup_app"
MAX_FAILURES, FAILURE_PAUSE = 10, 900


def _target_name(target):
    """"JDS Mail" for the line "Weiter zu JDS Mail"."""
    parts = urlsplit(target or "")
    config = SUBDOMAIN_CONFIG.get(get_subdomain(parts.netloc)) if parts.netloc else None
    if not config or "prefix" not in config:
        found = [c for c in SUBDOMAIN_CONFIG.values() if "prefix" in c and parts.path.startswith(c["prefix"])]
        config = max(found, key=lambda c: len(c["prefix"]), default=None)
    return config["name"] if config else "JDS"


def _accounts(login_id):
    """Accounts for a user name in any capitalisation, a JDS address or the contact address."""
    exact = User.objects.filter(username=login_id, is_active=True).first()
    owner = exact or user_for(login_id)
    others = User.objects.filter(Q(username__iexact=login_id) | Q(email__iexact=login_id), is_active=True)[:3]
    return list({user.pk: user for user in [owner, *others] if user and user.is_active}.values())


def _page(request, name, state, **context):
    return render(request, f"core/{name}.html", {
        "next": state.get("next", ""), "target": _target_name(state.get("next")), **state, **context})


# --- sign in ---

def _finish_login(request, user, target):
    """Signs in, or asks in the Joel Digitals app first. Raises AppError."""
    link = AppLink.objects.filter(user=user, confirm_login=True).first()
    if link:
        joel_digitals.start(request, link, AppRequest.LOGIN)
        request.session[NEXT_KEY] = target
        return redirect("login_confirm")
    request.session.pop(SIGNIN, None)
    login(request, user)
    return redirect(safe_next(request, target, "search_home"))


def _check_password(request, login_id, password):
    """(user, error)"""
    key = f"login:{client_ip(request)}:{login_id.lower()}"[:200].replace(" ", "_")
    if cache.get(key, 0) >= MAX_FAILURES:
        return None, "Zu viele falsche Versuche. Bitte warte 15 Minuten."
    for account in _accounts(login_id):
        if user := authenticate(request, username=account.username, password=password):
            cache.delete(key)
            return user, ""
    cache.add(key, 0, FAILURE_PAUSE)
    cache.incr(key)
    return None, "Falsches Passwort. Versuche es noch einmal oder setze es zurück."


@sensitive_post_parameters("password")
@never_cache
def login_view(request):
    state = {"login_id": "", "next": request.POST.get("next") or request.GET.get("next", "")}
    error = ""
    if request.method == "POST":
        state["login_id"] = login_id = request.POST.get("username", "").strip()[:254]
        password = request.POST.get("password", "")
        if password:  # filled in by a password manager
            user, error = _check_password(request, login_id, password)
            if user:
                try:
                    return _finish_login(request, user, state["next"])
                except joel_digitals.AppError as exc:
                    error = str(exc)
            elif _accounts(login_id):  # the stored password may belong to another name
                request.session[SIGNIN] = state
                return redirect("login_password")
        elif not login_id:
            error = "Gib deine E-Mail-Adresse oder deinen Benutzernamen ein."
        elif _accounts(login_id):
            request.session[SIGNIN] = state
            return redirect("login_password")
        else:
            error = "Dieses JDS-Konto gibt es nicht."
    elif known := request.GET.get("login_id"):
        state["login_id"] = known[:254]
    return _page(request, "login", state, error=error)


@sensitive_post_parameters("password")
@never_cache
def login_password(request):
    state = request.session.get(SIGNIN)
    if not state:
        return redirect("login")
    accounts = _accounts(state["login_id"])
    # Only if it is clear whose app would be asked.
    link = AppLink.objects.filter(user=accounts[0]).first() if len(accounts) == 1 else None
    app = link if joel_digitals.configured() else None
    error = ""
    if request.method == "POST":
        try:
            if request.POST.get("action") == "app" and app:
                joel_digitals.start(request, app, AppRequest.LOGIN, without_password=True)
                request.session[NEXT_KEY] = state["next"]
                return redirect("login_confirm")
            user, error = _check_password(request, state["login_id"], request.POST.get("password", ""))
            if user:
                return _finish_login(request, user, state["next"])
        except joel_digitals.AppError as exc:
            error = str(exc)
    return _page(request, "login_password", state, error=error, app=bool(app),
                 can_reset=joel_digitals.configured())


# --- create an account ---

def _plain(text):
    text = text.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    return re.sub(r"[^a-z0-9]+", "", text)


def _suggestions(state):
    first, last = _plain(state["first_name"]), _plain(state["last_name"])
    names = [f"{first}.{last}", f"{last}.{first}", first + last] if last else [first]
    names += [f"{names[0]}{number}" for number in (1, 7, 24, 88)]
    found = []
    for name in dict.fromkeys(names):
        if len(name) >= 3 and not address_problem(name, "") and len(found) < 2:
            found.append(name)
    return found


def _free_username(email):
    base = re.sub(r"[^a-z0-9._-]", "", email.split("@")[0]).strip("._-")[:50]
    base = base if len(base) >= 3 else f"nutzer{base}"
    for number in ["", *range(2, 1000)]:
        if not address_problem(f"{base}{number}", ""):
            return f"{base}{number}"
    return f"{base}{int(time.time())}"


@never_cache
def register_view(request):
    state = request.session.get(SIGNUP) or {"first_name": "", "last_name": "", "kind": "jds", "local": "", "email": ""}
    state["next"] = request.POST.get("next") or request.GET.get("next") or state.get("next", "")
    error = ""
    if request.method == "POST":
        for key in ("first_name", "last_name"):
            state[key] = " ".join(request.POST.get(key, "").split())[:60]
        if state["first_name"]:
            request.session[SIGNUP] = state
            return redirect("register_address")
        error = "Gib deinen Vornamen ein."
    return _page(request, "register", state, error=error)


def _address_error(state):
    if state["kind"] == "other":
        email = state["email"]
        try:
            validate_email(email)
        except ValidationError:
            return "Gib eine gültige E-Mail-Adresse ein."
        if email.endswith(DOMAIN):
            return "Für eine Adresse mit @jds-search.de wähle „Neue JDS-Adresse“."
        if User.objects.filter(email__iexact=email).exists():
            return "Mit dieser E-Mail-Adresse gibt es schon ein Konto. Melde dich damit an."
        return ""
    if len(state["local"]) < 3:
        return "Die Adresse braucht mindestens 3 Zeichen vor dem @."
    return address_problem(state["local"], "")


@never_cache
def register_address(request):
    state = request.session.get(SIGNUP)
    if not state:
        return redirect("register")
    error = ""
    if request.method == "POST":
        choice = request.POST.get("mail_kind", "")
        state["kind"] = "other" if choice == "other" else "jds"
        state["email"] = request.POST.get("email", "").strip().lower()[:254]
        local = choice[4:] if choice.startswith("jds:") else request.POST.get("email_local", "")
        state["local"] = local.strip().lower().removesuffix(DOMAIN)[:63]
        error = _address_error(state)
        if not error:
            state["ready"] = True
            request.session[SIGNUP] = state
            return redirect("register_password")
    return _page(request, "register_address", state, error=error, suggestions=_suggestions(state))


@sensitive_post_parameters("password1", "password2")
@never_cache
def register_password(request):
    state = request.session.get(SIGNUP)
    if not state or not state.get("ready"):
        return redirect("register")
    address = state["email"] if state["kind"] == "other" else state["local"] + DOMAIN
    error = ""
    if request.method == "POST":
        password = request.POST.get("password1", "")
        if len(password) < MIN_PASSWORD:
            error = f"Das Passwort braucht mindestens {MIN_PASSWORD} Zeichen."
        elif password != request.POST.get("password2", ""):
            error = "Die Passwörter stimmen nicht überein."
        elif taken := _address_error(state):
            error = f"{taken} Geh einen Schritt zurück."
        else:
            other = state["kind"] == "other"
            try:
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=_free_username(address) if other else state["local"], email=address,
                        password=password, first_name=state["first_name"], last_name=state["last_name"])
                    UserEmail.objects.create(user=user, address=None if other else address)
            except IntegrityError:  # someone was faster
                error = "Diese Adresse wurde gerade vergeben. Geh einen Schritt zurück."
            else:
                del request.session[SIGNUP]
                login(request, user)
                if joel_digitals.configured():
                    request.session[SIGNUP_APP] = {"next": state["next"]}
                    return redirect("register_app")
                return redirect(safe_next(request, state["next"], "search_home"))
    return _page(request, "register_password", state, error=error, address=address, minimum=MIN_PASSWORD)


@never_cache
def register_app(request):
    """Offers to protect the new account with the Joel Digitals app. The password was just set, so no question for it."""
    state = request.session.get(SIGNUP_APP)
    if not state or not request.user.is_authenticated:
        return redirect("profile")
    error = ""
    if request.method == "POST":
        if request.POST.get("action") != "link":
            del request.session[SIGNUP_APP]
            return redirect(safe_next(request, state["next"], "search_home"))
        try:
            request.session[LINK_KEY] = joel_digitals.create_link_code()
        except joel_digitals.AppError as exc:
            error = str(exc)
        else:
            del request.session[SIGNUP_APP]
            request.session[LINK_NEXT] = state["next"]
            request.session[LINK_CONFIRM] = bool(request.POST.get("confirm_login"))
            return redirect("app_link")
    return _page(request, "register_app", state, error=error)
