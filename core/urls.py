from django.urls import path
from . import app_views, views

urlpatterns = [
    path("", views.landing, name="landing"),
    path("home/", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("login/confirm/", app_views.login_confirm, name="login_confirm"),
    path("password/reset/", app_views.password_reset, name="password_reset"),
    path("password/reset/confirm/", app_views.reset_confirm, name="password_reset_confirm"),
    path("password/new/", app_views.password_new, name="password_new"),
    path("profile/app/", app_views.app_settings, name="app_settings"),
    path("profile/app/link/", app_views.app_link, name="app_link"),
    path("register/", views.register_view, name="register"),
    path("logout/", views.logout_view, name="logout"),
    path("translate/", views.translate_view, name="translate"),
    path("news/ping/", views.news_ping, name="news_ping"),
    path("news/", views.news_view, name="news"),
    path("profile/", views.profile_view, name="profile"),
    path("developer/", views.developer_view, name="developer"),
]
