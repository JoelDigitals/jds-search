import secrets
import hashlib
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


# What a key may do: area, name, [(level, name)]. Each level includes the ones before it.
AREAS = [
    ("mail", "Mail", [("list", "Nur auflisten, ohne Text"), ("read", "Lesen"), ("write", "Lesen, markieren und verschieben")]),
    ("calendar", "Kalender", [("read", "Lesen"), ("write", "Lesen und ändern")]),
    ("notes", "Notizen", [("read", "Lesen"), ("write", "Lesen und ändern")]),
    ("marketplace", "Marktplatz", [("write", "Eigene Produkte anbieten und ändern")]),
]
SEND = "mail:send"  # apart from the levels: a form on a website sends mails, but should not read any
RIGHTS = [f"{area}:{level}" for area, _name, levels in AREAS for level, _text in levels] + [SEND]
# Keys from the time before there were rights keep what they could do then, and get nothing new.
OLD_RIGHTS = "mail:list mail:send calendar:read"


def rights_from(data):
    """The rights chosen in the console, as they are stored."""
    chosen = [f"{area}:{data.get(area)}" for area, _name, _levels in AREAS]
    return " ".join(right for right in [*chosen, SEND if data.get("send") else ""] if right in RIGHTS)


class APIKey(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=200, default="Default")
    key_hash = models.CharField(max_length=128, unique=True)
    prefix = models.CharField(max_length=12)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)
    request_count = models.PositiveIntegerField(default=0)
    # db_default: for the keys that exist already, and those the old version creates while Render switches to the new one.
    rights = models.CharField(max_length=200, blank=True, default="", db_default=OLD_RIGHTS)

    def allows(self, right):
        """True if the key has this right or a higher level of the same area."""
        own = self.rights.split()
        if right in own:
            return True
        area, level = right.split(":")
        levels = next(([key for key, _text in levels] for name, _title, levels in AREAS if name == area), [])
        return level in levels and any(f"{area}:{higher}" in own for higher in levels[levels.index(level):])

    def choices(self):
        """[(area, name, levels, chosen level)] for the form in the console."""
        own = dict(right.split(":") for right in self.rights.split() if right != SEND)
        return [(area, name, levels, own.get(area, "")) for area, name, levels in AREAS]

    def sends(self):
        return SEND in self.rights.split()

    def summary(self):
        parts = [f"{name}: {dict(levels)[chosen]}" for _area, name, levels, chosen in self.choices() if chosen]
        return " · ".join(parts + (["Mails senden"] if self.sends() else [])) or "Nur das eigene Profil"

    @staticmethod
    def generate():
        key = "jds_" + secrets.token_hex(24)
        return key, hashlib.sha256(key.encode()).hexdigest(), key[:10]

    def __str__(self):
        return f"{self.name} ({self.prefix}...)"

    def log_use(self):
        self.last_used = timezone.now()
        self.request_count += 1
        self.save(update_fields=["last_used", "request_count"])


class APIRateLimit(models.Model):
    api_key = models.ForeignKey(APIKey, on_delete=models.CASCADE, related_name="rate_limits")
    endpoint = models.CharField(max_length=200)
    count = models.PositiveIntegerField(default=0)
    window_start = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["api_key", "endpoint"]
