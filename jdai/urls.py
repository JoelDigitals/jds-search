from django.urls import path
from . import views

urlpatterns = [
    path("", views.chat_home, name="jdai_home"),
    path("new/", views.new_chat, name="jdai_new"),
    path("status/", views.status_view, name="jdai_status"),
    path("send/", views.chat_send, name="jdai_send"),
    path("assist/<slug:task>/", views.assist, name="jdai_assist"),
    path("delete/<int:session_id>/", views.delete_chat, name="jdai_delete"),
]
