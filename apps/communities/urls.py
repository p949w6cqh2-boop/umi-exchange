from django.urls import path

from apps.audit.views import CoordinatorActivityView
from apps.dashboard.views import DashboardExportView, DashboardView
from apps.matches.views import (
    MatchAskView,
    MatchDetailView,
    MatchNotYetView,
    MatchProposeView,
    MatchShareView,
    MatchToldView,
    MatchUpdateView,
)
from apps.needs.views import NeedCreateView, NeedDeleteView, NeedDetailView
from apps.offers.views import OfferCreateView, OfferDeleteView, OfferDetailView

from . import views

urlpatterns = [
    path("create/", views.CommunityCreateView.as_view(), name="community-create"),
    path("<slug:slug>/", views.FeedView.as_view(), name="community-feed"),
    path("<slug:slug>/settings/", views.CommunitySettingsView.as_view(), name="community-settings"),
    path("<slug:slug>/members/vouch/", views.VouchMemberView.as_view(), name="member-vouch"),
    path("<slug:slug>/members/reset/", views.CoordinatorResetView.as_view(), name="member-reset"),
    path("<slug:slug>/intake/register/", views.IntakeRegisterView.as_view(), name="intake-register"),
    path("<slug:slug>/vouch/", views.VouchPageView.as_view(), name="member-vouch-page"),
    path("<slug:slug>/welcome/", views.CommunityWelcomeView.as_view(), name="community-welcome"),
    path("<slug:slug>/resources/", views.ResourceListView.as_view(), name="community-resources"),
    path("<slug:slug>/leave/", views.LeaveCommunityView.as_view(), name="community-leave"),
    path("<slug:slug>/posts-from-before/", views.LeftPostsView.as_view(), name="left-posts"),
    path("<slug:slug>/settings/qr/", views.JoinCodeQRView.as_view(), name="join-code-qr"),
    path("<slug:slug>/dashboard/", DashboardView.as_view(), name="community-dashboard"),
    path("<slug:slug>/dashboard/export/", DashboardExportView.as_view(), name="dashboard-export"),
    path("<slug:slug>/activity/", CoordinatorActivityView.as_view(), name="community-activity"),
    # Needs
    path("<slug:slug>/needs/new/", NeedCreateView.as_view(), name="need-create"),
    path("<slug:slug>/needs/<uuid:pk>/", NeedDetailView.as_view(), name="need-detail"),
    path("<slug:slug>/needs/<uuid:pk>/delete/", NeedDeleteView.as_view(), name="need-delete"),
    # Offers
    path("<slug:slug>/offers/new/", OfferCreateView.as_view(), name="offer-create"),
    path("<slug:slug>/offers/<uuid:pk>/", OfferDetailView.as_view(), name="offer-detail"),
    path("<slug:slug>/offers/<uuid:pk>/delete/", OfferDeleteView.as_view(), name="offer-delete"),
    # Matches
    path("<slug:slug>/matches/propose/", MatchProposeView.as_view(), name="match-propose"),
    path("<slug:slug>/matches/ask/", MatchAskView.as_view(), name="match-ask"),
    path("<slug:slug>/matches/<uuid:pk>/", MatchDetailView.as_view(), name="match-detail"),
    path("<slug:slug>/matches/<uuid:pk>/update/", MatchUpdateView.as_view(), name="match-update"),
    path("<slug:slug>/matches/<uuid:pk>/told/", MatchToldView.as_view(), name="match-told"),
    path("<slug:slug>/matches/<uuid:pk>/share/", MatchShareView.as_view(), name="match-share"),
    path("<slug:slug>/matches/<uuid:pk>/not-yet/", MatchNotYetView.as_view(), name="match-not-yet"),
]
