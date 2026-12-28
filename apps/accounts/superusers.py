"""Word to whoever runs the server."""

from django.contrib.auth import get_user_model
from django.core.mail import send_mail


def tell_superusers(subject, body):
    """Everybody with that role who gave an address we may write to."""
    for su in get_user_model().objects.filter(is_superuser=True, is_active=True):
        if su.deliverable_email:
            send_mail(subject, body, None, [su.deliverable_email], fail_silently=True)
