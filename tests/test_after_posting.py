"""After posting an ask, a person lands on a real page: a header, a menu, and word that it worked.

The form is sent in the background (htmx), so that what was typed stays on the screen when the signal
drops. A background request follows an ordinary redirect by itself and still says it is one, and the
board answers a background request with its cards alone. So the form tells the browser where to go.
"""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.needs.models import Need
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory

pytestmark = pytest.mark.django_db
POSTED = "Your need has been posted!"


@pytest.fixture
def w():
    class W:
        pass

    w = W()
    w.community = CommunityFactory()
    w.cat = CategoryFactory(community=w.community)
    w.ann = MemberFactory(community=w.community, display_name="Ann")
    w.browser = Client()
    w.board = reverse("community-feed", args=[w.community.slug])
    w.form = reverse("need-create", args=[w.community.slug])
    return w


def _email(w, confirmed):
    User.objects.filter(pk=w.ann.user_id).update(
        email="ann@example.org", email_confirmed_at=timezone.now() if confirmed else None, email_notifications=True
    )
    w.browser.force_login(User.objects.get(pk=w.ann.user_id))


def _post(w, in_the_background=True, **changes):
    data = {
        "title": "A ride to church",
        "description": "Ten in the morning.",
        "category": str(w.cat.pk),
        "urgency": "medium",
        "contact_pref": "in_app",
        **changes,
    }
    extra = {"HTTP_HX_REQUEST": "true", "HTTP_HX_TARGET": "body"} if in_the_background else {}
    return w.browser.post(w.form, data, **extra)


def _ask_page(w):
    return reverse("need-detail", args=[w.community.slug, Need.objects.get().pk])


@pytest.mark.parametrize("confirmed", [True, False], ids=["to the board", "no email yet: to their ask"])
def test_posting_an_ask_sends_the_browser_to_a_whole_page(w, confirmed):
    _email(w, confirmed)
    answer = _post(w)
    where = w.board if confirmed else _ask_page(w)
    assert (answer.status_code, answer.headers.get("HX-Redirect")) == (200, where)
    assert "Location" not in answer.headers  # an ordinary redirect would be followed inside the page

    page = w.browser.get(where).content.decode()
    assert "<header" in page and "<nav" in page
    assert page.count(POSTED) == 1 and "A ride to church" in page
    assert Need.objects.count() == 1


@pytest.mark.parametrize("confirmed", [True, False], ids=["to the board", "no email yet: to their ask"])
def test_without_javascript_it_is_an_ordinary_redirect(w, confirmed):
    _email(w, confirmed)
    answer = _post(w, in_the_background=False)
    assert (answer.status_code, answer.headers["Location"]) == (302, w.board if confirmed else _ask_page(w))
    assert "HX-Redirect" not in answer.headers


def test_a_form_with_something_missing_stays_and_keeps_what_was_typed(w):
    _email(w, confirmed=True)
    answer = _post(w, title="")
    page = answer.content.decode()
    assert answer.status_code == 200 and "HX-Redirect" not in answer.headers
    assert "Ten in the morning." in page and "This field is required." in page
    assert Need.objects.count() == 0
