"""Community, Member, and Category models — the organisational layer."""

import secrets
import string
import uuid

from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.text import slugify

DEFAULT_SETTINGS = {
    "auto_expire_days": 30,
    "timezone": "America/New_York",
    "neighborhood_mode": "optional",  # required | optional | hidden
    "notification_defaults": {"email_digest": "daily"},
}

DEFAULT_CATEGORIES = [
    ("\U0001f527", "Home Repair"),
    ("\U0001f697", "Transportation"),
    ("\U0001f35e", "Food"),
    ("\U0001f476", "Childcare"),
    ("\U0001f4da", "Tutoring"),
    ("\U0001f4bb", "Tech Help"),
    ("\U0001f30d", "Translation"),
    ("\U0001f33f", "Yard Work"),
    ("\U0001f91d", "Companionship"),
    ("\u2795", "Other"),
]


def generate_join_code():
    """8-char alphanumeric token. Uses a CSPRNG: join codes are auth tokens, so
    they must be unguessable. Collisions handled by unique constraint + retry."""
    chars = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(chars) for _ in range(8))


class Community(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    join_code = models.CharField(max_length=12, unique=True, default=generate_join_code)
    visibility = models.CharField(
        max_length=10,
        default="private",
        choices=[("public", "Public"), ("private", "Private"), ("unlisted", "Unlisted")],
    )
    # Shown in the public directory at /communities/ (name and description, never the code) only
    # when a coordinator or admin ticks it in settings. Off for every community until someone in
    # it chooses (docs/superpowers/specs/2026-12-16-community-directory-opt-in-design.md).
    listed = models.BooleanField(default=False)
    # Whether this community's coordinators and admins may make password reset codes. A code opens
    # the person's whole account while the role belongs to one community, so the role alone is not
    # enough: off until a superuser turns it on in /admin/, never from the community's own pages.
    resets_enabled = models.BooleanField(
        "password reset codes",
        default=False,
        help_text="Let this community's coordinators make password reset codes. "
        "Turn it on only for a community whose coordinators you know in person.",
    )
    settings = models.JSONField(default=dict)
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="created_communities"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "communities_community"
        verbose_name_plural = "communities"

    def __str__(self):
        return self.name

    # /c/create/ is the creation page: a community slugged "create" could never be reached.
    RESERVED_SLUGS = frozenset({"create"})

    def _free_slug(self):
        """A slug from the name that is non-empty, not reserved and not taken. A clashing,
        empty ("!!!") or reserved name used to fail the save with a 500 (2026-10 bug hunt)."""
        base = slugify(self.name)[:90] or "community"
        candidate, n = base, 1
        while candidate in self.RESERVED_SLUGS or Community.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
            n += 1
            candidate = f"{base}-{n}"
        return candidate

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        if not self.slug:
            self.slug = self._free_slug()
        if not self.settings:
            self.settings = DEFAULT_SETTINGS.copy()
        super().save(*args, **kwargs)
        if is_new:
            for i, (icon, name) in enumerate(DEFAULT_CATEGORIES):
                Category.objects.get_or_create(community=self, name=name, defaults={"icon": icon, "sort_order": i})

    def get_absolute_url(self):
        return f"/c/{self.slug}/"

    @property
    def auto_expire_days(self):
        return self.settings.get("auto_expire_days", 30)

    @property
    def neighborhood_mode(self):
        return self.settings.get("neighborhood_mode", "optional")

    @property
    def area_list(self):
        """The coordinator's own areas, in their order; empty means the area stays free text
        (apps/communities/areas.py, #210)."""
        return [a for a in (self.settings or {}).get("areas") or [] if isinstance(a, str) and a.strip()]

    @property
    def concerns_contact(self):
        """Who a neighbor can go to outside this site about a coordinator, in an admin's own words
        (Settings). Shown where a report about a coordinator would be written."""
        return (self.settings or {}).get("concerns_contact") or ""


class Member(models.Model):
    # "intake" is the narrow role (docs/specs/coordinator-roles.md): it can vouch and nothing else.
    # It is deliberately outside is_coordinator and every role__in=("coordinator", "admin") check.
    ROLE_CHOICES = [
        ("member", "Member"),
        ("intake", "Intake helper"),
        ("coordinator", "Coordinator"),
        ("admin", "Admin"),
    ]
    VOUCH_ROLES = ("coordinator", "admin", "intake")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="members")
    household = models.ForeignKey(
        "households.Household", null=True, blank=True, on_delete=models.SET_NULL, related_name="members"
    )
    role = models.CharField(max_length=15, default="member", choices=ROLE_CHOICES)
    display_name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    # When they chose to leave; empty again once they come back. Someone who left can still be
    # removed (so the code stops working for them), and undoing that must not put them back.
    left_at = models.DateTimeField(null=True, blank=True)
    # Moderation removal (distinct from a voluntary leave, which is is_active=False
    # with removed_at NULL). When removed_at is set, the join flow refuses to
    # silently reactivate the row — a removed member cannot walk back in on the
    # same code. Cleared by a coordinator reinstate (archive > delete).
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notification_prefs = models.JSONField(default=dict)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communities_member"
        unique_together = ["user", "community"]
        indexes = [models.Index(fields=["community", "is_active", "role"])]

    def __str__(self):
        return f"{self.display_name} @ {self.community.name}"

    @property
    def known_as(self):
        """What a list calls them: the board name, and when somebody else in it goes by the same one, the day they
        joined as well (apps/communities/names.py). Somebody no list has looked at is called by the board name."""
        return getattr(self, "_known_as", self.display_name)

    @property
    def is_coordinator(self):
        # NEVER add "intake" here. This one property gates moderation, member removal, hidden
        # content, the contact reveal, tags, resources, pages, federation oversight and casework;
        # widening it hands all of that to a role that exists to vouch (coordinator-roles.md).
        return self.role in ("coordinator", "admin")

    @property
    def can_vouch(self):
        """Mark a neighbor met in person as a real person. The intake helper's only power."""
        return self.role in self.VOUCH_ROLES

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def can_reset(self):
        """Issue a 15-minute reset code for a plain member of this community (A2). His ruling
        2026-09-30: coordinators and admins only; an intake helper never gets this. Since
        2026-12-23 also only where a superuser has turned codes on (Community.resets_enabled)."""
        return self.role in ("coordinator", "admin") and self.community.resets_enabled

    def come_back(self) -> bool:
        """Rejoin with the code after leaving, as a plain member. False when a coordinator has
        removed them, even a moment ago: the check and the change are one statement."""
        back = Member.objects.filter(pk=self.pk, is_active=False, removed_at__isnull=True).update(
            is_active=True, role="member", left_at=None
        )
        self.refresh_from_db(fields=["is_active", "role", "left_at", "removed_at"])
        return bool(back)

    def contact_dict(self, pref):
        """§8.2 contact shape: display name + only the channels `pref` opts into.
        Shared by match contact-revelation and coordinator oversight on need/offer detail."""
        info = {"display_name": self.display_name, "preference": pref}
        # Someone who left (or was removed) is no longer handed out: not to a coordinator, not to
        # an old match partner, and never a number they changed after leaving (bug hunt #8).
        if not self.is_active:
            info["left"] = True
            return info
        # A neighbor is handed this address to reach the member — so only an address
        # the member has PROVEN they read (#172). An unproven one may be someone else's.
        if pref in ("email", "any") and self.user.deliverable_email:
            info["email"] = self.user.deliverable_email
        if pref in ("phone", "any") and self.user.phone:
            info["phone"] = self.user.phone
        return info

    @classmethod
    def coordinating(cls, community_id):
        """Everyone who coordinates in this community now: they are in it, and their account is on."""
        return cls.objects.filter(
            community_id=community_id, is_active=True, user__is_active=True, role__in=("coordinator", "admin")
        )

    def contact_ways(self):
        """The contact preferences that would really reach this member, fullest first.

        Read off contact_dict, so a page never offers "phone" to someone with no number on their
        account, or "email" before the address is confirmed: either would hand over a bare name."""
        reach = self.contact_dict("any")
        ways = [pref for pref in ("email", "phone") if pref in reach]
        return [*(["any"] if len(ways) == 2 else []), *ways, "in_app"]

    @property
    def is_last_active_admin(self):
        """True if this is the only active admin — guards self-leave / demotion
        that would orphan the community with no admin. Read it under
        lock_admin_seats(), or two requests can both see another admin."""
        if self.role != "admin" or not self.is_active:
            return False
        return (
            not Member.objects.filter(community_id=self.community_id, role="admin", is_active=True)
            .exclude(pk=self.pk)
            .exists()
        )


class LastAdminError(Exception):
    """Leaving or a role change would leave the community with no admin."""


def lock_admin_seats(community_id):
    """Take the community's row lock for the rest of the transaction.

    Leaving and every role change take it before the last-admin check, so the check and the change
    are one step: two admins leaving at once both passed the check and left none (2026-10 bug
    hunt, L2). NO KEY, so the inserts that reference a community (a new ask, a new member) never
    wait on it.
    """
    Community.objects.select_for_update(no_key=True).filter(pk=community_id).first()


class Category(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=100)
    icon = models.CharField(max_length=50, default="\U0001f527")
    sort_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    # A request in this category keeps the asker's phone and email from the matched helper:
    # only coordinators see them (Communion at home, the founder's decision 2026-10-02).
    coordinators_only_contact = models.BooleanField(default=False)
    # Only a member holding this tag, verified, can be the helper here (the founder's key 402,
    # 2026-12-15: Childcare and Tutoring stay, and a helper "need tag"). Asking stays open to all.
    # PROTECT, so deleting the tag can never quietly lift the rule.
    required_tag = models.ForeignKey(
        "tags.Tag",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="required_by_categories",
        help_text="Only members holding this tag, verified by a coordinator, can offer or help in this category.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communities_category"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return f"{self.icon} {self.name}"

    def clean(self):
        super().clean()
        if self.required_tag_id and self.required_tag.community_id != self.community_id:
            raise ValidationError({"required_tag": "Pick a tag from this category's own community."})

    def helper_allowed(self, member):
        """Whether `member` may be the helper in this category: always, unless a tag is
        required, and then only with that tag verified (pending or self-claimed is not enough)."""
        if not self.required_tag_id:
            return True
        from apps.tags.models import MemberTag

        return MemberTag.objects.filter(member=member, tag_id=self.required_tag_id, status="verified").exists()

    def helper_refusal(self):
        """What a member without the required tag is told, wherever they try to help."""
        return f"Helping with {self.name} needs a verified {self.required_tag.label} tag. A coordinator can verify it."


class Resource(models.Model):
    """Coordinator-curated help beyond the board — the whole person (Lake 0's
    hands): where to turn for education, legal aid, mental health, benefits.
    Display-only links; nothing is fetched server-side. Archive, never delete."""

    CATEGORY_CHOICES = [
        ("education", "Education & tutoring"),
        ("legal", "Legal aid"),
        ("health", "Mental & physical health"),
        ("benefits", "Benefits & financial help"),
        ("food", "Food & essentials"),
        ("housing", "Housing & shelter"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="resources")
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, default="other")
    title = models.CharField(max_length=120)
    url = models.URLField(max_length=500)
    blurb = models.CharField(max_length=280, blank=True)
    added_by = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="resources_added")
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communities_resource"
        ordering = ["category", "sort_order", "title"]
        indexes = [models.Index(fields=["community", "is_active"], name="comm_resource_active_idx")]

    def __str__(self):
        return f"{self.title} ({self.get_category_display()})"


class Vouch(models.Model):
    """Someone trusted to vouch in THIS community met this person and vouched for them.

    Held per community on purpose (docs/specs/vouch-before-volunteer-reveal.md). Any coordinator
    can vouch for any account on the site, and anyone signed in can create a community and be its
    admin, so the site-wide User.verified_via == "coordinator" can be minted in a community nobody
    else is in. Only a vouch made in the asker's own community lets that asker's details reach a
    helper, offer or not (Match.get_contact_info_for; the founder's 17a)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="vouches")
    user = models.ForeignKey(django_settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vouches")
    vouched_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vouches_given",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communities_vouch"
        constraints = [models.UniqueConstraint(fields=["community", "user"], name="one_vouch_per_person_per_community")]

    def __str__(self):
        return f"Vouch for {self.user_id} in {self.community_id}"
