"""Offer model — umi:Offer entity."""

import uuid

from django.db import models
from django.utils import timezone


class Offer(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("matched", "Matched"),
        ("fulfilled", "Fulfilled"),
        ("withdrawn", "Withdrawn"),
        ("expired", "Expired"),  # past expires_at (apps.offers.tasks, spec §10.6)
    ]
    CONTACT_CHOICES = [("in_app", "In-app"), ("email", "Email"), ("phone", "Phone"), ("any", "Any")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    community = models.ForeignKey("communities.Community", on_delete=models.CASCADE, related_name="offers")
    offerer = models.ForeignKey("communities.Member", on_delete=models.CASCADE, related_name="offers")
    category = models.ForeignKey("communities.Category", on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    availability = models.JSONField(default=dict, blank=True)
    radius = models.IntegerField(null=True, blank=True, help_text="km; null=unlimited")
    # A general area, shown publicly like an ask's and never sent to a federated peer (#210).
    neighborhood = models.CharField(max_length=100, blank=True, default="")

    @property
    def radius_miles(self):
        """The radius as the offer form asked for it (#210); None means any distance."""
        from apps.communities.nearby import km_to_miles

        return km_to_miles(self.radius) if self.radius else None

    # Default "any" (was "in_app"), matching Need since 2026-07-12: with no in-app channel,
    # "in_app" made the connect moment a bare name. Offers were missed then (found 2026-10-29).
    # Existing offers keep the preference they were saved with; only new ones start here.
    contact_pref = models.CharField(max_length=10, default="any", choices=CONTACT_CHOICES)
    status = models.CharField(max_length=12, default="active", choices=STATUS_CHOICES)
    # Reversible coordinator action (moderation queue) — never a delete.
    moderation_hidden = models.BooleanField(default=False)
    # Set when its author left the community and leaving took it off the board (hidden, never
    # deleted). Coming back reposts nothing: the author puts it back or closes it
    # (LeftPostsView). Cleared when they do, or when a coordinator hides it, so their choice can
    # never undo a coordinator's (founder's decision 2026-10-12).
    hidden_on_leave_at = models.DateTimeField(null=True, blank=True)
    # Federation (Stage B): per-record opt-in, default OFF. See Need.share_scope.
    SHARE_CHOICES = [("local", "This community only"), ("federated", "Discoverable by linked communities")]
    share_scope = models.CharField(max_length=10, default="local", choices=SHARE_CHOICES)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    custom = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "offers_offer"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return f"/c/{self.community.slug}/offers/{self.id}/"

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timezone.timedelta(days=90)
        super().save(*args, **kwargs)
