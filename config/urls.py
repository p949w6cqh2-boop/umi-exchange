"""UMI Exchange — Root URL Configuration."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.accounts.admin_site import UMIAdminSite
from apps.accounts.views import StaffUnlockView
from apps.communities.views import LandingView, SecurityTxtView

# The admin asks staff for a verified second factor when ADMIN_REQUIRE_2FA is on (site scan
# 2026-12-12). Swapping the class keeps every admin.site.register() call working unchanged.
admin.site.__class__ = UMIAdminSite

# A limit is not a refusal: someone over one is told to wait, not that they have no access (option 457).
handler403 = "apps.accounts.ratelimit.permission_denied"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", LandingView.as_view(), name="landing"),
    # RFC 9116 — served by Django as the single source of truth (pipeline §B4).
    path(".well-known/security.txt", SecurityTxtView.as_view(), name="security-txt"),
    path("health/", include("apps.health.urls")),
    path("auth/", include("apps.accounts.urls")),
    # The audited admin unlock (account-recovery.md §A4), outside every community surface.
    path("staff/unlock/", StaffUnlockView.as_view(), name="staff-unlock"),
    path("join/", include("apps.households.urls_join")),
    path("hub/", include("apps.hub.urls")),
    path("c/<slug:slug>/cases/", include(("apps.casework.urls", "casework"), namespace="casework")),
    path("c/<slug:slug>/moderation/", include(("apps.moderation.urls", "moderation"), namespace="moderation")),
    path("c/<slug:slug>/tags/", include(("apps.tags.urls", "tags"), namespace="tags")),
    path("c/<slug:slug>/p/", include(("apps.pages.urls", "pages"), namespace="pages")),
    path("c/", include("apps.communities.urls")),
    path("account/", include("apps.accounts.urls_settings")),
    path("consent/", include("apps.consent.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("technology/", include("apps.communities.urls_tech")),
    path("", include("apps.communities.urls_mission")),
]

# Federation surface exists only when explicitly enabled (design: default OFF;
# flag off ⇒ routes absent, matching the threat model's containment posture).
if settings.FEDERATION_ENABLED:
    urlpatterns += [
        path(".well-known/umi-federation", include("apps.federation.urls_wellknown")),
        path("federation/v1/", include(("apps.federation.urls", "federation"), namespace="federation")),
        path(
            "c/<slug:slug>/federation/",
            include(("apps.federation.urls_admin", "federation_admin"), namespace="federation_admin"),
        ),
    ]

# Conditional 2FA URLs (only if django-two-factor-auth is installed)
if getattr(settings, "ENABLE_2FA", False):
    try:
        from two_factor.urls import urlpatterns as tf_urls

        # Everything except the package's own LoginView. Mounted, /account/login/ was a second
        # password door beside UMILoginView (/auth/login/): outside RATELIMIT_AUTH_PATHS, so the
        # per-IP and per-account throttles never saw it (2026-10 bug hunt). One door, one throttle.
        tf_patterns, tf_app = tf_urls
        # The setup wizard is swapped for one that refuses re-enrolment on POST as well as GET
        # (apps/accounts/twofactor.py; 2026-10 bug hunt, L54).
        from apps.accounts.twofactor import GuardedSetupView

        tf_patterns = [
            path(str(p.pattern), GuardedSetupView.as_view(), name="setup") if getattr(p, "name", None) == "setup" else p
            for p in tf_patterns
            if getattr(p, "name", None) != "login"
        ]
        urlpatterns += [path("", include((tf_patterns, tf_app)))]
    except ImportError:
        pass
