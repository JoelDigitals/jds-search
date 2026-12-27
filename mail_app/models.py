from django.db import models
from django.contrib.auth.models import User


class UserEmail(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="email_address")
    # None: the account was created with an address of another provider and has no JDS mailbox.
    address = models.EmailField(unique=True, null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.address == "":
            self.address = f"{self.user.username.lower()}@jds-search.de"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.address or "(keine JDS-Adresse)"


class MailAccount(models.Model):
    """A mailbox of another provider, see accounts.py."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mail_accounts")
    address = models.EmailField()
    kind = models.CharField(max_length=20)  # "google" or a key of accounts.PROVIDERS
    secret = models.TextField()  # encrypted
    cursor = models.CharField(max_length=60, blank=True)
    error = models.CharField(max_length=300, blank=True)
    last_sync = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["address"]
        constraints = [models.UniqueConstraint(fields=["user", "address"], name="mail_account_once")]

    def __str__(self):
        return self.address


class Email(models.Model):
    FOLDER_CHOICES = [
        ("inbox", "Posteingang"),
        ("sent", "Gesendet"),
        ("draft", "Entwürfe"),
        ("trash", "Papierkorb"),
        ("archive", "Archiv"),
        ("spam", "Spam"),
    ]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="emails")
    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, null=True, blank=True, related_name="emails")
    # db_default: the old version still inserts mails while Render switches to the new one.
    remote_id = models.CharField(max_length=100, blank=True, default="", db_default="")
    sender = models.EmailField()
    recipient = models.EmailField()
    subject = models.CharField(max_length=500)
    body = models.TextField(blank=True)
    folder = models.CharField(max_length=20, choices=FOLDER_CHOICES, default="inbox")
    is_read = models.BooleanField(default=False)
    is_starred = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(
            fields=["account", "remote_id"], condition=~models.Q(remote_id=""), name="mail_imported_once")]

    def __str__(self):
        return self.subject
