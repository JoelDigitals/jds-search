"""Mailboxes of other providers inside JDS Mail: Gmail through its API, the others by IMAP and SMTP."""
import base64
import email
import email.policy
import hashlib
import imaplib
import logging
import re
import secrets
import smtplib
import ssl
import time
from datetime import datetime, timedelta, timezone as dt_timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Email, MailAccount

logger = logging.getLogger(__name__)

# Only known servers: a free host field would let visitors reach the internal network.
PROVIDERS = {
    "gmail": ("Gmail", "imap.gmail.com", "smtp.gmail.com"),
    "gmx": ("GMX", "imap.gmx.net", "mail.gmx.net"),
    "webde": ("WEB.DE", "imap.web.de", "smtp.web.de"),
    "icloud": ("iCloud", "imap.mail.me.com", "smtp.mail.me.com"),
    "yahoo": ("Yahoo", "imap.mail.yahoo.com", "smtp.mail.yahoo.com"),
    "tonline": ("T-Online", "secureimap.t-online.de", "securesmtp.t-online.de"),
    "strato": ("STRATO", "imap.strato.de", "smtp.strato.de"),
    "ionos": ("IONOS", "imap.ionos.de", "smtp.ionos.de"),
    "mailbox": ("mailbox.org", "imap.mailbox.org", "smtp.mailbox.org"),
    "posteo": ("Posteo", "posteo.de", "posteo.de"),
}
MAX_ACCOUNTS = 5
BATCH = 25  # mails per run
CHUNK = 10  # mails per request to the IMAP server and per write to the database
TIME_LIMIT = 15  # seconds per run; Render ends a request after 30
MAX_BYTES = 300_000  # per mail; the text comes before the attachments
PAUSE = timedelta(minutes=1)

GOOGLE_SCOPES = ("https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.send")
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"


class AccountError(Exception):
    """The message is shown to the user."""


# --- stored credentials ---

def ready():
    return bool(settings.MAIL_ACCOUNT_KEY)


def google_ready():
    return bool(ready() and settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _fernet():
    # An own key: SECRET_KEY has a public default value.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.MAIL_ACCOUNT_KEY.encode()).digest()))


def _secret(account):
    try:
        return _fernet().decrypt(account.secret.encode()).decode()
    except InvalidToken:
        raise AccountError("Die Zugangsdaten sind nicht mehr lesbar. Bitte verbinde das Postfach neu.")


def _save(user, address, kind, secret):
    address = address.strip().lower()
    known = MailAccount.objects.filter(user=user)
    if not known.filter(address=address).exists() and known.count() >= MAX_ACCOUNTS:
        raise AccountError(f"Du kannst höchstens {MAX_ACCOUNTS} Postfächer verbinden.")
    account, _new = MailAccount.objects.update_or_create(
        user=user, address=address,
        defaults={"kind": kind, "secret": _fernet().encrypt(secret.encode()).decode(), "error": "", "last_sync": None},
    )
    return account


# --- Google ---

def google_start(session, redirect_uri):
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    session["google_mail"] = {"state": state, "verifier": verifier, "redirect_uri": redirect_uri}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(GOOGLE_SCOPES), "access_type": "offline", "prompt": "consent select_account",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


def _google_token(**data):
    try:
        response = requests.post(GOOGLE_TOKEN, timeout=10, data={
            "client_id": settings.GOOGLE_CLIENT_ID, "client_secret": settings.GOOGLE_CLIENT_SECRET, **data,
        })
        answer = response.json()
    except (requests.RequestException, ValueError):
        raise AccountError("Google ist gerade nicht erreichbar.")
    if response.status_code != 200 or not answer.get("access_token"):
        logger.warning("Google token request failed: %s", answer.get("error"))
        raise AccountError("Google hat den Zugriff abgelehnt. Bitte verbinde das Postfach neu.")
    return answer


def google_finish(user, session, params):
    started = session.pop("google_mail", None)
    if not started or not secrets.compare_digest(started["state"].encode(), params.get("state", "").encode()):
        raise AccountError("Die Verbindung ist abgelaufen. Bitte versuche es noch einmal.")
    if not params.get("code"):
        raise AccountError("Du hast die Freigabe bei Google abgebrochen.")
    answer = _google_token(
        grant_type="authorization_code", code=params["code"], code_verifier=started["verifier"],
        redirect_uri=started["redirect_uri"],
    )
    if not set(GOOGLE_SCOPES) <= set(answer.get("scope", "").split()) or not answer.get("refresh_token"):
        raise AccountError("Bitte erlaube bei Google das Lesen und das Senden von E-Mails.")
    profile = _gmail(answer["access_token"], "GET", "/profile")
    return _save(user, profile["emailAddress"], "google", answer["refresh_token"])


def _gmail(token, method, path, **kwargs):
    try:
        response = requests.request(
            method, GMAIL_API + path, timeout=15, headers={"Authorization": f"Bearer {token}"}, **kwargs)
        if response.status_code >= 400:
            logger.warning("Gmail answered %s: %s", response.status_code, response.text[:300])
            raise AccountError("Gmail hat die Anfrage abgelehnt.")
        return response.json()
    except (requests.RequestException, ValueError):
        raise AccountError("Gmail ist gerade nicht erreichbar.")


def _gmail_text(part, kind):
    if part.get("mimeType") == kind and not part.get("filename"):
        data = part.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    for child in part.get("parts") or []:
        if text := _gmail_text(child, kind):
            return text
    return ""


def _gmail_new(account, deadline):
    token = _google_token(grant_type="refresh_token", refresh_token=_secret(account))["access_token"]
    last = int(account.cursor or 0)  # milliseconds
    params = {"labelIds": "INBOX", "maxResults": 200 if last else BATCH}
    if last:
        params["q"] = f"after:{last // 1000}"
    found = _gmail(token, "GET", "/messages", params=params).get("messages") or []
    known = set(Email.objects.filter(
        account=account, remote_id__in=[item["id"] for item in found]).values_list("remote_id", flat=True))
    # Oldest first, so that an interrupted run continues where it stopped.
    for item in [item for item in reversed(found) if item["id"] not in known][:BATCH]:
        if time.monotonic() > deadline:
            return
        data = _gmail(token, "GET", f"/messages/{item['id']}", params={"format": "full"})
        moment = int(data.get("internalDate") or 0)
        if last and moment <= last:
            continue
        payload = data.get("payload") or {}
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers") or []}
        yield str(moment), {
            "remote_id": item["id"], "sender": headers.get("from", ""), "subject": headers.get("subject", ""),
            "text": _gmail_text(payload, "text/plain"), "html": _gmail_text(payload, "text/html"),
            "is_read": "UNREAD" not in (data.get("labelIds") or []),
            "date": datetime.fromtimestamp(moment / 1000, dt_timezone.utc),
        }


# --- IMAP and SMTP ---

def _login_error(name):
    if name == "Gmail":
        return AccountError(
            "Gmail hat die Anmeldung abgelehnt. Dein normales Google-Passwort geht hier nicht: "
            "Erstelle ein App-Passwort (16 Buchstaben) und füge es hier ein.")
    return AccountError(
        f"{name} hat die Anmeldung abgelehnt. Meist brauchst du ein App-Passwort und musst IMAP beim Anbieter einschalten.")


def _open(kind, address, password):
    name, host, _smtp = PROVIDERS[kind]
    try:
        box = imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=10)
    except (OSError, imaplib.IMAP4.error):
        raise AccountError(f"{name} ist gerade nicht erreichbar.")
    try:
        box.login(address, password)
    except (imaplib.IMAP4.error, OSError, ValueError):
        _close(box)
        raise _login_error(name)
    return box


def _close(box):
    try:
        box.logout()
    except (OSError, imaplib.IMAP4.error):
        pass


def connect(user, kind, address, password):
    if kind not in PROVIDERS:
        raise AccountError("Bitte wähle einen Anbieter aus der Liste.")
    if kind == "gmail":
        password = "".join(password.split())  # Google shows app passwords in groups of four
    _close(_open(kind, address, password))
    return _save(user, address, kind, password)


def _part_text(message, kind):
    part = message.get_body((kind,))
    if part is None:
        return ""
    try:
        return part.get_content()
    except (LookupError, ValueError):  # unknown charset
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _fetched(answer, uids):
    """The mails of one answer: {uid: (flags, raw mail)}. The server may name uid and flags before or after the mail."""
    found = []
    for item in answer:
        if isinstance(item, tuple):
            found.append([item[0], item[1]])
        elif item and found:
            found[-1][0] += b" " + item
    mails = {}
    for about, raw in found:
        uid = re.search(rb"\bUID (\d+)", about)
        if uid and int(uid[1]) in uids:
            mails[int(uid[1])] = about, raw
    return mails


def _imap_new(account, deadline):
    box = _open(account.kind, account.address, _secret(account))
    try:
        box.select("INBOX", readonly=True)
        validity = (box.response("UIDVALIDITY")[1] or [b"0"])[0] or b"0"
        validity = validity.decode()
        old_validity, _, last = account.cursor.partition(":")
        last = int(last or 0)
        found = box.uid("search", None, f"UID {last + 1}:*" if last and old_validity == validity else "ALL")[1]
        uids = sorted(int(uid) for uid in (found[0] or b"").split())
        if last and old_validity != validity:
            # The provider numbered all mails anew. Importing them again would only create duplicates.
            yield f"{validity}:{uids[-1] if uids else 0}", None
            return
        # "n:*" always contains the newest mail, even if it is older than n.
        uids = [uid for uid in uids if uid > last][:BATCH] if last else uids[-BATCH:]
        for start in range(0, len(uids), CHUNK):
            if time.monotonic() > deadline:
                return
            chunk = uids[start:start + CHUNK]
            answer = box.uid("fetch", ",".join(map(str, chunk)), f"(FLAGS BODY.PEEK[]<0.{MAX_BYTES}>)")[1]
            for uid, (flags, raw) in sorted(_fetched(answer, chunk).items()):
                message = email.message_from_bytes(raw, policy=email.policy.default)
                try:
                    date = parsedate_to_datetime(str(message.get("date", "")))
                except (TypeError, ValueError):
                    date = None
                yield f"{validity}:{uid}", {
                    "remote_id": f"{validity}:{uid}", "sender": str(message.get("from", "")),
                    "subject": str(message.get("subject", "")), "text": _part_text(message, "plain"),
                    "html": _part_text(message, "html"), "is_read": b"\\Seen" in flags, "date": date,
                }
    except (imaplib.IMAP4.error, OSError):
        raise AccountError(f"{PROVIDERS[account.kind][0]} hat die Verbindung unterbrochen.")
    finally:
        _close(box)


# --- for the views ---

def _as_mail(account, item, now):
    from .delivery import plain_text

    date = item["date"] or now
    if timezone.is_naive(date):
        date = timezone.make_aware(date, dt_timezone.utc)
    body = item["text"].strip() or plain_text(item["html"])
    return min(date, now), Email(
        account=account, remote_id=item["remote_id"], user_id=account.user_id, recipient=account.address,
        is_read=item["is_read"],
        # PostgreSQL does not accept NUL characters.
        sender=(parseaddr(item["sender"])[1] or item["sender"]).replace("\0", "")[:254],
        subject=" ".join(item["subject"].replace("\0", "").split())[:500] or "Kein Betreff",
        body=body.replace("\0", "")[:200_000],
    )


def _store(account, items, cursor):
    """Writes several mails at once: every query travels to the database and back. Returns the number of new mails."""
    now = timezone.now()
    known = set(Email.objects.filter(
        account=account, remote_id__in=[item["remote_id"] for item in items]).values_list("remote_id", flat=True))
    dates, mails = {}, []
    for item in items:
        if item["remote_id"] not in known:
            dates[item["remote_id"]], mail = _as_mail(account, item, now)
            mails.append(mail)
    if mails:
        with transaction.atomic():
            Email.objects.bulk_create(mails)
            for mail in mails:
                mail.created_at = dates[mail.remote_id]  # auto_now_add has set the current time
            Email.objects.bulk_update(mails, ["created_at"])
    MailAccount.objects.filter(pk=account.pk).update(cursor=cursor)
    return len(mails)


def sync(account):
    """Fetches new mails. Returns their number."""
    now = timezone.now()
    free = MailAccount.objects.filter(pk=account.pk).filter(Q(last_sync=None) | Q(last_sync__lt=now - PAUSE))
    if not free.update(last_sync=now):
        return 0  # another tab is already doing it
    count, problem, waiting, cursor = 0, "", [], None
    deadline = time.monotonic() + TIME_LIMIT
    try:
        try:
            for cursor, item in (_gmail_new if account.kind == "google" else _imap_new)(account, deadline):
                if item:
                    waiting.append(item)
                if len(waiting) == CHUNK:
                    ready_items, waiting = waiting, []
                    count += _store(account, ready_items, cursor)
        finally:  # what arrived before an interruption stays
            if cursor is not None:
                count += _store(account, waiting, cursor)
    except AccountError as exc:
        problem = str(exc)
    except Exception:
        logger.exception("Fetching mails failed for account %s", account.pk)
        problem = "Beim Abrufen ist ein Fehler aufgetreten."
    changes = {"error": problem}
    if count and not problem and (count >= BATCH or time.monotonic() > deadline):
        changes["last_sync"] = None  # more mails are waiting: the page asks again at once
    MailAccount.objects.filter(pk=account.pk).update(**changes)
    return count


def can_send(account):
    return account.kind == "google" or settings.MAIL_SMTP


def send(account, recipient, subject, body):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = account.address, recipient, subject
    message.set_content(body or " ")
    if account.kind == "google":
        token = _google_token(grant_type="refresh_token", refresh_token=_secret(account))["access_token"]
        _gmail(token, "POST", "/messages/send", json={"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()})
        return
    name, _imap, host = PROVIDERS[account.kind]
    if not settings.MAIL_SMTP:
        raise AccountError(f"Senden über {name} ist auf diesem Server nicht möglich.")
    try:
        with smtplib.SMTP(host, 587, timeout=10) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(account.address, _secret(account))
            server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise _login_error(name)
    except (smtplib.SMTPException, OSError, ValueError):
        raise AccountError(f"{name} hat die Nachricht nicht angenommen.")


def disconnect(account):
    if account.kind == "google":
        try:
            requests.post("https://oauth2.googleapis.com/revoke", data={"token": _secret(account)}, timeout=8)
        except (AccountError, requests.RequestException):
            pass  # the account is removed here in any case
    account.delete()


def guess_provider(address):
    domain = re.sub(r"^.*@", "", address.lower())
    return {
        "gmail.com": "gmail", "googlemail.com": "gmail", "gmx.de": "gmx", "gmx.net": "gmx", "gmx.at": "gmx",
        "web.de": "webde", "icloud.com": "icloud", "me.com": "icloud", "yahoo.de": "yahoo", "yahoo.com": "yahoo",
        "t-online.de": "tonline", "mailbox.org": "mailbox", "posteo.de": "posteo",
    }.get(domain, "")
