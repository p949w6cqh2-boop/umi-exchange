"""Public, login-exempt mission pages — the heart, story, and honest comparison.
These render for logged-out visitors; the needs board stays auth-gated as ever."""

from django.urls import path

from .views import (
    AboutView,
    BeliefsView,
    CommunityDirectoryView,
    ContactView,
    PrivacyView,
    ProtocolSpecRawView,
    ProtocolView,
    TermsView,
    WhyUmiView,
)

urlpatterns = [
    path("about/", AboutView.as_view(), name="about"),
    path("what-we-believe/", BeliefsView.as_view(), name="beliefs"),
    path("why-umi/", WhyUmiView.as_view(), name="why-umi"),
    path("contact/", ContactView.as_view(), name="contact"),
    path("communities/", CommunityDirectoryView.as_view(), name="community-directory"),
    path("privacy/", PrivacyView.as_view(), name="privacy"),
    path("terms/", TermsView.as_view(), name="terms"),
    path("protocol/", ProtocolView.as_view(), name="protocol"),
    path("protocol/spec.md", ProtocolSpecRawView.as_view(), name="protocol-spec"),
]
