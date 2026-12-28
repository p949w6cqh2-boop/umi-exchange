"""Flag creation (any member) + the coordinators' moderation queue.

Mirrors the tags verification queue's community gating; every action is
audited (§8.3) with PII-free details. Hiding is reversible: a boolean the
coordinator can flip back, never a delete (keyring: archive over delete).
"""

from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import ListView

from apps.accounts.ratelimit import rate_limit
from apps.audit.services import emit
from apps.common.ids import uuid_or_404 as _uuid_or_404
from apps.common.way_back import way_back
from apps.communities.models import Community, Member
from apps.communities.names import tell_apart
from apps.holds.services import report_is_held
from apps.matches.models import Match
from apps.needs.models import Need
from apps.notifications.adapter import NotificationAdapter
from apps.offers.models import Offer
from apps.pages.models import CommunityPage

from .forms import FlagForm
from .models import Block, Flag
from .services import block_neighbor, person_behind, reinstate_member, remove_member, report_route

# What a member can report. A match is only flagged automatically, for a listed word in its notes.
TARGET_MODELS = {"need": Need, "offer": Offer, "member": Member, "page": CommunityPage}


def _were_matched(one, other):
    """Whether these two members have ever been the two people in a match."""

    def asked_and_helped(asker, helper):
        return Q(need__requester=asker) & (Q(offer__offerer=helper) | Q(offer__isnull=True, proposed_by=helper))

    return Match.objects.filter(asked_and_helped(one, other) | asked_and_helped(other, one)).exists()


def _targets(community, target_type):
    """Everything a report of this kind can be about, scoped HARD to this community (IDOR guard).

    A neighbor who has left can still be reported, by someone who was matched with them: otherwise a
    helper could get an asker's details, leave, and be out of reach. The queue finds them too, so a
    coordinator can stop them coming back with the code. Someone already removed, or whose account is
    gone, is not found: there is nothing left to do about them.
    """
    if target_type == "match":
        return Match.objects.select_related("need").filter(need__community=community)
    found = TARGET_MODELS[target_type].objects.filter(community=community)
    if target_type == "member":
        return found.filter(Q(is_active=True) | Q(removed_at__isnull=True, user__is_active=True))
    # The queue row names a page's author (conflict-of-interest line): fetch it with the page.
    return found.select_related("created_by") if target_type == "page" else found


def _resolve_target(community, target_type, target_id, *, reporter=None, lock=False):
    """The one flagged thing, or a 404.

    `lock` holds an ask's or an offer's row until the transaction ends, so its owner can't delete it in
    the middle. The post comes first and the report after it, everywhere: deleting takes them in that order.
    """
    found = _targets(community, target_type)
    if lock and target_type in ("need", "offer"):
        found = found.select_for_update()
    target = get_object_or_404(found, pk=_uuid_or_404(target_id))
    if target_type == "member" and not target.is_active and reporter and not _were_matched(reporter, target):
        raise Http404("This neighbor is no longer here.")
    return target


def _target_url(community, target_type, target):
    if target_type == "need":
        return f"/c/{community.slug}/needs/{target.pk}/"
    if target_type == "offer":
        return f"/c/{community.slug}/offers/{target.pk}/"
    if target_type == "page":
        return reverse("pages:view", kwargs={"slug": community.slug, "page_slug": target.slug})
    if target_type == "match":
        return reverse("match-detail", args=[community.slug, target.pk])
    return f"/c/{community.slug}/"


@method_decorator(rate_limit("flag", 10, 3600, by="user"), name="post")
class FlagCreateView(LoginRequiredMixin, View):
    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        target_type = request.POST.get("target_type", "")
        if target_type not in TARGET_MODELS:
            messages.error(request, "That can't be reported.")
            return redirect("community-feed", slug=community.slug)
        with transaction.atomic():
            target = _resolve_target(community, target_type, request.POST.get("target_id"), reporter=member, lock=True)
            back = redirect(_target_url(community, target_type, target))

            form = FlagForm(request.POST)
            if not form.is_valid():
                messages.error(request, "Pick a reason and try again.")
                return back

            about = person_behind(target_type, target)
            route = report_route(community, target_type, about=about, reporter=member)
            if not route.readers:
                # The page shows no form then. This one was sent from a page opened before.
                messages.error(request, f"Nothing was sent. {route.note} {route.outside}")
                return back

            try:
                # Inner atomic block: the duplicate-INSERT rollback stays contained
                # instead of poisoning the surrounding transaction.
                with transaction.atomic():
                    flag = Flag.objects.create(
                        community=community,
                        reporter=member,
                        target_type=target_type,
                        target_id=target.pk,
                        about=about,
                        reason=form.cleaned_data["reason"],
                        detail=form.cleaned_data["detail"],
                    )
            except IntegrityError:
                messages.info(request, "You've already reported this — a coordinator will review it.")
                return back

        emit("flag.created", flag, user=request.user, request=request, details={"target_type": target_type})
        for coordinator in route.readers:
            NotificationAdapter.send(
                coordinator.user,
                "flag_received",
                "A neighbor raised a concern",
                "Something on the board was flagged for review.",
                link=f"/c/{community.slug}/moderation/",
                letter="concern_raised",
            )
        messages.success(request, "Thank you — a coordinator will take a look.")
        return back


class ModerationQueueView(LoginRequiredMixin, ListView):
    template_name = "moderation/queue.html"
    context_object_name = "flags"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        if not member.is_coordinator:
            raise PermissionDenied("Only coordinators and admins can review reports.")
        self._community = community
        self._member = member
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Flag.objects.readable_by(self._member).filter(status="open").select_related("reporter", "about")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # One question for each kind of thing, however many reports there are.
        reported = defaultdict(set)
        for flag in ctx["flags"]:
            reported[flag.target_type].add(flag.target_id)
        found = {kind: _targets(self._community, kind).in_bulk(ids) for kind, ids in reported.items()}
        # A target that is gone (a member already removed, say) is None: the report can still be closed.
        rows = [{"flag": flag, "target": found[flag.target_type].get(flag.target_id)} for flag in ctx["flags"]]
        # Which one it is, when somebody else here goes by the same name, reported or not.
        tell_apart(
            [who for row in rows for who in (row["flag"].about, row["target"]) if isinstance(who, Member)],
            among=self._community.members.filter(is_active=True),
        )
        recent = (
            Flag.objects.readable_by(self._member)
            .exclude(status="open")
            .select_related("reporter", "resolved_by")
            .order_by("-resolved_at")[:10]
        )
        removed_members = tell_apart(
            Member.objects.filter(community=self._community, removed_at__isnull=False)
            .select_related("removed_by")
            .order_by("-removed_at")
        )
        ctx.update(
            {
                "community": self._community,
                "member": self._member,
                "rows": rows,
                "recent": recent,
                "removed_members": removed_members,
            }
        )
        return ctx


class FlagResolveView(LoginRequiredMixin, View):
    """POST action — hide: content down + resolve; keep: resolve, content
    stays; dismiss: closed, no action. Once the post is gone, close: resolve;
    remove: whoever posted it is removed too. All audited; the reporter is told
    it was reviewed, never the outcome details. Closing it, whichever way, lets
    go of what a deleted post said."""

    ACTIONS = ("hide", "keep", "dismiss", "close", "remove")

    def post(self, request, slug, pk):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        if not member.is_coordinator:
            raise PermissionDenied("Only coordinators and admins can act on reports.")
        action = request.POST.get("action", "")
        queue = redirect("moderation:queue", slug=community.slug)
        if action not in self.ACTIONS:
            messages.error(request, "Unknown action.")
            return queue

        open_reports = Flag.objects.readable_by(member).filter(status="open")
        with transaction.atomic():
            flag = get_object_or_404(open_reports, pk=pk)
            if action == "hide" and flag.target_type == "match":
                # A match is between two people and has nothing to take off the board.
                messages.error(request, "A match can't be hidden. Open it and talk with the two people in it.")
                return queue
            if action == "hide":
                try:
                    target = _resolve_target(community, flag.target_type, flag.target_id, lock=True)
                except Http404:
                    if flag.target_type not in ("need", "offer"):
                        raise
                    messages.error(request, "That post is already down. The report about it is still open.")
                    return queue
            # Locked now, after the post, and read again: another coordinator may have closed it.
            flag = get_object_or_404(open_reports.select_for_update(of=("self",)), pk=pk)
            if action == "hide":
                if flag.target_type == "member":
                    # One who is serving. Someone who left keeps the role on the row and not the seat.
                    if target.is_active and target.is_coordinator:
                        raise PermissionDenied("Coordinators can't be hidden from the queue — handle directly.")
                    # Durable, complete removal: deactivate, stamp who/when, take
                    # their content off the board, cancel in-flight matches, and
                    # refuse a silent rejoin. Audits "member.removed" itself.
                    remove_member(target, by=member, request=request)
                else:
                    target.moderation_hidden = True
                    fields = ["moderation_hidden"]
                    if getattr(target, "hidden_on_leave_at", None) is not None:
                        # Hidden when its author left: now a coordinator's hide, which the
                        # author's choice on coming back must never undo.
                        target.hidden_on_leave_at = None
                        fields.append("hidden_on_leave_at")
                    target.save(update_fields=fields)
                    emit(
                        "content.hidden",
                        target,
                        user=request.user,
                        request=request,
                        details={"target_type": flag.target_type},
                    )
            elif action == "remove":
                # While the post is up, the report about the person is what removes them.
                if not flag.kept or flag.about is None or flag.about.removed_at:
                    messages.error(request, "Nobody was removed. Please look at that report again.")
                    return queue
                if flag.about.is_active and flag.about.is_coordinator:
                    raise PermissionDenied("Coordinators can't be removed from the queue.")
                remove_member(flag.about, by=member, request=request)
            flag.status = "dismissed" if action == "dismiss" else "resolved"
            flag.resolution = action
            flag.resolved_by = member
            flag.resolved_at = timezone.now()
            if not report_is_held(flag):  # else the daily sweep lets go of it (forget_closed_copies)
                flag.kept = None
            flag.save(update_fields=["status", "resolution", "resolved_by", "resolved_at", "kept"])

        emit(f"flag.{flag.status}", flag, user=request.user, request=request, details={"action": action})
        if flag.reporter is not None:  # an automatic flag has nobody to tell
            NotificationAdapter.send(
                flag.reporter.user,
                "flag_reviewed",
                "Your report was reviewed",
                "A coordinator looked into the concern you raised. Thank you for speaking up.",
                link="",
                letter="report_reviewed",
            )
        messages.success(request, "Handled — thank you.")
        return queue


def _safe_redirect(request, community):
    """Back to where they were if it's a safe local URL, else the feed."""
    return way_back(request, request.POST.get("next")) or redirect("community-feed", slug=community.slug)


@method_decorator(rate_limit("block", 20, 3600, by="user"), name="post")
class BlockCreateView(LoginRequiredMixin, View):
    """A neighbor blocks another: preventative and quiet. No future matches
    between them, hidden from each other's board. The blocked person is not
    told. An offer still waiting between them ends the way a Decline ends it.
    A past match is not recalled, and what was already seen cannot be: its page
    stops showing the two of them each other's details."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        target = get_object_or_404(Member, pk=_uuid_or_404(request.POST.get("blocked_id")), community=community)
        if target.id == member.id:
            messages.error(request, "You can't block yourself.")
            return _safe_redirect(request, community)
        ended = block_neighbor(member, target, reason=(request.POST.get("reason", "") or "")[:500], request=request)
        what_ended = f"The offer{'' if len(ended) == 1 else 's'} waiting between you " if ended else ""
        what_ended += ("has ended. " if len(ended) == 1 else "have ended. ") if ended else ""
        messages.success(
            request,
            "Done. You won't be matched with this neighbor again, and you won't see each "
            f"other on the board. {what_ended}They aren't told about the block.",
        )
        return _safe_redirect(request, community)


class BlockDeleteView(LoginRequiredMixin, View):
    """Undo a block."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        target = get_object_or_404(Member, pk=_uuid_or_404(request.POST.get("blocked_id")), community=community)
        deleted, _ = Block.objects.filter(community=community, blocker=member, blocked=target).delete()
        if deleted:
            emit("member.unblocked", target, user=request.user, request=request, details={})
            messages.success(request, "Unblocked. You can be matched and see each other again.")
        return _safe_redirect(request, community)


class BlockListView(LoginRequiredMixin, ListView):
    """A member's own 'neighbors you've blocked' list, with unblock controls."""

    template_name = "moderation/blocks.html"
    context_object_name = "blocks"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self._community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self._member = get_object_or_404(Member, user=request.user, community=self._community, is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Block.objects.filter(blocker=self._member).select_related("blocked")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self._community
        ctx["member"] = self._member
        return ctx


class ReinstateMemberView(LoginRequiredMixin, View):
    """Coordinator action: undo a removal, bringing the member and their content
    back on the board. The reverse of the queue's hide-a-member action."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        if not member.is_coordinator:
            raise PermissionDenied("Only coordinators and admins can reinstate a member.")
        target = get_object_or_404(
            Member,
            pk=_uuid_or_404(request.POST.get("member_id")),
            community=community,
            removed_at__isnull=False,
        )
        reinstate_member(target, by=member, request=request)
        if target.is_active:
            messages.success(request, "Reinstated — they're back on the board.")
        else:
            messages.success(request, f"{target.display_name} had left. The code works for them again if they want it.")
        return redirect("moderation:queue", slug=community.slug)
