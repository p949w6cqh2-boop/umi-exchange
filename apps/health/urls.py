from django.urls import path

from .views import HealthCheckView, MailHealthView

urlpatterns = [
    path("", HealthCheckView.as_view(), name="health-check"),
    path("mail/", MailHealthView.as_view(), name="mail-health"),
]
