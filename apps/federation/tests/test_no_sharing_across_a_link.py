"""Key 641: on a match with another community, what the asker's ask shares crosses with the acceptance
(federation/outbox.py) and nothing sent later could follow it. So there is no button to share more, and the page
doesn't say that anything is waiting."""

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("picked", ["email", "in_app"])
def test_the_asker_has_no_button_and_pressing_one_anyway_saves_nothing(authority_match, world, picked):
    match, need = authority_match.match, authority_match.need
    get_user_model().objects.filter(pk=world.plain_u.pk).update(phone="555-0101")
    type(need).objects.filter(pk=need.pk).update(contact_pref=picked)
    match.refresh_from_db()
    match.transition_to("accepted")
    asker = Client()
    asker.force_login(world.plain_u)
    button = reverse("match-share", args=[world.community.slug, match.pk])

    page = asker.get(reverse("match-detail", args=[world.community.slug, match.pk]))
    assert page.status_code == 200
    words = page.content.decode()
    assert "You&rsquo;re connected." in words, "control: this is the page a button would be on"
    assert button not in words
    assert "vouched for them in person" not in words and "You can share your" not in words

    for way in ("phone", "email"):
        assert asker.post(button, {"share": way}).status_code == 409
    match.refresh_from_db()
    assert (match.asker_shares, match.helper_shares) == (None, None)
