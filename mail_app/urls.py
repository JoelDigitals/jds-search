from django.urls import path
from . import views

urlpatterns = [
    path("", views.mail_home, name="mail_home"),
    path("folder/<str:folder>/", views.mail_home, name="mail_folder"),
    path("compose/", views.compose, name="mail_compose"),
    path("detail/<int:pk>/", views.mail_detail, name="mail_detail"),
    path("action/<int:pk>/<str:action>/", views.mail_action, name="mail_action"),
    path("address/", views.create_address, name="mail_address"),
    path("accounts/", views.account_list, name="mail_accounts"),
    path("accounts/<int:pk>/disconnect/", views.disconnect_account, name="mail_disconnect"),
    path("sync/", views.sync, name="mail_sync"),
    path("google/", views.google_start, name="mail_google"),
    path("google/callback/", views.google_callback, name="mail_google_callback"),
    path("webhook/", views.mail_webhook, name="mail_webhook"),
]
