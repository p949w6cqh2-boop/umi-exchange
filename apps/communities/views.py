"""Community views: landing, join, feed, settings, QR code."""

import io
import re
import uuid
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.validators import URLValidator
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, FormView, ListView, TemplateView
from django_ratelimit.decorators import ratelimit

from apps.accounts.credentials import issue as issue_credential
from apps.accounts.models import RecoveryCredential
from apps.accounts.ratelimit import rate_limit
from apps.accounts.verification import PENDING_JOIN_CODE_KEY, VerifiedRequiredMixin, keep_join_code
from apps.audit.services import emit
from apps.common.ids import parse_uuid, uuid_or_404
from apps.communities.identity import SCENE_LABELS, SCENE_SLUGS, SCENE_SURFACES, parse_identity_post
from apps.hub.selectors import home_community
from apps.moderation.services import (
    blocked_member_ids,
    coordinators_who_read,
    flag_listed_words,
    leave_community,
    review_note,
)
from apps.needs.models import Need
from apps.offers.models import Offer
from apps.tags.badges import verified_badges_for

from .forms import CommunityCreateForm, CommunitySettingsForm, JoinForm
from .models import Community, LastAdminError, Member, Resource, generate_join_code, lock_admin_seats
from .themes import THEME_DEFAULT, THEMES


class LandingView(TemplateView):
    template_name = "pages/landing.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["home"] = home_community(self.request)
        return ctx


# Join-code redemption is brute-forceable without a throttle (codes are 8-char
# CSPRNG, but the space only protects if attempts are bounded). Per-user, not
# per-IP: a parish onboarding event legitimately joins many members from one
# NAT, while account creation is already IP-throttled upstream.
@method_decorator(rate_limit("join", 10, 3600, by="user"), name="post")
class JoinCommunityView(LoginRequiredMixin, VerifiedRequiredMixin, FormView):
    template_name = "communities/join.html"
    form_class = JoinForm

    def dispatch(self, request, *args, **kwargs):
        # The parish flyer's QR opens this page with ?code=. A newcomer is sent on from here to
        # sign in, then to sign up, then to confirm their email, and every hop used to drop the
        # code. Keep a well-formed one in the session BEFORE the guards below send them away, so
        # the form can offer it when they come back (option 289, 2026-12-09).
        keep_join_code(request, request.GET.get("code", ""))
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"username": self.request.user.username}

    def get_initial(self):
        initial = super().get_initial()
        code_from_url = self.request.GET.get("code", "")
        if code_from_url:
            initial["join_code"] = code_from_url.upper()
        elif self.request.session.get(PENDING_JOIN_CODE_KEY):
            initial["join_code"] = self.request.session[PENDING_JOIN_CODE_KEY]
        return initial

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # Where "Not you? Sign out" leads. Signing out empties the session, so a kept code goes in the address.
        code = self.request.session.get(PENDING_JOIN_CODE_KEY)
        ctx["way_back"] = reverse("community-join") + (f"?code={code}" if code else "")
        return ctx

    def form_valid(self, form):
        code = form.cleaned_data["join_code"].upper().strip()
        try:
            community = Community.objects.get(join_code=code, is_active=True)
        except Community.DoesNotExist:
            form.add_error("join_code", "This code does not match any community. Please check and try again.")
            return self.form_invalid(form)
        # The code found its community: whatever happens next, it has done its job.
        self.request.session.pop(PENDING_JOIN_CODE_KEY, None)

        existing = Member.objects.filter(user=self.request.user, community=community).first()
        if existing is not None:
            role_before = existing.role
            # Reads the row again: a coordinator may have removed them since the line above.
            came_back = not existing.is_active and existing.come_back()
            if existing.removed_at is not None:
                # Removed by a coordinator. Removal is durable: a removed member
                # cannot silently walk back in by re-entering the still-valid
                # code. Reinstatement is a coordinator action, not a rejoin.
                messages.error(
                    self.request,
                    "You can't rejoin this community right now. Please reach out to a coordinator.",
                )
                return redirect("landing")
            if came_back:
                # Returning member: reactivated the archived row (Member is unique
                # per (user, community), so a stale is_active=False row can't be
                # replaced — and feed access requires is_active=True, so without
                # this the returning member is told "already a member" and then
                # 404s on the feed). The display name is kept; the role is not.
                # Coming back with the code is open to anyone who has it, so it
                # comes back as a member: a coordinator who left got the seat, and
                # casework on every standard case, back by re-entering the code
                # (2026-10 bug hunt, L3). An admin can make them a coordinator again.
                details = {"role": "member", "rejoined": True}
                if role_before != "member":
                    details["role_before"] = role_before
                emit("member.joined", existing, user=self.request.user, request=self.request, details=details)
                messages.success(self.request, f"Welcome back to {community.name}!")
            else:
                messages.info(self.request, "You are already a member of this community.")
            return redirect("community-feed", slug=community.slug)

        display_name = form.board_name()
        try:
            with transaction.atomic():
                member = Member.objects.create(
                    user=self.request.user, community=community, display_name=display_name, role="member"
                )
        except IntegrityError:
            # A double tap: the other request joined first (2026-10 bug hunt, L34).
            messages.info(self.request, "You are already a member of this community.")
            return redirect("community-feed", slug=community.slug)
        emit("member.joined", member, user=self.request.user, request=self.request, details={"role": member.role})
        messages.success(self.request, f"Welcome to {community.name}!")
        if flag_listed_words(member, "member", member.display_name, author=member, request=self.request):
            messages.info(self.request, review_note("Your display name"))
        return redirect("community-feed", slug=community.slug)


class LeaveCommunityView(LoginRequiredMixin, View):
    """POST: the requesting member leaves a community. Soft (is_active=False) so
    history/audit/FK references survive (keyring: archive > delete). Their open
    asks and offers come off the board, hidden and never deleted, and their matches
    still in progress are cancelled (leave_community). The last active admin cannot
    leave — they'd orphan the community."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug)
        member = get_object_or_404(Member, user=request.user, community=community, is_active=True)
        try:
            leave_community(member, request=request)
        except LastAdminError:
            messages.error(request, "Make someone else an admin before you leave this community.")
            return redirect("community-feed", slug=slug)
        messages.success(
            request,
            f"You have left {community.name}. Your open asks and offers are off the board. "
            "If you come back, you choose which ones return.",
        )
        return redirect("landing")


def _left_posts(member):
    """What leaving hid that is still theirs to put back: open asks and active offers."""
    needs = Need.objects.filter(requester=member, status="open", hidden_on_leave_at__isnull=False)
    offers = Offer.objects.filter(offerer=member, status="active", hidden_on_leave_at__isnull=False)
    return needs, offers


class LeftPostsView(LoginRequiredMixin, TemplateView):
    """Your posts from before you left (founder's decision 2026-10-12: "a toggle for them to
    unhide it when they join instead of it just re posting, so they can consent").

    Leaving hid them; rejoining reposts nothing. Here the member puts each one back on the
    board, or closes it (closed, never deleted). A post a coordinator hid is not offered: its
    hidden_on_leave_at was cleared when they hid it.
    """

    template_name = "communities/left_posts.html"
    LIVE = {"need": (Need, "requester", "open", "closed"), "offer": (Offer, "offerer", "active", "withdrawn")}

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=request.user, community=self.community, is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        needs, offers = _left_posts(self.member)
        ctx.update(
            {
                "community": self.community,
                "member": self.member,
                "needs": needs.select_related("category"),
                "offers": offers.select_related("category"),
            }
        )
        return ctx

    def post(self, request, slug):
        action, kind = request.POST.get("action"), request.POST.get("kind")
        if action not in ("restore", "close") or kind not in self.LIVE:
            return HttpResponse(status=400)
        try:
            pk = uuid.UUID(str(request.POST.get("id")))
        except ValueError:
            raise Http404("malformed id")
        model, owner, live, closed = self.LIVE[kind]
        with transaction.atomic():
            post = get_object_or_404(
                model.objects.select_for_update(),
                pk=pk,
                community=self.community,
                status=live,
                hidden_on_leave_at__isnull=False,
                **{owner: self.member},
            )
            post.hidden_on_leave_at = None
            fields = ["hidden_on_leave_at", "updated_at"]
            if action == "restore":
                post.moderation_hidden = False
                fields.append("moderation_hidden")
                now = dj_timezone.now()
                if kind == "need" and post.expires_at <= now:
                    # Its date passed while it was off the board: a fresh window, as a reopened ask gets.
                    post.expires_at = now + timedelta(days=self.community.auto_expire_days)
                    fields.append("expires_at")
            else:
                post.status = closed
                fields.append("status")
            post.save(update_fields=fields)
        if action == "restore":
            emit(f"{kind}.restored", post, user=request.user, request=request, details={"after_leaving": True})
            messages.success(request, f"'{post.title}' is back on the board.")
        else:
            emit(f"{kind}.updated", post, user=request.user, request=request, details={"status": closed})
            messages.success(request, f"'{post.title}' is closed. It stays in your history.")
        needs, offers = _left_posts(self.member)
        if needs.exists() or offers.exists():
            return redirect("left-posts", slug=slug)
        return redirect("community-feed", slug=slug)


class CommunityCreateView(LoginRequiredMixin, CreateView):
    model = Community
    form_class = CommunityCreateForm
    template_name = "communities/create.html"

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"username": self.request.user.username}

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        emit(
            "community.created",
            self.object,
            user=self.request.user,
            request=self.request,
            details={"visibility": self.object.visibility},
        )
        # Creator becomes admin
        creator = Member.objects.create(
            user=self.request.user,
            community=self.object,
            display_name=form.board_name(),
            role="admin",
        )
        emit("member.joined", creator, user=self.request.user, request=self.request, details={"role": creator.role})
        messages.success(self.request, f"Community '{self.object.name}' created!")
        return response

    def get_success_url(self):
        return reverse("community-welcome", kwargs={"slug": self.object.slug})


class CommunityWelcomeView(LoginRequiredMixin, TemplateView):
    """The setup wizard — shown right after creating a community, revisitable
    from settings. Four moves with data-derived checkmarks (no tracking):
    share the code, make it yours, add coordinators, put the first thing on
    the board. Admin-gated: this is the founder's page."""

    template_name = "communities/welcome.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=request.user, community=self.community, is_active=True)
        if not self.member.is_admin:
            raise PermissionDenied("Only this community's admin sees the setup guide.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        members = Member.objects.filter(community=self.community, is_active=True)
        ctx.update(
            {
                "community": self.community,
                "member": self.member,
                "themes": THEMES,
                "current_theme": (self.community.settings or {}).get("theme", THEME_DEFAULT),
                "steps": {
                    "shared": members.count() > 1,
                    "themed": "theme" in (self.community.settings or {}),
                    "coordinators": members.filter(role__in=("coordinator", "admin")).count() > 1,
                    "posted": Need.objects.filter(community=self.community).exists()
                    or Offer.objects.filter(community=self.community).exists(),
                },
            }
        )
        return ctx


class ResourceListView(LoginRequiredMixin, TemplateView):
    """Beyond the board — the community's curated help directory. Members
    read; coordinators add and archive (never delete) on the same page."""

    template_name = "communities/resources.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=request.user, community=self.community, is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        resources = Resource.objects.filter(community=self.community, is_active=True)
        grouped = {}
        for r in resources:
            grouped.setdefault(r.get_category_display(), []).append(r)
        ctx.update(
            {
                "community": self.community,
                "member": self.member,
                "grouped": grouped,
                "categories": Resource.CATEGORY_CHOICES,
            }
        )
        return ctx

    def post(self, request, *args, **kwargs):
        if not self.member.is_coordinator:
            raise PermissionDenied("Only coordinators curate the directory.")
        action = request.POST.get("action", "")
        if action == "add":
            title = (request.POST.get("title") or "").strip()[:120]
            url = (request.POST.get("url") or "").strip()
            category = request.POST.get("category", "other")
            blurb = (request.POST.get("blurb") or "").strip()[:280]
            validate = URLValidator(schemes=["http", "https"])
            try:
                validate(url)
            except ValidationError:
                messages.error(request, "That link doesn't look like a web address.")
                return redirect("community-resources", slug=self.community.slug)
            if not title:
                messages.error(request, "Give the link a name people will recognize.")
                return redirect("community-resources", slug=self.community.slug)
            if len(url) > Resource._meta.get_field("url").max_length:
                # The column holds 500; a longer link (SharePoint, Maps) was a Postgres 500 (L66).
                messages.error(request, "That link is too long to save. Try a shorter link to the same page.")
                return redirect("community-resources", slug=self.community.slug)
            resource = Resource.objects.create(
                community=self.community,
                title=title,
                url=url,
                category=category if category in dict(Resource.CATEGORY_CHOICES) else "other",
                blurb=blurb,
                added_by=self.member,
            )
            emit(
                "resource.added", resource, user=request.user, request=request, details={"category": resource.category}
            )
            messages.success(request, "Added to the directory.")
        elif action == "archive":
            resource = get_object_or_404(
                Resource, pk=uuid_or_404(request.POST.get("resource_id")), community=self.community, is_active=True
            )
            resource.is_active = False
            resource.save(update_fields=["is_active"])
            emit(
                "resource.archived",
                resource,
                user=request.user,
                request=request,
                details={"category": resource.category},
            )
            messages.success(request, "Archived — it can come back any time.")
        else:
            messages.error(request, "Unknown action.")
        return redirect("community-resources", slug=self.community.slug)


class FeedView(LoginRequiredMixin, ListView):
    """Community feed: merged needs + offers, filterable, with HTMX infinite scroll."""

    template_name = "communities/feed.html"
    context_object_name = "items"
    paginate_by = 20
    # Cap rows pulled per type so the feed can't load an entire community's
    # open needs+offers into memory just to sort and paginate. The DB applies
    # the LIMIT (newest-first); we merge the two capped sets. Matches the
    # bounded-list pattern used by the casework list view.
    feed_per_type_cap = 500

    def dispatch(self, request, *args, **kwargs):
        # §I: the ONE anonymous branch. A community that chose a front door
        # (≥1 pre-auth page, not private, active) sends logged-out visitors to
        # it; every other anonymous case falls through to LoginRequiredMixin's
        # redirect unchanged, so missing and private stay indistinguishable.
        if not request.user.is_authenticated:
            from apps.pages.models import CommunityPage

            community = Community.objects.filter(slug=kwargs["slug"], is_active=True).first()
            if community is not None and CommunityPage.objects.pre_auth_visible(community).exists():
                return redirect("pages:index", slug=community.slug)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        self.community = get_object_or_404(Community, slug=self.kwargs["slug"], is_active=True)
        self.member = get_object_or_404(Member, user=self.request.user, community=self.community, is_active=True)

        needs = Need.objects.filter(community=self.community, status="open", moderation_hidden=False).select_related(
            "category", "requester"
        )
        offers = Offer.objects.filter(
            community=self.community, status="active", moderation_hidden=False
        ).select_related("category", "offerer")

        # Block: hide the viewer and anyone they've blocked (either direction)
        # from each other's board. Preventative, symmetric. A coordinator keeps the
        # whole board, for oversight (the founder's call, 2026-10-13, bug hunt L1): a
        # member could otherwise take themselves out of one coordinator's view.
        blocked_ids = set() if self.member.is_coordinator else blocked_member_ids(self.member)
        if blocked_ids:
            needs = needs.exclude(requester_id__in=blocked_ids)
            offers = offers.exclude(offerer_id__in=blocked_ids)

        cat = self.request.GET.get("category")
        urg = self.request.GET.get("urgency")
        q = self.request.GET.get("q")
        if cat:
            # category_id is a UUID FK — a malformed value would raise ValueError
            # inside the ORM filter and 500 the feed. Ignore an unparseable param.
            try:
                cat = uuid.UUID(str(cat))
            except (ValueError, TypeError):
                cat = None
        if cat:
            needs = needs.filter(category_id=cat)
            offers = offers.filter(category_id=cat)
        if urg:
            needs = needs.filter(urgency=urg)
        if q:
            from apps.needs.search import apply_search

            needs = apply_search(needs, q)
            offers = apply_search(offers, q)
        from apps.needs.search import order_by_relevance

        # Type tabs (All / Asks / Offers): a lane the surfer can pick.
        kind = self.request.GET.get("type")
        # Tag items with their type for template rendering. Order + slice at
        # the DB layer (LIMIT) so memory stays bounded regardless of community size.
        cap = self.feed_per_type_cap
        need_list = [] if kind == "offer" else list(order_by_relevance(needs, q)[:cap])
        offer_list = [] if kind == "need" else list(order_by_relevance(offers, q)[:cap])
        for n in need_list:
            n.item_type = "need"
        for o in offer_list:
            o.item_type = "offer"

        if q:
            # Searching: each list arrives relevance-ranked (ts_rank); merge by
            # rank so the best answer tops the board, not merely the newest.
            combined = sorted(
                need_list + offer_list,
                key=lambda x: getattr(x, "_rank", 0.0),
                reverse=True,
            )
        else:
            combined = sorted(need_list + offer_list, key=lambda x: x.created_at, reverse=True)
        return combined

    def get_template_names(self):
        if self.request.htmx:
            return ["communities/_feed_results.html"]
        return ["communities/feed.html"]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self.community
        ctx["member"] = self.member
        ctx["categories"] = self.community.categories.filter(is_active=True)
        ctx["feed_type"] = self.request.GET.get("type", "")
        # Pulse strip: the week's collective numbers (hub selector, read-only).
        if not self.request.htmx:
            from apps.hub.selectors import week_stats

            ctx["week_stats"] = week_stats(self.community)
            # Back after leaving: their old posts wait off the board until they choose.
            needs, offers = _left_posts(self.member)
            ctx["left_posts_count"] = needs.count() + offers.count()
        self._attach_poster_badges(ctx.get("items", []))
        # Federation (Stage C3): surface the cross-community board only when
        # the flag is on AND this community holds a live link (no query when off).
        from django.conf import settings as dj_settings

        ctx["federation_links_active"] = False
        if getattr(dj_settings, "FEDERATION_ENABLED", False):
            from apps.federation.models import FederationLink

            ctx["federation_links_active"] = FederationLink.objects.filter(
                community=self.community, status="active"
            ).exists()
        return ctx

    def _attach_poster_badges(self, items):
        """Attach each item's poster's verified, viewer-visible tag badges for
        read-only display on feed cards — one batched query for the whole page."""

        def poster_id(it):
            return it.requester_id if it.item_type == "need" else it.offerer_id

        badges = verified_badges_for({poster_id(it) for it in items}, self.member)
        for it in items:
            it.poster_badges = badges.get(poster_id(it), [])


class CommunitySettingsView(LoginRequiredMixin, TemplateView):
    template_name = "communities/settings.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=self.kwargs["slug"], is_active=True)
        self.member = Member.objects.filter(
            user=request.user,
            community=self.community,
            is_active=True,
            role__in=["admin", "coordinator"],
        ).first()
        if not self.member:
            messages.error(request, "You need coordinator or admin access for settings.")
            return redirect("community-feed", slug=self.community.slug)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self.community
        ctx["members"] = self.community.members.filter(is_active=True).select_related("user")
        ctx["categories"] = self.community.categories.all()
        ctx["themes"] = THEMES
        ctx["is_admin"] = self.member.is_admin
        ctx["nobody_else_reads"] = not coordinators_who_read(self.community, about=self.member).exists()
        ctx["role_choices"] = Member.ROLE_CHOICES
        ctx["current_theme"] = (self.community.settings or {}).get("theme", THEME_DEFAULT)
        ctx["current_preset"] = THEMES.get(ctx["current_theme"], THEMES[THEME_DEFAULT])
        ctx["theme_custom"] = (self.community.settings or {}).get("theme_custom", {})
        s = self.community.settings or {}
        ctx["identity"] = {
            "patron": s.get("patron", ""),
            "welcome_lines": "\n".join(s.get("welcome_lines", [])),
            "signin_blurb": s.get("signin_blurb", ""),
            "scene_choices": s.get("scene_choices", {}),
        }
        ctx["scene_options"] = [
            {"slug": slug, "label": SCENE_LABELS[slug], "preview": static(f"img/scenes/{slug}.webp")}
            for slug in SCENE_SLUGS
        ]
        # The community's own areas (#210): the mode, the list, which of them border each other.
        from apps.communities.areas import AREA_MODES

        mode = self.community.neighborhood_mode
        ctx["areas"] = {
            "mode": mode if mode in AREA_MODES else "optional",
            "list": "\n".join(self.community.area_list),
            "borders": "\n".join(
                f"{p[0]}, {p[1]}" for p in s.get("area_borders") or [] if isinstance(p, (list, tuple)) and len(p) == 2
            ),
        }
        ctx["area_modes"] = [("optional", "Optional"), ("required", "Required"), ("hidden", "Not asked")]
        chosen = ctx["identity"]["scene_choices"]
        # The saved choice, previewed without JavaScript; the hub's default is the well, the
        # front page's is no picture at all (identity.scene_template's defaults).
        ctx["scene_preview"] = {
            "hub": static(f"img/scenes/{chosen.get('hub') or 'well'}.webp"),
            "landing": static(f"img/scenes/{chosen['landing']}.webp") if chosen.get("landing") else "",
        }
        if "form" not in ctx:
            ctx["form"] = CommunitySettingsForm(instance=self.community)
        return ctx

    def post(self, request, slug):
        action = request.POST.get("action")
        if action == "regenerate_join_code":
            new_code = generate_join_code()
            self.community.join_code = new_code
            self.community.save(update_fields=["join_code"])
            emit("community.code_reset", self.community, user=request.user, request=request)
            messages.success(request, f"Join code regenerated: {new_code}")
            return redirect("community-settings", slug=self.community.slug)

        if action == "set_theme":
            key = request.POST.get("theme", THEME_DEFAULT)
            # Optional custom overrides — only accept valid #RRGGBB hex, and only when the
            # "use my own colors" box is ticked. A color picker ALWAYS submits a value, so
            # without the box the untouched pickers sent the evergreen defaults with every
            # save and silently undid whichever preset was picked (first coordinator,
            # 2026-10-02: "the color customization doesn't work").
            custom = {}
            for var in ("primary", "accent") if request.POST.get("use_custom") else ():
                val = (request.POST.get(f"custom_{var}") or "").strip()
                if re.fullmatch(r"#[0-9A-Fa-f]{6}", val):
                    custom[var] = val
            # Same shared-blob rule as set_identity: mutate under the row lock.
            with transaction.atomic():
                community = Community.objects.select_for_update().get(pk=self.community.pk)
                settings = dict(community.settings or {})
                settings["theme"] = key if key in THEMES else THEME_DEFAULT
                if custom:
                    settings["theme_custom"] = custom
                else:
                    settings.pop("theme_custom", None)
                community.settings = settings
                community.save(update_fields=["settings"])
            self.community.settings = settings
            emit(
                "community.theme_set",
                self.community,
                user=request.user,
                request=request,
                details={"theme": settings["theme"]},
            )
            messages.success(request, "Theme updated.")
            nxt = request.POST.get("next", "")
            # url_has_allowed_host_and_scheme rejects the bypasses the manual
            # startswith check missed (e.g. "/\evil.com" and "/%2f%2fevil.com",
            # which browsers normalize to a protocol-relative //evil.com).
            if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
                return redirect(nxt)
            return redirect("community-settings", slug=self.community.slug)

        if action == "set_identity":
            updates, errors = parse_identity_post(request.POST)
            if errors:
                # Keep the admin's words on the page — re-render the form with
                # exactly what they typed instead of redirecting it away.
                messages.error(request, " ".join(errors))
                ctx = self.get_context_data()
                stored = ctx["identity"]
                ctx["identity"] = {
                    "patron": request.POST.get("patron", stored["patron"]),
                    "welcome_lines": request.POST.get("welcome_lines", stored["welcome_lines"]),
                    "signin_blurb": request.POST.get("signin_blurb", stored["signin_blurb"]),
                    "scene_choices": {
                        surface: request.POST.get(f"scene_{surface}", stored["scene_choices"].get(surface, ""))
                        for surface in SCENE_SURFACES
                    },
                }
                return self.render_to_response(ctx)
            scene_updates = updates.pop("scene_choices", None)
            changed = []
            # settings is a shared JSON blob with two writers (theme + identity):
            # read-modify-write under a row lock or concurrent saves clobber
            # each other's keys (CLAUDE.md: contended writes use select_for_update).
            with transaction.atomic():
                community = Community.objects.select_for_update().get(pk=self.community.pk)
                settings = dict(community.settings or {})
                for key, value in updates.items():
                    if value:
                        if settings.get(key) != value:
                            settings[key] = value
                            changed.append(key)
                    elif key in settings:
                        # Blank clears the key — zero customization is today's warm default.
                        settings.pop(key)
                        changed.append(key)
                if scene_updates is not None:
                    scenes = dict(settings.get("scene_choices") or {})
                    for surface, slug in scene_updates.items():
                        if slug in SCENE_SLUGS:
                            if scenes.get(surface) != slug:
                                scenes[surface] = slug
                                changed.append("scene_choices")
                        elif slug == "" and surface in scenes:
                            scenes.pop(surface)
                            changed.append("scene_choices")
                        # Unknown slug: silent no-op (resolve_theme posture).
                    if scenes:
                        settings["scene_choices"] = scenes
                    else:
                        settings.pop("scene_choices", None)
                community.settings = settings
                community.save(update_fields=["settings"])
            self.community.settings = settings
            emit(
                "community.identity_set",
                self.community,
                user=request.user,
                request=request,
                # PII-free: the key names only, never the parish's words.
                details={"keys": sorted(set(changed))},
            )
            messages.success(request, "Identity saved. The hub wears it now.")
            return redirect("community-settings", slug=self.community.slug)

        if action == "set_areas":
            # The founder's keys "90a", "90b" and "88" (#210): the rules live in apps/communities/areas.py.
            from apps.communities.areas import AREA_MODES, parse_areas, parse_borders

            mode = request.POST.get("area_mode", "optional")
            names, errors = parse_areas(request.POST.get("areas", ""))
            pairs, border_errors = parse_borders(request.POST.get("area_borders", ""), names)
            errors += border_errors
            if mode not in AREA_MODES:
                errors.insert(0, "Choose whether the area is optional, required or not asked.")
            if errors:
                # Keep the coordinator's words on the page, as the identity form does.
                messages.error(request, " ".join(errors))
                ctx = self.get_context_data()
                ctx["areas"] = {
                    "mode": mode if mode in AREA_MODES else ctx["areas"]["mode"],
                    "list": request.POST.get("areas", ""),
                    "borders": request.POST.get("area_borders", ""),
                }
                return self.render_to_response(ctx)
            # settings is a shared JSON blob with several writers: read-modify-write under a row lock.
            with transaction.atomic():
                community = Community.objects.select_for_update().get(pk=self.community.pk)
                settings = dict(community.settings or {})
                settings["neighborhood_mode"] = mode
                for key, value in (("areas", names), ("area_borders", pairs)):
                    if value:
                        settings[key] = value
                    else:
                        settings.pop(key, None)
                community.settings = settings
                community.save(update_fields=["settings"])
            self.community.settings = settings
            emit(
                "community.areas_set",
                self.community,
                user=request.user,
                request=request,
                # Counts only, never the community's words, as the identity save keeps to key names.
                details={"mode": mode, "areas": len(names), "borders": len(pairs)},
            )
            messages.success(request, "Areas saved. New asks and offers use them now.")
            return redirect("community-settings", slug=self.community.slug)

        if action == "set_concerns":
            # Whom a neighbor can go to outside this site about a coordinator. An admin's to say: the
            # coordinators it may be about don't choose who hears about them (founder's key 598).
            back = redirect("community-settings", slug=self.community.slug)
            if not self.member.is_admin:
                messages.error(request, "Only an admin can change this.")
                return back
            words = " ".join(request.POST.get("concerns_contact", "").split())
            if len(words) > 200:
                messages.error(request, "Please keep it to 200 characters: a name, and how to reach them.")
                return back
            # settings is a shared JSON blob with several writers: read-modify-write under a row lock.
            with transaction.atomic():
                community = Community.objects.select_for_update().get(pk=self.community.pk)
                settings = dict(community.settings or {})
                settings.pop("concerns_contact", None)
                if words:
                    settings["concerns_contact"] = words
                community.settings = settings
                community.save(update_fields=["settings"])
            # Whether there is one, never who: the log keeps no names.
            emit(
                "community.concerns_set",
                self.community,
                user=request.user,
                request=request,
                details={"set": bool(words)},
            )
            messages.success(request, "Saved." if words else "Saved. Nobody outside the site is named now.")
            return back

        if action == "change_role":
            with transaction.atomic():
                # Every check below is read under the community's lock, the one leaving takes too
                # (2026-10 bug hunt, L2): two admins demoting each other at once both passed the
                # last-admin check and left none. The actor is re-read for the same reason: an
                # admin demoted a moment ago must not finish a role change.
                lock_admin_seats(self.community.pk)
                # Least privilege: only admins change roles (coordinators manage content).
                if not self.community.members.filter(pk=self.member.pk, is_active=True, role="admin").exists():
                    messages.error(request, "Only admins can change member roles.")
                    return redirect("community-settings", slug=self.community.slug)
                # Same-community lookup prevents cross-community IDOR.
                member_id = parse_uuid(request.POST.get("member_id"))  # junk is an unknown member, not a 500
                target = self.community.members.filter(id=member_id, is_active=True).first() if member_id else None
                new_role = request.POST.get("role")
                if not target or new_role not in dict(Member.ROLE_CHOICES):
                    messages.error(request, "Invalid member or role.")
                    return redirect("community-settings", slug=self.community.slug)
                if target.is_last_active_admin and new_role != "admin":
                    messages.error(request, "The community must keep at least one admin.")
                    return redirect("community-settings", slug=self.community.slug)
                old_role = target.role
                released = 0
                if new_role != old_role:
                    target.role = new_role
                    target.save(update_fields=["role"])
                    emit(
                        "member.role_changed",
                        target,
                        user=request.user,
                        request=request,
                        details={"from": old_role, "to": new_role},
                    )
                    # Losing the role ends their casework access; their open cases wait for an
                    # admin to hand on (the founder's call, 2026-10-13, bug hunt L13).
                    from apps.casework.ties import release_case_ties, stops_coordinating

                    if stops_coordinating(old_role, new_role):
                        released = release_case_ties(target, reason="role_changed", user=request.user, request=request)
            done = f"{target.display_name}'s role updated."
            if released == 1:
                done += " The open case they held now has no one assigned. Hand it on from the case list."
            elif released:
                done += (
                    f" The {released} open cases they held now have no one assigned."
                    " Hand each one on from the case list."
                )
            messages.success(request, done)
            return redirect("community-settings", slug=self.community.slug)

        form = CommunitySettingsForm(request.POST, instance=self.community)
        if form.is_valid():
            # Only the form's own fields: a full-row save from the row loaded at the top of this
            # request undid a theme or identity saved meanwhile, and reverted a join-code rotation
            # the rotating coordinator had already been shown (2026-10 bug hunt, L45).
            community = form.save(commit=False)
            community.save(update_fields=[*CommunitySettingsForm.Meta.fields, "updated_at"])
            emit(
                "community.updated",
                self.community,
                user=request.user,
                request=request,
                details={"visibility": self.community.visibility, "listed": self.community.listed},
            )
            messages.success(request, "Community settings updated.")
            return redirect("community-settings", slug=self.community.slug)
        else:
            return self.render_to_response(self.get_context_data(form=form))


class JoinCodeQRView(LoginRequiredMixin, View):
    """Generate QR code PNG for community join URL."""

    def get(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        # The same door as the settings page that shows this QR (CommunitySettingsView):
        # active coordinators and admins. Admin-only left every coordinator looking at a
        # broken image beside a join code they could already read and copy (tutorial v2
        # recording, 2026-10-06). is_active matters: leaving is soft and keeps the role,
        # so without it someone who left kept serving the live join code, and rotating it
        # no longer locked them out.
        member = Member.objects.filter(
            user=request.user, community=community, role__in=["admin", "coordinator"], is_active=True
        ).first()
        if not member:
            return HttpResponse(status=403)

        import qrcode

        base_url = django_settings.SITE_URL.rstrip("/")
        join_url = f"{base_url}/join/?code={community.join_code}"

        qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=4)
        qr.add_data(join_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")

        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        buffer.seek(0)
        return HttpResponse(
            buffer,
            content_type="image/png",
            headers={"Content-Disposition": f'inline; filename="{community.slug}-join-qr.png"'},
        )


class AboutView(TemplateView):
    """Public: the founder's story + mission (Lake 0's soul, plain-text)."""

    template_name = "pages/about.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # DB-IP's CC BY 4.0 attribution, shown only while its data is configured.
        ctx["geo_attribution"] = bool(django_settings.GEO_DB_PATH)
        return ctx


class PrivacyView(TemplateView):
    """Public: the retention/privacy promise in plain language (policy set
    by Jasiah Williams 2026-07-11; enforcement = crypto-shred sweeps + backup aging)."""

    template_name = "pages/privacy.html"


class TermsView(TemplateView):
    """Public: what this board is, and what it is not.

    Ethics gate item 5 requires the limits to be stated plainly where people can
    read them — that UMI brokers introductions and does not vet people, run
    background checks, supervise meetings, or guarantee anyone's safety. Promising
    safety we do not provide is worse than promising nothing, because people act
    on it. Logged-out visible, so someone can read it before deciding to join.
    """

    template_name = "pages/terms.html"


class BeliefsView(TemplateView):
    """Public: what we believe — CST foundation, the vision, faithful citizenship."""

    template_name = "pages/beliefs.html"


class WhyUmiView(TemplateView):
    """Public: an honest, factual comparison — mutual aid vs case-management referral."""

    template_name = "pages/why_umi.html"


class TechnologyView(TemplateView):
    template_name = "pages/technology.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["tech_items"] = [
            ("Python", "1991 — 34 years"),
            ("Django", "2005 — 20 years"),
            ("PostgreSQL", "1996 — 29 years"),
            ("Redis", "2009 — 16 years"),
            ("HTML + CSS", "1993 — 32 years"),
            ("HTMX", "2020 — hypermedia"),
            ("Alpine.js", "2019 — 1.2 KB"),
            ("Docker", "2013 — 12 years"),
            ("Caddy", "2015 — auto-TLS"),
        ]
        return ctx


# The ways a visitor can reach a human: each one is a surface that is live today.
# Whether its messages are read is the founder's to say, so no note here claims it
# (2026-11-21: "reaches a person, not a queue" and "every issue is written by hand"
# were removed on his key, being unchecked and untrue respectively). The site had no
# contact destination at all until 2026-10-22, the day the videos started asking
# people to reach out.
CONTACT_ROUTES = [
    (
        "Message me",
        "@Jasiahbuilds",
        "https://x.com/Jasiahbuilds",
        "On X.",
    ),
    (
        "Message me",
        "@jasiahbuilds",
        "https://www.instagram.com/jasiahbuilds/",
        "On Instagram, where most of the videos live.",
    ),
    (
        "Reply to the newsletter",
        "jasiahbuilds.substack.com",
        "https://jasiahbuilds.substack.com",
        "Replies come straight back to me.",
    ),
]


class ContactView(TemplateView):
    """Public: how to reach a human, and deliberately not a form.

    A contact form would put a real person's name, address and words into this
    database. docs/ethics-and-safety.md holds an unpassed gate before any real
    personal data onboards, so this page is a signpost: it stores nothing,
    accepts nothing, and names routes that already exist. tests/
    test_contact_page.py holds it to that, including a POST returning 405.
    """

    template_name = "pages/contact.html"
    http_method_names = ["get", "head", "options"]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["contact_routes"] = CONTACT_ROUTES
        ctx["security_contact"] = SECURITY_CONTACT
        ctx["security_policy_url"] = SECURITY_POLICY_URL
        return ctx


class CommunityDirectoryView(ListView):
    """Public: the communities that chose to be found (his "416", 2026-12-16).

    Only a community a coordinator or admin listed, and only its name and description. Never
    the join code, a member, or a count: joining still takes the code from a person. A listed
    community whose front door is open (the pre_auth_visible rule in apps/pages/models.py) links
    to it. Spec: docs/superpowers/specs/2026-12-16-community-directory-opt-in-design.md.
    """

    template_name = "communities/directory.html"
    context_object_name = "communities"
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        from django.db.models import Exists, OuterRef

        from apps.pages.models import CommunityPage

        # The template links only when this is true AND visibility is not private: together,
        # the pre_auth_visible rule, without a query per community.
        front_page = CommunityPage.objects.filter(
            community=OuterRef("pk"), status="published", moderation_hidden=False, show_on_landing=True
        )
        return (
            Community.objects.filter(listed=True, is_active=True)
            .annotate(has_front_page=Exists(front_page))
            .only("name", "slug", "description", "visibility")
            .order_by("name")
        )


# --- Layer P: the platform floor (pipeline §B) --------------------------------
# The protocol lives ON the instance so the footer's promise holds on an offline
# laptop. No runtime markdown: the fragment is pre-rendered by
# scripts/render_protocol.py, committed, and staleness-tested against spec.md.

SPEC_PATH = Path(django_settings.BASE_DIR) / "docs" / "protocol" / "spec.md"
SPEC_FRAGMENT_PATH = Path(django_settings.BASE_DIR) / "templates" / "pages" / "_protocol_spec.html"

# Monitored address until a real domain is registered and deployed; upgrade
# path to security@<domain> is noted in SECURITY.md. (Steward's key, 2026-07-16.)
SECURITY_CONTACT = "usermegadatainfrastructure@proton.me"
SECURITY_POLICY_URL = "https://github.com/p949w6cqh2-boop/umi-exchange/blob/main/SECURITY.md"


class ProtocolView(TemplateView):
    """Public, community-unscoped: the UMI Protocol, readable on this very server."""

    template_name = "pages/protocol.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # The fragment is nh3-written at build time — the only |safe surface here.
        # Split markers let the template keep the keyed reading order:
        # document head → intro card → TOC → sections.
        head, toc, body = SPEC_FRAGMENT_PATH.read_text(encoding="utf-8").split("<!--SPLIT-->")
        ctx.update(spec_head=head, spec_toc=toc, spec_body=body)
        ctx["security_policy_url"] = SECURITY_POLICY_URL
        return ctx


class ProtocolSpecRawView(View):
    """The canonical spec.md, streamed as plain markdown next to the rendered page."""

    def get(self, request):
        try:
            content = SPEC_PATH.read_bytes()
        except OSError:
            # A missing canonical file is a server fault — warm page, never a traceback.
            return render(request, "500.html", status=500)
        return HttpResponse(content, content_type="text/markdown; charset=utf-8")


class SecurityTxtView(View):
    """RFC 9116 security.txt — the ONLY copy; Caddy proxies this path through."""

    def get(self, request):
        expires = datetime.now(dt_timezone.utc) + timedelta(days=365)
        lines = [
            f"Contact: mailto:{SECURITY_CONTACT}",
            f"Expires: {expires.strftime('%Y-%m-%dT%H:%M:%SZ')}",
            f"Policy: {SECURITY_POLICY_URL}",
            f"Canonical: {request.build_absolute_uri('/.well-known/security.txt')}",
            "Preferred-Languages: en",
        ]
        return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


@method_decorator(ratelimit(key="user", rate="30/h", method="POST", block=True), name="post")
class VouchMemberView(LoginRequiredMixin, View):
    """The vouch exit of the human-verification gate (his key, option 1,
    2026-08-12): a coordinator who has met the neighbor in person marks their
    account verified — the path for members who don't use email. Coordinator-only,
    audited (§8.3); the vouched account still needs a join code like everyone.

    The voucher must be a verified person themselves (2026-10 bug hunt): creating a community
    needs only a sign-in and makes the creator its admin, so without this an unverified account
    could vouch for itself, or for any number of other accounts. 30/hour per voucher matches the
    intake sign-up limit, the busiest legitimate vouching morning.

    Kept on purpose (the founder's call, 2026-10-13, bug hunt L10): any coordinator can vouch for
    any account on the site by username, and the reply says whether the name exists and whether it
    has already been vouched for here. The sign-up form already tells anyone whether a username is
    taken, being verified only unlocks joining and posting, and every vouch is audited with who and
    where. Revisit if the audit log ever shows probing (many user.vouched rows from one voucher).

    What a vouch adds beyond that stays in the community it was made in (communities.Vouch): it lets
    an asker HERE share their details with the vouched person when they help with an ask
    (docs/specs/vouch-before-volunteer-reveal.md), so the site-wide reach above unlocks nothing new."""

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        member = Member.objects.filter(user=request.user, community=community, is_active=True).first()
        # can_vouch, not is_coordinator: an intake helper vouches too (coordinator-roles.md).
        if member is None or not member.can_vouch:
            raise PermissionDenied("Only a coordinator or intake helper can vouch for a neighbor.")
        if not request.user.is_human_verified:
            raise PermissionDenied("Confirm your own email, or be vouched for, before you vouch for anyone.")
        # A helper cannot load community settings, so send them back to their own vouch page.
        back = "member-vouch-page" if request.POST.get("return_to") == "vouch" or not member.is_coordinator else None
        back = back or "community-settings"

        username = (request.POST.get("username") or "").strip()
        from django.contrib.auth import get_user_model

        from apps.accounts.usernames import accounts_named, fit

        # The exact username first. Ignoring case only when that finds one account: with "Maria"
        # and "maria" both registered, a case-blind .first() vouched for whichever sorted first
        # (2026-10 bug hunt, L31).
        found = accounts_named(username, get_user_model().objects.filter(is_active=True))
        if len(found) > 1:
            messages.error(
                request,
                "More than one account has that name with different capital letters. "
                "Ask your neighbor to show you their username exactly.",
            )
            return redirect(back, slug=slug)
        target = found[0] if found else None
        if target is None:
            if fit(username) != username:
                # Never matched for them (accounts_named says why): a vouch lands on who it names.
                messages.error(
                    request,
                    "No account with that username. A username has no spaces. Ask your neighbor to show you theirs.",
                )
            else:
                messages.error(request, "No account with that username. Check the spelling with your neighbor.")
            return redirect(back, slug=slug)
        from django.db import transaction
        from django.utils import timezone as dj_timezone

        from .models import Vouch

        # Email or backfill already let someone join and post, so this used to stop at "already
        # verified". The vouch is recorded now, in this community only, because it is also what lets
        # an asker's details reach them when they help with an ask here (vouch-before-volunteer-reveal.md).
        # How they were first verified is kept.
        was_verified = target.is_human_verified
        with transaction.atomic():
            _vouch, created = Vouch.objects.get_or_create(
                community=community, user=target, defaults={"vouched_by": request.user}
            )
            if not created:
                messages.info(request, f"{target.username} has already been vouched for here.")
                return redirect(back, slug=slug)
            if not was_verified:
                target.verified_at = dj_timezone.now()
                target.verified_via = "coordinator"
                target.save(update_fields=["verified_at", "verified_via"])
            # Never their name: this record can't be edited, so it would outlive the account it names.
            details = {"community": community.slug}
            if was_verified:
                details["previously"] = target.verified_via
            emit("user.vouched", target, user=request.user, request=request, details=details)
        if was_verified:
            messages.success(
                request,
                f"Vouched for {target.username}. When they help with an ask here, the asker's details "
                "can now reach them. Let them know.",
            )
        else:
            # In words, because they are standing there: nothing on the site reaches someone who is
            # signed out and has no email.
            messages.success(
                request,
                f"Vouched for {target.username}. Tell them now: sign in, then type this community's invite "
                "code to join.",
            )
        return redirect(back, slug=slug)


@method_decorator(ratelimit(key="user", rate="5/h", method="POST", block=True), name="post")
class CoordinatorResetView(LoginRequiredMixin, View):
    """A coordinator-issued reset (docs/specs/account-recovery.md §C, A2): a 15-minute code the
    coordinator reads aloud; the person sets their own password at /auth/recover/code/. The
    coordinator never sees or sets the password.

    His ruling 2026-09-30: coordinators and admins only (can_reset), and since 2026-12-23 only in
    a community where a superuser has turned codes on (Community.resets_enabled). Unlike VouchMemberView, the
    target must be an ACTIVE, PLAIN member of THIS community, and never the issuer, a coordinator
    or an admin: a reset must never be a way to climb. Every issue is audited with both members
    and the community, the person is emailed if they have a confirmed address, and the limit is
    per coordinator (5/hour), which is what bounds a compromised coordinator account.
    """

    NOT_FOUND = "No plain member of this community has that username. Check the spelling with them."
    REFUSED = "A coordinator can't reset this account. The board's staff can unlock it instead."

    def post(self, request, slug):
        community = get_object_or_404(Community, slug=slug, is_active=True)
        issuer = Member.objects.filter(user=request.user, community=community, is_active=True).first()
        if issuer is None or not issuer.can_reset:
            raise PermissionDenied("Only a coordinator can issue a reset code, and only where codes are turned on.")

        username = (request.POST.get("username") or "").strip()
        target = (
            Member.objects.filter(community=community, is_active=True, role="member", user__username=username)
            .exclude(pk=issuer.pk)
            .select_related("user")
            .first()
        )
        if target is None:
            messages.error(request, self.NOT_FOUND)
            return render(request, "communities/reset_done.html", {"community": community, "code": None})
        # The code opens the whole ACCOUNT, not this membership, so "plain member here" is not
        # enough: a person who holds any role in any community (past seats included, since a
        # rejoin with an unrotated code restores the role) or a staff flag is out of reach.
        # Found 2026-10 (bug hunt): any account can create a community, become its admin, and
        # so reach a parish admin who had joined it as a plain member.
        user = target.user
        if user.is_staff or user.is_superuser or Member.objects.filter(user=user).exclude(role="member").exists():
            messages.error(request, self.REFUSED)
            return render(request, "communities/reset_done.html", {"community": community, "code": None})

        _, code = issue_credential(target.user, RecoveryCredential.PURPOSE_COORDINATOR_RESET, issued_by=issuer)
        emit(
            "account.reset.coordinator",
            target.user,
            user=request.user,
            request=request,
            details={"community": community.slug, "issuer_member": str(issuer.pk), "target_member": str(target.pk)},
        )
        if target.user.deliverable_email:
            send_mail(
                "A coordinator started a password reset for you on the Reciprocal Aid Network",
                f"{issuer.display_name}, a coordinator of {community.name}, made a reset code for your "
                "account. It works for 15 minutes.\n\nIf you asked them for this, nothing else to do. "
                "If you did not, tell someone you trust at your parish and sign in to change your password."
                "\n\nReciprocal Aid Network",
                None,
                [target.user.deliverable_email],
                fail_silently=True,
            )
        return render(request, "communities/reset_done.html", {"community": community, "code": code, "target": target})


@method_decorator(ratelimit(key="user", rate="30/h", method="POST", block=True), name="post")
class IntakeRegisterView(LoginRequiredMixin, TemplateView):
    """Coordinator-assisted sign-up (#170, build plan B8). His ruling 2026-09-30: build now,
    outside the ethics gate.

    The public sign-up silently drops a form that comes back faster than a human reads it, which
    is right against a script and wrong against a coordinator on their tenth neighbor of the
    morning. This route is for this community's coordinators, admins and intake helpers, signed in. It drops ONLY
    the speed check: the hidden-field check still applies. RegisterView is untouched.

    Named cost: this is an authenticated path around an anti-abuse control. It is compensated by
    the per-coordinator limit (30/hour) and an audit row for every account made here. The new
    person is never signed in (the coordinator stays themselves), and someone with no email leaves
    with their paper recovery code, because otherwise they could never get back in.
    """

    template_name = "communities/intake_register.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.member = Member.objects.filter(user=request.user, community=self.community, is_active=True).first()
        # can_vouch: coordinators, admins and intake helpers (his B8 ruling 2026-09-30 named
        # "coordinators and helpers"). Never can_reset: a helper still cannot touch a password.
        if self.member is None or not self.member.can_vouch:
            raise PermissionDenied("Only a coordinator or intake helper can register neighbors here.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.accounts.forms import RegistrationForm

        ctx = super().get_context_data(**kwargs)
        ctx.setdefault("form", RegistrationForm())
        ctx.update({"community": self.community, "member": self.member})
        return ctx

    def post(self, request, *args, **kwargs):
        from apps.accounts.forms import RegistrationForm
        from apps.accounts.verification import letter_went, send_registration_email
        from apps.accounts.views import issue_recovery_code, render_recovery_code

        here = reverse("intake-register", kwargs={"slug": self.community.slug})
        if request.POST.get("website", "").strip():
            # The hidden field still trips: same quiet answer as the public door, no account.
            return redirect(here)
        form = RegistrationForm(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        email = form.cleaned_data.get("email")
        with transaction.atomic():
            user = form.save()
            code = None if email else issue_recovery_code(request, user)
            emit(
                "account.registered.intake",
                user,
                user=request.user,
                request=request,
                details={"community": self.community.slug},
            )
        if note := form.username_note("Their"):
            messages.info(request, note)
        if email and letter_went(send_registration_email, request, user, email):
            messages.success(request, f"Account {user.username} made. A confirmation link went to their email.")
            return redirect(here)
        if email:
            # The account has no address on it until a link is tapped, so without one they get paper.
            code = issue_recovery_code(request, user)
        return render_recovery_code(
            request, code, user, continue_url=here, first_time=True, email_did_not_go=bool(email)
        )


class VouchPageView(LoginRequiredMixin, TemplateView):
    """The vouch form on its own page, for anyone who can vouch. It exists because an intake
    helper cannot open community settings, where coordinators find the same form."""

    template_name = "communities/vouch.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.member = Member.objects.filter(user=request.user, community=self.community, is_active=True).first()
        if self.member is None or not self.member.can_vouch:
            raise PermissionDenied("Only a coordinator or intake helper can vouch for a neighbor.")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({"community": self.community, "member": self.member})
        return ctx
