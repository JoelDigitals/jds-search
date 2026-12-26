from django.urls import path
from oauth2_provider.views import RevokeTokenView, TokenView

from . import oauth

app_name = "oauth2_provider"  # the library looks its pages up under this name

urlpatterns = [
    path("authorize/", oauth.Authorize.as_view(), name="authorize"),
    path("token/", oauth.open_to_browsers(TokenView.as_view()), name="token"),
    path("revoke/", oauth.open_to_browsers(RevokeTokenView.as_view()), name="revoke-token"),
    path("userinfo/", oauth.userinfo, name="userinfo"),
    path("apps/", oauth.manage, name="apps"),
    path("disconnect/", oauth.disconnect, name="disconnect"),
]
