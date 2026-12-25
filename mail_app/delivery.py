"""Sending and receiving mail for JDS addresses."""
import logging

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail

from .models import Email, UserEmail

logger = logging.getLogger(__name__)

DOMAIN = "@jds-search.de"


def address_for(user):
    entry = UserEmail.objects.filter(user=user).first()
    return entry.address if entry else f"{user.username.lower()}{DOMAIN}"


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


def receive(sender, recipient, subject, body):
    user = user_for(recipient)
    if user is None:
        return None
    return Email.objects.create(
        user=user, sender=sender[:254], recipient=recipient, subject=(subject or "Kein Betreff")[:500],
        body=body, folder="inbox",
    )


def send(user, recipient, subject, body):
    """Returns (stored mail, problem). JDS addresses are delivered directly, others by SMTP."""
    sender = address_for(user)
    subject = " ".join((subject or "").split())[:500] or "Kein Betreff"
    problem = ""

    if recipient.lower().endswith(DOMAIN):
        if receive(sender, recipient, subject, body) is None:
            problem = f"Die Adresse {recipient} gibt es bei JDS nicht."
    elif not settings.DEBUG and not settings.EMAIL_HOST_USER:
        problem = "Der Versand an externe Adressen ist noch nicht eingerichtet."
    else:
        try:
            send_mail(subject, body, sender, [recipient])
        except Exception:
            logger.exception("SMTP delivery failed")
            problem = "Der Versand über den Mailserver ist fehlgeschlagen."

    mail = Email.objects.create(
        user=user, sender=sender, recipient=recipient, subject=subject, body=body,
        folder="draft" if problem else "sent", is_read=True,
    )
    return mail, problem
