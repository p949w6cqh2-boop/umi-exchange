"""
Match views: propose, detail, accept/fulfill/cancel.
Implements self-matching prevention (Section 8.6) and race condition handling (Section 8.7).
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView

from apps.accounts.verification import VerifiedRequiredMixin
from apps.audit.models import AuditLog
from apps.audit.services import emit
from apps.common.ids import uuid_or_404
from apps.communities.models import Community, Member
from apps.communities.nearby import beyond_radius
from apps.communities.related import related_category_ids
from apps.communities.validators import sanitize_text_field
from apps.moderation.services import (
    blocked_member_ids,
    flag_listed_words,
    has_blocked,
    is_blocked_between,
    review_note,
)
from apps.needs.models import Need
from apps.notifications.adapter import NotificationAdapter
from apps.offers.models import Offer

from .endings import ENDED_BY_A_COORDINATOR, WONT_GO_AHEAD, tell_it_ended
from .models import Match, OfferAsk
from .refusals import refused
from .sharing import STOP, WAYS, already_shares, can_share, share, sharing_for, stop_sharing
from .still_on import is_it_done, not_yet
from .waiting import ASKER, TOLD_COLUMN, matches_to_carry, still_answerable


def _reject(request, slug, pk, message, status, *, back="need-detail"):
    """Refuse a step and say why (refusals.refused), with a way back. `back` names the page `pk` belongs to;
    None when this person may not open it (a taken-down ask, a block), so the way out is never a dead end."""
    words = "Back to the match" if back == "match-detail" else "Back to the ask"
    links = [(reverse(back, kwargs={"slug": slug, "pk": pk}), words)] if back else []
    return refused(request, slug, message, status, links=links)


class MatchProposeView(LoginRequiredMixin, VerifiedRequiredMixin, View):
    """POST: propose a match between a need and an offer."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)

        need_id = request.POST.get("need_id")
        offer_id = request.POST.get("offer_id")

        need = get_object_or_404(Need, id=uuid_or_404(need_id), community=community)
        offer = get_object_or_404(Offer, id=uuid_or_404(offer_id), community=community) if offer_id else None

        # Moderation containment: a hidden need/offer — a coordinator-hidden post
        # or a removed member's — is not matchable by ordinary members (mirrors
        # the read gate in needs/views.py). Coordinators keep oversight. Without
        # this, a hidden post stays matchable and its owner's contact is disclosed
        # on accept, defeating the hide.
        if (need.moderation_hidden or (offer is not None and offer.moderation_hidden)) and not member.is_coordinator:
            return _reject(request, slug, need_id, "This post is no longer available.", 404, back=None)

        # Self-matching prevention (Protocol Section 8.6): the proposer must not
        # be the need's requester, and an offer owned by the requester cannot be
        # matched to that same person's need.  Check both Member-level AND
        # User-level identity to block the same human using separate sessions.
        if need.requester_id == member.id or need.requester.user_id == request.user.id:
            return _reject(request, slug, need_id, "You cannot propose a match on your own need.", 400)
        if offer is not None and (
            offer.offerer_id == need.requester_id or offer.offerer.user_id == need.requester.user_id
        ):
            return _reject(request, slug, need_id, "An offer cannot be matched to its owner's own need.", 400)

        # H-2: a member may only propose an OFFER THEY OWN — UNLESS they are a
        # coordinator/admin brokering the match on a member's behalf.
        # Subsidiarity: the coordinator *assists*, but the offerer keeps agency —
        # a brokered proposal signals the offerer (below), who can accept or
        # decline. Without one of these paths, a stranger could bind an offer and
        # disclose its owner's contact on accept, with zero action from them.
        # Offer-less direct-volunteer proposals (offer is None) stay allowed.
        if offer is not None and offer.offerer_id != member.id and not member.is_coordinator:
            return _reject(request, slug, need_id, "You can only propose an offer you own.", 400)

        # Block: two neighbors who've blocked each other are not matched. The
        # proposer must not be blocked-with the need's requester, nor (when an
        # offer is supplied) with the offer's owner, and a coordinator brokering
        # a match cannot pair the two people in it when one blocked the other
        # (2026-10 bug hunt, L4). Preventative, not a recall.
        #
        # Whoever made the block is told it is why. The other person never is, so
        # they get an answer somebody without a block gets too (2026-12-24): that
        # the post is gone, or for a coordinator, who still sees it on the board,
        # that the ask was taken a moment ago (last, below: whatever else is in
        # the way is said first, as it would be without a block).
        people = [need.requester] + ([offer.offerer] if offer is not None else [])
        if any(has_blocked(member, person) for person in people):
            return _reject(
                request, slug, need_id, "You blocked a neighbor in this match, so you can't set it up.", 409, back=None
            )
        blocked = any(is_blocked_between(member, person) for person in people)
        if blocked and not member.is_coordinator:
            return _reject(request, slug, need_id, "This post is no longer available.", 404, back=None)
        # The two being paired. When the offer is the coordinator's own, that is the line above.
        if offer is not None and offer.offerer_id != member.id and is_blocked_between(need.requester, offer.offerer):
            return _reject(request, slug, need_id, "This match can't be made.", 409, back=None)

        # A category that requires a tag (402): the helper (the offer's owner, or the volunteer
        # proposing with no offer) must hold it, verified. The NEED's category decides, so an offer
        # filed elsewhere cannot help, and a coordinator brokering gets no exemption for the helper.
        helper = offer.offerer if offer is not None else member
        if not need.category.helper_allowed(helper):
            return _reject(request, slug, need_id, need.category.helper_refusal(), 403)

        # A volunteer with no offer says how the asker may reach them; an offer already says it.
        # Nothing sent (a page opened before this existed) keeps the old reveal, a name.
        helper_contact_pref = request.POST.get("contact_pref") if offer is None else None
        if helper_contact_pref is not None and helper_contact_pref not in dict(Match.HELPER_CONTACT_CHOICES):
            return _reject(request, slug, need_id, "Choose one of the ways to be reached.", 400)

        # The offer, when supplied, must still be available (offer-less
        # "direct volunteer" proposals are allowed and skip this check).
        if offer is not None and offer.status != "active":
            messages.error(request, "That offer is no longer available.")
            return redirect("need-detail", slug=slug, pk=need_id)

        # One unit: a proposal whose notification fails must not survive as a half-made match
        # that the member's retry then duplicates (2026-10 bug hunt: a long title did exactly that).
        with transaction.atomic():
            # Need, then offer, the order every match write takes. Either may have been taken down
            # since it was read above.
            need = get_object_or_404(Need.objects.select_for_update(), pk=need.pk)
            if offer is not None:
                offer = get_object_or_404(Offer.objects.select_for_update(), pk=offer.pk)

            # Need must be open
            if need.status != "open":
                messages.error(request, "This need is not accepting matches.")
                return redirect("need-detail", slug=slug, pk=need_id)

            # A double tap or a retry made a second identical proposal and a second notice (2026-10
            # bug hunt, L40). Under the need's lock an identical live one is the answer instead.
            # For someone offering their own help, any live one is: the asker already has their name,
            # and a second match would be a second notice about the same person.
            same = Q(offer=offer)
            if helper == member:
                same = Q(offer__isnull=True) | Q(offer__offerer=member)
            existing = Match.objects.filter(
                same, need=need, proposed_by=member, status__in=("proposed", "accepted")
            ).first()
            if existing is not None:
                messages.info(request, "You've already proposed this one.")
                return redirect("match-detail", slug=slug, pk=existing.pk)
            if blocked:  # a coordinator: the words for an ask that was just taken, and never why
                messages.error(request, "This need is not accepting matches.")
                return redirect("need-detail", slug=slug, pk=need_id)
            match = Match.objects.create(
                need=need, offer=offer, proposed_by=member, helper_contact_pref=helper_contact_pref
            )

            # Audit log
            AuditLog.log(member.user, "create", "match", match.id, request=request)

            # Notifications
            NotificationAdapter.send(
                need.requester.user,
                "match_proposed",
                f"{member.display_name} proposed a match on your need '{need.title}'",
                "View the match to accept or decline.",
                link=f"/c/{slug}/matches/{match.id}/",
                letter="someone_offered",
            )

            # Coordinator-brokered match: the offerer did not propose their own offer,
            # so signal them explicitly. This is the consent safeguard that keeps
            # brokering subsidiarity (assist) rather than substitution — the offerer
            # can still accept or decline the match.
            if offer is not None and offer.offerer_id != member.id:
                NotificationAdapter.send(
                    offer.offerer.user,
                    "match_proposed",
                    f"{member.display_name} proposed your offer '{offer.title}' for a match",
                    "Review the match — you can accept or decline.",
                    link=f"/c/{slug}/matches/{match.id}/",
                    letter="your_offer_fits",
                )

        if helper == member:
            asker = need.requester.display_name
            messages.success(
                request,
                f"{asker} gets a notice, and you'll get one when they answer. They may not see it right away.",
            )
        else:
            messages.success(request, "Match proposed! Both parties will be notified.")
        return redirect("match-detail", slug=slug, pk=match.id)


class MatchAskView(LoginRequiredMixin, VerifiedRequiredMixin, View):
    """POST: the person who posted a need asks an offer's owner to help (the founder's key 156a).

    A notice and nothing more. No Match is made and nothing is shared, so the offerer still
    proposes with the button already on the need's page, and Protocol §8.6 ("Proposer MUST NOT
    equal requester") stands as written. The guards are the proposal's own.
    """

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        need = get_object_or_404(Need, id=uuid_or_404(request.POST.get("need_id")), community=community)
        offer = get_object_or_404(Offer, id=uuid_or_404(request.POST.get("offer_id")), community=community)

        if need.moderation_hidden or offer.moderation_hidden:
            return _reject(request, slug, need.id, "This post is no longer available.", 404, back=None)
        if need.requester_id != member.id or need.requester.user_id != request.user.id:
            return _reject(request, slug, need.id, "Only the person who posted this can ask.", 403)
        if offer.offerer_id == member.id or offer.offerer.user_id == request.user.id:
            return _reject(request, slug, need.id, "That offer is your own.", 400)
        # Only whoever made a block is told it is why. The other person reads what they would if the
        # offer were gone: telling somebody they were blocked is its own harm. A coordinator still has
        # it in front of them, so theirs comes last, below, as in a proposal.
        if has_blocked(member, offer.offerer):
            return _reject(request, slug, need.id, "You blocked this neighbor, so nothing was sent.", 409)
        blocked = is_blocked_between(member, offer.offerer)
        if blocked and not member.is_coordinator:
            return _reject(request, slug, need.id, "This post is no longer available.", 404, back=None)
        # A page left open can go stale: answer the way a proposal does, back to the need with a
        # message, never a bare-text dead end (final review I1).
        if need.status != "open":
            messages.error(request, "This need is not accepting matches.")
            return redirect("need-detail", slug=slug, pk=need.pk)
        if offer.status != "active":
            messages.error(request, "That offer is no longer available.")
            return redirect("need-detail", slug=slug, pk=need.pk)
        if offer.category_id not in {need.category_id, *related_category_ids(need.category)}:
            return _reject(request, slug, need.id, "That offer doesn't fit this ask.", 400)
        # The page never suggests an offer whose radius leaves the asker out (NeedDetailView's
        # nearest()), so neither does the ask (final review M1).
        if beyond_radius(offer.radius, need.requester.user.postal_code, offer.offerer.user.postal_code):
            return _reject(request, slug, need.id, "That offer doesn't fit this ask.", 400)
        if blocked and not OfferAsk.objects.filter(need=need, offer=offer).exists():
            messages.error(request, "That offer is no longer available.")
            return redirect("need-detail", slug=slug, pk=need.pk)

        with transaction.atomic():
            _ask, created = OfferAsk.objects.get_or_create(need=need, offer=offer)
            if created:
                # A proposal leaves an audit row; so does an ask (M3). Ids only, never a name.
                AuditLog.log(
                    member.user, "create", "offer_ask", offer.id, details={"need_id": str(need.id)}, request=request
                )
                NotificationAdapter.send(
                    offer.offerer.user,
                    "match_requested",
                    f"{member.display_name} asked about your offer",
                    f"Could '{offer.title}' help with their ask, '{need.title}'? If so, open it and offer it.",
                    link=reverse("need-detail", args=[slug, need.pk]),
                    letter="asked_about_your_offer",
                )
        # A repeat says nothing: the row already reads "Asked", and a second message beside the
        # first is what a double tap used to show (M5).
        if created:
            messages.success(request, "Asked. They'll get a notice.")
        return redirect("need-detail", slug=slug, pk=need.pk)


class MatchDetailView(LoginRequiredMixin, DetailView):
    model = Match
    template_name = "matches/detail.html"
    context_object_name = "match"

    def get_object(self, queryset=None):
        """Enforce community membership — prevent cross-community IDOR."""
        from django.http import Http404

        obj = super().get_object(queryset)
        if not obj.need.community.is_active:
            raise Http404("This community is closed.")  # switched off in admin (2026-10 bug hunt, L7)
        viewer = Member.objects.filter(user=self.request.user, community=obj.need.community, is_active=True).first()
        if viewer is None:
            raise Http404("You are not a member of this community.")
        # Someone outside the match who has a block with either person in it does not see it,
        # as on the board. The two people in it always do (a block is not a recall), and so do
        # coordinators, for oversight (2026-10 bug hunt).
        participants = (obj.need.requester, obj.helper_member)
        if viewer not in participants and not viewer.is_coordinator:
            if any(is_blocked_between(viewer, p) for p in participants):
                raise Http404("This match is not available.")
            # A hidden post's title stays off this page too, as on the need page (2026-10 bug
            # hunt, L8), and so does one its owner took down; the two people in it and
            # coordinators keep it.
            if obj.need.moderation_hidden or (obj.offer is not None and obj.offer.moderation_hidden):
                raise Http404("This match is not available.")
            if obj.need.status == "closed" or (obj.offer is not None and obj.offer.status == "withdrawn"):
                raise Http404("This match is not available.")
        return obj

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        match = self.object
        community = match.need.community
        member = Member.objects.filter(user=self.request.user, community=community, is_active=True).first()

        ctx["community"] = community
        ctx["member"] = member
        ctx["is_requester"] = member and match.need.requester == member
        # The offering party is the offer owner, or — for an offer-less direct
        # volunteer match — the proposer (mirrors Match.get_contact_info_for).
        ctx["is_offerer"] = member and (
            (match.offer and match.offer.offerer == member) or (match.offer is None and match.proposed_by == member)
        )
        ctx["is_participant"] = ctx["is_requester"] or ctx["is_offerer"]
        ctx["is_coordinator"] = member and member.is_coordinator

        # Every person says yes (2026-10-06): who has, and who the page is waiting for.
        if ctx["is_requester"]:
            ctx["my_yes"], ctx["their_yes"] = match.asker_said_yes, match.helper_said_yes
            ctx["other_party"] = match.helper_member
        elif ctx["is_offerer"]:
            ctx["my_yes"], ctx["their_yes"] = match.helper_said_yes, match.asker_said_yes
            ctx["other_party"] = match.need.requester

        # What the accept box may promise, from the rule that will do the revealing. Afterwards it says whose
        # turn it is to reach out, by what the reader shares themselves: never by what the other person could
        # share and hasn't, and never by a block (key 641).
        if ctx["is_participant"] and (match.status == "proposed" or match.contact_open):
            ctx["promise"] = match.what_a_yes_shares(member)
        # Nobody besides the two of them coordinates here, so the page doesn't point them to a coordinator.
        ctx["nobody_to_carry"] = ctx["is_participant"] and not match.coordinators_besides_the_two().exists()
        # A match that ended leaves the asker with one question, and this page never answered it (key 635).
        ctx["ask_is_up_again"] = bool(
            ctx["is_requester"]
            and match.status in ("cancelled", "expired", "unfulfilled")
            and match.need.status == "open"
            and not match.need.moderation_hidden
        )
        # A month after both said yes, the two of them are asked whether it is done (key 699).
        ctx["is_it_done"] = bool(ctx["is_participant"]) and is_it_done(Match.objects.filter(pk=match.pk)).exists()
        # A post this person can't open any more is named, never linked: the link ended on "not found".
        ctx["need_opens"] = match.need.readable_by(member)
        ctx["offer_opens"] = match.offer is not None and match.offer.readable_by(member)

        # Contact revelation (Protocol Section 8.2)
        ctx["contact_info"] = match.get_contact_info_for(member)
        ctx["show_contact"] = ctx["contact_info"] is not None
        # It was here for them, and two weeks after the match was done it closed (key 682). The same words
        # whatever either of them shared.
        ctx["contact_closed"] = (
            match.status == "fulfilled"
            and not match.contact_open
            and bool(ctx["is_participant"] or ctx["is_coordinator"])
        )
        # Only ever for the one who made the block. The other person is not told, so their page keeps the
        # words any two neighbors who share no phone or email would read.
        ctx["blocked_by_me"] = bool(
            ctx["is_participant"]
            and ctx["show_contact"]
            and member.blocks_made.filter(blocked=ctx["other_party"]).exists()
        )
        # What this reader can share with the other person here, and has (key 641).
        ctx["sharing"] = sharing_for(match, member)

        # Report/block this neighbor: only for a participant, at every status. It used to wait for the
        # contact reveal, so a helper could propose, block the asker, and leave them no page to
        # report from: the offer's own page is hidden by the block. Names are on this page from
        # the start, so waiting protected nobody. Someone who has left the community stays
        # reportable too: a helper could get the asker's details and then leave, and leaving took
        # both controls off the only page the asker still had. What is skipped is an account that is
        # nobody here (another community's stand-in, or one that was erased) and someone a
        # coordinator has removed, about whom there is nothing left to do.
        counterpart = match.counterpart_member_for(member)
        ctx["counterpart"] = counterpart
        ctx["can_flag_member"] = bool(
            ctx["is_participant"]
            and counterpart
            and counterpart.community_id == community.id
            and counterpart.user.is_active
            and counterpart.removed_at is None
        )

        # Federation (Stage C2): on a federated match the proxy member carries
        # no channels — the counterpart's exchanged §8.2 dict lives on the
        # sidecar. Same audience, and the same two weeks, as above.
        if ctx["show_contact"] and (ctx["is_requester"] or ctx["is_coordinator"]):
            from apps.federation.matching import remote_contact_for

            remote = remote_contact_for(match)
            if remote:
                if ctx["is_requester"]:
                    ctx["contact_info"] = remote
                elif "parties" in ctx["contact_info"]:
                    ctx["contact_info"]["parties"].append(remote)

        # A proposal from another community: what it offers, as its proposal said (L61). Plain text;
        # the offer itself lives on the other instance, so there is nothing here to link to.
        fed = getattr(match, "federated", None)
        if fed is not None and fed.role == "authority" and fed.offer_title:
            ctx["federated_offer"] = {
                "title": fed.offer_title,
                "category": fed.offer_category,
                "source": fed.link.remote_community_label or "another community",
            }

        # Audit every contact-info disclosure (Section 8.3): record who accessed
        # whose contact details and when, so reveals leave an immutable trail.
        if ctx["show_contact"] and member:
            AuditLog.log(member.user, "read", "match_contact", match.id, request=self.request)

        return ctx


class MatchUpdateView(LoginRequiredMixin, View):
    """POST: update match status (accept, fulfill, cancel, unfulfill)."""

    def post(self, request, slug, pk):
        new_status = request.POST.get("status")
        if new_status not in ("accepted", "fulfilled", "unfulfilled", "cancelled"):
            return HttpResponse(status=400)
        # Trimmed only. A listed word no longer refuses the note (it used to, with a 400);
        # once the change is saved, it flags the match for the coordinators instead.
        notes = sanitize_text_field(request.POST.get("notes", ""))

        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)

        # Race condition prevention (Protocol Section 8.7): pessimistic locking.
        # Lock the Need (the contended resource) so two concurrent accepts on the
        # same need cannot both succeed; then lock the Match row itself.
        with transaction.atomic():
            # One lock order everywhere: Need, then Match, then Offer. The hourly need sweep
            # (apps/needs/tasks.py) locks a Need and then writes its Matches; taking the Match
            # first here deadlocked against it under load (2026-10 bug hunt, reproduced on
            # Postgres). A match's need never changes, so reading need_id unlocked is safe.
            need_id = get_object_or_404(Match.objects.values_list("need_id", flat=True), pk=pk)
            need = Need.objects.select_for_update().get(pk=need_id)
            # Lock only the Match row (of=("self",)): select_related pulls in the
            # nullable `offer` as a LEFT OUTER JOIN, and Postgres refuses a bare
            # FOR UPDATE on the nullable side of an outer join.
            match = Match.objects.select_for_update(of=("self",)).select_related("need", "offer").get(pk=pk)
            match.need = need  # operate on the freshly locked instance
            # Lock the offer too (separately, for the same nullable-outer-join
            # reason as the match): an accept commits the offer, so two matches
            # sharing one offer must serialize on it — see the accept guard below.
            if match.offer_id is not None:
                match.offer = Offer.objects.select_for_update().get(pk=match.offer_id)

            # Cross-community IDOR guard: the match must belong to the
            # community identified by the URL slug.  Without this, a
            # coordinator in Community A could mutate matches in Community B.
            if need.community_id != community.id:
                return _reject(request, slug, pk, "Match does not belong to this community.", 403, back=None)

            # Authorization (Protocol Section 8.2): only the need requester, the
            # offer owner (or, for a direct-volunteer match, the proposer), or a
            # community coordinator may change a match's status.
            is_requester = need.requester_id == member.id
            if match.offer is not None:
                is_offerer = match.offer.offerer_id == member.id
            else:
                is_offerer = match.proposed_by_id == member.id  # direct volunteer
            if not (is_requester or is_offerer or member.is_coordinator):
                return _reject(
                    request, slug, pk, "You are not authorized to update this match.", 403, back="match-detail"
                )

            # The same button twice, or a page left open while the other person acted: the match is
            # already where this asks it to be, so show it to them. It used to be a refusal.
            if match.status == new_status:
                return redirect("match-detail", slug=slug, pk=pk)

            # It ended while this page was open. A yes was still written down ("Your yes is in"), and
            # the other person was told to open the match and answer it.
            if not Match.VALID_TRANSITIONS.get(match.status):
                closed = "This match has already closed, so nothing was changed."
                return _reject(request, slug, pk, closed, 409, back="match-detail")

            # A coordinator who isn't one of the two can end it while they are still deciding (key 625). Once
            # both have said yes it is theirs, whatever the coordinator's page showed when it was opened.
            if match.status != "proposed" and not (is_requester or is_offerer):
                theirs = "They have both said yes, so only the two of them can end it now. Nothing was changed."
                return _reject(request, slug, pk, theirs, 409, back="match-detail")

            # Double-accept guard (Section 8.7): the need must still be open to accept.
            if new_status == "accepted" and need.status != "open":
                return _reject(request, slug, pk, "This need has already been matched.", 409, back="match-detail")

            # Offer over-commitment guard (Section 8.7 for the offer): an offer is
            # single-use — once accepted against one need it must not be accepted
            # against another. Checked under the offer's row lock so concurrent
            # accepts of two matches sharing one offer cannot both pass.
            if new_status == "accepted" and match.offer is not None and match.offer.status != "active":
                return _reject(request, slug, pk, "That offer has already been matched.", 409, back="match-detail")

            # Moderation containment on accept (mirrors the propose-time guard and
            # the read gate): a need/offer hidden AFTER this match was proposed
            # must not be acceptable by an ordinary member — otherwise the reveal
            # that the hide was meant to prevent still happens. Coordinators keep
            # oversight.
            if (
                new_status == "accepted"
                and (need.moderation_hidden or (match.offer is not None and match.offer.moderation_hidden))
                and not member.is_coordinator
            ):
                return _reject(request, slug, pk, "This post is no longer available.", 409, back="match-detail")

            # Block on accept: a block created after the proposal must stop the
            # §8.2 contact reveal — the exact recall a block promises. Party-based
            # (requester ↔ offering member), no actor exemption, mirroring the
            # propose-time block guard. The propose-time check can't cover a block
            # made while the match already sits in 'proposed'.
            if new_status == "accepted":
                offering_member = match.offer.offerer if match.offer is not None else match.proposed_by
                if is_blocked_between(need.requester, offering_member):
                    # Whoever made it is told; the other person reads what they would if the post
                    # were gone. A coordinator who isn't in the match is told neither.
                    if not (is_requester or is_offerer):
                        refusal = "This match can't go ahead."
                    elif has_blocked(member, offering_member if is_requester else need.requester):
                        refusal = "You blocked this neighbor, so this match can't go ahead."
                    else:
                        refusal = "This post is no longer available."
                    return _reject(request, slug, pk, refusal, 409, back="match-detail")
                # The required tag (402), checked again: one revoked since the proposal stops it here.
                if not need.category.helper_allowed(offering_member):
                    return _reject(request, slug, pk, need.category.helper_refusal(), 403, back="match-detail")

            # Every person says yes (the founder's call, 2026-10-06). Only the two people in
            # the match can say it, never a coordinator for them (spec §4.1), and contact opens
            # (§8.2) only once both have: a first yes is recorded and the match stays proposed.
            # A helper who proposed their own offer, or volunteered, said yes by proposing.
            first_yes_only = False
            ended_for_them = new_status == "cancelled" and not (is_requester or is_offerer)
            if new_status == "accepted":
                if not (is_requester or is_offerer):
                    return _reject(
                        request, slug, pk, "Only the two people in a match can say yes to it.", 403, back="match-detail"
                    )
                said_before = match.asker_said_yes if is_requester else match.helper_said_yes
                if not match.record_yes(member):
                    if said_before:  # a second tap: the other person has been told already
                        return redirect("match-detail", slug=slug, pk=pk)
                    first_yes_only = True

            if not first_yes_only:
                # Persist an optional note alongside the status change (saved by
                # transition_to()'s final save()). Blank input leaves notes intact.
                if notes:
                    match.notes = notes

                # Capture pre-transition status so we only audit a real cascade change.
                old_need_status = need.status
                old_offer_status = match.offer.status if match.offer else None
                try:
                    match.transition_to(new_status)
                except ValidationError as e:
                    return _reject(request, slug, pk, str(e.message), 409, back="match-detail")

                # Federation (Stage C2): queue the peer event INSIDE the
                # transaction so it commits (or rolls back) with the transition —
                # no-op for local matches or when the flag is off.
                from apps.federation.outbox import queue_match_event

                queue_match_event(match, new_status)
                if ended_for_them:
                    # For "Who did what". The community is written down, because the match goes with its ask.
                    emit("match.ended", match, user=member.user, request=request, details={"community": slug})

                closed_proposals = _expire_competing_proposals(match) if new_status == "fulfilled" else []

        # A first yes: recorded and committed above; the match stays proposed and nothing is
        # revealed. Tell the other person it is their turn, after the commit like every notice.
        if first_yes_only:
            other = match.helper_member if is_requester else need.requester
            AuditLog.log(
                member.user,
                "update",
                "match",
                match.id,
                details={"yes": "asker" if is_requester else "helper"},
                request=request,
            )
            NotificationAdapter.send(
                other.user,
                "match_proposed",
                f"{member.display_name} said yes to a match on '{need.title}'",
                "Contact opens once you say yes too. Open the match to say yes or no.",
                link=f"/c/{slug}/matches/{match.id}/",
                letter="waiting_for_your_yes",
            )
            messages.success(request, f"Your yes is in. Contact opens once {other.display_name} says yes too.")
            return redirect("match-detail", slug=slug, pk=pk)

        # Audit log. Record THAT a note was provided, never the note: the audit
        # table is append-only (UPDATE/DELETE revoked), so free text here could
        # never be corrected or crypto-shredded — the note itself lives on
        # Match.notes, which a shred can reach. Mirrors the casework
        # emergency-open discipline ({"justification_provided": True}).
        details = {"status": new_status}
        if notes:
            details["notes_provided"] = True
        AuditLog.log(member.user, "update", "match", match.id, details=details, request=request)
        if notes and flag_listed_words(match, "match", notes, author=member, request=request):
            messages.info(request, review_note("Your note"))

        # Dotted state-change audit (§8.3) for the need/offer that transition_to()
        # cascaded — only when it actually changed them, so no-op saves don't log.
        if need.status != old_need_status:
            emit("need.updated", need, user=member.user, request=request, details={"status": need.status})
        if match.offer is not None and match.offer.status != old_offer_status:
            emit(
                "offer.updated",
                match.offer,
                user=member.user,
                request=request,
                details={"status": match.offer.status},
            )

        # Notifications — inform the counterpart participant(s); never the actor.
        if new_status == "accepted":
            # A participant handed only a name is told a coordinator can pass a message along,
            # so those coordinators hear about it here; nothing else ever told them (2026-10-29).
            only_a_name = match.participants_seeing_only_a_name()
            recipients = []
            if not is_requester:
                recipients.append(need.requester)
            if match.offer and not is_offerer:
                recipients.append(match.offer.offerer)
            elif match.offer is None and match.proposed_by_id != member.id:
                recipients.append(match.proposed_by)
            # It said a coordinator "will help you get in touch", and there may be none, or none who was told.
            others_here = match.coordinators_besides_the_two()
            a_coordinator_can = "A coordinator can pass a message along. " if others_here.exists() else ""
            for other in recipients:
                body = (
                    f"You'll see only their name for now. {a_coordinator_can}Open the match to see where things stand."
                    if other in only_a_name
                    else "Contact info has been shared — open the match page to see it."
                )
                NotificationAdapter.send(
                    other.user,
                    "match_accepted",
                    f"Match accepted on '{match.need.title}'!",
                    body,
                    link=f"/c/{slug}/matches/{match.id}/",
                    letter="both_said_yes",
                )
            if only_a_name:
                # Not the two of them, not whoever just acted, and nobody who shares a block with
                # either: a block must not end with that person carrying the messages.
                leave_out = {member.pk}
                for participant in (need.requester, match.helper_member):
                    if participant is not None:
                        leave_out |= {participant.pk} | blocked_member_ids(participant)
                for coordinator in others_here.exclude(pk__in=leave_out).select_related("user"):
                    NotificationAdapter.send(
                        coordinator.user,
                        "match_accepted",
                        "Two neighbors need you to connect them",
                        # True for both reasons a reveal is a bare name: nothing to share, or a
                        # helper not yet vouched for in person (vouch-before-volunteer-reveal.md).
                        f"A match on '{need.title}' was accepted, but contact details were not shared on "
                        "one side. Open the match to pass a message along.",
                        link=f"/c/{slug}/matches/{match.id}/",
                        letter="connect_them",
                    )
        else:
            # Every other ending reaches the other person too, never the one who acted (2026-10
            # bug hunt: only an accept was ever announced, so a declined proposal or a cancelled
            # match left the other person waiting on nothing).
            endings = {
                "unfulfilled": (
                    "match_cancelled",
                    "Match on '{}' was marked not done",
                    "The ask is back on the board.",
                ),
                "fulfilled": (
                    "match_fulfilled",
                    "Match on '{}' was marked done",
                    "Thank you for helping each other.",
                ),
            }
            for other in {need.requester, match.helper_member} - {member}:
                if new_status == "cancelled":
                    tell_it_ended(match, other, ENDED_BY_A_COORDINATOR if ended_for_them else WONT_GO_AHEAD)
                    continue
                kind, title, body = endings[new_status]
                NotificationAdapter.send(
                    other.user,
                    kind,
                    title.format(need.title),
                    body,
                    link=f"/c/{slug}/matches/{match.id}/",
                    letter="done" if new_status == "fulfilled" else "not_done",
                )
            for closed in closed_proposals:
                NotificationAdapter.send(
                    closed.proposed_by.user,
                    "match_cancelled",
                    f"Your proposal on '{closed.need.title}' has closed",
                    "Someone else helped with this one. Thank you for offering.",
                    link=f"/c/{slug}/matches/{closed.id}/",
                    letter="someone_else_helped",
                )
            if new_status == "fulfilled":
                messages.success(request, "Match marked as fulfilled! Thank you.")
            elif new_status == "cancelled":
                messages.info(request, "You ended this match." if ended_for_them else "Match cancelled.")

        return redirect("match-detail", slug=slug, pk=pk)


def _expire_competing_proposals(match):
    """When a match is fulfilled, the other open proposals on its need, and on its offer, can never
    happen: close them so their proposers are not left waiting (2026-10 bug hunt). Only at
    fulfilled, not accepted, so a cancelled match still has its backups. Runs under the need lock
    and takes each sibling's lock in pk order, keeping the Need-then-Match order."""
    from django.db.models import Q

    from apps.federation.outbox import queue_match_event

    same = Q(need_id=match.need_id)
    if match.offer_id is not None:
        same |= Q(offer_id=match.offer_id)
    siblings = list(
        Match.objects.select_for_update(of=("self",))
        .select_related("need", "proposed_by__user")
        .filter(same, status="proposed")
        .exclude(pk=match.pk)
        .order_by("pk")
    )
    for sibling in siblings:
        sibling.transition_to("expired")
        emit("match.expired", sibling, details={"reason": "fulfilled_elsewhere"})
        queue_match_event(sibling, "expired")
    return siblings


class MatchToldView(LoginRequiredMixin, View):
    """POST: a coordinator says they told a neighbor, in person, that an offer is waiting (option 586).

    For the list in waiting.py: a neighbor no email of ours reaches. It is not a yes, which only the two
    people can say (spec §4.1), and it sends nobody anything. It moves the row down, so that a second
    coordinator doesn't also go, and writes down who told them.
    """

    def post(self, request, slug, pk):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        if not member.is_coordinator:
            return _reject(request, slug, pk, "Only a coordinator can do that.", 403, back=None)
        # Another board's match, one this coordinator is part of, and one with somebody they share a
        # block with all answer the same way, so the address never says which.
        matches = matches_to_carry(member)
        match = get_object_or_404(matches.select_related("need", "offer__offerer", "proposed_by"), pk=pk)
        who = request.POST.get("who")
        if who not in TOLD_COLUMN:
            return HttpResponse(status=400)

        said_yes = match.asker_said_yes if who == ASKER else match.helper_said_yes
        if said_yes or not still_answerable(matches.filter(pk=pk)).exists():
            messages.info(request, "That one has already been answered or closed.")
        else:
            column = TOLD_COLUMN[who]
            with transaction.atomic():
                # One statement decides, so two coordinators tapping at once leave one time and one row.
                first = Match.objects.filter(pk=pk, **{f"{column}__isnull": True}).update(**{column: timezone.now()})
                if first:
                    emit("match.told", match, user=request.user, request=request, details={"who": who})
        return redirect(f"{reverse('community-dashboard', args=[slug])}#waiting")


class MatchNotYetView(LoginRequiredMixin, View):
    """POST: one of the two says a match they agreed on a month ago isn't done yet (still_on.py, key 699)."""

    def post(self, request, slug, pk):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        match = get_object_or_404(
            Match.objects.select_related("need__requester", "offer__offerer", "proposed_by"),
            pk=pk,
            need__community=community,
        )
        if match.counterpart_member_for(member) is None:
            return _reject(request, slug, pk, "Only the two people in a match can answer for it.", 403, back=None)
        if match.status != "accepted":
            closed = "This match has already closed, so nothing was changed."
            return _reject(request, slug, pk, closed, 409, back="match-detail")
        with transaction.atomic():
            if not_yet(match):
                emit("match.not_yet", match, user=member.user, request=request)
        messages.info(request, "Okay. We'll ask again in a month.")
        return redirect("match-detail", slug=slug, pk=pk)


class MatchShareView(LoginRequiredMixin, View):
    """POST: one of the two shares a phone number or an email with the other on this match, or stops (key 641).

    What it saves is a kind, never the number itself. The rules are in sharing.py, and are asked again here because
    the page may have been open for a while. A request nobody's page would send gets a bare 400.
    """

    def post(self, request, slug, pk):
        what = request.POST.get("share")
        if what != STOP and what not in WAYS:
            return HttpResponse(status=400)
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)

        first_time = False
        with transaction.atomic():
            # Only the match is locked (of=("self",)), as when it is answered: nothing else here changes.
            match = get_object_or_404(
                Match.objects.select_for_update(of=("self",)).select_related(
                    "need__category", "need__requester", "offer__offerer", "proposed_by"
                ),
                pk=pk,
                need__community=community,
            )
            other = match.counterpart_member_for(member)
            if other is None:
                return _reject(request, slug, pk, "Only the two people in a match can share on it.", 403, back=None)
            if what == STOP:  # always theirs to do, even from a page left open after the match ended
                if stop_sharing(match, member):
                    emit("match.share_stopped", match, user=member.user, request=request)
            elif can_share(match, member, what):
                first_time = share(match, member, what)
                emit("match.shared", match, user=member.user, request=request, details={"way": what})
            elif not already_shares(match, member, what):
                words = "That can't be shared on this match now, so nothing was saved."
                return _reject(request, slug, pk, words, 409, back="match-detail")

        if what == STOP:
            messages.info(request, "You're not sharing it on this match any more.")
            return redirect("match-detail", slug=slug, pk=pk)

        # The other person hears of it once, however often it is changed, and the notice never holds the number: an
        # email can't be taken back. Whoever is blocked is answered the same, and nothing is sent.
        if first_time and not is_blocked_between(member, other):
            NotificationAdapter.send(
                other.user,
                "match_accepted",
                f"{member.display_name} shared their {WAYS[what]} with you",
                f"Open your match on '{match.need.title}' to see it.",
                link=reverse("match-detail", args=[slug, match.pk]),
                letter="they_shared",
            )
        messages.success(request, "Saved for this match.")
        return redirect("match-detail", slug=slug, pk=pk)
