import re
from datetime import datetime

from django.db import models
from django.contrib.auth.models import User


def city_from_address(address):
    if not address:
        return ""
    parts = [p.strip() for p in str(address).replace("\n", ",").split(",") if p.strip()]
    if not parts:
        return ""
    if len(parts) >= 2:
        tail = parts[-1]
        match = re.match(r"^(?:[A-Z]{1,2}-)?\d{4,5}\s+(.+)$", tail)
        return match.group(1) if match else tail
    return parts[-1]


DAY_KEYS = ["mo", "di", "mi", "do", "fr", "sa", "so"]
DAY_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
DAY_LABELS = [
    "Montag", "Dienstag", "Mittwoch", "Donnerstag",
    "Freitag", "Samstag", "Sonntag",
]


def parse_hours_line(raw_line):
    """Return (weekday indexes, hours text) for one opening-hours line."""
    line = (raw_line or "").strip().lower()
    if not line:
        return None

    if ":" in line:
        day_part, rest = line.split(":", 1)
    else:
        match = re.match(r"^(.*?)\s+(\d.*)$", line)
        if not match:
            return None
        day_part, rest = match.group(1), match.group(2)

    day_part = day_part.replace("–", "-").replace("—", "-").strip()
    if "täglich" in day_part or "taeglich" in day_part:
        days = set(range(7))
    else:
        days = set()
        for part in re.split(r"[,/&]", day_part):
            part = part.strip()
            range_match = re.match(
                r"^(mo|di|mi|do|fr|sa|so)\s*-\s*(mo|di|mi|do|fr|sa|so)$", part
            )
            if range_match:
                start = DAY_KEYS.index(range_match.group(1))
                end = DAY_KEYS.index(range_match.group(2))
                if end >= start:
                    days.update(range(start, end + 1))
                else:
                    days.update(range(start, 7))
                    days.update(range(0, end + 1))
                continue
            token = part[:2]
            if token in DAY_KEYS:
                days.add(DAY_KEYS.index(token))

    if not days:
        return None
    return days, rest.strip(" .;,")


def clean_hours_text(text):
    text = (text or "").strip(" .;,")
    if not text:
        return "Geschlossen"
    lower = text.lower()
    if "geschlossen" in lower or "closed" in lower:
        return "Geschlossen"
    if "24" in lower and ("h" in lower or "stunden" in lower or "00:00" in lower):
        return "24 Stunden geöffnet"
    text = re.sub(r"(?<=\d)\s*[-–]\s*(?=\d)", "–", text)
    text = re.sub(r"\buhr\b", "Uhr", text)
    return text


class BusinessProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    business_name = models.CharField(max_length=300)
    slogan = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    logo_url = models.URLField(blank=True)
    website = models.URLField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    service_area = models.CharField(max_length=500, blank=True, help_text="z.B. Berlin, Brandenburg, deutschlandweit")
    opening_hours = models.TextField(blank=True, help_text="Mo-Fr: 9-18 Uhr, Sa: 10-14 Uhr")
    special_hours = models.TextField(blank=True, help_text="Feiertage, Sonderzeiten")
    category = models.CharField(max_length=200, blank=True, help_text="z.B. Restaurant, Arzt, Handwerker")
    inquiry_url = models.URLField(blank=True, help_text="Link zum Kontakt-/Anfrageformular")
    tags = models.CharField(max_length=500, blank=True, help_text="Kommagetrennt: handwerk, notdienst, 24h")
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def city(self):
        return city_from_address(self.address)

    def average_rating(self):
        avg = self.reviews.aggregate(models.Avg("rating"))["rating__avg"]
        return round(avg, 1) if avg else 0

    def review_count(self):
        return self.reviews.count()

    def _day_hours(self, day_index):
        if not self.opening_hours:
            return None
        found = None
        for raw_line in self.opening_hours.splitlines():
            parsed = parse_hours_line(raw_line)
            if parsed and day_index in parsed[0]:
                found = parsed[1]
        return found

    def today_hours(self):
        if not self.opening_hours:
            return ""
        value = self._day_hours(datetime.now().weekday())
        if value is None:
            return ""
        return clean_hours_text(value)

    def weekly_hours(self):
        today = datetime.now().weekday()
        rows = []
        for index, short in enumerate(DAY_SHORT):
            raw = self._day_hours(index)
            hours = clean_hours_text(raw) if raw is not None else "Geschlossen"
            rows.append({
                "short": short,
                "label": DAY_LABELS[index],
                "hours": hours,
                "today": index == today,
                "closed": hours == "Geschlossen",
            })
        return rows

    def is_open_now(self):
        if not self.opening_hours:
            return None

        now = datetime.now()
        rest = self._day_hours(now.weekday())
        if rest is None:
            return None

        lower = rest.lower()
        current = now.hour * 60 + now.minute

        if "geschlossen" in lower or "closed" in lower:
            return False
        if "rund um die uhr" in lower:
            return True
        if "24" in lower and ("h" in lower or "stunden" in lower or "00:00" in lower):
            return True
        if "nach vereinbarung" in lower or "termin" in lower:
            return None

        windows = re.findall(
            r"(\d{1,2})(?:[:.](\d{2}))?\s*(?:uhr)?\s*(?:-|–|bis)\s*(\d{1,2})(?:[:.](\d{2}))?",
            rest,
        )
        if not windows:
            return None

        for start_h, start_m, end_h, end_m in windows:
            start = int(start_h) * 60 + int(start_m or 0)
            end = int(end_h) * 60 + int(end_m or 0)
            if end < start:
                if current >= start or current < end:
                    return True
            elif start <= current < end:
                return True
        return False

    def __str__(self):
        return self.business_name


class BusinessService(models.Model):
    profile = models.ForeignKey(
        BusinessProfile, on_delete=models.CASCADE, related_name="services"
    )
    name = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    image_url = models.URLField(blank=True)

    def __str__(self):
        return self.name


class BusinessReview(models.Model):
    profile = models.ForeignKey(
        BusinessProfile, on_delete=models.CASCADE, related_name="reviews"
    )
    author = models.ForeignKey(User, on_delete=models.CASCADE)
    rating = models.PositiveSmallIntegerField(choices=[(i, str(i)) for i in range(1, 6)])
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.author} - {self.rating}★"
