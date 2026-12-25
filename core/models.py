from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class AppLink(models.Model):
    """JDS account connected to a Joel Digitals account. Only created after the code was confirmed in the app."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="app_link")
    email = models.EmailField()
    confirm_login = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} ({self.email})"


class AppRequest(models.Model):
    """A login or password reset waiting for approval in the app. Kept for a day to limit the number of resets."""
    LOGIN, RESET = "login", "reset"

    link = models.ForeignKey(AppLink, on_delete=models.CASCADE, related_name="requests")
    kind = models.CharField(max_length=10, choices=[(LOGIN, "Anmeldung"), (RESET, "Passwort zurücksetzen")])
    token = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=10)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
