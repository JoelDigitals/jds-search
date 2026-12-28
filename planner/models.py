from django.db import models
from django.contrib.auth.models import User


class Calendar(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="calendars")
    name = models.CharField(max_length=200)
    color = models.CharField(max_length=7, default="#4285f4")
    # A calendar from elsewhere (Google, Outlook, iCloud ...): its events are copied from this address, read only.
    url = models.CharField(max_length=1000, blank=True, default="", db_default="")
    synced_at = models.DateTimeField(null=True, blank=True)
    sync_error = models.CharField(max_length=300, blank=True, default="", db_default="")
    # Whoever knows this secret can read the calendar at /planner/feed/<token>.ics.
    feed_token = models.CharField(max_length=43, null=True, blank=True, unique=True)

    def __str__(self):
        return self.name


class Event(models.Model):
    calendar = models.ForeignKey(
        Calendar, on_delete=models.CASCADE, related_name="events"
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=500, blank=True)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    color = models.CharField(max_length=7, default="#4285f4")
    repeat = models.CharField(max_length=10, blank=True, choices=[
        ("", "Nie"), ("daily", "Täglich"), ("weekly", "Wöchentlich"), ("biweekly", "Alle zwei Wochen"),
        ("monthly", "Monatlich"), ("nthday", "Monatlich am gleichen Wochentag"),
        ("lastday", "Monatlich am letzten Wochentag dieser Art"), ("yearly", "Jährlich"),
    ])
    repeat_until = models.DateField(null=True, blank=True)
    # db_default: the server that is still running while a new version starts does not know these columns.
    repeat_interval = models.PositiveSmallIntegerField(default=1, db_default=1)
    repeat_days = models.CharField(max_length=20, blank=True, default="", db_default="")  # weekly: "0,2" = Mo, We
    repeat_count = models.PositiveSmallIntegerField(null=True, blank=True)
    skipped = models.TextField(blank=True, default="", db_default="")  # days without this event: "2026-03-05,..."
    reminder = models.PositiveIntegerField(null=True, blank=True)  # minutes before the start
    uid = models.CharField(max_length=300, blank=True, default="", db_default="")  # of an imported event
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_time"]

    def __str__(self):
        return self.title
