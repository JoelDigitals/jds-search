from django.urls import path
from . import views

urlpatterns = [
    path("", views.insights_home, name="insights_home"),
    path("jds/", views.jds_overview, name="insights_jds"),
    path("collect/", views.collect, name="insights_collect"),
    path("<slug:key>/", views.site_dashboard, name="insights_site"),
    path("<slug:key>/check/", views.site_check, name="insights_check"),
    path("<slug:key>/live/", views.site_live, name="insights_live"),
    path("<slug:key>/export.csv", views.site_export, name="insights_export"),
    path("<slug:key>/delete/", views.site_delete, name="insights_delete"),
]
