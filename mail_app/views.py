import json
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from core.oauth import site_url
from core.utils import MAX_ID, int_param, safe_next
from . import accounts, delivery
from .models import Email, MailAccount, UserEmail

SYNC_AFTER = timedelta(minutes=5)

FOLDERS = [
    ("inbox", "Posteingang"),
    ("starred", "Markiert"),
    ("sent", "Gesendet"),
    ("draft", "Entwürfe"),
    ("archive", "Archiv"),
    ("spam", "Spam"),
    ("trash", "Papierkorb"),
]


def _sidebar(request, folder=""):
    return {
        "folders": FOLDERS,
        "current_folder": folder,
        "unread_count": Email.objects.filter(user=request.user, folder="inbox", is_read=False).count(),
        "address": delivery.address_for(request.user),
        "accounts": MailAccount.objects.filter(user=request.user),
    }


def needs_mailbox(view):
    """An account registered with an address of another provider first has to choose a mailbox."""
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not delivery.address_for(request.user) and not MailAccount.objects.filter(user=request.user).exists():
            return render(request, "mail_app/none.html")
        return view(request, *args, **kwargs)
    return wrapper


@needs_mailbox
def mail_home(request, folder="inbox"):
    names = dict(FOLDERS)
    if folder not in names:
        raise Http404
    query = request.GET.get("q", "").strip()
    emails = Email.objects.filter(user=request.user)
    if folder == "starred":
        emails = emails.filter(is_starred=True).exclude(folder="trash")
    else:
        emails = emails.filter(folder=folder)
    account = MailAccount.objects.filter(
        user=request.user, pk=int_param(request.GET.get("account"), 0, 1, MAX_ID)).first()
    if account:
        emails = emails.filter(account=account)
    if query:
        emails = emails.filter(
            Q(subject__icontains=query) | Q(body__icontains=query)
            | Q(sender__icontains=query) | Q(recipient__icontains=query)
        )
    return render(request, "mail_app/mail.html", {
        **_sidebar(request, folder), "emails": emails[:200], "query": query, "folder_name": names[folder],
        "account": account,
        "sync_due": folder == "inbox" and not query and MailAccount.objects.filter(user=request.user).filter(
            Q(last_sync=None) | Q(last_sync__lt=timezone.now() - SYNC_AFTER)).exists(),
    })


@needs_mailbox
def compose(request):
    draft = None
    draft_id = int_param(request.POST.get("draft") or request.GET.get("draft"), 0, 1, MAX_ID)
    if draft_id:
        draft = Email.objects.filter(pk=draft_id, user=request.user, folder="draft").first()

    form = {"to": "", "subject": "", "body": ""}
    error = ""
    address = delivery.address_for(request.user)
    senders = [a for a in MailAccount.objects.filter(user=request.user) if accounts.can_send(a)]
    chosen = request.POST.get("from", "")
    if request.method != "POST" and draft:
        chosen = str(draft.account_id or "")
    account = next((a for a in senders if str(a.pk) == chosen), None)
    if account is None and not address:
        account = senders[0] if senders else None
    if request.method == "POST":
        form = {key: request.POST.get(key, "").strip() for key in form}
        if request.POST.get("action") == "draft":
            draft = draft or Email(user=request.user, folder="draft", is_read=True)
            draft.account = account
            draft.sender = account.address if account else address
            draft.recipient = form["to"][:254]
            draft.subject = form["subject"][:500] or "(ohne Betreff)"
            draft.body = form["body"]
            draft.save()
            messages.success(request, "Entwurf gespeichert.")
            return redirect("mail_folder", "draft")
        try:
            validate_email(form["to"])
        except ValidationError:
            error = "Bitte gib eine gültige E-Mail-Adresse ein."
        if not error and not account and not address:
            error = "Über deine verbundenen Postfächer kannst du hier nur empfangen. Zum Senden brauchst du eine JDS-Adresse."
        if not error:
            _mail, problem = delivery.send(request.user, form["to"], form["subject"], form["body"], account)
            if draft:
                draft.delete()
            if problem:
                messages.error(request, f"{problem} Die Nachricht liegt in den Entwürfen.")
                return redirect("mail_folder", "draft")
            messages.success(request, f"E-Mail an {form['to']} gesendet.")
            return redirect("mail_home")
    elif draft:
        form = {"to": draft.recipient, "subject": draft.subject, "body": draft.body}
    else:
        form["to"] = request.GET.get("to", "")[:254]
        reply_id = int_param(request.GET.get("reply"), 0, 1, MAX_ID)
        if reply_id:
            original = get_object_or_404(Email, pk=reply_id, user=request.user)
            subject = original.subject
            account = next((a for a in senders if a.pk == original.account_id), account)
            quoted = "\n".join("> " + line for line in original.body.splitlines())
            form = {
                "to": original.sender,
                "subject": subject if subject.lower().startswith("re:") else f"Re: {subject}",
                "body": f"\n\n{original.sender} schrieb:\n{quoted}",
            }
        forward_id = int_param(request.GET.get("forward"), 0, 1, MAX_ID)
        if forward_id:
            original = get_object_or_404(Email, pk=forward_id, user=request.user)
            form = {
                "to": "", "subject": f"Fwd: {original.subject}"[:500],
                "body": f"\n\n---------- Weitergeleitete Nachricht ----------\nVon: {original.sender}\n"
                        f"An: {original.recipient}\nBetreff: {original.subject}\n\n{original.body}",
            }

    return render(request, "mail_app/compose.html", {
        **_sidebar(request), "form": form, "error": error, "draft": draft, "outside": delivery.can_send_outside(request.user),
        "senders": senders, "sender_account": account,
    })


@login_required
def mail_detail(request, pk):
    email = get_object_or_404(Email, pk=pk, user=request.user)
    if email.folder == "draft":
        return redirect(f"/mail/compose/?draft={email.pk}")
    if not email.is_read:
        email.is_read = True
        email.save(update_fields=["is_read"])
    return render(request, "mail_app/detail.html", {**_sidebar(request, email.folder), "email": email})


@login_required
@require_POST
def mail_action(request, pk, action):
    email = get_object_or_404(Email, pk=pk, user=request.user)
    if action in ("trash", "archive", "spam", "inbox"):
        email.folder = action
    elif action == "star":
        email.is_starred = not email.is_starred
    elif action == "unread":
        email.is_read = False
    elif action == "delete" and email.folder == "trash":
        email.delete()
        messages.success(request, "E-Mail endgültig gelöscht.")
        return redirect("mail_folder", "trash")
    else:
        raise Http404
    email.save()
    return redirect(safe_next(request, request.POST.get("next"), "mail_home"))


@login_required
@require_POST
def create_address(request):
    local = request.POST.get("email_local", "").strip().lower()
    if delivery.address_for(request.user):
        messages.error(request, "Du hast schon eine JDS-Adresse.")
        return redirect("mail_home")
    if problem := delivery.address_problem(local, request.user.username):
        messages.error(request, problem)
        return redirect("mail_accounts")
    UserEmail.objects.update_or_create(user=request.user, defaults={"address": local + delivery.DOMAIN})
    messages.success(request, f"Deine neue Adresse: {local}{delivery.DOMAIN}")
    return redirect("mail_home")


@sensitive_post_parameters("password")
@login_required
def account_list(request):
    form, error = {"address": "", "kind": ""}, ""
    if request.method == "POST" and accounts.ready():
        form = {key: request.POST.get(key, "").strip() for key in form}
        try:
            validate_email(form["address"])
            kind = form["kind"] or accounts.guess_provider(form["address"])
            account = accounts.connect(request.user, kind, form["address"], request.POST.get("password", ""))
        except ValidationError:
            error = "Bitte gib eine gültige E-Mail-Adresse ein."
        except accounts.AccountError as exc:
            error = str(exc)
        else:
            messages.success(request, f"{account.address} ist verbunden.")
            return redirect("mail_home")
    own = list(MailAccount.objects.filter(user=request.user))
    for account in own:
        account.name = "Gmail" if account.kind == "google" else accounts.PROVIDERS[account.kind][0]
        account.sends = accounts.can_send(account)
    return render(request, "mail_app/accounts.html", {
        "accounts": own, "address": delivery.address_for(request.user), "form": form, "error": error,
        "ready": accounts.ready(), "google": accounts.google_ready(), "smtp": settings.MAIL_SMTP,
        "providers": [(key, value[0]) for key, value in accounts.PROVIDERS.items()],
    })


@login_required
@require_POST
def disconnect_account(request, pk):
    account = get_object_or_404(MailAccount, pk=pk, user=request.user)
    accounts.disconnect(account)
    messages.success(request, f"{account.address} ist getrennt.")
    return redirect("mail_accounts")


@login_required
@require_POST
def sync(request):
    """Fetches one mailbox per request, so that several slow providers do not add up."""
    due = MailAccount.objects.filter(user=request.user).filter(
        Q(last_sync=None) | Q(last_sync__lt=timezone.now() - SYNC_AFTER))
    account = due.first() if accounts.ready() else None
    new = accounts.sync(account) if account else 0
    return JsonResponse({"new": new, "more": bool(account) and due.exists()})


@login_required
@require_POST
def google_start(request):
    if not accounts.google_ready():
        raise Http404
    return redirect(accounts.google_start(request.session, site_url(request) + reverse("mail_google_callback")))


@login_required
def google_callback(request):
    if not accounts.google_ready():
        raise Http404
    try:
        account = accounts.google_finish(request.user, request.session, request.GET)
    except accounts.AccountError as exc:
        messages.error(request, str(exc))
        return redirect("mail_accounts")
    messages.success(request, f"{account.address} ist verbunden.")
    return redirect("mail_home")


@csrf_exempt
def mail_webhook(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    # Without a secret anyone could put mails into the inboxes.
    if not settings.MAIL_WEBHOOK_SECRET or not constant_time_compare(
        request.GET.get("secret", ""), settings.MAIL_WEBHOOK_SECRET
    ):
        return JsonResponse({"error": "forbidden"}, status=403)

    if request.content_type == "application/json":
        try:
            data = json.loads(request.body)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return JsonResponse({"error": "invalid JSON"}, status=400)
        return JsonResponse({"status": "ok" if delivery.receive_parsed(data) else "ignored"})

    mail = delivery.receive(
        request.POST.get("from", ""),
        request.POST.get("to", ""),
        request.POST.get("subject", ""),
        request.POST.get("text", request.POST.get("body", "")),
    )
    return JsonResponse({"status": "ok" if mail else "ignored"})
