"""A first name is enough on the board, so a parish has more than one Maria. Wherever a page asks somebody to decide
something about one of them (give her a role, a case to read, a verified tag), it says which one: by the day she
joined, which each of them finds in her own account settings."""

import datetime as dt
import re
import unicodedata
import uuid
from html import unescape
from html.parser import HTMLParser

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.audit.services import emit
from apps.casework.models import CaseAccessGrant, FollowUp, WarmHandoff
from apps.casework.tests.conftest import _encryption_key, auth, make_note, make_user, u, world  # noqa: F401
from apps.communities.models import Member
from apps.communities.names import by_name, tell_apart
from apps.moderation.models import Block, Flag
from apps.tags.models import MemberTag, Tag
from tests.conftest import MatchFactory, NeedFactory, OfferFactory

MARCH, NOVEMBER = "Maria (joined Mar 3, 2026)", "maria (joined Nov 20, 2026)"


def _at(words):
    """That moment on the board's own clock, the way the database gives it back."""
    return timezone.make_aware(dt.datetime.fromisoformat(words)).astimezone(dt.UTC)


# ---- the rule itself ---------------------------------------------------------------------------------------------


def _somebody(name, joined="2026-03-03 15:05", pk=None):
    return Member(pk=pk or uuid.uuid4(), display_name=name, joined_at=_at(joined))


def _called(*people, among=()):
    return [m.known_as for m in tell_apart(people, among=among)]


def test_somebody_with_a_name_of_their_own_is_called_by_it():
    assert _called(_somebody("Maria"), _somebody("Sam")) == ["Maria", "Sam"]
    assert _somebody("Maria").known_as == "Maria", "and so is anybody no list has looked at"


def test_two_with_one_name_are_told_apart_by_the_day_they_joined():
    assert _called(_somebody("Maria"), _somebody("Sam"), _somebody("Maria", "2026-11-20 09:00")) == [
        "Maria (joined Mar 3, 2026)",
        "Sam",
        "Maria (joined Nov 20, 2026)",
    ]


@pytest.mark.parametrize(
    "one, other",
    [
        ("Maria Lopez", "maria lopez"),
        ("Maria Lopez", "Mar\u00eda L\u00f3pez"),
        ("Maria Lopez", "Maria  Lopez."),
        ("Ann-Marie", "Ann Marie"),
        ("Zo\u00eb", unicodedata.normalize("NFD", "Zo\u00eb")),
        ("Stra\u00dfe", "STRASSE"),
        ("Maria", "M\u0430ria"),  # an a from the Cyrillic alphabet
        ("Nora", "\u039dora"),  # an N from the Greek one
        ("2nd Maria", "(2nd) Maria"),
        ("Maria", "Maria (joined Mar 3, 2026)"),
        ("Maria", "Maria, joined Mar 3, 2026"),
        ("Maria", "Maria (Mar 3, 2026)"),
        ("Maria", "Maria \u3010Mar 3, 2026\u3011"),
        ("Maria", "Maria, Mar 3, 2026"),
        ("Maria", "Maria (mom)"),
        ("Maria", "Maria 2"),
        ("Maria", "\U0001d40caria"),  # a bold M, which has no small letter of its own
        ("Maria", "Mar\u034fia"),  # three that show nothing
        ("Maria", "Maria\ufe0f"),
        ("Maria", "Mar\u3164ia"),
        ("\u263a", "\u263a\ufe0f"),
    ],
)
def test_names_that_only_look_the_same_count_as_the_same(one, other):
    assert _called(_somebody(one), _somebody(other, "2026-11-20 09:00")) == [
        f"{one} (joined Mar 3, 2026)",
        f"{other} (joined Nov 20, 2026)",
    ]


@pytest.mark.parametrize(
    "one, other",
    [
        ("Maria", "Maria L."),
        ("Ann", "Anna"),
        ("\u0930\u093e\u092e", "\u0930\u0940\u092e\u093e"),  # Ram and Reema, whose vowels are marks
        ("\u0410\u043d\u043d\u0430", "\u0418\u043d\u043d\u0430"),  # Anna and Inna, in Cyrillic
        ("Maria (mom)", "Maria (daughter)"),
        ("Maria 2", "Maria 3"),
        ("Maria Lopez", "Maria 2"),
        ("(1)", "(2)"),
        ("\U0001f642", "\U0001f643"),
    ],
)
def test_names_that_differ_are_left_alone(one, other):
    assert _called(_somebody(one), _somebody(other)) == [one, other]


def test_who_joined_on_the_same_day_is_told_apart_by_the_time():
    """On the board's own clock: half past eleven at night there is the next day already in the database."""
    assert _called(
        _somebody("Maria", "2026-03-03 14:05"), _somebody("Maria", "2026-03-03 23:30"), _somebody("Maria", "2026-04-01")
    ) == [
        "Maria (joined Mar 3, 2026 at 2:05 PM)",
        "Maria (joined Mar 3, 2026 at 11:30 PM)",
        "Maria (joined Apr 1, 2026)",
    ]


def test_one_person_in_a_list_twice_is_one_person():
    who = uuid.uuid4()
    assert _called(_somebody("Maria", pk=who), _somebody("Maria", pk=who)) == ["Maria", "Maria"]


def test_somebody_is_compared_with_people_who_are_not_in_the_list():
    assert _called(_somebody("Maria"), among=[_somebody("maria", "2026-11-20 09:00")]) == ["Maria (joined Mar 3, 2026)"]


def test_a_list_goes_by_name_and_whoever_joined_first_comes_first():
    names = ["Zoe", "\u00c1lvaro", "maria", "Ben", "Maria", "alma"]
    days = ["2026-01-01", "2026-01-01", "2026-11-20", "2026-01-01", "2026-03-03", "2026-01-01"]
    assert [m.known_as for m in by_name(_somebody(n, d) for n, d in zip(names, days, strict=True))] == [
        "alma",
        "\u00c1lvaro",
        "Ben",
        "Maria (joined Mar 3, 2026)",
        "maria (joined Nov 20, 2026)",
        "Zoe",
    ]


# ---- on the pages ------------------------------------------------------------------------------------------------


class _Lists(HTMLParser):
    """Every list on a page to pick from: what it says, by its name."""

    def __init__(self, html):
        super().__init__()
        self.said, self.name, self.on = {}, None, False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "select":
            self.name = dict(attrs).get("name")
            self.said[self.name] = []
        if tag == "option":
            self.said[self.name].append("")
            self.on = True

    def handle_endtag(self, tag):
        self.on = self.on and tag != "option"

    def handle_data(self, data):
        if self.on:
            self.said[self.name][-1] += data.strip()


def _words(response):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", response.content.decode())))


@pytest.fixture
def marias(world):  # noqa: F811
    """The one whose case it is joined in March. Another one, with a small m, joined in November."""
    other = Member.objects.create(user=make_user("maria2"), community=world.community, display_name="maria")
    for member, day in ((world.subject_member, "2026-03-03 15:05"), (other, "2026-11-20 09:00")):
        Member.objects.filter(pk=member.pk).update(joined_at=_at(day))
    world.march, world.november = world.subject_member, other
    return world


@pytest.fixture
def annes(marias):
    """And both coordinators are Anne. The case is the first one's."""
    for member, day in ((marias.coordinator, "2026-01-05 12:00"), (marias.coordinator2, "2026-01-06 12:00")):
        Member.objects.filter(pk=member.pk).update(display_name="Anne", joined_at=_at(day))
    return marias


ANNE, OTHER_ANNE = "Anne (joined Jan 5, 2026)", "Anne (joined Jan 6, 2026)"
pages = pytest.mark.django_db


@pages
def test_every_list_on_a_case_says_which_one(marias, auth, u):  # noqa: F811
    lists = _Lists(auth(marias.coord_u).get(u("detail", pk=marias.case.pk)).content.decode()).said
    everybody = ["Anne", "Father Tom", "Luis", MARCH, NOVEMBER, "Sam"]
    assert lists["member"][1:] == everybody, "who else may read the case"
    assert lists["co_visitor"][1:] == everybody
    assert lists["assigned_to"][1:] == everybody
    assert lists["to_member"][1:] == ["Father Tom", "Luis"], "a list with one of each says just the names"


@pages
def test_the_visit_page_and_a_new_case_too(marias, auth, u):  # noqa: F811
    lists = _Lists(auth(marias.coord_u).get(u("visit")).content.decode()).said
    assert lists["co_visitor"][1:] == ["Anne", "Father Tom", "Luis", MARCH, NOVEMBER, "Sam"]


@pages
@pytest.mark.parametrize("way", ["htmx", "plain"])
def test_giving_somebody_a_case_to_read_says_who_has_it_now(marias, auth, u, way):  # noqa: F811
    client = auth(marias.coord_u)
    sends = {"member": marias.november.pk, "role": "viewer", "reason": "Cover"}
    how = {"HTTP_HX_REQUEST": "true"} if way == "htmx" else {"follow": True}
    said = _words(client.post(u("grant-create", pk=marias.case.pk), sends, **how))
    assert CaseAccessGrant.objects.get().member == marias.november
    assert f"{NOVEMBER} (" in said, "in the row that comes back, and on the page after it"
    assert f"{MARCH} (" not in said


@pages
def test_what_a_case_says_somebody_did_says_which_one(marias, auth, u, make_note):  # noqa: F811
    make_note(status="final", co_visitor=marias.march)
    CaseAccessGrant.objects.create(
        case=marias.case, member=marias.november, granted_by=marias.coordinator, reason="Cover"
    )
    client = auth(marias.coord_u)
    row = client.post(
        u("followup-create", pk=marias.case.pk),
        {"title": "Call back", "due_date": timezone.localdate(), "assigned_to": marias.november.pk},
        HTTP_HX_REQUEST="true",
    )
    assert NOVEMBER in _words(row)
    said = _words(client.get(u("detail", pk=marias.case.pk)))
    assert f"+ {MARCH}" in said, "who came along on the visit"
    assert re.search(rf"Due [^·]+· {re.escape(NOVEMBER)}", said), "and who calls back"


@pages
def test_whose_case_it_is_says_which_one(annes, auth, u):  # noqa: F811
    client = auth(annes.admin_u)
    assert _Lists(client.get(u("create")).content.decode()).said["assigned_to"][1:] == [ANNE, OTHER_ANNE, "Father Tom"]
    assert ANNE in _words(client.get(u("list")))
    said = _words(client.get(u("detail", pk=annes.case.pk)))
    assert f"by {ANNE}" in said and f"Assigned: {ANNE}" in said


@pages
def test_a_case_handed_on_says_who_it_comes_from(annes, auth, u):  # noqa: F811
    handoff = WarmHandoff(case=annes.case, from_member=annes.coordinator, to_member=annes.coordinator2)
    handoff.summary = "They like a call first."
    handoff.save()
    assert f"From {ANNE} ·" in _words(auth(annes.coord2_u).get(u("detail", pk=annes.case.pk)))
    WarmHandoff.objects.update(status="acknowledged")
    assert f"{ANNE} → {OTHER_ANNE}" in _words(auth(annes.coord_u).get(u("detail", pk=annes.case.pk)))


@pages
def test_what_comes_back_after_a_press_says_which_one(annes, auth, u, make_note):  # noqa: F811
    """The case page swaps these in by themselves, so each looks its own names up."""
    draft, final = make_note(co_visitor=annes.november), make_note(status="final")
    call = FollowUp.objects.create(
        case=annes.case,
        created_by=annes.coordinator,
        assigned_to=annes.march,
        title="Call back",
        due_date=timezone.localdate(),
    )
    visit = {"kind": "visit", "occurred_at": "2026-12-01T10:00", "location_kind": "home", "body": "All well."}
    client = auth(annes.coord_u)

    def back(where, sends, **ids):
        answer = client.post(u(where, **ids), sends, HTTP_HX_REQUEST="true")
        assert answer.status_code == 200, (where, _words(answer))
        return _words(answer)

    case = {"pk": annes.case.pk}
    said = back("note-create", {**visit, "co_visitor": annes.march.pk}, **case)
    assert f"· {ANNE}" in said and f"+ {MARCH}" in said
    said = back("note-finalize", {}, note_id=draft.pk, **case)
    assert f"· {ANNE}" in said and f"+ {NOVEMBER}" in said
    assert f"· {ANNE}" in back("note-amend", {"body": "The heat is on again."}, note_id=final.pk, **case)
    assert f"· {MARCH}" in back("followup-status", {"status": "done"}, pk=call.pk)


@pages
def test_a_list_does_not_tell_of_somebody_it_leaves_out(marias, auth, u, make_note):  # noqa: F811
    """Sam helps with this case, and blocked the other Maria. She isn't in his lists, and nothing hints at her."""
    make_note(status="final", co_visitor=marias.march)
    CaseAccessGrant.objects.create(
        case=marias.case, member=marias.plain, role="contributor", granted_by=marias.coordinator, reason="Cover"
    )
    Block.objects.create(community=marias.community, blocker=marias.plain, blocked=marias.november)
    page = auth(marias.plain_u).get(u("detail", pk=marias.case.pk)).content.decode()
    assert _Lists(page).said["co_visitor"][1:] == ["Anne", "Father Tom", "Luis", "Maria", "Sam"]
    said = _words(auth(marias.plain_u).get(u("detail", pk=marias.case.pk)))
    assert "+ Maria" in said and "joined" not in said


@pages
def test_the_members_list_says_whose_role_it_is(marias, auth):  # noqa: F811
    page = auth(marias.admin_u).get(reverse("community-settings", args=[marias.community.slug])).content.decode()
    roles = re.findall(r'aria-label="Role for ([^"]+)"', page)
    assert roles == ["Anne", "Father Tom", "Luis", MARCH, NOVEMBER, "Sam"]
    said = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert "Members (6)" in said and MARCH in said and NOVEMBER in said
    assert "Some people here go by the same name. Each of them finds the day they joined in their account" in said
    Member.objects.filter(pk=marias.november.pk).update(display_name="Maria L.")
    page = auth(marias.admin_u).get(reverse("community-settings", args=[marias.community.slug])).content.decode()
    assert "Maria L." in page and "same name" not in page and "joined Mar" not in page


@pages
def test_a_report_and_the_way_back_in_say_which_one(marias, auth):  # noqa: F811
    slug = marias.community.slug
    Flag.objects.create(
        community=marias.community,
        reporter=marias.plain,
        target_type="member",
        target_id=marias.march.pk,
        about=marias.march,
        reason="unsafe",
    )
    queue = reverse("moderation:queue", args=[slug])
    said = _words(auth(marias.admin_u).get(queue))
    assert f"Member: {MARCH}" in said
    assert f"Remove {MARCH}" in said and f"Yes, remove {MARCH}" in said
    Member.objects.filter(pk__in=[marias.march.pk, marias.november.pk]).update(
        is_active=False, removed_at=timezone.now()
    )
    said = _words(auth(marias.admin_u).get(queue))
    removed = said[said.index("Removed members (2)") :]
    assert f"{MARCH} · removed" in removed and f"{NOVEMBER} · removed" in removed


@pages
def test_a_post_that_was_taken_down_says_whose_it_was(marias, auth):  # noqa: F811
    Flag.objects.create(
        community=marias.community,
        reporter=marias.plain,
        target_type="need",
        target_id=uuid.uuid4(),
        about=marias.march,
        reason="unsafe",
        kept={"title": "Cash for keys", "description": "Call me.", "posted": "Dec 1, 2026", "category": "Other"},
    )
    said = _words(auth(marias.admin_u).get(reverse("moderation:queue", args=[marias.community.slug])))
    assert f"Posted by {MARCH}, Dec 1, 2026" in said


@pages
def test_a_report_on_a_coordinator_says_which_one_coordinates(marias, auth):  # noqa: F811
    Member.objects.filter(pk=marias.march.pk).update(role="coordinator")
    Flag.objects.create(
        community=marias.community,
        reporter=marias.plain,
        target_type="member",
        target_id=marias.march.pk,
        about=marias.march,
        reason="unsafe",
    )
    said = _words(auth(marias.admin_u).get(reverse("moderation:queue", args=[marias.community.slug])))
    assert f"{MARCH} coordinates here." in said


@pages
def test_a_reset_code_says_whose_account_it_opens(marias, auth):  # noqa: F811
    """It was made for the username the coordinator typed. This is where they see it's the wrong Maria's."""
    marias.community.resets_enabled = True
    marias.community.save()
    page = reverse("member-reset", args=[marias.community.slug])
    said = _words(auth(marias.admin_u).post(page, {"username": "maria2"}, REMOTE_ADDR="10.77.3.1"))
    assert f"Reset code for {NOVEMBER}" in said


@pages
def test_who_did_what_says_which_one(marias, auth):  # noqa: F811
    """Each of the two did something, and something was done to each of them."""
    for doer, done_to in ((marias.march, marias.november), (marias.november, marias.march)):
        emit("member.role_changed", done_to, user=doer.user, details={"from": "member", "to": "intake"})
    emit(
        "account.reset.coordinator",
        marias.november.user,
        user=marias.admin_u,
        details={"community": marias.community.slug, "target_member": str(marias.november.pk)},
    )
    said = _words(auth(marias.admin_u).get(reverse("community-activity", args=[marias.community.slug])))
    assert f"{MARCH} changed a role: {NOVEMBER} (member → intake)" in said
    assert f"{NOVEMBER} changed a role: {MARCH} (member → intake)" in said
    assert f"made a password reset code: for {NOVEMBER}" in said


@pages
def test_a_tag_to_verify_says_whose_it_is(marias, auth):  # noqa: F811
    """The other one asked for nothing, and is just who the coordinator may be thinking of."""
    tag = Tag.objects.create(
        community=marias.community, slug="childcare", label="Childcare", tier="coordinator_verified"
    )
    MemberTag.objects.create(member=marias.november, tag=tag, status="pending", requested_at=timezone.now())
    said = _words(auth(marias.admin_u).get(reverse("tags:queue", args=[marias.community.slug])))
    assert f"{NOVEMBER} · requested" in said


@pages
def test_somebody_to_find_in_person_is_the_right_one(marias, auth):  # noqa: F811
    """Neither Maria has an address we can write to. The coordinator goes and tells her."""
    marias.subject_u.email, marias.subject_u.email_confirmed_at = "", None
    marias.subject_u.save()
    need = NeedFactory(community=marias.community, requester=marias.march, title="A lift to the clinic")
    offer = OfferFactory(community=marias.community, offerer=marias.plain, category=need.category)
    MatchFactory(need=need, offer=offer, proposed_by=marias.plain, helper_yes_at=timezone.now())
    said = _words(auth(marias.coord_u).get(reverse("community-dashboard", args=[marias.community.slug])))
    assert f"{MARCH} Sam offered to help with" in said and f"I told {MARCH}" in said


@pages
def test_each_of_them_finds_the_day_they_joined(marias):
    client = Client()
    client.force_login(marias.november.user)
    said = _words(client.get(reverse("account-settings")))
    assert "St. Brigid Conference You're maria here. You joined Nov 20, 2026 at 9:00 AM." in said
