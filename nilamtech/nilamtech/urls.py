from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView


def admin_has_permission(request):
    """Django admin is reachable only after the two-step staff sign-in.

    The session value is the signed-in user's pk, so an MFA flag from one account can never
    unlock another account in the same browser session.
    """
    return bool(
        request.user.is_active
        and request.user.is_superuser
        and request.session.get("mfa") == request.user.pk
    )


admin.site.has_permission = admin_has_permission

urlpatterns = [
    # Never show Django's password-only admin login. Send people to the staff login and keep
    # the ?next=/admin/... destination so they land where they were going.
    path("admin/login/", RedirectView.as_view(url="/staff/login/", query_string=True)),
    path("admin/", admin.site.urls),
    path("", include("market.urls")),
]
