""""Mit JDS anmelden": other websites sign people in with their JDS account (OAuth 2.0, authorization code)."""
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from oauth2_provider.generators import generate_client_secret
from oauth2_provider.models import AccessToken, Application, Grant, RefreshToken
from oauth2_provider.oauth2_backends import get_oauthlib_core
from oauth2_provider.views import AuthorizationView

from core.seo import site_url
from core.utils import MAX_ID, int_param
from mail_app.delivery import address_for, user_for

MAX_APPS = 20
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
SECRET_KEY = "oauth_new_secret"


def pkce_required(client_id):
    """Apps without a secret must prove with PKCE that they started the login themselves."""
    return not Application.objects.filter(client_id=client_id, client_type=Application.CLIENT_CONFIDENTIAL).exists()


class Authorize(AuthorizationView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Anyone can call an app "Bank", so the page also shows where the data goes.
        context["target_host"] = urlsplit(context.get("redirect_uri") or "").hostname or ""
        return context


def open_to_browsers(view):
    """Other websites may call this from the browser. It is safe: no cookie is read, only the token counts."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        response = HttpResponse(status=204) if request.method == "OPTIONS" else view(request, *args, **kwargs)
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return response
    return csrf_exempt(wrapper)


@open_to_browsers
@never_cache
def userinfo(request):
    valid, result = get_oauthlib_core().verify_request(request, scopes=["profile"])
    user = getattr(result, "user", None)
    if not valid or user is None or not user.is_active:
        response = JsonResponse({"error": "invalid_token"}, status=401)
        response["WWW-Authenticate"] = 'Bearer error="invalid_token"'
        return response
    data = {
        "sub": str(user.pk),
        "preferred_username": user.username,
        "name": user.get_full_name() or user.username,
    }
    if result.access_token.allow_scopes(["email"]):
        # Never user.email: people can enter any address there, and websites use it to recognise accounts.
        address = address_for(user)
        owner = user_for(address)
        if owner and owner.pk == user.pk:
            data.update(email=address, email_verified=True)
    return JsonResponse(data, json_dumps_params={"ensure_ascii": False})


def endpoints(request):
    # Both addresses work; an issuer has to be the one it was read from.
    auth = settings.AUTH_HOST and (request.path.startswith(("/developer/", "/api/")) or request.get_host() == settings.AUTH_HOST)
    base = f"https://{settings.AUTH_HOST}" if auth else site_url(request)
    return {
        "issuer": base,
        "authorization_endpoint": base + reverse("oauth2_provider:authorize"),
        "token_endpoint": base + reverse("oauth2_provider:token"),
        "revocation_endpoint": base + reverse("oauth2_provider:revoke-token"),
        "userinfo_endpoint": base + reverse("oauth2_provider:userinfo"),
    }


@open_to_browsers
def metadata(request):
    return JsonResponse({
        **endpoints(request),
        "scopes_supported": list(settings.OAUTH2_PROVIDER["SCOPES"]),
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
    })


def _redirect_uris(text):
    """Checked addresses, separated by spaces. Raises ValidationError with a message for people."""
    uris = list(dict.fromkeys((text or "").split()))
    if not uris:
        raise ValidationError("Gib mindestens eine Weiterleitungsadresse an.")
    if len(uris) > 10:
        raise ValidationError("Höchstens zehn Weiterleitungsadressen sind möglich.")
    for uri in uris:
        try:
            parts = urlsplit(uri)
            host = parts.hostname
        except ValueError:
            host = None
        if not host or "#" in uri or "*" in uri or parts.username or len(uri) > 500:
            raise ValidationError(f"„{uri[:80]}“ ist keine gültige Weiterleitungsadresse.")
        if parts.scheme != "https" and not (parts.scheme == "http" and host in LOCAL_HOSTS):
            raise ValidationError(f"„{uri[:80]}“ muss mit https:// beginnen (http:// geht nur mit localhost).")
    return " ".join(uris)


@login_required
@require_POST
def manage(request):
    """Create and change own apps (developer page)."""
    action = request.POST.get("action")
    own = Application.objects.filter(user=request.user)
    try:
        if action == "create":
            name = request.POST.get("name", "").strip()[:100]
            if not name:
                raise ValidationError("Gib deiner Website einen Namen.")
            if own.count() >= MAX_APPS:
                raise ValidationError(f"Mehr als {MAX_APPS} Websites sind nicht möglich.")
            public = request.POST.get("kind") == "public"
            app = Application(
                user=request.user, name=name, redirect_uris=_redirect_uris(request.POST.get("redirect_uris")),
                client_type=Application.CLIENT_PUBLIC if public else Application.CLIENT_CONFIDENTIAL,
                authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            )
            secret = app.client_secret  # only a hash of it is stored
            app.full_clean()
            app.save()
            if not public:
                request.session[SECRET_KEY] = {"app": app.pk, "secret": secret}
            messages.success(request, f"„{name}“ ist angelegt.")
        else:
            app = get_object_or_404(own, pk=int_param(request.POST.get("app"), 0, 1, MAX_ID))
            if action == "save":
                app.redirect_uris = _redirect_uris(request.POST.get("redirect_uris"))
                app.save(update_fields=["redirect_uris", "updated"])
                messages.success(request, "Gespeichert.")
            elif action == "secret" and app.client_type == Application.CLIENT_CONFIDENTIAL:
                app.client_secret = secret = generate_client_secret()
                app.save(update_fields=["client_secret", "updated"])
                request.session[SECRET_KEY] = {"app": app.pk, "secret": secret}
            elif action == "delete":
                app.delete()
                messages.success(request, f"„{app.name}“ ist gelöscht.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect(reverse("developer") + "#oauth")


def developer_context(request):
    context = {"oauth": endpoints(request), "oauth_apps": []}
    if request.user.is_authenticated:
        # Shown once and then forgotten.
        new = request.session.pop(SECRET_KEY, None) or {}
        context["oauth_apps"] = [
            {"app": app, "secret": new.get("secret") if new.get("app") == app.pk else ""}
            for app in Application.objects.filter(user=request.user).order_by("name", "pk")
        ]
    return context


def connected_apps(user):
    """Websites that can currently read the profile of this person."""
    now = timezone.now()
    ids = set(AccessToken.objects.filter(user=user, expires__gt=now).values_list("application_id", flat=True))
    ids |= set(RefreshToken.objects.filter(user=user, revoked__isnull=True).values_list("application_id", flat=True))
    return [
        {"pk": app.pk, "name": app.name, "host": urlsplit(app.redirect_uris.split()[0]).hostname}
        for app in Application.objects.filter(pk__in=ids - {None}).order_by("name") if app.redirect_uris
    ]


@login_required
@require_POST
def disconnect(request):
    app_id = int_param(request.POST.get("app"), 0, 1, MAX_ID)
    for model in (Grant, RefreshToken, AccessToken):
        model.objects.filter(user=request.user, application_id=app_id).delete()
    messages.success(request, "Die Website hat keinen Zugriff mehr.")
    return redirect("settings", "sicherheit")
