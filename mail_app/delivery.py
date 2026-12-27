"""Sending and receiving mail for JDS addresses."""
import hashlib
import logging
import re

import requests
from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone

from . import accounts
from .models import Email, UserEmail

logger = logging.getLogger(__name__)

DOMAIN = "@jds-search.de"


def address_for(user):
    """The JDS address, or "" for an account without one."""
    entry = UserEmail.objects.filter(user=user).first()
    return (entry.address or "") if entry else f"{user.username.lower()}{DOMAIN}"


def address_problem(local, username):
    """Why the user cannot get this JDS address ("" = free)."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", local):
        return "Die E-Mail-Adresse darf nur Buchstaben, Zahlen, Punkt, Binde- und Unterstrich enthalten."
    if (UserEmail.objects.filter(address__iexact=local + DOMAIN).exists()
            or User.objects.filter(username__iexact=local).exclude(username=username).exists()):
        return "Diese E-Mail-Adresse ist bereits vergeben."
    return ""


def user_for(address):
    address = (address or "").strip().lower()
    if not address.endswith(DOMAIN):
        return None
    entry = UserEmail.objects.filter(address__iexact=address).select_related("user").first()
    if entry:
        return entry.user
    user = User.objects.filter(username__iexact=address[: -len(DOMAIN)]).first()
    # A user with an own address does not also receive mail for the user name.
    if user and UserEmail.objects.filter(user=user).exists():
        return None
    return user


def receive(sender, recipient, subject, body, folder="inbox"):
    user = user_for(recipient)
    if user is None:
        return None
    return Email.objects.create(
        user=user, sender=sender[:254], recipient=recipient, subject=(subject or "Kein Betreff")[:500],
        body=body, folder=folder,
    )


def _addresses(value):
    """Addresses in the format of mailparser: {"value": [{"address": ...}]}, or a list of them."""
    items = value if isinstance(value, list) else [value]
    found = []
    for item in items:
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            found += [entry.get("address") or "" for entry in item.get("value") or [] if isinstance(entry, dict)]
    return [address.strip().lower() for address in found if address]


def plain_text(html):
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "head", "title"]):
        tag.decompose()
    lines = (" ".join(line.split()) for line in soup.get_text("\n").splitlines())
    return "\n".join(line for line in lines if line)


def receive_parsed(data):
    """A mail as Forward Email posts it. Returns the number of delivered copies."""
    sender = next(iter(_addresses(data.get("from"))), "")
    recipients = dict.fromkeys(_addresses(data.get("recipients")) or _addresses(data.get("to")))
    text = str(data.get("text") or "").strip() or plain_text(str(data.get("html") or ""))
    dmarc = data.get("dmarc")
    status = dmarc.get("status") if isinstance(dmarc, dict) else None
    # The sender address is forged.
    folder = "spam" if isinstance(status, dict) and status.get("result") == "fail" else "inbox"
    count = 0
    for recipient in recipients:
        message_id = data.get("messageId")
        key = "mail:seen:" + hashlib.sha256(f"{message_id} {recipient}".encode()).hexdigest()
        # The provider repeats a delivery if the answer took too long.
        if message_id and cache.get(key):
            continue
        if receive(sender, recipient, str(data.get("subject") or ""), text, folder):
            cache.set(key, 1, 2 * 86400)
            count += 1
    return count


def can_send_outside(user):
    if settings.SMTP2GO_API_KEY:
        return user.is_superuser or bool({"*", user.username.lower()} & settings.MAIL_SENDERS)
    return bool(settings.RESEND_API_KEY or settings.EMAIL_HOST_USER)


def daily_limit(user, account=None):
    named = user.is_superuser or user.username.lower() in settings.MAIL_SENDERS
    shared = settings.SMTP2GO_API_KEY and not account and not named
    return settings.MAIL_SHARED_LIMIT if shared else settings.MAIL_DAILY_LIMIT


def _limit_reached(user, account=None):
    """Keeps a single account from using the domain for spam."""
    key = f"mail:sent:{user.pk}:{timezone.localdate()}"
    cache.add(key, 0, 86400)
    return cache.incr(key) > daily_limit(user, account)


def _send_outside(sender, recipient, subject, body):
    if settings.SMTP2GO_API_KEY:
        response = requests.post(
            "https://eu-api.smtp2go.com/v3/email/send", timeout=15,
            headers={"X-Smtp2go-Api-Key": settings.SMTP2GO_API_KEY},
            json={"sender": sender, "to": [recipient], "subject": subject, "text_body": body or " "},
        )
        response.raise_for_status()
        # A refused recipient is also answered with 200.
        if response.json().get("data", {}).get("succeeded") != 1:
            raise requests.RequestException("SMTP2GO did not accept the mail", response=response)
    elif settings.RESEND_API_KEY:
        response = requests.post(
            "https://api.resend.com/emails", timeout=15,
            headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
            json={"from": sender, "to": [recipient], "subject": subject, "text": body or " "},
        )
        response.raise_for_status()
    else:
        send_mail(subject, body, sender, [recipient])


def send(user, recipient, subject, body, account=None):
    """Returns (stored mail, problem). JDS addresses are delivered directly, others by SMTP or the own account."""
    sender = account.address if account else address_for(user)
    subject = " ".join((subject or "").split())[:500] or "Kein Betreff"
    problem = ""

    if recipient.lower().endswith(DOMAIN):
        if receive(sender, recipient, subject, body) is None:
            problem = f"Die Adresse {recipient} gibt es bei JDS nicht."
    elif account:
        if _limit_reached(user, account):
            problem = f"Du hast heute schon {daily_limit(user, account)} Mails nach außen gesendet."
        else:
            try:
                accounts.send(account, recipient, subject, body)
            except accounts.AccountError as exc:
                problem = str(exc)
    elif not can_send_outside(user):
        problem = "Mit deiner JDS-Adresse erreichst du nur @jds-search.de. Verbinde für andere Empfänger ein eigenes Postfach."
    elif _limit_reached(user):
        problem = f"Du hast heute schon {daily_limit(user)} Mails nach außen gesendet."
    else:
        try:
            _send_outside(sender, recipient, subject, body)
        except Exception as exc:
            answer = getattr(exc, "response", None)
            logger.error("Mail delivery failed: %s %s", type(exc).__name__, answer.text[:300] if answer is not None else exc)
            problem = "Der Versand über den Mailserver ist fehlgeschlagen."

    mail = Email.objects.create(
        user=user, account=account, sender=sender, recipient=recipient, subject=subject, body=body,
        folder="draft" if problem else "sent", is_read=True,
    )
    return mail, problem
