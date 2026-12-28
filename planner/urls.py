from django.urls import path
from . import views

urlpatterns = [
    path("", views.planner_home, name="planner_home"),
    path("events/", views.event_list, name="event_list"),
    path("calendars/", views.calendar_action, name="calendar_action"),
    path("calendars/sync/", views.calendar_sync, name="calendar_sync"),
    path("calendars/feed/", views.calendar_feed_link, name="calendar_feed_link"),
    path("feed/<str:token>.ics", views.calendar_feed, name="calendar_feed"),
    path("import/", views.calendar_import, name="calendar_import"),
    path("export/<int:pk>/", views.calendar_export, name="calendar_export"),
    path("create/", views.event_create, name="event_create"),
    path("edit/<int:pk>/", views.event_edit, name="event_edit"),
    path("delete/<int:pk>/", views.event_delete, name="event_delete"),
]
