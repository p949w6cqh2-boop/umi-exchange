"""Three small things that could stall or sour a community's first match.

1. A new offer opened with "In-app" already chosen, though the model, the form object and the
   changelog all said a new offer shares contact. This app has no messages of its own, so the match
   ended in a bare name. tests/test_connect_moment.py reads the form object; the page draws its own
   radio buttons, so these tests read the page.
2. Report and block sat on the match page only while contact was open. A helper could propose their
   offer and then block the asker: the offer's page was gone for the asker, and the match page, still
   only proposed, had no way to report anyone.
3. On an accepted match "Cancel" sat beside "Mark fulfilled" and acted on one tap. Contact closes, and
   that match can never be reopened.
"""

import re
from html.parser import HTMLParser

import pytest
from django.test import Client
from django.urls import reverse

from apps.matches.models import Match
from apps.moderation.models import Block, Flag

from .conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

EVERY_STATUS = [value for value, _label in Match.STATUS_CHOICES]


class _Forms(HTMLParser):
    """Every form a page serves: where it posts, its hidden fields, and its buttons in order, each
    marked with whether it sits inside a closed <dialog>, which nobody sees until they ask for it."""

    VOID = {"input", "br", "img", "hr", "meta", "link", "path", "circle", "rect", "line"}

    def __init__(self):
        super().__init__()
        self.forms, self._form, self._stack, self._button = [], None, [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self._form = {"action": attrs.get("action"), "hidden": {}, "buttons": []}
            self.forms.append(self._form)
            self._stack = []
        elif self._form is not None and tag == "input" and attrs.get("type") == "hidden":
            self._form["hidden"][attrs["name"]] = attrs.get("value", "")
        elif self._form is not None and tag == "button":
            in_dialog = any(tag == "dialog" and "open" not in a for tag, a in self._stack)
            self._button = {"type": attrs.get("type", "submit"), "in_dialog": in_dialog, "text": ""}
            self._form["buttons"].append(self._button)
        if self._form is not None and tag not in self.VOID:
            self._stack.append((tag, attrs))

    def handle_startendtag(self, tag, attrs):
        if tag == "input":
            self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        if self._button is not None:
            self._button["text"] += data

    def handle_endtag(self, tag):
        if tag == "button":
            self._button = None
        if tag == "form":
            self._form = None
        elif self._form is not None and self._stack:
            self._stack.pop()


def _forms(html, action):
    parser = _Forms()
    parser.feed(html)
    return [form for form in parser.forms if form["action"] == action]


def _client(member):
    client = Client()
    client.force_login(member.user)
    return client


def _world(status="proposed", with_offer=True):
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    asker = MemberFactory(community=community, display_name="Ada")
    helper = MemberFactory(community=community, display_name="Ben")
    MemberFactory(community=community, role="coordinator")  # somebody a report can go to
    need = NeedFactory(community=community, category=category, requester=asker, status="open")
    offer = OfferFactory(community=community, category=category, offerer=helper) if with_offer else None
    match = MatchFactory(need=need, offer=offer, proposed_by=helper, status=status)
    return community, asker, helper, match


def _match_page(viewer, match):
    resp = _client(viewer).get(reverse("match-detail", args=[match.need.community.slug, match.pk]))
    assert resp.status_code == 200
    return resp.content.decode()


def _chosen(html, name):
    """The values of the radio buttons already chosen when the page opens."""
    radios = re.findall(rf'<input type="radio" name="{name}" value="([^"]*)"([^>]*)>', html)
    assert radios, f"no {name} radio buttons on the page"
    return [value for value, rest in radios if "checked" in rest]


# --- 1. a new offer can be answered --------------------------------------------------------------


def test_a_new_offer_page_opens_on_a_way_to_reach_the_helper():
    community = CommunityFactory()
    CategoryFactory(community=community)
    # Both ways on the account: a form offers only what would really reach them (test_first_day.py).
    helper = MemberFactory(community=community, user=UserFactory(email="ben@example.org", phone="555-0100"))

    html = _client(helper).get(reverse("offer-create", args=[community.slug])).content.decode()

    assert _chosen(html, "contact_pref") == ["any"]


@pytest.mark.parametrize("choice", ["in_app", "email", "phone", "any"])
def test_a_refused_offer_page_keeps_the_choice_the_helper_made(choice):
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    helper = MemberFactory(community=community)

    resp = _client(helper).post(
        reverse("offer-create", args=[community.slug]),
        {"category": str(category.id), "title": "", "contact_pref": choice},
    )

    assert resp.status_code == 200  # refused for its empty title, so the page comes back
    assert _chosen(resp.content.decode(), "contact_pref") == [choice]


# --- 2. report and block, at every point in a match ------------------------------------------------


@pytest.mark.parametrize("with_offer", [True, False], ids=["offer", "no offer"])
@pytest.mark.parametrize("status", EVERY_STATUS)
def test_each_person_can_report_and_block_the_other_whatever_the_match_status(status, with_offer):
    community, asker, helper, match = _world(status=status, with_offer=with_offer)
    flag_url = reverse("moderation:flag", args=[community.slug])
    block_url = reverse("moderation:block", args=[community.slug])

    for viewer, other in ((asker, helper), (helper, asker)):
        html = _match_page(viewer, match)
        report, block = _forms(html, flag_url), _forms(html, block_url)
        assert len(report) == 1 and len(block) == 1, f"{viewer.display_name} has no way to report or block"

        # Send what the page itself would send, so a form that names the wrong person fails here.
        _client(viewer).post(flag_url, {**report[0]["hidden"], "reason": "unsafe"})
        _client(viewer).post(block_url, block[0]["hidden"])

        assert Flag.objects.filter(reporter=viewer, target_type="member", target_id=other.pk).count() == 1
        assert Block.objects.filter(blocker=viewer, blocked=other).count() == 1


def test_a_helper_who_proposes_and_then_blocks_can_still_be_reported():
    community, asker, helper, match = _world(status="proposed")
    Block.objects.create(community=community, blocker=helper, blocked=asker)

    # The offer's own page, where the asker could once have reported them, is gone.
    offer_page = _client(asker).get(reverse("offer-detail", args=[community.slug, match.offer.pk]))
    assert offer_page.status_code == 404

    report = _forms(_match_page(asker, match), reverse("moderation:flag", args=[community.slug]))
    assert [form["hidden"]["target_id"] for form in report] == [str(helper.pk)]


def test_a_neighbor_outside_the_match_is_offered_no_report_on_it():
    community, _asker, _helper, match = _world(status="proposed")
    bystander = MemberFactory(community=community)

    html = _match_page(bystander, match)

    assert _forms(html, reverse("moderation:flag", args=[community.slug])) == []
    assert _forms(html, reverse("moderation:block", args=[community.slug])) == []


def test_there_is_no_report_box_for_an_account_that_is_nobody_here():
    # The stand-in member for another community's proposer: its membership and its account are both
    # off. Someone who only left keeps the box (tests/test_first_day.py).
    community, asker, helper, match = _world(status="proposed")
    helper.is_active = False
    helper.save(update_fields=["is_active"])
    helper.user.is_active = False
    helper.user.save(update_fields=["is_active"])

    assert _forms(_match_page(asker, match), reverse("moderation:flag", args=[community.slug])) == []


# --- 3. cancelling an accepted match asks first ------------------------------------------------------


@pytest.mark.parametrize("who", ["asker", "helper"])
def test_cancelling_an_accepted_match_takes_two_taps_and_says_what_closes(who):
    community, asker, helper, match = _world(status="accepted")
    viewer = asker if who == "asker" else helper
    html = _match_page(viewer, match)

    forms = _forms(html, reverse("match-update", args=[community.slug, match.pk]))
    cancel = [form for form in forms if form["hidden"].get("status") == "cancelled"]
    assert len(cancel) == 1

    on_the_page = [b for b in cancel[0]["buttons"] if not b["in_dialog"]]
    in_the_dialog = [b for b in cancel[0]["buttons"] if b["in_dialog"]]
    assert [b["type"] for b in on_the_page] == ["button"], "one tap still cancels the match"
    assert [b["type"] for b in in_the_dialog] == ["button", "submit"]
    # "Cancel" beside "Cancel" is a guess; each button says what it does.
    assert "Cancel" not in in_the_dialog[0]["text"]
    assert "can't be reopened" in html


def test_marking_a_match_fulfilled_is_still_one_tap():
    community, asker, _helper, match = _world(status="accepted")

    forms = _forms(_match_page(asker, match), reverse("match-update", args=[community.slug, match.pk]))
    fulfil = [form for form in forms if form["hidden"].get("status") == "fulfilled"]

    assert [(b["type"], b["in_dialog"]) for b in fulfil[0]["buttons"]] == [("submit", False)]
