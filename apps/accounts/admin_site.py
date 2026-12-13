"""The admin site: staff need a verified second factor (site scan 2026-12-12, finding 1).

The app already signs people in with a second factor (UMILoginView, then the code step, which
stamps the session verified). The admin did not ask for it: a staff account opened /admin/ with
a password alone. With ADMIN_REQUIRE_2FA on (production's default, config/settings/production.py)
the admin needs a session that passed the second factor.

django-two-factor-auth ships AdminSiteOTPRequired for this, but it sends every unverified staff
member back to the sign-in page, and one with no authenticator can never pass the code step
there: a dead end. This site sends that person to set one up instead. The setup wizard verifies
the session when it finishes, so the admin opens straight after.
"""

from django.conf import settings
from django.contrib.admin import AdminSite
from django.shortcuts import redirect


def _required():
    return getattr(settings, "ADMIN_REQUIRE_2FA", False)


def _has_device(user):
    try:
        from django_otp import user_has_device
    except ImportError:  # no django-otp installed: nobody can hold a device
        return False
    return user_has_device(user)


class UMIAdminSite(AdminSite):
    def has_permission(self, request):
        if not super().has_permission(request):
            return False
        if not _required():
            return True
        is_verified = getattr(request.user, "is_verified", None)
        # No OTP middleware means no session can be verified: refuse rather than wave through.
        return bool(is_verified and is_verified())

    def login(self, request, extra_context=None):
        user = request.user
        if (
            _required()
            and getattr(settings, "ENABLE_2FA", False)
            and user.is_authenticated
            and user.is_active
            and user.is_staff
            and not _has_device(user)
        ):
            return redirect("two_factor:setup")
        return super().login(request, extra_context)
