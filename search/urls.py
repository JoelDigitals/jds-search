from django.urls import path
from django.views.generic import RedirectView

from . import ads_manager, console, views

urlpatterns = [
    path("", views.search_home, name="search_home"),
    path("autocomplete/", views.autocomplete, name="search_autocomplete"),
    path("history/", views.history_view, name="search_history"),
    path("history/delete/<int:pk>/", views.history_delete, name="history_delete"),
    path("admin/", views.admin_index, name="search_admin"),
    path("admin/delete/<int:pk>/", views.delete_index, name="search_delete"),
    path("extra/", views.extra, name="search_extra"),
    path("click/", console.click, name="search_click"),
    path("verify/", RedirectView.as_view(pattern_name="console_home")),
    path("ads/", ads_manager.home, name="ads_home"),
    path("ads/campaigns/", ads_manager.campaigns, name="ads_campaigns"),
    path("ads/keywords/", ads_manager.keywords, name="ads_keywords"),
    path("ads/terms/", ads_manager.terms, name="ads_terms"),
    path("ads/billing/", ads_manager.billing, name="ads_billing"),
    path("ads/<int:pk>/delete/", ads_manager.delete, name="ads_delete"),
    path("ads/create/", views.ads_create, name="ads_create"),
    path("ads/suggest/", views.ads_suggest, name="ads_suggest"),
    path("ads/<int:pk>/", views.ads_edit, name="ads_edit"),
    path("ads/<int:pk>/toggle/", views.ads_toggle, name="ads_toggle"),
    path("ads/click/<int:ad_id>/", ads_manager.click, name="ad_click"),
    path("wallet/topup/", views.wallet_topup, name="wallet_topup"),
    path("maps/", views.maps_view, name="maps_view"),
    path("maps/data/", views.map_data, name="map_data"),
    path("maps/reports/", views.map_reports, name="map_reports"),
    path("maps/reports/<int:pk>/", views.map_report_vote, name="map_report_vote"),
    path("privacy/", views.privacy_view, name="privacy"),
    path("dns-guide/", views.dns_guide, name="dns_guide"),
    path("sitemap.xml", views.sitemap_view, name="sitemap"),
    path("robots.txt", views.robots_view, name="robots"),
]
