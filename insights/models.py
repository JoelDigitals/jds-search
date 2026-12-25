import secrets

from django.contrib.auth.models import User
from django.db import models


class AnalyticsSnapshot(models.Model):
    date = models.DateField(unique=True)
    searches = models.PositiveIntegerField(default=0)
    page_views = models.PositiveIntegerField(default=0)
    mails_sent = models.PositiveIntegerField(default=0)
    events_created = models.PositiveIntegerField(default=0)
    products_listed = models.PositiveIntegerField(default=0)
    ai_chats = models.PositiveIntegerField(default=0)
    new_users = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return str(self.date)


def new_key():
    return secrets.token_hex(8)


class Site(models.Model):
    """A domain whose visits are measured."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sites")
    domain = models.CharField(max_length=253)
    key = models.CharField(max_length=16, unique=True, default=new_key, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["domain"]
        constraints = [models.UniqueConstraint(fields=["owner", "domain"], name="one_site_per_owner")]

    def __str__(self):
        return self.domain


class Visit(models.Model):
    """One session. Holds no IP address; `visitor` is a hash that changes every day."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="visits")
    visitor = models.CharField(max_length=32)
    started_at = models.DateTimeField()
    last_seen = models.DateTimeField()
    seconds = models.PositiveIntegerField(default=0)
    views = models.PositiveIntegerField(default=0)
    events = models.PositiveIntegerField(default=0)
    entry = models.CharField(max_length=300, blank=True)
    exit = models.CharField(max_length=300, blank=True)
    channel = models.CharField(max_length=20)
    source = models.CharField(max_length=120)
    campaign = models.CharField(max_length=120, blank=True)
    device = models.CharField(max_length=10)
    browser = models.CharField(max_length=30)
    system = models.CharField(max_length=30)
    language = models.CharField(max_length=8, blank=True)
    country = models.CharField(max_length=2, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["site", "started_at"]),
            models.Index(fields=["site", "visitor", "last_seen"]),
            models.Index(fields=["site", "last_seen"]),
        ]

    def __str__(self):
        return f"{self.site} {self.started_at:%Y-%m-%d %H:%M}"


class Hit(models.Model):
    """A page view (empty name) or an event on a page."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="hits")
    visit = models.ForeignKey(Visit, on_delete=models.CASCADE, related_name="hits")
    at = models.DateTimeField()
    path = models.CharField(max_length=300)
    title = models.CharField(max_length=200, blank=True)
    name = models.CharField(max_length=80, blank=True)
    token = models.CharField(max_length=16, blank=True)
    seconds = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["site", "at"]), models.Index(fields=["visit", "token"])]

    def __str__(self):
        return f"{self.name or 'view'} {self.path}"


class Audit(models.Model):
    """Result of one SEO, GEO and AEO check."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="audits")
    created_at = models.DateTimeField(auto_now_add=True)
    data = models.JSONField()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.site} {self.created_at:%Y-%m-%d}"
