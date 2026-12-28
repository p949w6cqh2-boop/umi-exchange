"""
Casework views (design §3.7). HTMX-first with plain-POST fallbacks; every
authorization decision goes through access.case_access(); every state change
goes through transition_to() and maps TransitionConflict → HTTP 409.
"""

import json
import logging
import time
import uuid

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Case as SqlCase
from django.db.models import CharField, IntegerField, Q, Value, When
from django.db.models.functions import Cast, Substr, Upper
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.ratelimit import rate_limit
from apps.common.dates import check_the_year
from apps.common.way_back import way_back
from apps.communities.models import Community
from apps.communities.names import tell_apart
from apps.consent.models import Consent
from apps.people.models import Person

from . import access, audit
from .forms import (
    AssignForm,
    CaseCreateForm,
    FollowUpForm,
    GrantForm,
    NoteForm,
    ReauthForm,
    RecordConsentForm,
    VisitForm,
    people_to_name,
)
from .middleware import mark_authenticated
from .models import CaseAccessGrant, CaseFile, CaseNote, FollowUp, WarmHandoff
from .notify import notify
from .state import TransitionConflict
from .tasks import DRAFT_DAYS

logger = logging.getLogger(__name__)

VIEW_AUDIT_THROTTLE_SECONDS = 15 * 60  # case.viewed at most 1/15min/session/case


CLOSED_CASE = "This case is closed. Reopen it first."  # 2026-10 bug hunt, L44
NOTE_BODY_MAX = 8000  # NoteForm's cap, and the offline sync's
SAVED_BEFORE = (
    "This note was already saved, without your last changes. Open this page in a new tab to see it, and save what's "
    "new as a note of its own. What you typed is still here."
)


def _is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _conflict(exc_or_msg) -> HttpResponse:
    msg = "; ".join(exc_or_msg.messages) if isinstance(exc_or_msg, TransitionConflict) else str(exc_or_msg)
    return _refuse(msg, 409)


def _forbidden(msg="You don't have access to this.") -> HttpResponse:
    return _refuse(msg, 403)


def _refuse(why, status=400) -> HttpResponse:
    """A no, with its reason. Plain text is what the page shows the person, word for word (base.html)."""
    return HttpResponse(why, status=status, content_type="text/plain")


def _tell(response, said) -> HttpResponse:
    """What the button just did, in a line the page shows and reads aloud (base.html)."""
    response["HX-Trigger"] = json.dumps({"showToast": {"message": said, "type": "success"}})
    return response


def _wrong_in(form) -> HttpResponse:
    """Every box that is wrong, by the name it has on the page: "Due: Check the year."."""
    said = [
        f"{form[box].label}: {error}" if box in form.fields else error
        for box, errors in form.errors.items()
        for error in errors
    ]
    return _refuse(" ".join(said))


class CommunityMixin(LoginRequiredMixin):
    """Resolves community + active membership for every casework view."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.community = get_object_or_404(Community, slug=kwargs["slug"], is_active=True)
        self.membership = access.get_membership(request.user, self.community)
        if self.membership is None:
            return _forbidden("You are not a member of this community.")
        return super().dispatch(request, *args, **kwargs)

    # ---- shared helpers -------------------------------------------------
    def call_by_name(self, *people):
        """People this page is about to name: called what this member's own lists call them (PersonField)."""
        tell_apart(filter(None, people), among=people_to_name(self.community, self.membership))

    def get_case(self, pk) -> CaseFile:
        return get_object_or_404(
            CaseFile.objects.select_related("subject_person", "assigned_to", "opened_by", "consent"),
            pk=pk,
            community=self.community,
        )

    def contributable_cases(self):
        """Cases this member may ADD NOTES to (visit page + sync)."""
        m = self.membership
        qs = CaseFile.objects.filter(community=self.community, status__in=("open", "monitoring"))
        if not access.is_admin(m):
            now = timezone.now()
            grant_q = Q(grants__member=m, grants__role="contributor", grants__revoked_at__isnull=True) & (
                Q(grants__expires_at__isnull=True) | Q(grants__expires_at__gt=now)
            )
            # Opener and assignee count only while they coordinate (L13, access.py).
            if access.is_coordinator(m):
                role_q = Q(sensitivity="standard") | Q(assigned_to=m) | Q(opened_by=m)
            else:
                role_q = Q(pk=None)
            qs = qs.filter(role_q | grant_q).distinct()
        return (
            qs.select_related("subject_person")
            .annotate(prio=SqlCase(When(assigned_to=m, then=Value(0)), default=Value(1), output_field=IntegerField()))
            .order_by("prio", "-updated_at")
        )

    def own_visit_cases(self):
        """Cases the member has a CONCRETE tie to — assigned, opened, or an
        active contributor grant. Deliberately narrower than
        contributable_cases(): it omits the community-wide "all standard cases"
        that coordinators otherwise get, so the reauth-exempt offline manifest
        can't be used to enumerate the whole caseload (M-5). Applies uniformly,
        admins included — the manifest is an offline enumeration surface, and
        online capture still uses the full contributable_cases() list."""
        m = self.membership
        now = timezone.now()
        grant_q = Q(grants__member=m, grants__role="contributor", grants__revoked_at__isnull=True) & (
            Q(grants__expires_at__isnull=True) | Q(grants__expires_at__gt=now)
        )
        tie_q = (Q(assigned_to=m) | Q(opened_by=m)) if access.is_coordinator(m) else Q(pk=None)  # L13
        return (
            CaseFile.objects.filter(community=self.community, status__in=("open", "monitoring"))
            .filter(tie_q | grant_q)
            .select_related("subject_person")
            .distinct()
            .order_by("-updated_at")
        )

    def empty_note_form(self):
        """With a reference of its own: the same words sent twice are one note."""
        return NoteForm(self.community, self.membership, initial={"client_uuid": uuid.uuid4()})

    def note_card(self, request, case, note, fresh_form=False):
        """A note as the case page shows it, and what the button did. With `fresh_form` the form comes back empty."""
        self.call_by_name(note.author, note.co_visitor)
        page = {
            "community": self.community,
            "case": case,
            "note": note,
            "membership": self.membership,
            "can_contribute": True,
        }
        html = render_to_string("casework/_note.html", page, request)
        if fresh_form:
            page |= {"note_form": self.empty_note_form(), "fresh": True}
            html += render_to_string("casework/_note_form.html", page, request)
        if note.status == CaseNote.STATUS_DRAFT:
            said = f"Saved as a draft. Only you can see it, and it goes in {DRAFT_DAYS} days if you don't finish it."
        else:
            said = "Added to the case." if note.amends_id else "Saved to the case."
        return _tell(HttpResponse(html), said)

    def follow_up_row(self, request, fu, said, fresh_form=False):
        self.call_by_name(fu.assigned_to)
        page = {"community": self.community, "fu": fu, "membership": self.membership}
        html = render_to_string("casework/_followup_row.html", page, request)
        if fresh_form:
            page |= {"case": fu.case, "followup_form": FollowUpForm(self.community, self.membership), "fresh": True}
            html += render_to_string("casework/_followup_form.html", page, request)
        return _tell(HttpResponse(html), said)

    def _consent_frozen(self, case) -> bool:
        """Revocation freeze (§3.6): consent was given but is no longer
        active → no new notes, no export. Emergency cases are exempt
        until consent is regularized."""
        return bool(case.consent_id) and not case.consent_is_active()


def _record_consent(person, community, membership, method, include_export):
    """Consent given verbally or on paper, written down for `person`: when a case is opened, and
    when consent is recorded on an emergency case afterwards (L26).

    A3: most subjects have no account (Person.linked_user is never assigned in the running app),
    so the paper or verbal record IS the instrument. It is recorded AGAINST THEM, with the
    coordinator named only as the witness who wrote it down — never as the grantor, which §4.1
    forbids and which left the subject unable to see or revoke their own consent."""
    on_behalf = not person.linked_user_id
    scope = ["case_records"] + (["case_export"] if include_export else [])
    return Consent.objects.create(
        participant=None if on_behalf else person.linked_user,
        subject_person=person if on_behalf else None,
        recorded_by=membership if on_behalf else None,
        granted_to=community.name[:200],
        grantee_type="community",
        grantee_id=community.id,
        scope=scope,
        purpose=f"Case records for you at {community.name}"[:500],
        method=method,
    )


# ---------------------------------------------------------------------------
# Case list / create / detail
# ---------------------------------------------------------------------------
class CaseListView(CommunityMixin, View):
    def get(self, request, slug):
        if not access.is_coordinator(self.membership):
            return _forbidden("Case files are visible to coordinators and admins.")
        m, now = self.membership, timezone.now()
        qs = (
            CaseFile.objects.filter(community=self.community)
            .select_related("subject_person", "assigned_to")
            .prefetch_related("subject_person__consents_about")
        )
        if not access.is_admin(m):
            grant_q = Q(grants__member=m, grants__revoked_at__isnull=True) & (
                Q(grants__expires_at__isnull=True) | Q(grants__expires_at__gt=now)
            )
            qs = qs.filter(Q(sensitivity="standard") | Q(assigned_to=m) | Q(opened_by=m) | grant_q).distinct()

        status = request.GET.get("status", "")
        if status in dict(CaseFile.STATUS_CHOICES):
            qs = qs.filter(status=status)
        if request.GET.get("mine") == "1":
            qs = qs.filter(assigned_to=m)

        q = (request.GET.get("q") or "").strip()
        if q:  # encrypted names are unsearchable by design — code/paper ref only
            # In SQL, before the slice: filtering the 200 most recently updated in Python made
            # every older case unfindable, and closed cases are kept seven years (2026-10 bug hunt,
            # L22). The code is the first 8 characters of the id, upper-cased (CaseFile.short_code).
            qs = qs.annotate(_code=Upper(Substr(Cast("id", CharField()), 1, 8))).filter(
                Q(_code__contains=q.upper()) | Q(physical_ref__icontains=q)
            )
        cases = list(qs[:200])

        # subject_display, not display_name: a person who has not spoken for themselves is shown
        # by initials everywhere, and the list was the one place that printed the full name.
        rows = [{"case": c, "name": access.subject_display(c)["label"]} for c in cases]
        self.call_by_name(*(c.assigned_to for c in cases))
        template = "casework/_case_rows.html" if _is_htmx(request) else "casework/list.html"
        return render(
            request,
            template,
            {
                "community": self.community,
                "membership": m,
                "rows": rows,
                "status_filter": status,
                "q": q,
                "mine": request.GET.get("mine") == "1",
            },
        )


class CaseCreateView(CommunityMixin, View):
    def get(self, request, slug):
        if not access.is_coordinator(self.membership):
            return _forbidden("Only coordinators and admins can open cases.")
        form = CaseCreateForm(self.community, self.membership)
        return render(request, "casework/create.html", {"community": self.community, "form": form})

    def post(self, request, slug):
        if not access.is_coordinator(self.membership):
            return _forbidden("Only coordinators and admins can open cases.")
        form = CaseCreateForm(self.community, self.membership, request.POST)
        if not form.is_valid():
            return render(request, "casework/create.html", {"community": self.community, "form": form}, status=200)
        d = form.cleaned_data
        with transaction.atomic():
            person = d["person"]
            if not person:
                person = Person(created_in_community=self.community, created_by=self.membership)
                person.display_name = d["new_person_name"].strip()
                if d.get("new_person_contact"):
                    person.contact = {"raw": d["new_person_contact"].strip()}
                person.save()
                audit.emit("person.created", person, user=request.user, request=request)

            consent, emergency = None, False
            if d["consent_mode"] == "existing":
                consent = d["existing_consent"]
            elif d["consent_mode"] == "record":
                consent = _record_consent(
                    person, self.community, self.membership, d["record_method"], d["include_export"]
                )
            else:
                emergency = True

            case = CaseFile(
                community=self.community,
                subject_person=person,
                opened_by=self.membership,
                assigned_to=d["assigned_to"] or self.membership,
                sensitivity=d["sensitivity"],
                consent=consent,
                emergency_opened=emergency,
                primary_needs=d["primary_needs"],
                intake_date=d["intake_date"],
                physical_ref=d["physical_ref"].strip(),
            )
            if d["summary"]:
                case.summary = d["summary"]
            if emergency:
                # Encrypt at rest via the property (mirrors summary); never a
                # plaintext column, and never logged (see the emit below).
                case.emergency_justification = d["emergency_justification"].strip()
            case.save()

            if emergency:
                audit.emit(
                    "case.opened_emergency",
                    case,
                    user=request.user,
                    request=request,
                    # H-1: record only THAT a justification was provided — the
                    # text is DV-safety narrative and must stay out of the
                    # append-only, unshreddable audit log.
                    details={"justification_provided": True},
                )
            else:
                audit.emit(
                    "case.opened", case, user=request.user, request=request, details={"consent_id": str(consent.pk)}
                )

            if case.assigned_to and case.assigned_to != self.membership:
                notify(
                    case.assigned_to.user,
                    "case_assigned",
                    f"Case {case.short_code} assigned to you",
                    "A new case file was assigned to you.",
                    reverse("casework:detail", kwargs={"slug": slug, "pk": case.pk}),
                )
        return redirect("casework:detail", slug=slug, pk=case.pk)


class CaseDetailView(CommunityMixin, View):
    def get(self, request, slug, pk):
        case = self.get_case(pk)
        level = access.case_access(self.membership, case)
        if level == access.NONE:
            return _forbidden("You don't have access to this case.")

        # Read-access audit, throttled (§3.8). Before the handoff gate: that screen decrypts the
        # handoff summary, and it wrote no read audit at all (2026-10 bug hunt, L23).
        key, now = f"cw_viewed:{case.pk}", time.time()
        last = request.session.get(key)
        if not last or (now - last) > VIEW_AUDIT_THROTTLE_SECONDS:
            audit.emit("case.viewed", case, user=request.user, request=request)
            request.session[key] = now

        # Warm-handoff gate (§3.6): the incoming member's FIRST screen is the
        # summary — no case data renders until they acknowledge.
        pending = case.handoffs.filter(to_member=self.membership, status="pending").first()
        if pending:
            self.call_by_name(pending.from_member)
            return render(
                request, "casework/handoff_ack.html", {"community": self.community, "case": case, "handoff": pending}
            )

        notes = case.notes.exclude(status=CaseNote.STATUS_DISCARDED).select_related("author", "co_visitor", "amends")
        visible_notes = [n for n in notes if n.status == CaseNote.STATUS_FINAL or n.author_id == self.membership.id]
        followups = list(case.followups.filter(status="open").select_related("assigned_to"))
        grants = list(case.grants.filter(revoked_at__isnull=True).select_related("member"))
        handoffs = list(case.handoffs.select_related("from_member", "to_member")[:5])
        self.call_by_name(
            *(case.opened_by, case.assigned_to),
            *(who for n in visible_notes for who in (n.author, n.co_visitor)),
            *(f.assigned_to for f in followups),
            *(g.member for g in grants),
            *(who for h in handoffs for who in (h.from_member, h.to_member)),
        )

        can_contribute = level >= access.CONTRIBUTOR
        can_assign = access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)
        can_export = (
            access.is_admin(self.membership)
            and case.consent_id
            and case.consent_is_active()
            and "case_export" in (case.consent.scope or [])
        )

        return render(
            request,
            "casework/detail.html",
            {
                "community": self.community,
                "membership": self.membership,
                "case": case,
                "level": level,
                # Not the raw name: access.subject_display decides how much of a
                # non-consenting third party's identity this page may show (gate 5).
                "subject": access.subject_display(case),
                "notes": visible_notes,
                "followups": followups,
                "grants": grants,
                "handoffs": handoffs,
                "note_form": self.empty_note_form(),
                "followup_form": FollowUpForm(self.community, self.membership),
                "assign_form": AssignForm(self.community, exclude_member=case.assigned_to),
                "grant_form": GrantForm(self.community),
                "can_contribute": can_contribute,
                "can_assign": can_assign,
                "can_grant": can_assign,
                "can_export": can_export,
                "is_admin": access.is_admin(self.membership),
                "consent_frozen": self._consent_frozen(case),
                # An emergency case waiting for its consent (L26): who may record it, and the form.
                "can_record_consent": can_assign and case.emergency_opened and not case.consent_id,
                "consent_form": RecordConsentForm(case.subject_person),
            },
        )


class CaseConsentView(CommunityMixin, View):
    """Record consent on a case opened in an emergency (the founder's call, 2026-10-13, bug hunt
    L26). The emergency path may open a case with no consent, and the spec says consent MUST then
    be regularized (§3.7-3.8). The case page asked for it and nothing could do it, so an emergency
    case stayed outside the §3.6 freeze for good. An admin, or the coordinator handling the case,
    records it with the choices opening a case offers. emergency_opened stays as the record of how
    the case began; from now on a revoked consent freezes it like any other."""

    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if not (access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)):
            return _forbidden("Only an admin or the coordinator handling this case can record its consent.")
        form = RecordConsentForm(case.subject_person, request.POST)
        if not form.is_valid():
            return _wrong_in(form)
        d = form.cleaned_data
        with transaction.atomic():
            # Locked and re-read, so two people recording at once attach one consent, not two.
            case = CaseFile.objects.select_for_update(of=("self",)).get(pk=case.pk)
            if not case.emergency_opened or case.consent_id:
                return _conflict("This case already has its consent.")
            if d["consent_mode"] == "existing":
                consent = d["existing_consent"]
            else:
                consent = _record_consent(
                    case.subject_person, self.community, self.membership, d["record_method"], d["include_export"]
                )
            case.consent = consent
            case.save(update_fields=["consent", "updated_at"])
            details = {"mode": d["consent_mode"]}
            if d["consent_mode"] == "record":
                details["method"] = d["record_method"]
            audit.emit("case.consent_recorded", case, user=request.user, request=request, details=details)
        return redirect("casework:detail", slug=slug, pk=case.pk)


# ---------------------------------------------------------------------------
# Status / assign / handoff
# ---------------------------------------------------------------------------
class CaseStatusView(CommunityMixin, View):
    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You can't change this case's status.")
        new = request.POST.get("status", "")
        if new not in dict(CaseFile.STATUS_CHOICES):
            return _refuse("Unknown status.")
        reopen = case.status == CaseFile.STATUS_CLOSED and new == CaseFile.STATUS_OPEN
        if reopen and not access.is_admin(self.membership):
            return _forbidden("Only admins can reopen a closed case.")
        try:
            if new == CaseFile.STATUS_OPEN:
                case.closed_at = None
                case.transition_to(new, extra_update_fields=("closed_at",))
            else:
                case.transition_to(new)
        except TransitionConflict as exc:
            return _conflict(exc)
        audit.emit(
            "case.reopened" if reopen else "case.status_changed",
            case,
            user=request.user,
            request=request,
            details={"to": new},
        )
        if _is_htmx(request):
            return render(
                request,
                "casework/_case_status.html",
                {"community": self.community, "case": case, "is_admin": access.is_admin(self.membership)},
            )
        return redirect("casework:detail", slug=slug, pk=case.pk)


class CaseAssignView(CommunityMixin, View):
    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if not (access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)):
            return _forbidden("Only an admin or the current assignee can hand off.")
        # Revocation freeze (§3.6). A handoff summary is new subject narrative —
        # envelope-encrypted, often the most acute detail in the case — and the
        # reassignment widens read access. Every other narrative-write path checks
        # this; without it a coordinator whose note-create is 403'd could still
        # push that narrative into a fresh WarmHandoff.
        if self._consent_frozen(case):
            return _forbidden("Consent was revoked — the case is frozen; close it via status instead.")
        form = AssignForm(self.community, exclude_member=case.assigned_to, data=request.POST)
        if not form.is_valid():
            return _wrong_in(form)
        to_member = form.cleaned_data["to_member"]
        with transaction.atomic():
            # Locked and re-read: two handoffs at once both landed (two pending handoffs, the last
            # write winning the assignee), and a closed case took one (2026-10 bug hunt, L43).
            case = CaseFile.objects.select_for_update(of=("self",)).get(pk=case.pk)
            if not (access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)):
                return _forbidden("Only an admin or the current assignee can hand off.")
            if case.status == "closed":
                return _conflict(CLOSED_CASE)
            ho = WarmHandoff(case=case, from_member=self.membership, to_member=to_member)
            ho.summary = form.cleaned_data["summary"]
            ho.save()
            sysnote = CaseNote(
                case=case,
                author=self.membership,
                kind="handoff",
                occurred_at=timezone.now(),
                status=CaseNote.STATUS_FINAL,
                finalized_at=timezone.now(),
            )
            sysnote.body = f"Case handed off from {self.membership.display_name} to {to_member.display_name}."
            sysnote.save()
            case.assigned_to = to_member
            case.save(update_fields=["assigned_to", "updated_at"])
            audit.emit(
                "case.assigned", case, user=request.user, request=request, details={"to_member": str(to_member.pk)}
            )
            notify(
                to_member.user,
                "handoff_pending",
                f"Case {case.short_code} handed to you",
                "Read the handoff summary — it's your first screen.",
                reverse("casework:detail", kwargs={"slug": slug, "pk": case.pk}),
            )
        return redirect("casework:detail", slug=slug, pk=case.pk)


class HandoffAckView(CommunityMixin, View):
    def post(self, request, slug, pk, handoff_id):
        case = self.get_case(pk)
        handoff = get_object_or_404(WarmHandoff, pk=handoff_id, case=case)
        if handoff.to_member_id != self.membership.id:
            return _forbidden("Only the receiving visitor can acknowledge.")
        try:
            handoff.transition_to("acknowledged")
        except TransitionConflict as exc:
            return _conflict(exc)
        audit.emit("handoff.acknowledged", handoff, user=request.user, request=request)
        return redirect("casework:detail", slug=slug, pk=case.pk)


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------
class NoteCreateView(CommunityMixin, View):
    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You can't add notes to this case.")
        if self._consent_frozen(case):
            return _forbidden("Consent was revoked — new notes are frozen; close the case via status instead.")
        if case.status == "closed":
            return _conflict(CLOSED_CASE)
        form = NoteForm(self.community, self.membership, request.POST)
        if not form.is_valid():
            return _wrong_in(form)
        d = form.cleaned_data
        note = CaseNote(
            case=case,
            author=self.membership,
            kind=d["kind"],
            occurred_at=d["occurred_at"],
            duration_minutes=d["duration_minutes"],
            location_kind=d["location_kind"],
            actions=d["actions"],
            aid_value_cents=form.aid_cents(),
            co_visitor=d["co_visitor"],
            client_uuid=d["client_uuid"] or None,
        )
        note.body = d["body"]
        try:
            with transaction.atomic():  # savepoint: an IntegrityError must not poison the request txn
                note.save()
        except IntegrityError:  # client_uuid replay via the online form
            # Scope to THIS case: client_uuid is globally unique, so an unscoped
            # lookup would render another case's decrypted note body to a caller
            # who only has access here. A cross-case collision surfaces nothing.
            # And to your own note that the case page would show you: another author's draft or
            # a discarded note came back in full (2026-10 bug hunt, L18).
            existing = (
                CaseNote.objects.filter(client_uuid=d["client_uuid"], case=case, author=self.membership)
                .exclude(status=CaseNote.STATUS_DISCARDED)
                .first()
            )
            if existing is None:
                return _refuse("That note reference is already in use.", 409)
            # The first try got here, its answer never got back, and they wrote on since. Those words aren't in the
            # case, so the page keeps them and says so, like SyncView (786, 2026-12-28).
            if existing.body is not None and not same_words(existing.body, d["body"]):
                return _refuse(SAVED_BEFORE, 409)
            note = existing
        if "finalize" in request.POST and note.status == CaseNote.STATUS_DRAFT:
            note.transition_to(CaseNote.STATUS_FINAL)
            audit.emit("note.finalized", note, user=request.user, request=request)
        if _is_htmx(request):
            return self.note_card(request, case, note, fresh_form=True)
        return redirect("casework:detail", slug=slug, pk=case.pk)


class NoteFinalizeView(CommunityMixin, View):
    def post(self, request, slug, pk, note_id):
        case = self.get_case(pk)
        note = get_object_or_404(CaseNote, pk=note_id, case=case)
        # Re-check case access at finalize time, not just authorship: a grant
        # revoked (or the case reclassified restricted) after drafting must stop
        # the note being committed on a stale session. Mirrors NoteCreate/Amend.
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You no longer have contributor access to this case.")
        if note.author_id != self.membership.id:
            return _forbidden("Only the author can finalize a draft.")
        try:
            note.transition_to(CaseNote.STATUS_FINAL)
        except TransitionConflict as exc:
            return _conflict(exc)
        action = "note.amended" if note.amends_id else "note.finalized"
        audit.emit(
            action,
            note,
            user=request.user,
            request=request,
            details=({"amends": str(note.amends_id)} if note.amends_id else None),
        )
        if _is_htmx(request):
            return self.note_card(request, case, note)
        return redirect("casework:detail", slug=slug, pk=case.pk)


class NoteAmendView(CommunityMixin, View):
    def post(self, request, slug, pk, note_id):
        case = self.get_case(pk)
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You can't amend notes on this case.")
        if self._consent_frozen(case):
            # §3.6: once consent is revoked, no new note content may be written.
            # An amendment is a brand-new CaseNote row (fresh PII), so it must be
            # frozen exactly like NoteCreate/Visit/Sync — otherwise it is the one
            # open door to writing about someone who withdrew consent.
            return _forbidden("Consent was revoked — amendments are frozen.")
        original = get_object_or_404(CaseNote, pk=note_id, case=case)
        if original.status != CaseNote.STATUS_FINAL:
            return _conflict("Only finalized notes can be amended (discard drafts instead).")
        body = (request.POST.get("body") or "").strip()
        if not body:
            return _refuse("Amendment text is required.")
        if len(body) > NOTE_BODY_MAX:  # a note's own cap (NoteForm); amendments had none (L69)
            return HttpResponse(f"Amendments are limited to {NOTE_BODY_MAX} characters.", status=400)
        note = CaseNote(
            case=case,
            author=self.membership,
            kind=original.kind,
            occurred_at=timezone.now(),
            location_kind=original.location_kind,
            amends=original,
        )
        note.body = body
        note.save()
        if "finalize" in request.POST:
            note.transition_to(CaseNote.STATUS_FINAL)
            audit.emit("note.amended", note, user=request.user, request=request, details={"amends": str(original.pk)})
        if _is_htmx(request):
            return self.note_card(request, case, note)
        return redirect("casework:detail", slug=slug, pk=case.pk)


class NoteDiscardView(CommunityMixin, View):
    def post(self, request, slug, pk, note_id):
        case = self.get_case(pk)
        note = get_object_or_404(CaseNote, pk=note_id, case=case)
        # Same case-access re-check as finalize: a de-authorized author must not
        # be able to discard (hide) a draft after their access was pulled.
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You no longer have contributor access to this case.")
        if note.author_id != self.membership.id:
            return _forbidden("Only the author can discard a draft.")
        try:
            note.transition_to(CaseNote.STATUS_DISCARDED)
        except TransitionConflict as exc:
            return _conflict(exc)
        if _is_htmx(request):
            return _tell(HttpResponse(""), "Draft discarded.")  # hx-swap=outerHTML removes the card
        return redirect("casework:detail", slug=slug, pk=case.pk)


# ---------------------------------------------------------------------------
# Visit capture + offline (item 4)
# ---------------------------------------------------------------------------
class VisitCaptureView(CommunityMixin, View):
    def get(self, request, slug):
        form = VisitForm(self.community, self.membership, self.contributable_cases())
        return render(
            request,
            "casework/visit.html",
            {"community": self.community, "form": form, "saved": request.GET.get("saved", "")},
        )

    def post(self, request, slug):
        form = VisitForm(self.community, self.membership, self.contributable_cases(), data=request.POST)
        if not form.is_valid():
            return render(request, "casework/visit.html", {"community": self.community, "form": form, "saved": ""})
        d = form.cleaned_data
        case = d["case"]
        if self._consent_frozen(case):
            return _forbidden("Consent was revoked — new notes are frozen.")
        note = CaseNote(
            case=case,
            author=self.membership,
            kind=d["kind"],
            occurred_at=d["occurred_at"],
            duration_minutes=d["duration_minutes"],
            location_kind=d["location_kind"],
            actions=d["actions"],
            aid_value_cents=form.aid_cents(),
            co_visitor=d["co_visitor"],
            client_uuid=d["client_uuid"] or None,
        )
        note.body = d["body"]
        saved_url = f"{reverse('casework:visit', kwargs={'slug': slug})}?saved={case.short_code}"
        try:
            with transaction.atomic():  # savepoint: the IntegrityError must not poison the request txn
                note.save()
        except IntegrityError:
            # client_uuid is globally unique. Scope the lookup to the authorized
            # case, like SyncView: an unscoped one would leak whether a uuid exists
            # in a case this visitor can't see. An identical resubmit is the ordinary
            # double-tap and stays idempotent; anything else — a bfcache Back that
            # restored a used uuid under edited text, or a collision with another
            # case — means this note was NOT stored, and saying "saved" would lose
            # the visitor's correction silently.
            existing = (
                CaseNote.objects.filter(client_uuid=note.client_uuid, case=case).first() if note.client_uuid else None
            )
            if existing is not None and same_words(existing.body or "", d["body"]):
                return redirect(saved_url)
            form.add_error(
                None,
                "This visit wasn't saved — a note was already sent from this device. "
                "Open the case and amend that note instead, so nothing you've written is lost.",
            )
            return render(
                request,
                "casework/visit.html",
                {"community": self.community, "form": form, "saved": ""},
                status=409,
            )
        if "finalize" in request.POST:
            note.transition_to(CaseNote.STATUS_FINAL)
            audit.emit("note.finalized", note, user=request.user, request=request)
        return redirect(f"{reverse('casework:visit', kwargs={'slug': slug})}?saved={case.short_code}")


class VisitManifestView(CommunityMixin, View):
    """Minimal offline case list: short codes + initials ONLY — never names,
    never bodies (design §3.6, deliberate deviation from the manual)."""

    def get(self, request, slug):
        # own_visit_cases(), not contributable_cases(): this endpoint is
        # reauth-exempt, so it must not enumerate community-wide standard cases
        # a coordinator has no concrete tie to (M-5 — minimal disclosure).
        cases = [
            {"id": str(c.id), "code": c.short_code, "initials": c.subject_person.initials}
            for c in self.own_visit_cases()[:50]
        ]
        resp = JsonResponse({"cases": cases})
        resp["Cache-Control"] = "private, max-age=0"
        return resp


class ServiceWorkerView(CommunityMixin, TemplateView):
    """Serves the SW from /c/<slug>/cases/visit/sw.js so its scope is
    naturally limited to the visit routes — it can never cache the rest
    of the app. Served as JavaScript: a SW delivered as text/html will not
    register in browsers."""

    template_name = "casework/sw.js"
    content_type = "application/javascript"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["community"] = self.community
        return ctx

    content_type = "text/javascript"


def same_words(kept, sent):
    """Whether a note that arrives a second time, under one number, is the note we have. A form sends its line breaks
    as two characters and a phone's queue sends them as one, so those don't count."""

    def plain(text):
        text = text.encode("utf-8", "replace").decode()  # half of a cut emoji, as SyncView writes it down
        return text.replace("\r\n", "\n").strip()[:8000]

    return plain(kept) == plain(sent)


@method_decorator(rate_limit("cw-sync", 30, 60, by="user"), name="post")
class SyncView(CommunityMixin, View):
    """POST /c/<slug>/cases/sync/ — idempotent by client_uuid (item 4)."""

    def post(self, request, slug):
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"error": "invalid JSON"}, status=400)
        # Valid JSON of another shape was a 500 (2026-10 bug hunt, L19).
        drafts = payload.get("drafts") if isinstance(payload, dict) else None
        if not isinstance(drafts, list):
            return JsonResponse({"error": 'expected {"drafts": [...]}'}, status=400)
        results = [self._one_at_a_time(request, slug, item) for item in drafts[:50]]
        return JsonResponse({"results": results, "author": str(request.user.pk)})

    def _one_at_a_time(self, request, slug, item):
        """One note, whole or not at all. The phone keeps its queue on an error and sends all of it again, so
        a note that broke the answer held up every note behind it for good (three ways by 2026-12-27)."""
        try:
            with transaction.atomic():
                return self._one(request, slug, item)
        except Exception:
            logger.exception("A queued visit note was not saved")
            return {"client_uuid": item.get("client_uuid"), "status": "error", "error": "not saved"}

    @staticmethod
    def _bounded_int(raw, hi):
        """(value, ok). None when absent/empty; ok=False for wrong-type,
        negative, or out-of-range (would DataError on Postgres)."""
        if raw in (None, ""):
            return None, True
        try:
            v = int(raw)
        except (ValueError, TypeError, OverflowError):
            return None, False
        return (v, True) if 0 <= v <= hi else (None, False)

    @staticmethod
    def _moment(raw):
        """When a queued note says it happened, or None when that can't be read or can't be right."""
        try:
            when = parse_datetime(raw.replace("Z", "+00:00"))
            if when is None:
                return None
            check_the_year(when)
        except (ValueError, ValidationError):
            return None
        return timezone.make_aware(when) if timezone.is_naive(when) else when

    def _sent_before(self, cu, existing, item):
        """The same note a second time is one note. Its author's other words under the same number are not in the
        case, so the phone keeps them and says so. (Words erased since are gone for good, and nobody is asked.)"""
        body = item.get("body")
        mine = existing.author_id == self.membership.pk and isinstance(body, str)
        if mine and existing.body is not None and not same_words(existing.body, body):
            return {"client_uuid": cu, "status": "error", "error": "sent before"}
        return {"client_uuid": cu, "status": "duplicate", "note_id": str(existing.pk)}

    def _one(self, request, slug, item):
        if not isinstance(item, dict):
            return {"client_uuid": None, "status": "error", "error": "invalid item"}
        raw_cu = item.get("client_uuid")
        if not raw_cu:
            return {"client_uuid": None, "status": "error", "error": "client_uuid required"}
        # Validate the uuid BEFORE any DB lookup: a non-empty malformed value
        # (e.g. "garbage", a number) would otherwise raise inside the ORM filter
        # and 500 the whole batch of sensitive visit notes.
        try:
            cu = str(uuid.UUID(str(raw_cu)))
        except (ValueError, TypeError, AttributeError):
            return {"client_uuid": None, "status": "error", "error": "invalid client_uuid"}
        # A queued draft names the account that wrote it (visit_offline.js). On a shared device
        # the next person to sign in must not file someone else's notes as their own (2026-10
        # bug hunt). A draft queued before drafts carried an author has none and is accepted;
        # the client no longer sends those, since nobody can tell whose they are.
        author = item.get("author")
        if author not in (None, "") and str(author) != str(request.user.pk):
            return {"client_uuid": cu, "status": "error", "error": "wrong_author"}
        # Same pre-validation as client_uuid above, and for the same reason: a
        # non-uuid case_id (a legacy short_code, a corrupted IndexedDB entry) makes
        # UUIDField raise django.core.exceptions.ValidationError — not ValueError or
        # TypeError — which escaped this except and 500'd the whole batch. The client
        # keeps the queue on failure and re-POSTs, so that wedges offline sync for good.
        try:
            case_pk = uuid.UUID(str(item.get("case_id")))
        except (ValueError, TypeError, AttributeError):
            return {"client_uuid": cu, "status": "error", "error": "unknown case"}
        try:
            case = CaseFile.objects.select_related("consent", "subject_person").get(
                pk=case_pk, community=self.community
            )
        except CaseFile.DoesNotExist:
            return {"client_uuid": cu, "status": "error", "error": "unknown case"}
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return {"client_uuid": cu, "status": "error", "error": "forbidden"}
        # Duplicate detection is scoped to the authorized case. client_uuid is
        # globally unique, so an unscoped lookup would leak (via note_id) whether a
        # uuid exists in a case the caller can't access — run it AFTER the gate.
        existing = CaseNote.objects.filter(client_uuid=cu, case=case).first()
        if existing:
            return self._sent_before(cu, existing, item)
        if self._consent_frozen(case):
            return {"client_uuid": cu, "status": "error", "error": "consent_revoked"}
        if case.status == "closed":
            return {"client_uuid": cu, "status": "error", "error": "case_closed"}

        body = item.get("body")
        if not isinstance(body, str) or not body.strip():
            return {"client_uuid": cu, "status": "error", "error": "body required"}
        # Half of a cut emoji can't be written down: it becomes a question mark, and the note still goes in.
        body = body.encode("utf-8", "replace").decode().strip()
        # occurred_at: absent → now() (client didn't capture a time); present but
        # unparseable/wrong-type → per-item error, NEVER a silent now() that would
        # corrupt the legal timestamp, mis-order the export, and defeat dup-detection.
        raw_occurred = item.get("occurred_at")
        if raw_occurred in (None, ""):
            occurred = timezone.now()
        elif not isinstance(raw_occurred, str):
            return {"client_uuid": cu, "status": "error", "error": "invalid occurred_at"}
        else:
            occurred = self._moment(raw_occurred)
            if occurred is None:
                return {"client_uuid": cu, "status": "error", "error": "invalid occurred_at"}
        raw_kind, raw_location = item.get("kind"), item.get("location_kind")
        kind = raw_kind if isinstance(raw_kind, str) and raw_kind in dict(CaseNote.KIND_CHOICES) else "visit"
        allowed_actions = {a for a, _ in CaseNote.ACTIONS}
        raw_actions = item.get("actions")
        actions = (
            [a for a in raw_actions if isinstance(a, str) and a in allowed_actions]
            if isinstance(raw_actions, list)
            else []
        )
        duration, ok = self._bounded_int(item.get("duration_minutes"), 32767)
        if not ok:
            return {"client_uuid": cu, "status": "error", "error": "invalid duration_minutes"}
        aid_cents, ok = self._bounded_int(item.get("aid_value_cents"), 2_147_483_647)
        if not ok:
            return {"client_uuid": cu, "status": "error", "error": "invalid aid_value_cents"}
        # Whoever came along, if the form would offer them. A name that can't go with it never costs the note.
        try:
            co_visitor = (
                people_to_name(self.community, self.membership).filter(pk=item.get("co_visitor") or None).first()
            )
        except (ValidationError, ValueError, TypeError):
            co_visitor = None

        note = CaseNote(
            case=case,
            author=self.membership,
            kind=kind,
            occurred_at=occurred,
            duration_minutes=duration,
            actions=actions,
            aid_value_cents=aid_cents,
            location_kind=raw_location
            if isinstance(raw_location, str) and raw_location in dict(CaseNote.LOCATION_CHOICES)
            else "home",
            co_visitor=co_visitor,
            client_uuid=cu,
        )
        note.body = body[:8000]
        try:
            with transaction.atomic():  # savepoint: an IntegrityError must not poison the batch txn
                note.save()
        except IntegrityError:  # replay race on the unique client_uuid
            # Scope to the authorized case — a cross-case collision must not leak
            # a foreign note's id (client_uuid is globally unique).
            existing = CaseNote.objects.filter(client_uuid=cu, case=case).first()
            if existing is None:
                return {"client_uuid": cu, "status": "error", "error": "duplicate client_uuid"}
            return self._sent_before(cu, existing, item)
        audit.emit("note.synced_offline", note, user=request.user, request=request, details={"client_uuid": str(cu)})
        if item.get("finalize", True):
            note.transition_to(CaseNote.STATUS_FINAL)
            audit.emit("note.finalized", note, user=request.user, request=request)
        return {
            "client_uuid": cu,
            "status": "created",
            "note_id": str(note.pk),
            "dup_warning": note.duplicate_suspects.exists(),
        }


# ---------------------------------------------------------------------------
# Follow-ups
# ---------------------------------------------------------------------------
class FollowUpCreateView(CommunityMixin, View):
    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if access.case_access(self.membership, case) < access.CONTRIBUTOR:
            return _forbidden("You can't add follow-ups to this case.")
        if self._consent_frozen(case):
            # §3.6: a follow-up's `detail` is envelope-encrypted subject narrative
            # (new PII), so it is frozen with notes/visits/amendments once consent
            # is revoked — the case can still be closed via status.
            return _forbidden("Consent was revoked — new follow-ups are frozen.")
        if case.status == "closed":
            return _conflict(CLOSED_CASE)
        form = FollowUpForm(self.community, self.membership, request.POST)
        if not form.is_valid():
            return _wrong_in(form)
        d = form.cleaned_data
        # An assignee who cannot open the case would be told its title and never be able to
        # see, complete or bump the follow-up (2026-10 bug hunt).
        if access.case_access(d["assigned_to"], case) == access.NONE:
            return _refuse("They can't open this case yet. Give them access first.")
        source = None
        if d.get("source_note"):
            source = CaseNote.objects.filter(pk=d["source_note"], case=case).first()
        fu = FollowUp(
            case=case,
            created_by=self.membership,
            assigned_to=d["assigned_to"],
            title=d["title"].strip(),
            due_date=d["due_date"],
            source_note=source,
        )
        if d.get("detail"):
            fu.detail = d["detail"]
        fu.save()
        audit.emit("followup.created", fu, user=request.user, request=request)
        if fu.assigned_to_id != self.membership.id:
            notify(
                fu.assigned_to.user,
                "followup_assigned",
                f"Follow-up on case {case.short_code}",
                fu.title,
                reverse("casework:followups-mine", kwargs={"slug": slug}),
            )
        if _is_htmx(request):
            return self.follow_up_row(request, fu, "Follow-up added.", fresh_form=True)
        return redirect("casework:detail", slug=slug, pk=case.pk)


class FollowUpStatusView(CommunityMixin, View):
    def post(self, request, slug, pk):
        fu = get_object_or_404(
            FollowUp.objects.select_related("case", "assigned_to"), pk=pk, case__community=self.community
        )
        # Current case access is required IN ADDITION to identity: a grant can be
        # revoked or expire after a follow-up is assigned, and the HTMX partial
        # below renders the sensitive FollowUp.detail. Mirror MyFollowUpsView's
        # re-check so a stale assignee can never pull a restricted case's PII.
        has_access = access.case_access(self.membership, fu.case) > access.NONE
        allowed = has_access and (
            fu.assigned_to_id == self.membership.id
            or fu.created_by_id == self.membership.id
            or access.is_admin(self.membership)
        )
        if not allowed:
            return _forbidden(
                "Only the assignee, creator, or an admin with current case access can update this follow-up."
            )
        new = request.POST.get("status", "")
        if new not in ("done", "cancelled"):
            return _refuse("Unknown status.")
        try:
            fu.transition_to(new)
        except TransitionConflict as exc:
            return _conflict(exc)
        audit.emit(f"followup.{new}", fu, user=request.user, request=request)
        if _is_htmx(request):
            return self.follow_up_row(request, fu, f"Follow-up {new}.")
        return redirect("casework:detail", slug=slug, pk=fu.case_id)


class MyFollowUpsView(CommunityMixin, View):
    def get(self, request, slug):
        assigned = (
            FollowUp.objects.filter(assigned_to=self.membership, status="open", case__community=self.community)
            .select_related("case")
            .order_by("due_date")
        )
        # Being the assignee is not, by itself, current authorization: access
        # to a case can be revoked or expire after a follow-up is assigned.
        # Re-check case_access() so a stale assignment never leaks case data.
        items = [fu for fu in assigned if access.case_access(self.membership, fu.case) > access.NONE]
        ctx = {
            "community": self.community,
            "membership": self.membership,
            "items": items,
            "today": timezone.localdate(),
        }
        if _is_htmx(request):
            return render(request, "casework/_followups_mine.html", ctx)
        return render(request, "casework/followups_mine.html", ctx)


# ---------------------------------------------------------------------------
# Grants / export / re-auth / validation
# ---------------------------------------------------------------------------
class GrantCreateView(CommunityMixin, View):
    def post(self, request, slug, pk):
        case = self.get_case(pk)
        if not (access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)):
            return _forbidden("Only an admin or the assignee can grant access.")
        # Revocation freeze (§3.6), as on handoff: a grant widens who can read the case, and the
        # subject has withdrawn. Revoking a grant (GrantRevokeView) stays open, since it narrows.
        if self._consent_frozen(case):
            return _forbidden("Consent was revoked — the case is frozen; access cannot be widened.")
        form = GrantForm(self.community, request.POST)
        if not form.is_valid():
            return _wrong_in(form)
        target = form.cleaned_data["member"]
        if target.pk == self.membership.pk:
            return _refuse("You already have access.")
        now = timezone.now()
        # An expired grant gives no access, yet it held the one-active-grant slot, so renewing a
        # cover arrangement was a 409 until someone revoked the dead one (2026-10 bug hunt, L20).
        for lapsed in CaseAccessGrant.objects.filter(
            case=case, member=target, revoked_at__isnull=True, expires_at__lte=now
        ):
            lapsed.revoked_at = now
            lapsed.save(update_fields=["revoked_at"])
            audit.emit("grant.revoked", lapsed, user=request.user, request=request, details={"reason": "expired"})
        try:
            with transaction.atomic():  # savepoint: an IntegrityError must not poison the request txn
                grant = CaseAccessGrant.objects.create(
                    case=case,
                    member=target,
                    role=form.cleaned_data["role"],
                    granted_by=self.membership,
                    reason=form.cleaned_data["reason"].strip(),
                    expires_at=form.cleaned_data["expires_at"],
                )
        except IntegrityError:
            return _conflict("That member already has an active grant.")
        audit.emit(
            "grant.granted",
            grant,
            user=request.user,
            request=request,
            details={"member": str(target.pk), "role": grant.role, "case": str(case.pk)},
        )
        # The reason stays on the grant, where a shred reaches it: a copy in the notification
        # outlived the case (2026-10 bug hunt, L17).
        notify(
            target.user,
            "case_grant",
            f"Access granted: case {case.short_code}",
            f"You have {grant.role} access to this case.",
            reverse("casework:detail", kwargs={"slug": slug, "pk": case.pk}),
        )
        if _is_htmx(request):
            self.call_by_name(grant.member)
            return render(
                request, "casework/_grant_row.html", {"community": self.community, "case": case, "grant": grant}
            )
        return redirect("casework:detail", slug=slug, pk=case.pk)


class GrantRevokeView(CommunityMixin, View):
    def post(self, request, slug, pk, grant_id):
        case = self.get_case(pk)
        if not (access.is_admin(self.membership) or access.is_case_assignee(self.membership, case)):
            return _forbidden("Only an admin or the assignee can revoke access.")
        grant = get_object_or_404(CaseAccessGrant, pk=grant_id, case=case)
        if grant.revoked_at:
            return _conflict("That grant is already revoked.")
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
        audit.emit(
            "grant.revoked",
            grant,
            user=request.user,
            request=request,
            details={"member": str(grant.member_id), "case": str(case.pk)},
        )
        if _is_htmx(request):
            return HttpResponse("")
        return redirect("casework:detail", slug=slug, pk=case.pk)


@method_decorator(rate_limit("cw-export", 10, 3600, by="user"), name="get")
class CaseExportView(CommunityMixin, View):
    def get(self, request, slug, pk):
        case = self.get_case(pk)
        if not access.is_admin(self.membership):
            return _forbidden("Exports are admin-only.")
        if not (case.consent_id and case.consent_is_active() and "case_export" in (case.consent.scope or [])):
            return _forbidden("No active consent covering export (case_export).")
        p = case.subject_person
        lines = [
            f"CASE EXPORT — {case.short_code}",
            f"Community: {self.community.name}",
            f"Exported: {timezone.now().isoformat()} by {request.user}",
            "",
            "SUBJECT",
            f"  Name: {p.display_name or '—'}",
            f"  Contact: {p.contact or '—'}",
            f"  DOB: {p.dob or '—'}",
            "",
            "CASE",
            f"  Status: {case.status} · Sensitivity: {case.sensitivity}",
            f"  Opened: {case.intake_date} by {case.opened_by.display_name}",
            f"  Assigned: {case.assigned_to.display_name if case.assigned_to else '—'}",
            f"  Primary needs: {', '.join(case.primary_needs) or '—'}",
            f"  Paper ref: {case.physical_ref or '—'}",
            f"  Summary: {case.summary or '—'}",
            "",
            "NOTES (finalized)",
        ]
        for n in case.notes.filter(status=CaseNote.STATUS_FINAL).order_by("occurred_at").select_related("author"):
            aid = f" · aid ${n.aid_value_cents / 100:.2f}" if n.aid_value_cents else ""
            lines += [
                # Local time with its zone: raw UTC moved every visit 5-6 hours and gave evening
                # visits the next day's date, in the one copy that leaves the system (L30).
                f"--- {timezone.localtime(n.occurred_at):%Y-%m-%d %H:%M %Z} · {n.kind} · {n.author.display_name}{aid}",
                f"    actions: {', '.join(n.actions) or '—'}",
                f"    {n.body or ''}",
            ]
        lines += ["", "FOLLOW-UPS"]
        for fu in case.followups.all():
            lines.append(f"  [{fu.status}] {fu.title} — due {fu.due_date}")
        audit.emit("case.exported", case, user=request.user, request=request, details={"scope": case.consent.scope})
        resp = HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="case-{case.short_code}.txt"'
        return resp


@method_decorator(rate_limit("cw-reauth", 5, 60, by="ip"), name="post")
class ReauthView(CommunityMixin, View):
    """4-hour sensitive-session confirmation (§3.8)."""

    def get(self, request, slug):
        return render(
            request,
            "casework/reauth.html",
            {"community": self.community, "form": ReauthForm(), "next": request.GET.get("next", "")},
        )

    def post(self, request, slug):
        form = ReauthForm(request.POST)
        if form.is_valid() and request.user.check_password(form.cleaned_data["password"]):
            mark_authenticated(request)
            back = way_back(request, request.POST.get("next") or request.GET.get("next"))
            return back or redirect("casework:list", slug=slug)
        form.add_error("password", "That password didn't match.")
        return render(
            request,
            "casework/reauth.html",
            {"community": self.community, "form": form, "next": request.POST.get("next", "")},
            status=200,
        )


class ValidateFieldView(CommunityMixin, View):
    """Inline HTMX validation of a box someone types in: its error list, empty when the words will do.

    Only the boxes the case page asks about. One that picks a person or a record gets no answer here,
    whatever was picked: who or what is on a list is for the page that shows the list to say.
    """

    TYPED = {("note", "body"): NoteForm, ("followup", "title"): FollowUpForm}

    def post(self, request, slug):
        which, field = request.POST.get("form", ""), request.POST.get("field", "")
        if (which, field) not in self.TYPED:
            return HttpResponse("", status=400)
        form = self.TYPED[which, field](self.community, self.membership, request.POST)
        return render(request, "casework/_field_errors.html", {"errors": form.errors.get(field, [])})
