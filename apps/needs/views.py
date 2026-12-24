"""Need views: create and detail."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, resolve_url
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, DetailView
from django_htmx.http import HttpResponseClientRedirect

from apps.accounts.verification import VerifiedRequiredMixin
from apps.audit.services import emit
from apps.common.twice import save_once
from apps.communities.contact_choices import contact_choices, shares_only_a_name
from apps.communities.models import Community, Member
from apps.matches.models import Match
from apps.moderation.services import flag_listed_words, has_blocked, is_blocked_between, keep_copies, review_note
from apps.offers.models import Offer
from apps.tags.badges import verified_badges_for

from .forms import NeedForm
from .models import Need


class NeedCreateView(LoginRequiredMixin, VerifiedRequiredMixin, CreateView):
    model = Need
    form_class = NeedForm
    template_name = "needs/create.html"

    def get_community_and_member(self):
        self.community = get_object_or_404(Community, slug=self.kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=self.request.user, community=self.community, is_active=True)

    def get_form_kwargs(self):
        self.get_community_and_member()
        kwargs = super().get_form_kwargs()
        kwargs["community"] = self.community
        kwargs["member"] = self.member
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self.community
        ctx["member"] = self.member
        ctx["categories"] = self.community.categories.filter(is_active=True)
        ctx["contact_choices"] = contact_choices(ctx["form"], self.member)
        ctx["only_a_name"] = shares_only_a_name(self.member)
        return ctx

    def form_valid(self, form):
        self.object, is_new = save_once(form, self.member, self.member.needs.filter(status="open"))
        if is_new:
            emit(
                "need.created",
                self.object,
                user=self.request.user,
                request=self.request,
                details={"urgency": self.object.urgency},
            )
        if flag_listed_words(
            self.object, "need", self.object.title, self.object.description, author=self.member, request=self.request
        ):
            messages.info(self.request, "Your ask is on the board. " + review_note("It"))
        else:
            messages.success(self.request, "Your need has been posted!")
        user = self.request.user
        if not (user.deliverable_email and user.email_notifications):
            # Nobody can write to them when a neighbor offers. Their ask's own page says to come back
            # and look; the board does not, and it is where they stopped reading.
            there = resolve_url("need-detail", slug=self.community.slug, pk=self.object.pk)
        else:
            there = resolve_url("community-feed", slug=self.community.slug)
        # The form is sent in the background, and a browser follows an ordinary redirect inside that same
        # request, which the board answers with its cards alone. So the browser is told where to go.
        return HttpResponseClientRedirect(there) if self.request.htmx else redirect(there)


class NeedDetailView(LoginRequiredMixin, DetailView):
    model = Need
    template_name = "needs/detail.html"
    context_object_name = "need"

    def get_object(self, queryset=None):
        from django.http import Http404

        obj = super().get_object(queryset)
        if not obj.community.is_active:
            raise Http404("This community is closed.")  # switched off in admin (2026-10 bug hunt, L7)
        viewer = Member.objects.filter(user=self.request.user, community=obj.community, is_active=True).first()
        if viewer is None:
            raise Http404("You are not a member of this community.")
        if obj.moderation_hidden and not viewer.is_coordinator:
            raise Http404("This post is no longer available.")
        # Coordinators keep oversight through a block, as through a hidden post (the
        # founder's call, 2026-10-13, bug hunt L1). The pair is still never matched.
        if not viewer.is_coordinator and is_blocked_between(viewer, obj.requester):
            raise Http404("This post is no longer available.")
        # Taken down by its owner, and kept only because two neighbors were connected through it: it
        # opens for the people it connected and for coordinators, and for nobody else.
        if obj.status == "closed" and not (viewer.is_coordinator or viewer == obj.requester):
            connected = obj.matches.filter(accepted_at__isnull=False)
            if not connected.filter(Q(proposed_by=viewer) | Q(offer__offerer=viewer)).exists():
                raise Http404("This post is no longer available.")
        return obj

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        need = self.object
        community = need.community
        member = Member.objects.filter(user=self.request.user, community=community, is_active=True).first()
        ctx["community"] = community
        ctx["member"] = member
        ctx["poster_badges"] = verified_badges_for([need.requester_id], member).get(need.requester_id, [])
        ctx["is_own_need"] = member and need.requester == member
        if ctx["is_own_need"]:
            # What the page tells the asker about their own details, by what would really be shared:
            # "Email" on an ask whose owner never confirmed one shares nothing.
            shared = member.contact_dict(need.contact_pref)
            if not (shared.get("email") or shared.get("phone")):
                ctx["ask_shares"] = "nothing"
            else:
                ctx["ask_shares"] = "coordinators" if need.category.coordinators_only_contact else "details"
        # Only a coordinator reaches a blocked-with neighbor's page (L1, above). A block must not hand
        # its blocked person a way to reach the one who made it, nor tell them it exists: they get the
        # page of a neighbor who shares no phone or email, and MatchProposeView never matches the two.
        # Whoever made it reads that instead of the offer buttons. Another coordinator still has both.
        shares_block = bool(member) and need.requester != member and is_blocked_between(member, need.requester)
        ctx["blocked_by_me"] = shares_block and has_blocked(member, need.requester)
        # §8.2: contact stays locked for ordinary members (revealed only via an
        # accepted match). Coordinators get oversight access here — audited (§8.3).
        contact_info = None
        if member and member.is_coordinator and need.requester != member and need.requester.is_active:
            if shares_block:
                contact_info = need.requester.contact_dict("in_app")  # a name and nothing else, so nothing to audit
            else:
                contact_info = need.requester.contact_dict(need.contact_pref)
                emit(
                    "need.contact_disclosed",
                    need,
                    user=self.request.user,
                    request=self.request,
                    details={"viewer_role": member.role},
                )
        ctx["contact_info"] = contact_info
        ctx["show_contact"] = contact_info is not None
        # Federation (§2.3/§4.1): the owner's share-beyond-this-community
        # panel — None (hidden) unless flag on + owner + an active link.
        from apps.federation.sharing import share_panel

        ctx["share_panel"] = share_panel(need, member)
        # Suggested offers: same category, active. The own-need branch lists other
        # members' offers, so it carries the same two filters as the feed and the
        # hub — a coordinator-hidden offer, or one from a blocked neighbor, must
        # not be re-listed here. The else branch is self-scoped (offerer=member) so
        # it needs no block filter, but it does filter hidden: propose already 404s
        # on hidden content (apps/matches/views.py:58), so listing your own hidden
        # offer is a dead button, and its own detail page 404s you out anyway
        # (apps/offers/views.py:62). Keyed by Jasiah 2026-07-25.
        # Since #210 (his key "86a", 2026-11-29) both branches also reach RELATED categories
        # (apps/communities/related.py), same category first. Both filters above still apply.
        # Then the area (his keys "90a"/"90b"): same area, a bordering one, the rest
        # (apps/communities/areas.py), then the distance between ZIP codes ("91",
        # apps/communities/nearby.py), and an offer whose radius the ask lies beyond is left out.
        # A pool of 50 is ranked in Python; ties keep newest first.
        from django.db.models import Case, IntegerField, Value, When

        from apps.communities.areas import area_rank, bordering_map
        from apps.communities.nearby import beyond_radius, distance_rank
        from apps.communities.related import related_category_ids
        from apps.moderation.services import left_out_for

        related_ids = related_category_ids(need.category)
        ctx["has_related_categories"] = bool(related_ids)
        same_first = Case(
            When(category_id=need.category_id, then=Value(0)), default=Value(1), output_field=IntegerField()
        )
        borders = bordering_map(community)
        asker_zip = need.requester.user.postal_code

        def nearest(pool):
            pool = [o for o in pool if not beyond_radius(o.radius, asker_zip, o.offerer.user.postal_code)]
            pool.sort(
                key=lambda o: (
                    o.category_id != need.category_id,
                    area_rank(need.neighborhood, o.neighborhood, borders),
                    distance_rank(asker_zip, o.offerer.user.postal_code),
                )
            )
            return pool[:5]

        if ctx["is_own_need"]:
            offers = Offer.objects.filter(
                community=community,
                category_id__in=[need.category_id, *related_ids],
                status="active",
                moderation_hidden=False,
            )
            # 402: on a gated ask, suggest only neighbors who hold the tag, verified; asking anyone
            # else would end at a refusal.
            if need.category.required_tag_id:
                from apps.tags.models import MemberTag

                offers = offers.filter(
                    offerer_id__in=MemberTag.objects.filter(
                        tag_id=need.category.required_tag_id, status="verified"
                    ).values("member_id")
                )
            ctx["suggested_offers"] = nearest(
                offers.exclude(offerer=member)
                .exclude(offerer_id__in=left_out_for(member))
                .select_related("offerer__user", "category")
                .order_by(same_first, "-created_at")[:50]
            )
        elif ctx["blocked_by_me"]:
            ctx["suggested_offers"] = Offer.objects.none()
        else:
            ctx["suggested_offers"] = nearest(
                Offer.objects.filter(
                    community=community,
                    category_id__in=[need.category_id, *related_ids],
                    status="active",
                    moderation_hidden=False,
                    offerer=member,
                )
                .select_related("offerer__user", "category")
                .order_by(same_first, "-created_at")[:50]
            )
        # A category that requires a tag (402): a member who could not help is told why instead of
        # being shown buttons that would be refused.
        ctx["helper_refusal"] = ""
        if member and not ctx["is_own_need"] and not need.category.helper_allowed(member):
            ctx["helper_refusal"] = need.category.helper_refusal()
            ctx["suggested_offers"] = Offer.objects.none()
        # "Ask this neighbor" (key 156a): which suggested offers the asker has already asked.
        if ctx["is_own_need"]:
            from apps.matches.models import OfferAsk

            ctx["asked_offer_ids"] = set(OfferAsk.objects.filter(need=need).values_list("offer_id", flat=True))
        else:
            ctx["asked_offer_ids"] = set()
        # Active matches on this need
        matches = need.matches.select_related("offer", "proposed_by", "federated").order_by("-proposed_at")
        if member and need.requester != member and not member.is_coordinator:
            # On someone else's need, a neighbor this member blocked (or who blocked them) is not
            # listed, as on the board. The asker keeps every match on their own need: a block is
            # preventative, not a recall; coordinators keep oversight (2026-10 bug hunt).
            from apps.moderation.services import blocked_member_ids

            blocked = blocked_member_ids(member)
            matches = matches.exclude(proposed_by_id__in=blocked).exclude(offer__offerer_id__in=blocked)
        ctx["matches"] = matches
        # Someone with no offer that fits can still offer to help, and says how the asker may reach
        # them. Once they have, that way or with an offer of theirs, the page says so instead of
        # asking again. A coordinator who paired someone else has not offered their own help.
        ctx["my_help"] = next(
            (
                m
                for m in matches
                if member
                and m.proposed_by_id == member.pk
                and (m.offer_id is None or m.offer.offerer_id == member.pk)
                and m.status in ("proposed", "accepted")
            ),
            None,
        )
        labels = dict(Match.HELPER_CONTACT_CHOICES)
        ctx["contact_ways"] = [(way, labels[way]) for way in member.contact_ways()] if member else []
        return ctx


class NeedDeleteView(LoginRequiredMixin, DeleteView):
    model = Need

    def get(self, request, *args, **kwargs):
        # Deleting is a POST from the post's own page; there is no confirmation page. A GET (a
        # sign-in that returns here with next=) was a 500 on the missing template (2026-10 bug
        # hunt, L5): go back to the post instead.
        return redirect("need-detail", slug=kwargs["slug"], pk=kwargs["pk"])

    def form_valid(self, form):
        # Checked and deleted with the ask's own row held, the one every match write and every report
        # takes first. Without it, help offered in the same moment was deleted along with the ask.
        with transaction.atomic():
            held = Need.objects.select_for_update().filter(pk=self.object.pk).first()
            if held is None:  # a second tap, and the first one took it down
                return redirect(self.get_success_url())
            self.object = held
            return self._take_down(form)

    def _take_down(self, form):
        # Block deletion while a Match is live (proposed/accepted): the cascade
        # would destroy the Match and strand the counterpart Offer in "matched"
        # forever, with no reset path and no notification. Cancel the match first.
        if self.object.matches.filter(status__in=("proposed", "accepted")).exists():
            return HttpResponse(
                "This need has an active match. Cancel the match before deleting it.",
                status=409,
                content_type="text/plain",
            )
        # A need under an active legal hold is evidence: nothing deletes it (docs/specs/legal-hold.md).
        from apps.holds.services import need_is_held

        if need_is_held(self.object):
            return HttpResponse(
                "This need is under a legal hold and can't be deleted.",
                status=409,
                content_type="text/plain",
            )
        # Two neighbors were connected through this ask, and the match page is where either of them can
        # report or block the other. Deleting the ask took that page with it (2026-12-23), so it is
        # closed and kept, the way an offer with history is (OfferDeleteView).
        if self.object.matches.filter(accepted_at__isnull=False).exists():
            return self._close_and_keep(
                "Your ask is closed and off the board."
                if self.object.requester.user_id == self.request.user.id
                else "This ask is closed and off the board.",
                "It is kept, because two neighbors were connected through it.",
            )
        # The audit row and the delete go together or not at all: the audit table is append-only,
        # so a delete that then failed left a need.deleted row that could never be taken back.
        try:
            with transaction.atomic():
                # self.object is loaded in post() before deletion — emit while its pk still exists.
                emit(
                    "need.deleted",
                    self.object,
                    user=self.request.user,
                    request=self.request,
                    details={"status": self.object.status},
                )
                keep_copies("need", self.object)  # for a report still waiting on it (key 599)
                return super().form_valid(form)
        except ProtectedError:
            # A record must outlive the post (a released legal hold still points at it). Keep it
            # and take it off the board instead of failing with a 500 (2026-10 bug hunt).
            return self._close_and_keep("This need was closed and taken off the board.")

    def _close_and_keep(self, *words):
        Need.objects.filter(pk=self.object.pk).update(status="closed", updated_at=timezone.now())
        emit(
            "need.closed",
            self.object,
            user=self.request.user,
            request=self.request,
            details={"status": self.object.status, "kept": True},
        )
        messages.info(self.request, " ".join(words))
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse_lazy("community-feed", kwargs={"slug": self.object.community.slug})

    def get_object(self, queryset=None):
        from django.core.exceptions import PermissionDenied
        from django.http import Http404

        obj = super().get_object(queryset)
        if not obj.community.is_active:
            raise Http404("This community is closed.")  # switched off in admin (2026-10 bug hunt, L7)
        member = Member.objects.filter(user=self.request.user, community=obj.community, is_active=True).first()
        if not member:
            raise Http404("You are not a member of this community.")
        if obj.requester != member and member.role not in ["admin", "coordinator"]:
            raise PermissionDenied("You do not have permission to delete this need.")
        return obj
