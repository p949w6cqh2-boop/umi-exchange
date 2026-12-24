from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, DetailView

from apps.accounts.verification import VerifiedRequiredMixin
from apps.audit.services import emit
from apps.common.twice import save_once
from apps.communities.contact_choices import contact_choices, shares_only_a_name
from apps.communities.models import Community, Member
from apps.moderation.services import flag_listed_words, is_blocked_between, keep_copies, review_note
from apps.needs.models import Need
from apps.tags.badges import verified_badges_for

from .forms import OfferForm
from .models import Offer


class OfferCreateView(LoginRequiredMixin, VerifiedRequiredMixin, CreateView):
    model = Offer
    form_class = OfferForm
    template_name = "offers/create.html"

    def get_form_kwargs(self):
        self.community = get_object_or_404(Community, slug=self.kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=self.request.user, community=self.community, is_active=True)
        kwargs = super().get_form_kwargs()
        kwargs["community"] = self.community
        kwargs["member"] = self.member
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self.community
        ctx["categories"] = self.community.categories.filter(is_active=True)
        ctx["contact_choices"] = contact_choices(ctx["form"], self.member)
        ctx["only_a_name"] = shares_only_a_name(self.member)
        return ctx

    def form_valid(self, form):
        self.object, is_new = save_once(form, self.member, self.member.offers.filter(status="active"), "radius")
        if is_new:
            emit(
                "offer.created",
                self.object,
                user=self.request.user,
                request=self.request,
                details={"status": self.object.status},
            )
        if flag_listed_words(
            self.object, "offer", self.object.title, self.object.description, author=self.member, request=self.request
        ):
            messages.info(self.request, "Your offer is on the board. " + review_note("It"))
        else:
            messages.success(self.request, "Your offer has been posted!")
        return redirect("community-feed", slug=self.community.slug)


class OfferDetailView(LoginRequiredMixin, DetailView):
    model = Offer
    template_name = "offers/detail.html"
    context_object_name = "offer"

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
        # Coordinators keep oversight through a block (the founder's call, 2026-10-13, L1).
        if not viewer.is_coordinator and is_blocked_between(viewer, obj.offerer):
            raise Http404("This post is no longer available.")
        # Taken down by its owner and kept for its matches, as a closed ask is (NeedDetailView).
        if obj.status == "withdrawn" and not (viewer.is_coordinator or viewer == obj.offerer):
            if not obj.matches.filter(need__requester=viewer, accepted_at__isnull=False).exists():
                raise Http404("This post is no longer available.")
        return obj

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        offer = self.object
        ctx["community"] = offer.community
        member = Member.objects.filter(user=self.request.user, community=offer.community, is_active=True).first()
        ctx["member"] = member
        ctx["poster_badges"] = verified_badges_for([offer.offerer_id], member).get(offer.offerer_id, [])
        ctx["is_own_offer"] = member and offer.offerer == member
        # §8.2: contact locked for ordinary members; coordinators get audited oversight, except
        # the one who shares a block with the offerer (L1: they see the post, not the person). Their
        # page is the one of a neighbor who shares no phone or email: a block never tells of itself.
        contact_info = None
        if member and member.is_coordinator and offer.offerer != member and offer.offerer.is_active:
            if is_blocked_between(member, offer.offerer):
                contact_info = offer.offerer.contact_dict("in_app")  # a name and nothing else, so nothing to audit
            else:
                contact_info = offer.offerer.contact_dict(offer.contact_pref)
                emit(
                    "offer.contact_disclosed",
                    offer,
                    user=self.request.user,
                    request=self.request,
                    details={"viewer_role": member.role},
                )
        ctx["contact_info"] = contact_info
        ctx["show_contact"] = contact_info is not None
        # Federation (§2.3/§4.1): the owner's share panel.
        from apps.federation.sharing import share_panel

        ctx["share_panel"] = share_panel(offer, member)
        # Same two filters the feed and the hub apply. Without them this panel
        # re-listed coordinator-hidden asks (with a working Propose Match button)
        # and asks from neighbors the viewer has blocked.
        # Since #210 (his keys "86a" and "86c", 2026-11-29): related categories too
        # (apps/communities/related.py), and the most urgent ask first; at equal urgency the
        # same category comes first, then the same area, a bordering one, the rest ("90a"/"90b",
        # apps/communities/areas.py), then the nearest by ZIP code ("91", apps/communities/nearby.py),
        # then the newest; an ask beyond this offer's radius is left out. A pool of 50 is ranked in Python.
        from django.db.models import Case, IntegerField, Value, When

        from apps.communities.areas import area_rank, bordering_map
        from apps.communities.nearby import beyond_radius, distance_rank
        from apps.communities.related import related_category_ids
        from apps.moderation.services import left_out_for

        related_ids = related_category_ids(offer.category)
        ctx["has_related_categories"] = bool(related_ids)
        most_urgent_first = Case(
            When(urgency="critical", then=Value(0)),
            When(urgency="high", then=Value(1)),
            When(urgency="medium", then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
        same_first = Case(
            When(category_id=offer.category_id, then=Value(0)), default=Value(1), output_field=IntegerField()
        )
        pool = list(
            Need.objects.filter(
                community=offer.community,
                category_id__in=[offer.category_id, *related_ids],
                status="open",
                moderation_hidden=False,
            )
            .exclude(requester=member)
            .exclude(requester_id__in=left_out_for(member))
            .select_related("requester__user", "category")
            .order_by(most_urgent_first, same_first, "-created_at")[:50]
        )
        urgency_rank = {"critical": 0, "high": 1, "medium": 2}
        borders = bordering_map(offer.community)
        helper_zip = offer.offerer.user.postal_code
        pool = [n for n in pool if not beyond_radius(offer.radius, helper_zip, n.requester.user.postal_code)]
        pool.sort(
            key=lambda n: (
                urgency_rank.get(n.urgency, 3),
                n.category_id != offer.category_id,
                area_rank(offer.neighborhood, n.neighborhood, borders),
                distance_rank(helper_zip, n.requester.user.postal_code),
            )
        )
        ctx["matching_needs"] = pool[:5]
        return ctx


class OfferDeleteView(LoginRequiredMixin, DeleteView):
    model = Offer

    def get(self, request, *args, **kwargs):
        # Deleting is a POST from the post's own page; there is no confirmation page. A GET (a
        # sign-in that returns here with next=) was a 500 on the missing template (2026-10 bug
        # hunt, L5): go back to the post instead.
        return redirect("offer-detail", slug=kwargs["slug"], pk=kwargs["pk"])

    def form_valid(self, form):
        # Checked and deleted with the offer's own row held, as an ask is (NeedDeleteView).
        with transaction.atomic():
            held = Offer.objects.select_for_update().filter(pk=self.object.pk).first()
            if held is None:  # a second tap, and the first one took it down
                return redirect(self.get_success_url())
            self.object = held
            return self._take_down(form)

    def _take_down(self, form):
        # Block deletion while a Match is live (proposed/accepted): deleting the
        # offer nulls the Match's offer (SET_NULL) and strands the counterpart
        # Need in "matched" forever. Cancel the match first.
        if self.object.matches.filter(status__in=("proposed", "accepted")).exists():
            return HttpResponse(
                "This offer has an active match. Cancel the match before deleting it.",
                status=409,
                content_type="text/plain",
            )
        if self.object.matches.exists():
            # Its matches are history: deleting nulled their offer (SET_NULL), and a brokered match
            # then named the coordinator as the helper (2026-10 bug hunt, L33). Keep it and take it
            # off the board, as a need with history is closed.
            Offer.objects.filter(pk=self.object.pk).update(status="withdrawn", updated_at=timezone.now())
            emit(
                "offer.updated",
                self.object,
                user=self.request.user,
                request=self.request,
                details={"status": "withdrawn", "kept": True},
            )
            messages.info(self.request, "This offer was withdrawn and taken off the board.")
            return redirect(self.get_success_url())
        emit(
            "offer.deleted",
            self.object,
            user=self.request.user,
            request=self.request,
            details={"status": self.object.status},
        )
        keep_copies("offer", self.object)  # for a report still waiting on it (key 599)
        return super().form_valid(form)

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
        if obj.offerer != member and member.role not in ["admin", "coordinator"]:
            raise PermissionDenied("You do not have permission to delete this offer.")
        return obj
