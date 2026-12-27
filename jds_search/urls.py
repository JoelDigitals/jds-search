from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView

from core import oauth
from search import views as search_views

urlpatterns = [
    # One login for everything, so the admin cannot be used to skip the confirmation in the app.
    path("admin/login/", RedirectView.as_view(pattern_name="login", query_string=True)),
    path("admin/", admin.site.urls),
    path("robots.txt", search_views.robots_view, name="root_robots"),
    path("llms.txt", search_views.llms_view, name="llms"),
    path("sitemap.xml", search_views.sitemap_view, name="root_sitemap"),
    path(".well-known/oauth-authorization-server", oauth.metadata, name="oauth_metadata"),
    path("oauth/", include("core.oauth_urls")),
    path("", include("core.urls")),
    path("search/", include("search.urls")),
    path("console/", include("search.console_urls")),
    path("jdai/", include("jdai.urls")),
    path("mail/", include("mail_app.urls")),
    path("planner/", include("planner.urls")),
    path("marketplace/", include("marketplace.urls")),
    path("insights/", include("insights.urls")),
    path("present/", include("present.urls")),
    path("notes/", include("notes.urls")),
    path("api/", include("api.urls")),
]
