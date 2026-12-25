from django.contrib import admin
from .models import AnalyticsSnapshot, Site


@admin.register(AnalyticsSnapshot)
class AnalyticsSnapshotAdmin(admin.ModelAdmin):
    list_display = ["date", "searches", "page_views", "mails_sent", "new_users"]
    list_filter = ["date"]


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ["domain", "owner", "created_at"]
    search_fields = ["domain"]
