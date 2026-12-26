import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.utils import MAX_ID, int_param, safe_next
from . import delivery
from .models import Email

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
    }


@login_required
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
    if query:
        emails = emails.filter(
            Q(subject__icontains=query) | Q(body__icontains=query)
            | Q(sender__icontains=query) | Q(recipient__icontains=query)
        )
    return render(request, "mail_app/mail.html", {
        **_sidebar(request, folder), "emails": emails[:200], "query": query, "folder_name": names[folder],
    })


@login_required
def compose(request):
    draft = None
    draft_id = int_param(request.POST.get("draft") or request.GET.get("draft"), 0, 1, MAX_ID)
    if draft_id:
        draft = Email.objects.filter(pk=draft_id, user=request.user, folder="draft").first()

    form = {"to": "", "subject": "", "body": ""}
    error = ""
    if request.method == "POST":
        form = {key: request.POST.get(key, "").strip() for key in form}
        if request.POST.get("action") == "draft":
            draft = draft or Email(user=request.user, folder="draft", is_read=True)
            draft.sender = delivery.address_for(request.user)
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
        else:
            _mail, problem = delivery.send(request.user, form["to"], form["subject"], form["body"])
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
        **_sidebar(request), "form": form, "error": error, "draft": draft, "outside": delivery.can_send_outside(),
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
