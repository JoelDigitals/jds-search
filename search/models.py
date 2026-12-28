from django.db import models
from django.utils import timezone
from django.contrib.auth.models import User
from urllib.parse import urlparse
import secrets


class DomainVerification(models.Model):
    METHOD_CHOICES = [("dns", "DNS TXT Record"), ("meta", "Meta-Tag"), ("file", "HTML-Datei")]
    STATUS_CHOICES = [("pending", "Ausstehend"), ("verified", "Verifiziert"), ("rejected", "Abgelehnt")]

    domain = models.CharField(max_length=253, unique=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="verified_domains")
    method = models.CharField(max_length=10, choices=METHOD_CHOICES, default="dns")
    token = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = "jds-verify-" + secrets.token_hex(20)
        super().save(*args, **kwargs)

    @property
    def host(self):
        return self.domain.removeprefix("www.")

    @property
    def dns_record(self):
        return f"jds-verification={self.token}"

    @property
    def file_name(self):
        return f"jds-verify-{self.token[:12]}.html"

    @property
    def meta_tag(self):
        return f'<meta name="jds-verify" content="{self.token}">'

    def __str__(self):
        return f"{self.domain} ({self.status})"


class SearchAppearance(models.Model):
    """How often a page of a confirmed website was shown and opened for a query on one day. Nothing about the visitor."""

    site = models.ForeignKey(DomainVerification, on_delete=models.CASCADE, related_name="appearances")
    day = models.DateField()
    query = models.CharField(max_length=200, blank=True)
    url = models.CharField(max_length=500)
    key = models.CharField(max_length=40, unique=True)  # hash of the four fields above
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    positions = models.PositiveIntegerField(default=0)  # sum, for the average

    class Meta:
        indexes = [models.Index(fields=["site", "day"])]

    def __str__(self):
        return f"{self.day} {self.query}"


class Sitemap(models.Model):
    site = models.ForeignKey(DomainVerification, on_delete=models.CASCADE, related_name="sitemaps")
    url = models.CharField(max_length=500)
    found = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["url"]
        constraints = [models.UniqueConstraint(fields=["site", "url"], name="one_sitemap_per_site")]

    def __str__(self):
        return self.url


class SearchIndex(models.Model):
    url = models.URLField(unique=True)
    title = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    content = models.TextField(blank=True)
    category = models.CharField(max_length=100, default="Web")
    domain = models.CharField(max_length=253, blank=True, db_index=True)
    keywords = models.TextField(blank=True)
    # Everything else the page says about itself, see metadata.read().
    meta = models.JSONField(default=dict, blank=True)
    is_verified = models.BooleanField(default=False, db_index=True)
    page_rank = models.FloatField(default=0.0)
    indexed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-indexed_at"]
        indexes = [models.Index(fields=["domain"]), models.Index(fields=["category"])]

    def save(self, *args, **kwargs):
        if not self.domain and self.url:
            self.domain = urlparse(self.url).netloc
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class CrawlQueue(models.Model):
    STATUS_CHOICES = [("pending", "Wartend"), ("crawling", "In Arbeit"), ("done", "Erledigt"), ("failed", "Fehler")]

    url = models.URLField(max_length=2000)
    priority = models.IntegerField(default=2)  # 1-4
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    domain = models.CharField(max_length=253, blank=True, db_index=True)
    depth = models.IntegerField(default=0)
    retries = models.IntegerField(default=0)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-priority", "created_at"]

    def save(self, *args, **kwargs):
        if not self.domain and self.url:
            self.domain = urlparse(self.url).netloc
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[P{self.priority}] {self.url}"


class CrawlLog(models.Model):
    url = models.URLField(max_length=2000)
    status_code = models.IntegerField(null=True)
    pages_indexed = models.IntegerField(default=0)
    pages_queued = models.IntegerField(default=0)
    duration_ms = models.IntegerField(default=0)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class SearchQuery(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="search_history")
    query = models.CharField(max_length=500)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    results_count = models.PositiveIntegerField(default=0)
    searched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-searched_at"]
        verbose_name_plural = "Search queries"

    def __str__(self):
        return self.query


class AdCampaign(models.Model):
    advertiser = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ad_campaigns")
    title = models.CharField(max_length=200)
    description = models.TextField(max_length=500)
    target_url = models.URLField()
    # One per line: broad, "phrase" or [exact]
    keywords = models.TextField(blank=True)
    negative_keywords = models.TextField(blank=True)
    # What the target page says about itself; decides if there are no keywords.
    site_text = models.TextField(blank=True)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    budget = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cost_per_click = models.DecimalField(max_digits=8, decimal_places=2, default=0.10)
    # At most this much on one day; empty: no limit but the budget
    daily_budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    spent = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    clicks = models.PositiveIntegerField(default=0)
    impressions = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def is_running(self):
        return self.is_active and self.remaining_budget() >= self.cost_per_click

    def remaining_budget(self):
        return max(self.budget - self.spent, 0)

    @property
    def status(self):
        """(good, bad or empty, label)"""
        today = timezone.localdate()
        if not self.is_running:
            return ("bad", "Budget aufgebraucht") if self.remaining_budget() < self.cost_per_click else ("", "Pausiert")
        if self.ends_on and self.ends_on < today:
            return "", "Beendet"
        if self.starts_on and self.starts_on > today:
            return "", f"Startet am {self.starts_on:%d.%m.%Y}"
        return "good", "Aktiv"


class AdStat(models.Model):
    """What a campaign achieved on one day with one search term (see ads_manager.py)."""
    campaign = models.ForeignKey(AdCampaign, on_delete=models.CASCADE, related_name="stats")
    day = models.DateField()
    term = models.CharField(max_length=200, blank=True)  # empty if it could point to a person
    keyword = models.CharField(max_length=80, blank=True)  # the one that fitted
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["campaign", "day", "term"], name="ad_stat_once")]


class Wallet(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="wallet")
    balance = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.user.username}: {self.balance} EUR"

    def charge(self, amount):
        from decimal import Decimal
        amount = Decimal(str(amount))
        if self.balance >= amount:
            self.balance -= amount
            self.save()
            return True
        return False


class RoadReport(models.Model):
    """A disturbance on the road, reported by someone in JDS Maps (see reports.py)."""
    KIND_CHOICES = [
        ("jam", "Stau"), ("accident", "Unfall"), ("closure", "Sperrung"),
        ("roadwork", "Baustelle"), ("hazard", "Gefahrenstelle"), ("weather", "Glätte oder Nebel"),
    ]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    latitude = models.FloatField()
    longitude = models.FloatField()
    heading = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Fahrtrichtung in Grad, 0 = Norden")
    confirmations = models.PositiveIntegerField(default=1)
    denials = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    seen_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-seen_at"]

    def __str__(self):
        return f"{self.get_kind_display()} ({self.latitude:.4f}, {self.longitude:.4f})"
