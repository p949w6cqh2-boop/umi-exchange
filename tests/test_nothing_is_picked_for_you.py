"""The page never answers a question in somebody's name (785, 2026-12-28).

An answer that is already there is a sentence nobody reads. The first kind of help used to be picked before anybody had
looked, and the kind decides who can help. So a question that matters waits, and the browser stops whoever missed it.
"""

import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.matches.models import Match
from apps.needs.models import Need
from apps.offers.models import Offer
from apps.tags.models import Tag
from tests.conftest import CategoryFactory, CommunityFactory, MemberFactory, NeedFactory

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
ASK = {"title": "Someone to watch my two kids", "urgency": "medium", "contact_pref": "in_app"}


def signed_in(member):
    client = Client()
    client.force_login(member.user)
    return client


def tiles(html):
    """The kinds on offer, and which of them are picked."""
    found = re.findall(r'<input type="radio" name="category" value="([^"]+)"([^>]*)>', html)
    return [value for value, _ in found], [value for value, rest in found if "checked" in rest], [r for _, r in found]


def by_itself(html):
    """What a menu starts on when nobody touches it."""
    menu = re.search(r'<select name="reason".*?</select>', html, re.S)[0]
    return re.search(r'<option value="([^"]*)"', menu)[1], "required" in menu.split(">", 1)[0]


@pytest.mark.django_db
@pytest.mark.parametrize("taps", [True, False], ids=["taps Childcare", "taps nothing"])
def test_only_who_the_kind_allows_can_help(taps):
    c = CommunityFactory()  # comes with the ten default kinds
    kind = c.categories.get(name="Childcare")
    kind.required_tag = Tag.objects.create(community=c, slug="safe-environment", label="Safe Environment")
    kind.save()
    rosa, ben = MemberFactory(community=c), MemberFactory(community=c)
    where = reverse("need-create", args=[c.slug])
    asks = signed_in(rosa)
    kinds, picked, _ = tiles(asks.get(where).content.decode())
    assert str(kind.pk) in kinds, "the tile is there to tap"
    sent = str(kind.pk) if taps else (picked or [""])[0]
    asks.post(where, {**ASK, "category": sent})
    assert Need.objects.filter(requester=rosa).exists() is taps
    for need in Need.objects.filter(requester=rosa):
        signed_in(ben).post(reverse("match-propose", args=[c.slug]), {"need_id": str(need.pk)})
    assert not Match.objects.filter(need__requester=rosa).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("page, model", [("need-create", Need), ("offer-create", Offer)])
def test_no_kind_is_picked_and_the_page_waits_for_one(page, model):
    c = CommunityFactory()
    member = signed_in(MemberFactory(community=c))
    where = reverse(page, args=[c.slug])
    kinds, picked, rest = tiles(member.get(where).content.decode())
    assert len(kinds) == 10 and picked == []
    assert all("required" in each for each in rest), "the browser stops them where the question is"
    again = member.post(where, {**ASK, "category": ""}).content.decode()
    assert "so the right neighbor sees it." in again
    assert ASK["title"] in again, "what they typed is still there"
    assert not model.objects.exists()
    chosen = tiles(member.post(where, {**ASK, "category": kinds[3], "title": ""}).content.decode())[1]
    assert chosen == [kinds[3]], "their own answer stays"


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["need-create", "offer-create"])
def test_one_kind_is_no_question(page):
    c = CommunityFactory()
    c.categories.all().delete()
    only = CategoryFactory(community=c)
    html = signed_in(MemberFactory(community=c)).get(reverse(page, args=[c.slug])).content.decode()
    assert tiles(html)[1] == [str(only.pk)]


@pytest.mark.django_db
def test_a_board_where_the_kind_decides_says_so():
    c = CommunityFactory()
    member = signed_in(MemberFactory(community=c))
    where, line = (
        reverse("need-create", args=[c.slug]),
        "The kind you pick decides who can help, and who sees your number.",
    )
    assert line not in member.get(where).content.decode()
    c.categories.filter(name="Childcare").update(coordinators_only_contact=True)
    assert line in member.get(where).content.decode()
    assert line not in member.get(reverse("offer-create", args=[c.slug])).content.decode()


@pytest.mark.django_db
def test_how_urgent_says_who_to_call_first():
    c = CommunityFactory()
    html = signed_in(MemberFactory(community=c)).get(reverse("need-create", args=[c.slug])).content.decode()
    asked = html.index("How urgent?")
    assert (
        asked < html.index("If someone is in danger right now, call 911 first.") < html.index('name="urgency"', asked)
    )


@pytest.mark.django_db
def test_a_report_starts_on_nothing():
    c = CommunityFactory()
    MemberFactory(community=c, role="coordinator")
    need = NeedFactory(community=c, requester=MemberFactory(community=c), category=c.categories.first())
    page = signed_in(MemberFactory(community=c)).get(reverse("need-detail", args=[c.slug, need.pk])).content.decode()
    assert by_itself(page) == ("", True)
    assert by_itself((TEMPLATES / "components/_member_safety.html").read_text()) == ("", True)


ANSWERED_ON_PURPOSE = {
    "needs/_offer_to_help.html": "starts on the way that shares nothing: the coordinator passes it on",
}


def test_no_form_answers_for_you():
    """A new form that starts on an answer stops here. When the answer should be there, say why beside its name."""
    found = set()
    for path in TEMPLATES.rglob("*.html"):
        html = path.read_text(encoding="utf-8")
        lit = re.search(r"forloop\.first[^%]*%\}checked", html)
        for menu in re.findall(r"<select.*?</select>", html, re.S):
            first = re.search(r'<option[^>]*?value="([^"]*)"', menu)
            lit = lit or (first and first[1] and "selected" not in menu)
        if lit:
            found.add(str(path.relative_to(TEMPLATES)))
    assert sorted(found - set(ANSWERED_ON_PURPOSE)) == []
    assert set(ANSWERED_ON_PURPOSE) <= found, "off the list once it no longer does"
