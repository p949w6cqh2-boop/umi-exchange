"""Member-to-member block — preventative and member-initiated.

A neighbor can decide not to be matched with or shown another neighbor. A
block stops future matches between the two and hides each from the other on the
board. It is NOT a recall: contact already revealed by a past accepted match is
not taken back (§3.6 mental model). The blocked person is not told.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.communities.models import Vouch
from apps.matches.models import Match
from apps.moderation.models import Block
from apps.moderation.services import is_blocked_between
from apps.notifications.models import Notification
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db


def _login(member):
    c = Client()
    c.force_login(member.user)
    return c


@pytest.fixture
def pair():
    community = CommunityFactory()
    a = MemberFactory(community=community, role="member", display_name="Ada")
    b = MemberFactory(community=community, role="member", display_name="Ben")
    return community, a, b


class TestBlockHelper:
    def test_is_blocked_between_is_symmetric(self, pair):
        community, a, b = pair
        assert is_blocked_between(a, b) is False
        Block.objects.create(community=community, blocker=a, blocked=b)
        assert is_blocked_between(a, b) is True
        assert is_blocked_between(b, a) is True  # a blocked b, but neither can reach the other


class TestProposeGuard:
    def test_blocked_neighbor_cannot_propose_their_offer_on_your_need(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        Block.objects.create(community=community, blocker=a, blocked=b)
        resp = _login(b).post(
            reverse("match-propose", kwargs={"slug": community.slug}),
            {"need_id": str(need.pk), "offer_id": str(offer.pk)},
        )
        assert resp.status_code == 404  # as for a post that is gone: they aren't told (2026-12-24)
        assert Match.objects.count() == 0

    def test_you_cannot_propose_onto_a_blocked_neighbors_need(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        # b's need, a's offer; a blocked b, so a can't volunteer onto b's need either
        need = NeedFactory(community=community, requester=b, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=a, category=cat, status="active")
        Block.objects.create(community=community, blocker=a, blocked=b)
        resp = _login(a).post(
            reverse("match-propose", kwargs={"slug": community.slug}),
            {"need_id": str(need.pk), "offer_id": str(offer.pk)},
        )
        assert resp.status_code == 409
        assert Match.objects.count() == 0

    def test_unrelated_neighbors_can_still_propose(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        # no block
        resp = _login(b).post(
            reverse("match-propose", kwargs={"slug": community.slug}),
            {"need_id": str(need.pk), "offer_id": str(offer.pk)},
        )
        assert resp.status_code == 302
        assert Match.objects.count() == 1


class TestFeedHiding:
    def test_blocked_pair_are_hidden_from_each_others_feed(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        NeedFactory(community=community, requester=a, category=cat, status="open", title="Ada needs a lift")
        NeedFactory(community=community, requester=b, category=cat, status="open", title="Ben needs bread")
        Block.objects.create(community=community, blocker=a, blocked=b)

        a_feed = _login(a).get(reverse("community-feed", kwargs={"slug": community.slug})).content
        b_feed = _login(b).get(reverse("community-feed", kwargs={"slug": community.slug})).content
        assert b"Ben needs bread" not in a_feed  # a doesn't see b
        assert b"Ada needs a lift" not in b_feed  # b doesn't see a (symmetric)

    def test_unblocked_neighbor_still_sees_both(self, pair):
        community, a, b = pair
        c = MemberFactory(community=community, role="member", display_name="Cleo")
        cat = CategoryFactory(community=community)
        NeedFactory(community=community, requester=a, category=cat, status="open", title="Ada needs a lift")
        NeedFactory(community=community, requester=b, category=cat, status="open", title="Ben needs bread")
        Block.objects.create(community=community, blocker=a, blocked=b)
        c_feed = _login(c).get(reverse("community-feed", kwargs={"slug": community.slug})).content
        assert b"Ada needs a lift" in c_feed
        assert b"Ben needs bread" in c_feed


class TestDetailGating:
    def test_blocked_neighbor_cannot_open_your_need_detail(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        a_need = NeedFactory(community=community, requester=a, category=cat, status="open")
        Block.objects.create(community=community, blocker=a, blocked=b)
        # b tries to open a's need
        resp = _login(b).get(reverse("need-detail", kwargs={"slug": community.slug, "pk": a_need.pk}))
        assert resp.status_code == 404
        # and a can't open b would-be content either (symmetric) — use an offer
        b_offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        resp2 = _login(a).get(reverse("offer-detail", kwargs={"slug": community.slug, "pk": b_offer.pk}))
        assert resp2.status_code == 404


class TestPreventativeNotRecall:
    def test_block_does_not_cancel_or_unreveal_an_existing_match(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        match = MatchFactory(need=need, offer=offer, proposed_by=b, status="proposed")
        match.transition_to("accepted")
        # a blocks b AFTER contact was already revealed by the accepted match
        Block.objects.create(community=community, blocker=a, blocked=b)
        match.refresh_from_db()
        assert match.status == "accepted"  # not recalled
        assert match.get_contact_info_for(a) is not None  # past disclosure stands (§3.6)


class TestNothingNewAfterABlock:
    """What was already seen cannot be taken back. After a block, the match page shows the two of them
    each other's name and nothing else."""

    @pytest.fixture
    def connected(self, pair):
        """Ada asked, Ben is helping, both share a phone and an email, and Ben is vouched for."""
        community, a, b = pair
        for member, phone in ((a, "555-0100"), (b, "555-0200")):
            User.objects.filter(pk=member.user_id).update(
                phone=phone, email=f"{member.display_name.lower()}@example.org", email_confirmed_at=timezone.now()
            )
            member.user.refresh_from_db()
        coordinator = MemberFactory(community=community, role="coordinator", display_name="Cora")
        Vouch.objects.create(community=community, user=b.user, vouched_by=coordinator.user)
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open", contact_pref="any")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active", contact_pref="any")
        match = MatchFactory(need=need, offer=offer, proposed_by=b, status="proposed")
        match.transition_to("accepted")
        self.where = reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk})
        return community, a, b, coordinator, match

    def _page(self, member):
        return _login(member).get(self.where).content.decode()

    @pytest.mark.parametrize("status", ["accepted", "fulfilled"])
    @pytest.mark.parametrize("by_the_asker", [True, False])
    def test_neither_neighbor_is_handed_the_other_ones_details(self, connected, by_the_asker, status):
        community, a, b, _cora, match = connected
        if status == "fulfilled":
            match.transition_to("fulfilled")
        before = self._page(a) + self._page(b)
        for detail in ("555-0100", "555-0200", "ada@example.org", "ben@example.org"):
            assert detail in before, "setup: both were shown"
        blocker, blocked = (a, b) if by_the_asker else (b, a)
        Block.objects.create(community=community, blocker=blocker, blocked=blocked)
        blocker.user.phone = "555-0999"
        blocker.user.save(update_fields=["phone"])
        for viewer, other in ((a, b), (b, a)):
            page = self._page(viewer)
            assert other.display_name in page
            assert "555-0" not in page and "@example.org" not in page
        match.refresh_from_db()
        assert match.status == status  # the match itself is not recalled

    def test_what_is_handed_over_after_a_block_asks_for_a_coordinator(self, connected):
        """The name goes with "through a coordinator", as it does for anyone who shares no details."""
        community, a, b, _cora, match = connected
        assert match.get_contact_info_for(b)["preference"] == "any", "setup"
        Block.objects.create(community=community, blocker=a, blocked=b)
        for viewer, other in ((a, b), (b, a)):
            shown = match.get_contact_info_for(viewer)
            assert (shown["display_name"], shown["preference"]) == (other.display_name, "in_app")
            assert not shown.get("phone") and not shown.get("email")

    def test_the_page_never_says_there_is_a_block(self, connected):
        community, a, b, _cora, _match = connected
        Block.objects.create(community=community, blocker=a, blocked=b)
        page = self._page(b)
        assert f"There's no phone or email for {a.display_name} here. A coordinator can pass a message along." in page
        words = re.sub(r"<[^>]+>", " ", re.search(r"<main.*?</main>", page, re.S).group(0))
        assert "blocked" not in words.lower()

    REACH_OUT = "Reach out kindly and arrange the rest together."

    def test_it_says_to_reach_out_only_when_there_is_a_way_to(self, connected):
        """Said beside a name alone, it asked for something the page gives no way to do."""
        _community, a, b, _cora, _match = connected
        assert self.REACH_OUT in self._page(a), "control: Ben's phone and email are right above it"
        User.objects.filter(pk=b.user_id).update(phone="", email=None, email_confirmed_at=None)
        page = self._page(a)
        assert "Ben" in page and self.REACH_OUT not in page

    @pytest.mark.parametrize("status", ["accepted", "fulfilled"])
    def test_whoever_made_the_block_reads_what_it_did(self, connected, status):
        community, a, b, _cora, match = connected
        if status == "fulfilled":
            match.transition_to("fulfilled")
        assert "You&rsquo;re connected." in self._page(a), "setup"
        _login(a).post(
            reverse("moderation:block", kwargs={"slug": community.slug}), {"blocked_id": str(b.pk), "next": self.where}
        )
        page = " ".join(self._page(a).split())
        assert "You blocked Ben. This page no longer shows either of you the other's phone or email." in page
        assert "You&rsquo;re connected." not in page and self.REACH_OUT not in page
        still_open = "This match is still open. You can cancel it below."
        assert (still_open in page) == (status == "accepted")
        assert ("Yes, cancel it" in page) == (status == "accepted")

    def test_whoever_was_blocked_reads_what_any_two_who_share_nothing_read(self, connected):
        """The block is private to the person who made it, so their page may not differ by a word."""
        community, a, b, _cora, _match = connected

        def words():
            main = re.search(r"<main.*?</main>", self._page(b), re.S).group(0)
            return " ".join(re.sub(r"<[^>]+>|csrfmiddlewaretoken.*?>", " ", main).split())

        block = Block.objects.create(community=community, blocker=a, blocked=b)
        blocked = words()
        block.delete()
        User.objects.filter(pk=a.user_id).update(phone="", email=None, email_confirmed_at=None)
        assert blocked == words()

    def test_a_helper_waiting_for_a_vouch_reads_the_same_words_before_and_after(self, connected):
        community, a, b, _cora, _match = connected
        Vouch.objects.all().delete()
        words = "once this community has"
        assert words in self._page(b), "setup"
        Block.objects.create(community=community, blocker=a, blocked=b)
        assert words in self._page(b)

    def test_a_coordinator_still_sees_both_and_lifting_the_block_brings_them_back(self, connected):
        community, a, b, cora, _match = connected
        block = Block.objects.create(community=community, blocker=a, blocked=b)
        seen = self._page(cora)
        assert "555-0100" in seen and "555-0200" in seen
        block.delete()
        assert "555-0100" in self._page(b) and "555-0200" in self._page(a)

    def test_the_block_box_says_what_a_block_does_to_contact_details(self, connected):
        _community, a, _b, _cora, _match = connected
        page = " ".join(self._page(a).split())
        assert "They may have kept contact details you already shared, but this site stops showing them." in page


class TestBlockViews:
    def test_member_can_block_and_blocked_is_not_notified(self, pair):
        community, a, b = pair
        resp = _login(a).post(reverse("moderation:block", kwargs={"slug": community.slug}), {"blocked_id": str(b.pk)})
        assert resp.status_code in (302, 200)
        assert Block.objects.filter(blocker=a, blocked=b).exists()
        assert AuditLog.objects.filter(action="member.blocked").exists()
        assert not Notification.objects.filter(recipient=b.user).exists()  # the blocked person is not told

    def test_cannot_block_yourself(self, pair):
        community, a, b = pair
        _login(a).post(reverse("moderation:block", kwargs={"slug": community.slug}), {"blocked_id": str(a.pk)})
        assert not Block.objects.filter(blocker=a, blocked=a).exists()

    def test_unblock_removes_the_block(self, pair):
        community, a, b = pair
        Block.objects.create(community=community, blocker=a, blocked=b)
        _login(a).post(reverse("moderation:unblock", kwargs={"slug": community.slug}), {"blocked_id": str(b.pk)})
        assert not Block.objects.filter(blocker=a, blocked=b).exists()
        assert AuditLog.objects.filter(action="member.unblocked").exists()

    def test_cannot_block_across_communities(self, pair):
        community, a, b = pair
        outsider = MemberFactory(community=CommunityFactory(), role="member")
        resp = _login(a).post(
            reverse("moderation:block", kwargs={"slug": community.slug}), {"blocked_id": str(outsider.pk)}
        )
        assert resp.status_code == 404
        assert not Block.objects.filter(blocker=a, blocked=outsider).exists()


class TestBlockList:
    def test_member_sees_their_blocks_with_an_unblock_control(self, pair):
        community, a, b = pair
        Block.objects.create(community=community, blocker=a, blocked=b)
        resp = _login(a).get(reverse("moderation:blocks", kwargs={"slug": community.slug}))
        assert resp.status_code == 200
        assert b"Ben" in resp.content  # the blocked neighbor is listed
        assert reverse("moderation:unblock", kwargs={"slug": community.slug}).encode() in resp.content

    def test_list_shows_only_your_own_blocks(self, pair):
        community, a, b = pair
        c = MemberFactory(community=community, role="member", display_name="Cleo")
        Block.objects.create(community=community, blocker=b, blocked=c)  # b's block, not a's
        resp = _login(a).get(reverse("moderation:blocks", kwargs={"slug": community.slug}))
        assert b"Cleo" not in resp.content


class TestCounterpart:
    def test_counterpart_is_the_other_participant(self, pair):
        community, a, b = pair
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat)
        offer = OfferFactory(community=community, offerer=b, category=cat)
        match = MatchFactory(need=need, offer=offer, proposed_by=b)
        assert match.counterpart_member_for(a) == b
        assert match.counterpart_member_for(b) == a
        assert match.counterpart_member_for(MemberFactory(community=community)) is None


class TestMatchDetailSafetyControls:
    @pytest.fixture(autouse=True)
    def _somebody_to_read_a_report(self, pair):
        """With nobody coordinating there is no report form (2026-12-24)."""
        MemberFactory(community=pair[0], role="coordinator")

    def _accepted(self, community, a, b):
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        match = MatchFactory(need=need, offer=offer, proposed_by=b, status="proposed")
        match.transition_to("accepted")
        return match

    def test_participant_sees_report_and_block_after_accept(self, pair):
        community, a, b = pair
        match = self._accepted(community, a, b)
        content = (
            _login(a).get(reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk})).content.decode()
        )
        assert reverse("moderation:block", kwargs={"slug": community.slug}) in content
        assert reverse("moderation:flag", kwargs={"slug": community.slug}) in content
        assert str(b.pk) in content  # the counterpart is the block/report target

    def test_participant_sees_report_and_block_before_accept_too(self, pair):
        community, a, b = pair
        b.user.email = "ben@example.invalid"
        b.user.save(update_fields=["email"])
        cat = CategoryFactory(community=community)
        need = NeedFactory(community=community, requester=a, category=cat, status="open")
        offer = OfferFactory(community=community, offerer=b, category=cat, status="active")
        match = MatchFactory(need=need, offer=offer, proposed_by=b, status="proposed")
        content = (
            _login(a).get(reverse("match-detail", kwargs={"slug": community.slug, "pk": match.pk})).content.decode()
        )
        # Reversed 2026-12-23. This used to assert there was no control yet, "identities aren't
        # revealed pre-accept". The names are on this page from the proposal on, and the ask's and
        # the offer's own pages have carried both controls all along. Waiting only meant that
        # someone blocked during a proposal had no page left to report from. Contact still waits.
        assert reverse("moderation:block", kwargs={"slug": community.slug}) in content
        assert reverse("moderation:flag", kwargs={"slug": community.slug}) in content
        assert b.user.email not in content
