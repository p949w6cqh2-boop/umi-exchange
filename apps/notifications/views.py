from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.utils import timezone
from django.views import View
from django.views.generic import ListView

from .models import Notification


class NotificationListView(LoginRequiredMixin, ListView):
    template_name = "notifications/list.html"
    context_object_name = "notifications"
    paginate_by = 20

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user, cleared_at__isnull=True)


class MarkAllReadView(LoginRequiredMixin, View):
    def post(self, request):
        Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
        # HTMX requests: return empty 204 (no content swap needed)
        if getattr(request, "htmx", False):
            return HttpResponse(status=204)
        # Regular form POST: redirect back to the notification list
        messages.success(request, "All notifications marked as read.")
        return redirect("notification-list")


class ClearReadView(LoginRequiredMixin, View):
    """POST: hide this member's READ notifications from every list (key 157).

    Archive, not delete: each row stays and gains cleared_at. Unread ones are never touched,
    and the filter on recipient means nobody can clear another person's.
    """

    def post(self, request):
        Notification.objects.filter(recipient=request.user, is_read=True, cleared_at__isnull=True).update(
            cleared_at=timezone.now()
        )
        messages.success(request, "Read notifications cleared.")
        return redirect("notification-list")


class UnreadCountView(LoginRequiredMixin, View):
    def get(self, request):
        count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return JsonResponse({"count": count})


class RecentNotificationsView(LoginRequiredMixin, View):
    """Return an HTML partial of the 5 most recent notifications for the
    HTMX-powered dropdown in the header."""

    def get(self, request):
        notifications = Notification.objects.filter(recipient=request.user, cleared_at__isnull=True)[:5]
        html = render_to_string(
            "notifications/_recent_list.html",
            {"notifications": notifications},
            request=request,
        )
        return HttpResponse(html)
