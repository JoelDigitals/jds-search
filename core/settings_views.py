"""The settings of an account: name, password, devices, data. The mail address is only shown."""
from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from api.models import APIKey
from core import joel_digitals, oauth
from core.models import AppLink
from core.utils import MIN_PASSWORD
from jdai.models import ChatMessage, ChatSession
from mail_app.accounts import disconnect
from mail_app.models import Email, MailAccount, UserEmail
from marketplace.models import CloudFile, Product
from notes.models import Note
from planner.models import Event
from present.models import BusinessProfile, BusinessReview
from search.models import AdCampaign, SearchQuery


def _other_sessions(request):
    """Sessions do not know their user, so they have to be opened to find out."""
    user = str(request.user.pk)
    for session in Session.objects.filter(expire_date__gt=timezone.now()).exclude(pk=request.session.session_key).iterator():
        if session.get_decoded().get("_auth_user_id") == user:
            yield session


def _save_name(request):
    user = request.user
    user.first_name = request.POST.get("first_name", "").strip()[:150]
    user.last_name = request.POST.get("last_name", "").strip()[:150]
    user.save(update_fields=["first_name", "last_name"])
    return "Dein Name ist gespeichert."


def _save_password(request):
    user, new = request.user, request.POST.get("new_password", "")
    if not user.check_password(request.POST.get("password", "")):
        raise ValueError("Das aktuelle Passwort stimmt nicht.")
    if len(new) < MIN_PASSWORD:
        raise ValueError(f"Das neue Passwort braucht mindestens {MIN_PASSWORD} Zeichen.")
    if new != request.POST.get("new_password2", ""):
        raise ValueError("Die neuen Passwörter stimmen nicht überein.")
    user.set_password(new)
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)
    return "Dein Passwort ist geändert. Andere Geräte sind abgemeldet."


def _sign_out_others(request):
    sessions = list(_other_sessions(request))
    for session in sessions:
        session.delete()
    return "Alle anderen Geräte sind abgemeldet." if sessions else "Du bist auf keinem anderen Gerät angemeldet."


def _clear_history(request):
    SearchQuery.objects.filter(user=request.user).delete()
    return "Dein Suchverlauf ist gelöscht."


def _clear_chats(request):
    ChatSession.objects.filter(user=request.user).delete()
    return "Deine Chats mit JDAI sind gelöscht."


ACTIONS = {
    "name": _save_name, "password": _save_password, "sessions": _sign_out_others,
    "history": _clear_history, "chats": _clear_chats,
}


# key: (name, icon, explanation), the key is also the template core/account/<key>.html
SECTIONS = {
    "persoenlich": ("Persönliche Daten", "user", "Name, Benutzername und Adressen"),
    "sicherheit": ("Sicherheit", "lock", "Passwort, Geräte und verbundene Websites"),
    "daten": ("Daten und Datenschutz", "eye", "Verlauf, Chats, Download und Löschen"),
    "suche": ("Suche und KI", "search", "Treffer, Vorschläge und KI-Antworten"),
    "darstellung": ("Darstellung", "theme", "Design, Schriftgröße und Bewegung"),
    "dienste": ("Mail, Kalender und Maps", "grid", "Postfächer und Startansichten"),
}


def _section_data(user, section, request):
    if section == "persoenlich":
        return {"jds_address": UserEmail.objects.filter(user=user).values_list("address", flat=True).first(),
                "business": BusinessProfile.objects.filter(user=user).first()}
    if section == "sicherheit":
        return {"app_link": AppLink.objects.filter(user=user).first(), "app_ready": joel_digitals.configured(),
                "connected": oauth.connected_apps(user), "minimum": MIN_PASSWORD,
                "api_keys": APIKey.objects.filter(user=user, is_active=True).count(),
                "devices": sum(1 for _ in _other_sessions(request))}
    if section == "daten":
        return {"counts": (
            ("search_history", "Suchen", SearchQuery.objects.filter(user=user).count()),
            ("mail_home", "E-Mails", Email.objects.filter(user=user).count()),
            ("planner_home", "Termine", Event.objects.filter(calendar__user=user).count()),
            ("notes_home", "Notizen", Note.objects.filter(user=user).count()),
            ("jdai_home", "KI-Chats", ChatSession.objects.filter(user=user).count()))}
    if section == "dienste":
        return {"mailboxes": MailAccount.objects.filter(user=user)}
    return {}


@never_cache
@login_required
def settings_view(request, section=""):
    if section and section not in SECTIONS:
        raise Http404
    if request.method == "POST":
        action = ACTIONS.get(request.POST.get("action"))
        try:
            if action:
                messages.success(request, action(request))
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("settings", section) if section else redirect("profile")
    return render(request, f"core/account/{section or 'start'}.html", {
        "sections": [(key, *texts) for key, texts in SECTIONS.items()], "section": section,
        "section_name": SECTIONS[section][0] if section else "Übersicht",
        **_section_data(request.user, section, request),
    })


@never_cache
@login_required
def data_export(request):
    """Everything that belongs to the account, without passwords and keys."""
    user = request.user

    def rows(queryset, *fields):
        return list(queryset.values(*fields))

    data = {
        "konto": {
            "benutzername": user.username, "vorname": user.first_name, "nachname": user.last_name, "email": user.email,
            "jds_adresse": UserEmail.objects.filter(user=user).values_list("address", flat=True).first(),
            "angelegt": user.date_joined, "letzte_anmeldung": user.last_login,
        },
        "suchverlauf": rows(SearchQuery.objects.filter(user=user), "query", "results_count", "searched_at"),
        "postfaecher": rows(MailAccount.objects.filter(user=user), "address", "kind", "last_sync"),
        "emails": rows(Email.objects.filter(user=user), "folder", "sender", "recipient", "subject", "body", "is_read",
                       "is_starred", "created_at"),
        "termine": rows(Event.objects.filter(calendar__user=user), "calendar__name", "title", "description", "location",
                        "start_time", "end_time", "all_day", "repeat", "repeat_until"),
        "notizen": rows(Note.objects.filter(user=user), "title", "content", "is_pinned", "is_archived", "created_at", "updated_at"),
        "ki_chats": rows(ChatMessage.objects.filter(session__user=user).order_by("session", "created_at"), "session",
                         "session__title", "role", "content", "created_at"),
        "unternehmen": rows(BusinessProfile.objects.filter(user=user)),
        "bewertungen": rows(BusinessReview.objects.filter(author=user), "profile__business_name", "rating", "comment", "created_at"),
        "angebote": rows(Product.objects.filter(seller=user), "name", "description", "price", "image_url", "is_active", "created_at"),
        "dateien": rows(CloudFile.objects.filter(user=user), "name", "size", "view_url", "created_at"),
        "anzeigen": rows(AdCampaign.objects.filter(advertiser=user), "title", "description", "target_url", "keywords", "budget",
                         "spent", "clicks", "impressions", "created_at"),
    }
    response = JsonResponse(data, json_dumps_params={"ensure_ascii": False, "indent": 2})
    response["Content-Disposition"] = 'attachment; filename="jds-daten.json"'
    return response


@never_cache
@login_required
def account_delete(request):
    user, error = request.user, ""
    if request.method == "POST":
        if user.is_staff:
            error = "Ein Konto mit Verwaltungsrechten lässt sich hier nicht löschen."
        elif not user.check_password(request.POST.get("password", "")):
            error = "Das Passwort stimmt nicht."
        elif not request.POST.get("sure"):
            error = "Bitte bestätige, dass alles gelöscht werden soll."
        else:
            for account in MailAccount.objects.filter(user=user):
                disconnect(account)  # also takes back the permission at Google
            others = list(_other_sessions(request))
            with transaction.atomic():
                for session in others:
                    session.delete()
                user.delete()
            logout(request)
            messages.success(request, "Dein Konto und deine Daten sind gelöscht.")
            return redirect("landing")
    return render(request, "core/account_delete.html", {"error": error})
