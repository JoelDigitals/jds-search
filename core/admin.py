from django.contrib import admin

from .models import AppLink


@admin.register(AppLink)
class AppLinkAdmin(admin.ModelAdmin):
    """Delete an entry here if someone has lost access to the app."""
    list_display = ["user", "email", "confirm_login", "created_at"]
    search_fields = ["user__username", "email"]
    readonly_fields = ["user", "email", "created_at"]

    def has_add_permission(self, request):
        return False
