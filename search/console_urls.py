from django.urls import path

from . import console

urlpatterns = [
    path("", console.home, name="console_home"),
    path("<int:pk>/", console.overview, name="console_site"),
    path("<int:pk>/performance/", console.performance, name="console_performance"),
    path("<int:pk>/inspect/", console.inspect, name="console_inspect"),
    path("<int:pk>/pages/", console.pages, name="console_pages"),
    path("<int:pk>/sitemaps/", console.sitemaps, name="console_sitemaps"),
    path("<int:pk>/improve/", console.improve, name="console_improve"),
    path("<int:pk>/news/", console.news, name="console_news"),
    path("<int:pk>/settings/", console.settings_view, name="console_settings"),
]
