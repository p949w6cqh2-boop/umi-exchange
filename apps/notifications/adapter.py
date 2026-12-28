"""
Notification adapter: in-app + email. SMS can be added later.

Channels:
  - in_app: Always created (Notification model)
  - email:  Sent if user has an email address and EMAIL_BACKEND is configured

The adapter never blocks the calling operation — email failures are logged
but silently caught so that a misconfigured SMTP server does not prevent
a match from being accepted or a need from being posted.
"""

import logging

from django.conf import settings as django_settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.text import Truncator

from .letters import LETTERS, OPENS_YOUR_NOTIFICATIONS
from .models import Notification

logger = logging.getLogger(__name__)


class NotificationAdapter:
    @staticmethod
    def send(recipient_user, notification_type, title, body, link="", *, letter="news"):
        """Send notification through all enabled channels.

        Args:
            recipient_user: User instance (the recipient)
            notification_type: str — e.g. "match_proposed", "match_accepted", "need_expired"
            title: str — short notification title
            body: str — notification body text
            link: str — optional relative URL to the relevant page
            letter: str — which of our letters goes by email (letters.py). Never title or body: they quote
                what people wrote, and stay on the board
        """
        channels_sent = ["in_app"]
        # Callers quote a need or offer title (itself up to 200 characters) into the title, so
        # fit it to the column here, once, for every caller. Postgres rejects the overflow that
        # SQLite silently stored, and that failed every step of matching on a long title.
        title = Truncator(title).chars(Notification._meta.get_field("title").max_length)
        link = link[: Notification._meta.get_field("link").max_length]

        # 1. Always create in-app notification
        notification = Notification.objects.create(
            recipient=recipient_user,
            type=notification_type,
            title=title,
            body=body,
            link=link,
            channels_sent=channels_sent,
        )

        # 2. Email: send only to a neighbor who has a PROVEN address AND hasn't
        # opted out (consent, not surveillance — honoured on every send). An unproven
        # address may be a stranger's inbox; the in-app notice above still lands (#172).
        if recipient_user.deliverable_email and getattr(recipient_user, "email_notifications", True):
            email_sent = NotificationAdapter._send_email(recipient_user, letter, link)
            if email_sent:
                channels_sent.append("email")
                notification.channels_sent = channels_sent
                notification.save(update_fields=["channels_sent"])

        return notification

    @staticmethod
    def _send_email(recipient_user, letter, link=""):
        """Send one of our letters. Returns True on success, False on failure."""
        letter = letter if letter in LETTERS else "news"
        title, body = LETTERS[letter]
        if letter in OPENS_YOUR_NOTIFICATIONS:
            link = reverse("notification-list")
        try:
            # Build absolute URL for the link
            site_url = getattr(django_settings, "SITE_URL", "http://localhost:8000")
            absolute_link = f"{site_url.rstrip('/')}{link}" if link else ""

            # Plain text body, signed like every other mail (the HTML one has the name in its header)
            text_body = body
            if absolute_link:
                text_body += f"\n\nView: {absolute_link}"
            text_body += "\n\nReciprocal Aid Network"

            # Try to render HTML template; fall back to plain text
            html_body = None
            try:
                html_body = render_to_string(
                    "emails/notification.html",
                    {
                        "title": title,
                        "body": body,
                        "link": absolute_link,
                        "recipient": recipient_user,
                        "site_url": site_url,
                    },
                )
            except Exception:
                pass  # HTML template not found; plain text only

            # Send
            email = EmailMultiAlternatives(
                # The title alone: the sender's name says who it is, and a phone shows few letters.
                subject=title,
                body=text_body,
                from_email=django_settings.DEFAULT_FROM_EMAIL,
                to=[recipient_user.deliverable_email],
            )
            if html_body:
                email.attach_alternative(html_body, "text/html")

            email.send(fail_silently=False)
            logger.info(
                "Email sent to user %s for notification type=%s",
                recipient_user.pk,
                "notification",
            )
            return True

        except Exception as e:
            # What kind of failure, not its words: a mail server's answer repeats the address it refused.
            logger.warning(
                "Email failed for user %s: %s %s",
                recipient_user.pk,
                type(e).__name__,
                getattr(e, "smtp_code", ""),
            )
            return False
