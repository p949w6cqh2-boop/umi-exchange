"""Can a letter leave this server? What GET /health/mail/ answers with.

Two ways mail fails, and neither shows on /health/. The mail company can turn us away at the door
(a key that ran out, a name it stopped trusting, nobody there), which a knock finds without sending
anything. Or it can let us in and refuse the letter itself (a daily limit), which only a real letter
finds, so the sender below leaves a note when that happens.

What this cannot see: a letter that was taken and then lost, or put in someone's spam folder.
"""

import logging
import smtplib

from django.conf import settings
from django.core.cache import cache
from django.core.mail import get_connection
from django.core.mail.backends import smtp
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)

REFUSED = "mail:letter-refused"
REFUSED_FOR = 3600  # seconds a refused letter shows for, unless one goes out sooner
SECONDS = 5  # for each answer we wait for

# Fixed words, never the mail server's own: its answers can repeat an address.
TURNED_AWAY = {
    smtplib.SMTPAuthenticationError: "our sign-in was refused",
    smtplib.SMTPSenderRefused: "our sender address was refused",
}


def note_letter(*, went):
    """Remember that a letter was refused, until one goes out or an hour passes. Never raises: whoever
    was sending has a page to finish."""
    try:
        if went:
            cache.delete(REFUSED)
        else:
            cache.set(REFUSED, True, REFUSED_FOR)
    except Exception:  # noqa: BLE001 - a note is worth less than the page it would cost
        logger.warning("mail: the cache is unavailable; a letter's fate was not noted")


class EmailBackend(smtp.EmailBackend):
    """Django's own sender, leaving a note of how each letter fared. Production sends everything this
    way, so a letter counts even where its page has to keep quiet about it, like a password reset."""

    def send_messages(self, email_messages):
        sent = 0
        try:
            sent = super().send_messages(email_messages)
        finally:
            note_letter(went=bool(sent))
        return sent


def letters():
    return "refused" if cache.get(REFUSED) else "none refused"


def door():
    """Knock: connect, sign in, say who the letters are from, and leave without one."""
    if not issubclass(import_string(settings.EMAIL_BACKEND), smtp.EmailBackend):
        return "closed: mail is not set up"
    try:
        with get_connection(timeout=SECONDS) as connection:
            code, answer = connection.connection.mail(settings.DEFAULT_FROM_EMAIL)
            if code != 250:
                raise smtplib.SMTPSenderRefused(code, answer, settings.DEFAULT_FROM_EMAIL)
    except (smtplib.SMTPException, OSError) as error:
        logger.warning("mail door closed: %s %s", type(error).__name__, getattr(error, "smtp_code", ""))
        return f"closed: {TURNED_AWAY.get(type(error), 'we could not get through')}"
    return "open"
