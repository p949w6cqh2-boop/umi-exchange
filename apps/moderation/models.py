"""Community moderation — flags raised by members, reviewed by coordinators.

A platform holding vulnerable people must let a neighbor say "this isn't
right" and route that to a human the community already trusts (threat-model
follow-up; Jasiah Williams's P1, 2026-07-12). Flags reference their target the same
way the audit log does — type string + UUID — every model here has a UUID pk.
"""

import uuid

from django.db import models


class FlagQuerySet(models.QuerySet):
    def readable_by(self, member):
        """The reports `member` may read as a coordinator: their community's, but none about themself
        (founder's key 598). Every page and button that touches a report starts here."""
        return self.filter(community=member.community_id).exclude(about=member)


class Flag(models.Model):
    # "match" is only ever flagged automatically (its notes); members report needs, offers,
    # members and pages (apps.moderation.views.TARGET_MODELS).
    TARGET_CHOICES = [("need", "Need"), ("offer", "Offer"), ("member", "Member"), ("page", "Page"), ("match", "Match")]
    # What a member can pick when they raise a concern (FlagForm).
    REASON_CHOICES = [
        ("fake", "Seems fake or misleading"),
        ("unsafe", "Unsafe or threatening"),
        ("spam", "Spam or off-topic"),
        ("other", "Something else"),
    ]
    # Filed by the app itself, with no reporter: a post used a word on the review list
    # (apps.moderation.services.flag_listed_words; founder's decision 2026-10-12).
    AUTOMATIC_REASON_CHOICES = [("word_list", "Uses a word on the review list")]
    STATUS_CHOICES = [("open", "Open"), ("resolved", "Resolved"), ("dismissed", "Dismissed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("communities.Community", on_delete=models.CASCADE, related_name="flags")
    # None for an automatic flag: nobody reported it, so nobody is told it was reviewed.
    reporter = models.ForeignKey(
        "communities.Member", null=True, blank=True, on_delete=models.PROTECT, related_name="flags_raised"
    )
    target_type = models.CharField(max_length=12, choices=TARGET_CHOICES)
    target_id = models.UUIDField()
    # The person reported, or whoever posted what was. Kept on the row, so it holds after the post is
    # gone and if they are made a coordinator later. None for an automatic flag, and for a page, which
    # the coordinators write together.
    about = models.ForeignKey(
        "communities.Member", null=True, blank=True, on_delete=models.SET_NULL, related_name="flags_about"
    )
    reason = models.CharField(max_length=12, choices=REASON_CHOICES + AUTOMATIC_REASON_CHOICES)
    # Short, member-authored. The form coaches against names/private details;
    # the coordinator can see the flagged content itself. On an automatic flag it is the
    # listed word the post used.
    detail = models.CharField(max_length=500, blank=True)
    # What the post said, once it has been deleted while this was open (services.keep_copies; founder's
    # key 599). Emptied when the report is closed.
    kept = models.JSONField(null=True, blank=True)

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="open")
    resolved_by = models.ForeignKey(
        "communities.Member", null=True, blank=True, on_delete=models.SET_NULL, related_name="flags_resolved"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution = models.CharField(max_length=20, blank=True)  # hide / dismiss / keep / close / remove

    created_at = models.DateTimeField(auto_now_add=True)

    objects = FlagQuerySet.as_manager()

    class Meta:
        db_table = "moderation_flag"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["community", "status"], name="mod_flag_comm_status_idx"),
            models.Index(fields=["target_type", "target_id"], name="mod_flag_target_idx"),
        ]
        constraints = [
            # One OPEN flag per reporter per target — report once, not a pile-on.
            models.UniqueConstraint(
                fields=["reporter", "target_type", "target_id"],
                condition=models.Q(status="open"),
                name="mod_flag_one_open_per_reporter",
            ),
            # The same for automatic flags, which have no reporter (NULLs never collide in the
            # constraint above): a post edited or noted again waits in the queue once.
            models.UniqueConstraint(
                fields=["target_type", "target_id"],
                condition=models.Q(status="open", reporter__isnull=True),
                name="mod_flag_one_open_automatic",
            ),
        ]

    def __str__(self):
        return f"{self.get_reason_display()} · {self.target_type} · {self.status}"


class Block(models.Model):
    """One neighbor choosing not to be matched with or shown another.

    Member-initiated and preventative: it stops future matches between the two
    and hides each from the other on the board. It is NOT a recall — contact
    already revealed by a past accepted match is not taken back (§3.6 mental
    model: stops new, doesn't un-happen the past). Directed (blocker → blocked)
    for a clear "you blocked X" in the UI; enforcement is symmetric.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("communities.Community", on_delete=models.CASCADE, related_name="blocks")
    blocker = models.ForeignKey("communities.Member", on_delete=models.CASCADE, related_name="blocks_made")
    blocked = models.ForeignKey("communities.Member", on_delete=models.CASCADE, related_name="blocks_received")
    # Private to the blocker; never shown to the blocked person or the crowd.
    reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "moderation_block"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["blocker", "blocked"], name="mod_block_unique_pair"),
        ]
        indexes = [
            models.Index(fields=["community", "blocker"], name="mod_block_blocker_idx"),
            models.Index(fields=["community", "blocked"], name="mod_block_blocked_idx"),
        ]

    def __str__(self):
        return f"{self.blocker_id} ⊘ {self.blocked_id}"
