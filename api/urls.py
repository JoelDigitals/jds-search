from django.urls import path
from . import services, views

urlpatterns = [
    path("", views.api_docs, name="api_docs"),
    path("docs/<slug:slug>/", views.docs_page, name="api_page"),
    path("v1/search/", views.search_api, name="api_search"),
    path("v1/search/stats/", views.search_stats_api, name="api_search_stats"),
    path("v1/mail/inbox/", services.mails_api, name="api_mail_inbox"),
    path("v1/mail/messages/<int:pk>/", services.mail_api, name="api_mail"),
    path("v1/mail/send/", services.send_api, name="api_mail_send"),
    path("v1/calendar/calendars/", services.calendars_api, name="api_calendars"),
    path("v1/calendar/events/", services.events_api, name="api_calendar"),
    path("v1/calendar/events/<int:pk>/", services.event_api, name="api_event"),
    path("v1/notes/", services.notes_api, name="api_notes"),
    path("v1/notes/<int:pk>/", services.note_api, name="api_note"),
    path("v1/marketplace/products/", services.products_api, name="api_marketplace"),
    path("v1/marketplace/products/<int:pk>/", services.product_api, name="api_product"),
    path("v1/user/profile/", views.user_profile_api, name="api_user_profile"),
]
