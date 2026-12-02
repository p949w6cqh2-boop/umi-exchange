"""Clear read notifications (the founder's key 157, 2026-12-01; his June QA note: "cant clear
notifications").

"Clear read" hides read notifications from every place a member sees them (the list, the header
dropdown, the hub) without deleting them: the board's safe-fail default is archive, not delete.
Unread notifications are never touched, and nobody can clear another person's.
"""

import pytest
from django.urls import reverse

from apps.hub import selectors
from apps.notifications.models import Notification
from tests.conftest import UserFactory

pytestmark = pytest.mark.django_db


def _note(user, title, read):
    return Notification.objects.create(recipient=user, type="match_proposed", title=title, body="b", is_read=read)


def test_clear_read_hides_read_notifications_from_the_list(client, user):
    _note(user, "old news", read=True)
    _note(user, "still new", read=False)
    client.force_login(user)

    body = client.post(reverse("notifications-clear-read"), follow=True).content.decode()

    assert "still new" in body
    assert "old news" not in body


def test_clear_read_keeps_the_rows(client, user):
    note = _note(user, "old news", read=True)
    client.force_login(user)

    client.post(reverse("notifications-clear-read"))

    note.refresh_from_db()
    assert note.cleared_at is not None


def test_clear_read_never_touches_unread(client, user):
    note = _note(user, "still new", read=False)
    client.force_login(user)

    client.post(reverse("notifications-clear-read"))

    note.refresh_from_db()
    assert note.cleared_at is None


def test_clear_read_touches_only_your_own(client, user):
    theirs = _note(UserFactory(), "theirs", read=True)
    client.force_login(user)

    client.post(reverse("notifications-clear-read"))

    theirs.refresh_from_db()
    assert theirs.cleared_at is None


def test_cleared_notifications_leave_the_dropdown_and_the_hub(client, user):
    _note(user, "old news", read=True)
    client.force_login(user)

    client.post(reverse("notifications-clear-read"))

    assert "old news" not in client.get(reverse("notifications-recent")).content.decode()
    assert selectors.recent_notifications(user) == []


def test_clear_read_only_answers_a_post(client, user):
    client.force_login(user)

    assert client.get(reverse("notifications-clear-read")).status_code == 405


def test_the_list_offers_clear_read(client, user):
    client.force_login(user)

    body = client.get(reverse("notification-list")).content.decode()

    assert reverse("notifications-clear-read") in body
