"""
Django forms for casework (design §3.6/§3.7). All forms work as plain POSTs
(no-JS fallback); HTMX adds inline validation via casework:validate.
"""

from datetime import timedelta

from django import forms
from django.db.models import Prefetch
from django.utils import timezone
from django.utils.formats import date_format

from apps.common.dates import FIRST_YEAR, LAST_YEAR, check_the_year
from apps.communities.models import Member
from apps.communities.names import by_name, tell_apart
from apps.consent.models import Consent
from apps.moderation.services import blocked_member_ids
from apps.people.models import Person

from . import access
from .models import CaseFile, CaseNote

PRIMARY_NEEDS = [
    ("food", "Food"),
    ("rent", "Rent"),
    ("utilities", "Utilities"),
    ("transportation", "Transportation"),
    ("medical", "Medical"),
    ("clothing", "Clothing"),
    ("other", "Other"),
]

# The browser holds the year to the same span, and says so in the person's own language.
DATETIME_LOCAL = dict(
    widget=forms.DateTimeInput(
        attrs={"type": "datetime-local", "min": f"{FIRST_YEAR}-01-01T00:00", "max": f"{LAST_YEAR}-12-31T23:59"},
        format="%Y-%m-%dT%H:%M",
    ),
    input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"],
    validators=[check_the_year],
)
A_DAY = dict(
    widget=forms.DateInput(
        attrs={"type": "date", "min": f"{FIRST_YEAR}-01-01", "max": f"{LAST_YEAR}-12-31"}, format="%Y-%m-%d"
    ),
    validators=[check_the_year],
)


def _consent_is_active(c: Consent) -> bool:
    if getattr(c, "status", "active") != "active" or c.revoked_at:
        return False
    return not (c.expires_at and c.expires_at <= timezone.now())


class _InOrder(forms.models.ModelChoiceIterator):
    """Everybody at once, in the order the field puts them."""

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ("", self.field.empty_label)
        for who in self.field.in_order(self.queryset):
            yield self.choice(who)


class PersonField(forms.ModelChoiceField):
    """A list of people, by the name each of them has on the board."""

    iterator = _InOrder
    in_order = staticmethod(by_name)  # all at once, so two people with one name can be told apart

    def label_from_instance(self, member):
        return member.known_as  # str() adds the community, the same one for all, and looks it up each time


class SubjectField(forms.ModelChoiceField):
    """Somebody who has been here before: what the case list calls them, and their cases, the newest first."""

    iterator = _InOrder

    @staticmethod
    def in_order(people):
        cases = Prefetch("case_files", CaseFile.objects.order_by("-intake_date", "-created_at"))
        return sorted(people.prefetch_related("consents_about", cases), key=lambda p: access.short_name(p).casefold())

    def label_from_instance(self, person):
        codes = [case.short_code for case in person.case_files.all()]
        added = date_format(timezone.localtime(person.created_at), "M j, Y")
        which = f"case{'s' if len(codes) > 1 else ''} {', '.join(codes)}" if codes else f"no case yet, added {added}"
        return f"{access.short_name(person)} · {which}"


class ConsentField(forms.ModelChoiceField):
    """What somebody here agreed to by themselves. Never by their username: it can be an address or a number."""

    iterator = _InOrder

    def in_order(self, consents):
        return sorted(consents, key=lambda consent: self.label_from_instance(consent).casefold())

    def set_up(self, community, user_ids):
        """Only what these people gave this community, for its case records."""
        given = Consent.objects.filter(participant_id__in=user_ids, status="active", revoked_at__isnull=True)
        ours = [
            consent.pk
            for consent in given
            if consent.covers(grantee_type="community", grantee_id=community.pk, scopes=("case_records",))
            and (consent.grantee_id or consent.granted_to == community.name)  # an old one names us only in words
        ]
        self.names = {m.user_id: m.known_as for m in tell_apart(community.members.filter(is_active=True))}
        self.queryset = given.filter(pk__in=ours)

    def label_from_instance(self, consent):
        agreed = date_format(timezone.localtime(consent.granted_at), "M j, Y")
        return f"{self.names.get(consent.participant_id, 'Somebody who has left')}, agreed {agreed}"


class CaseworkForm(forms.Form):
    """Its boxes get the site's own look. Drawn plain they have no edge at all, white on a white card."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.RadioSelect, forms.HiddenInput)):
                field.widget.attrs.setdefault("class", "umi-input")


class CaseCreateForm(CaseworkForm):
    """Open a case: pick/create the person + the consent gate (§3.6)."""

    person = SubjectField(
        queryset=Person.objects.none(), required=False, label="Existing person", empty_label="— choose —"
    )
    new_person_name = forms.CharField(required=False, max_length=200, label="…or new person: full name")
    new_person_contact = forms.CharField(required=False, max_length=200, label="Contact (phone or email)")

    assigned_to = PersonField(queryset=Member.objects.none(), required=False, label="Assign to")
    sensitivity = forms.ChoiceField(
        choices=[("standard", "Standard"), ("restricted", "Restricted (admins + named people only)")],
        initial="restricted",
        help_text=(
            "Restricted is the safe default. Choose Standard only when the case carries no "
            "domestic-violence or other safety risk — every coordinator can read a standard case."
        ),
    )
    primary_needs = forms.MultipleChoiceField(
        choices=PRIMARY_NEEDS, required=False, widget=forms.CheckboxSelectMultiple
    )
    intake_date = forms.DateField(initial=timezone.localdate, **A_DAY)
    physical_ref = forms.CharField(required=False, max_length=100, label="Paper file reference")
    summary = forms.CharField(required=False, max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))

    CONSENT_MODES = [
        ("existing", "Use an existing digital consent"),
        ("record", "Record verbal or paper consent now"),
        ("emergency", "Emergency: open without consent (audited)"),
    ]
    consent_mode = forms.ChoiceField(choices=CONSENT_MODES, widget=forms.RadioSelect, initial="record")
    existing_consent = ConsentField(queryset=Consent.objects.none(), required=False, empty_label="— choose —")
    # values must be a subset of Consent.METHOD_CHOICES — a paper form is
    # "written" consent; objects.create() would store anything else unvalidated
    record_method = forms.ChoiceField(choices=[("verbal", "Verbal"), ("written", "Paper (filed)")], required=False)
    include_export = forms.BooleanField(required=False, label="Consent also covers data export (case_export)")
    emergency_justification = forms.CharField(required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, community, member, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.community, self.member = community, member
        # An erased person (apps/people/erasure.py) is not offered: a new case would hang off a record
        # with no name. Intake names everyone it creates, so only an erasure leaves this empty.
        persons = Person.objects.filter(
            created_in_community=community, merged_into__isnull=True, display_name_enc__isnull=False
        )
        if not access.is_admin(member):
            # Only people whose every case this member can open. Picking anyone else opens a
            # fresh case that shows their name, which is how a coordinator locked out of a
            # restricted case could learn who it is about (2026-10 bug hunt). The queryset is
            # also what validates a POST, so a hand-built submit is refused the same way.
            hidden = {
                case.subject_person_id
                for case in CaseFile.objects.filter(community=community)
                if access.case_access(member, case) < access.CONTRIBUTOR
            }
            persons = persons.exclude(pk__in=hidden)
        self.fields["person"].queryset = persons
        self.fields["assigned_to"].queryset = Member.objects.filter(
            community=community, is_active=True, role__in=("coordinator", "admin")
        )
        # Only somebody in that list can be the one who agreed (check_consent_choice), so nobody else is named here.
        them = Member.objects.filter(community=community, is_active=True, user__in=persons.values("linked_user"))
        self.fields["existing_consent"].set_up(community, them.values_list("user_id", flat=True))

    def clean(self):
        data = super().clean()
        person, new_name = data.get("person"), (data.get("new_person_name") or "").strip()
        if bool(person) == bool(new_name):
            raise forms.ValidationError("Choose an existing person OR enter a new person's name (not both).")

        check_consent_choice(self, data, person)
        if data.get("consent_mode") == "emergency":
            if len((data.get("emergency_justification") or "").strip()) < 10:
                self.add_error("emergency_justification", "A brief justification is required (audited).")
        return data


def check_consent_choice(form, data, person):
    """The consent checks opening a case makes, shared with recording consent on an emergency case
    afterwards (spec §3.7-3.8, L26): an existing digital consent must be active, cover case records
    and belong to this person; consent written down must say how it was given."""
    mode = data.get("consent_mode")
    if mode == "existing":
        consent = data.get("existing_consent")
        if not consent:
            form.add_error("existing_consent", "Pick the consent record.")
        elif not _consent_is_active(consent):
            form.add_error("existing_consent", "That consent is not active.")
        elif "case_records" not in (consent.scope or []):
            form.add_error("existing_consent", "That consent does not cover case records.")
        elif person and person.linked_user_id:
            if consent.participant_id != person.linked_user_id:
                form.add_error("existing_consent", "That consent belongs to a different person.")
        else:
            form.add_error("existing_consent", "This person has no account — record verbal/paper consent instead.")
    elif mode == "record":
        if not data.get("record_method"):
            form.add_error("record_method", "How was consent given?")


class RecordConsentForm(CaseworkForm):
    """Record consent on a case opened in an emergency (spec §3.7-3.8; the founder's call,
    2026-10-13, bug hunt L26): the choices opening a case offers, without the emergency one."""

    CONSENT_MODES = [
        ("existing", "Use their own digital consent"),
        ("record", "Write down verbal or paper consent now"),
    ]
    consent_mode = forms.ChoiceField(choices=CONSENT_MODES, widget=forms.RadioSelect, initial="record")
    existing_consent = ConsentField(queryset=Consent.objects.none(), required=False, empty_label="— choose —")
    record_method = forms.ChoiceField(choices=[("verbal", "Verbal"), ("written", "Paper (filed)")], required=False)
    include_export = forms.BooleanField(required=False, label="Consent also covers data export (case_export)")

    def __init__(self, person, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        # Only this person's own active consents: the case is about them, so nobody else's is offered.
        linked = getattr(person, "linked_user_id", None)
        if linked:
            self.fields["existing_consent"].set_up(person.created_in_community, [linked])

    def clean(self):
        data = super().clean()
        check_consent_choice(self, data, self.person)
        return data


def people_to_name(community, member):
    """Who `member` may pick from a list of people here: everyone, less anybody with a block between the
    two of them. A coordinator keeps the whole list, as on the board."""
    people = Member.objects.filter(community=community, is_active=True)
    return people if access.is_coordinator(member) else people.exclude(pk__in=blocked_member_ids(member))


class NoteForm(CaseworkForm):
    """The 3-minute note/visit form (design §3.6). Plain POST works without JS."""

    kind = forms.ChoiceField(choices=CaseNote.KIND_CHOICES[:4], initial="visit")
    occurred_at = forms.DateTimeField(initial=timezone.now, label="When", **DATETIME_LOCAL)
    duration_minutes = forms.IntegerField(required=False, min_value=1, max_value=600, label="Minutes")
    location_kind = forms.ChoiceField(choices=CaseNote.LOCATION_CHOICES, initial="home", label="Where")
    actions = forms.MultipleChoiceField(
        choices=CaseNote.ACTIONS, required=False, widget=forms.CheckboxSelectMultiple, label="Quick actions"
    )
    aid_amount = forms.DecimalField(required=False, min_value=0, max_digits=8, decimal_places=2, label="Aid value ($)")
    co_visitor = PersonField(queryset=Member.objects.none(), required=False, label="Co-visitor")
    body = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "What happened, what was agreed…"}),
        max_length=8000,
        label="Notes",
    )
    client_uuid = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, community, member, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["co_visitor"].queryset = people_to_name(community, member)

    def aid_cents(self):
        amt = self.cleaned_data.get("aid_amount")
        return int(amt * 100) if amt is not None else None


class VisitForm(NoteForm):
    """Visit-capture page variant: adds the case picker."""

    case = forms.ModelChoiceField(queryset=None, empty_label="Choose a case")

    def __init__(self, community, member, case_qs, *args, **kwargs):
        super().__init__(community, member, *args, **kwargs)
        self.fields["case"].queryset = case_qs
        if not case_qs.exists():
            # Nothing here for them to write about, so nobody to name. The page itself stays open to any
            # member: notes saved on their phone with no signal wait there to be sent.
            self.fields["co_visitor"].queryset = Member.objects.none()
        self.fields["case"].label_from_instance = lambda c: f"{c.short_code} · {c.subject_person.initials}"
        # field order: case first
        self.order_fields(["case", *[n for n in self.fields if n != "case"]])


class FollowUpForm(CaseworkForm):
    title = forms.CharField(
        max_length=200, help_text="Keep it non-sensitive — no names (e.g. “Check in re: utility bill”)."
    )
    detail = forms.CharField(
        required=False,
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Sensitive detail goes here (encrypted).",
    )
    due_date = forms.DateField(label="Due", **A_DAY)
    assigned_to = PersonField(queryset=Member.objects.none())
    source_note = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, community, member, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = people_to_name(community, member)
        self.fields["due_date"].initial = timezone.localdate() + timedelta(days=7)


class AssignForm(CaseworkForm):
    to_member = PersonField(queryset=Member.objects.none(), label="Hand off to")
    summary = forms.CharField(
        min_length=10,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "What the incoming visitor needs to know first…"}),
        label="Handoff summary (required — it becomes their first screen)",
    )

    def __init__(self, community, exclude_member=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Member.objects.filter(community=community, is_active=True, role__in=("coordinator", "admin"))
        if exclude_member is not None:
            qs = qs.exclude(pk=exclude_member.pk)
        self.fields["to_member"].queryset = qs


class GrantForm(CaseworkForm):
    member = PersonField(queryset=Member.objects.none())
    role = forms.ChoiceField(choices=[("viewer", "Viewer (read only)"), ("contributor", "Contributor (can add notes)")])
    # Plain text, unlike the notes: it asks for no names or circumstances (2026-10 bug hunt, L17).
    reason = forms.CharField(
        max_length=200,
        help_text="Why this person needs access, with no names or circumstances. It is not encrypted.",
        widget=forms.TextInput(attrs={"placeholder": "Covering the visits this month"}),
    )
    expires_at = forms.DateTimeField(required=False, label="Expires", **DATETIME_LOCAL)

    def __init__(self, community, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.filter(community=community, is_active=True)


class ReauthForm(CaseworkForm):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"autofocus": True, "autocomplete": "current-password"})
    )
