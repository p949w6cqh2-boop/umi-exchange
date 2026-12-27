"""
Match model — umi:Match entity.
Implements the protocol state machine (Section 4.3) with contact revelation (Section 8.2).
This is the most important model in the entire application.
"""

import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.formats import date_format

from apps.common.state import TransitionConflict

# How long the two can still see how to reach each other once a match is done (the founder's call, 2026-12-26, key
# 682). Long enough to say thank you or bring back the dish. The pages say "two weeks" in words.
CONTACT_STAYS = timedelta(weeks=2)


class Match(models.Model):
    """
    State machine transitions (UMI Protocol Section 4.3):
        proposed → accepted | cancelled | expired
        accepted → fulfilled | unfulfilled | cancelled
        fulfilled, unfulfilled, cancelled, expired → (terminal)
    """

    VALID_TRANSITIONS = {
        "proposed": ["accepted", "cancelled", "expired"],
        "accepted": ["fulfilled", "unfulfilled", "cancelled"],
        "fulfilled": [],
        "unfulfilled": [],
        "cancelled": [],
        "expired": [],
    }

    STATUS_CHOICES = [
        ("proposed", "Proposed"),
        ("accepted", "Accepted"),
        ("fulfilled", "Fulfilled"),
        ("unfulfilled", "Unfulfilled"),
        ("cancelled", "Cancelled"),
        ("expired", "Expired"),
    ]

    HELPER_CONTACT_CHOICES = [
        ("any", "Email or phone"),
        ("email", "Email"),
        ("phone", "Phone"),
        ("in_app", "Through a coordinator"),
    ]
    SHARED_HERE_CHOICES = [("any", "Email and phone"), ("email", "Email"), ("phone", "Phone")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    need = models.ForeignKey("needs.Need", on_delete=models.CASCADE, related_name="matches")
    offer = models.ForeignKey("offers.Offer", on_delete=models.SET_NULL, null=True, blank=True, related_name="matches")
    proposed_by = models.ForeignKey("communities.Member", on_delete=models.CASCADE, related_name="proposed_matches")
    status = models.CharField(max_length=12, default="proposed", choices=STATUS_CHOICES)
    notes = models.TextField(blank=True)
    rating = models.SmallIntegerField(null=True, blank=True)  # 1-5, coordinator only
    proposed_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Contact opens only after both people have said yes (the founder's call, 2026-10-06).
    # A helper who proposed their own offer, or volunteered directly, said yes by proposing
    # (helper_said_yes); these record the yeses a coordinator-brokered match still needs.
    asker_yes_at = models.DateTimeField(null=True, blank=True)
    helper_yes_at = models.DateTimeField(null=True, blank=True)
    # When a coordinator said "I told them", for a neighbor no email of ours reaches (waiting.py).
    # Never a yes: only the two people say that.
    asker_told_at = models.DateTimeField(null=True, blank=True)
    helper_told_at = models.DateTimeField(null=True, blank=True)
    # How the other person may reach a helper who volunteered with no offer posted; an offer carries
    # its own contact_pref, so with one this stays empty. Nullable on purpose: empty means "only a
    # name" (older matches, and every proposal from another community), and a release rolled back to
    # code that does not know the column can still write a match.
    helper_contact_pref = models.CharField(max_length=10, null=True, blank=True, choices=HELPER_CONTACT_CHOICES)
    # What each of the two added on the match page, for the other one alone (sharing.py): which kind, never the
    # number itself. On the match, because an ask and an offer go back on the board after a cancel, and the next
    # person would get what was meant for this one. Nullable for the same reason as above. None: never used.
    # Empty: used and taken back, so that sharing again doesn't send the other person a second notice.
    asker_shares = models.CharField(max_length=10, null=True, blank=True, choices=SHARED_HERE_CHOICES)
    helper_shares = models.CharField(max_length=10, null=True, blank=True, choices=SHARED_HERE_CHOICES)
    # A month after both said yes, the two of them are asked whether it is done (still_on.py, key 699). When the
    # notice for this time of asking went out, and when one of them last said "not yet". Nullable, as above.
    asked_if_done_at = models.DateTimeField(null=True, blank=True)
    not_yet_at = models.DateTimeField(null=True, blank=True)
    custom = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "matches_match"
        ordering = ["-proposed_at"]

    def __str__(self):
        return f"Match {self.id} ({self.status}): {self.need.title}"

    @property
    def helper_member(self):
        """The helping party: the offer's owner, or the direct volunteer who proposed."""
        return self.offer.offerer if self.offer is not None else self.proposed_by

    @property
    def asker_said_yes(self):
        return self.asker_yes_at is not None

    @property
    def helper_said_yes(self):
        """A helper who proposed the match themselves said yes by proposing it."""
        return self.helper_yes_at is not None or self.proposed_by_id == self.helper_member.id

    @property
    def said_yes_on(self):
        """The day both of them had said yes, in words. The year is there once it is another one."""
        day = timezone.localtime(self.accepted_at)
        return date_format(day, "F j" if day.year == timezone.localtime().year else "F j, Y")

    def record_yes(self, member):
        """Record `member`'s yes and return whether both people have now said it.

        Only the asker and the helper can say yes. A coordinator never says it for them
        (spec §4.1: coordinators must not consent on a member's behalf), so anyone else is
        refused. Saves only the yes; acceptance itself stays transition_to("accepted"),
        which the caller makes once this returns True.
        """
        if member.id == self.need.requester_id:
            if self.asker_yes_at is None:
                self.asker_yes_at = timezone.now()
                self.save(update_fields=["asker_yes_at"])
        elif member.id == self.helper_member.id:
            if not self.helper_said_yes:
                self.helper_yes_at = timezone.now()
                self.save(update_fields=["helper_yes_at"])
        else:
            raise ValidationError("Only the two people in a match can say yes to it.")
        return self.asker_said_yes and self.helper_said_yes

    def transition_to(self, new_status):
        """
        Enforce the protocol state machine. Raises ValidationError on an invalid
        transition, TransitionConflict (409) when the row moved since this instance
        was read. Cascades status changes to the linked need and offer.
        """
        snapshot = self.status
        with transaction.atomic():
            # Lock the row and re-read the committed status before validating.
            # MatchUpdateView locks first, but the unlocked callers (moderation
            # removal, federation revoke) hold snapshots that can be minutes old,
            # and the bare save() below would rewrite whatever landed in between —
            # cancelling a match somebody already fulfilled, or stranding the
            # need/offer at 'matched'. Same lock-and-recheck contract as
            # apps/common/state.py StateMachineMixin. Re-locking a row this
            # transaction already holds is a no-op, so the locking callers are
            # unaffected.
            current = Match.objects.select_for_update().filter(pk=self.pk).values_list("status", flat=True).first()
            if current is None:
                raise ValidationError("This match no longer exists.")
            if current != snapshot:
                raise TransitionConflict(
                    f"This match changed while you were viewing it (now '{current}'). Reload and try again.",
                    current=current,
                    target=new_status,
                )
            return self._apply_transition(current, new_status)

    def _apply_transition(self, old_status, new_status):
        valid = self.VALID_TRANSITIONS.get(old_status, [])
        if new_status not in valid:
            raise ValidationError(f"Cannot transition match from '{old_status}' to '{new_status}'.")

        self.status = new_status
        now = timezone.now()

        if new_status == "accepted":
            self.accepted_at = now
            # Cascade: need → matched, offer → matched
            self.need.status = "matched"
            self.need.save(update_fields=["status", "updated_at"])
            if self.offer:
                self.offer.status = "matched"
                self.offer.save(update_fields=["status", "updated_at"])

        elif new_status == "fulfilled":
            self.fulfilled_at = now
            self.need.status = "fulfilled"
            self.need.fulfilled_at = now
            self.need.save(update_fields=["status", "fulfilled_at", "updated_at"])
            if self.offer:
                self.offer.status = "fulfilled"
                self.offer.save(update_fields=["status", "updated_at"])

        elif new_status == "cancelled":
            self.cancelled_at = now
            # If cancelling from accepted, re-open need and offer
            if old_status == "accepted":
                self._reopen_need(now)
                if self.offer:
                    self.offer.reopen()

        elif new_status == "unfulfilled":
            self._reopen_need(now)
            if self.offer:
                self.offer.reopen()

        self.save()

    def _reopen_need(self, now):
        """Put the need back on the board. A need whose expiry passed while it was matched gets
        a fresh window; with its old date the hourly sweep expired it straight away (2026-10)."""
        self.need.status = "open"
        fields = ["status", "updated_at"]
        if self.need.expires_at <= now:
            self.need.expires_at = now + timezone.timedelta(days=self.need.community.auto_expire_days)
            fields.append("expires_at")
        self.need.save(update_fields=fields)

    def counterpart_member_for(self, member):
        """The other participant Member (the one whose contact is revealed to
        `member`), or None if `member` is not a participant. Mirrors the
        requester/offerer split in get_contact_info_for; used to hang the
        report/block-this-neighbor controls on the match detail page."""
        if member is None:
            return None
        requester = self.need.requester
        offering = self.offer.offerer if self.offer else self.proposed_by
        if requester == member:
            return offering
        if offering == member:
            return requester
        return None

    @property
    def contact_closes_at(self):
        """The moment a finished match stops showing contact. None while it isn't finished, or has no date."""
        if self.status != "fulfilled" or self.fulfilled_at is None:
            return None
        return self.fulfilled_at + CONTACT_STAYS

    @property
    def contact_open(self):
        """Whether anybody can be shown contact on this match now (§8.2): once both have said yes, until two weeks
        after it is done. Worked out each time a page opens. A job that closed it could fail and tell nobody."""
        closes = self.contact_closes_at
        return self.status == "accepted" or (closes is not None and timezone.now() < closes)

    def _contact_dict(self, member, pref):
        """The §8.2 shape (Member.contact_dict, shared with a coordinator's look at an ask or offer), without a
        number or an address that came after this match was done. It is then like anyone's who shares none."""
        info = member.contact_dict(pref)
        if self.status == "fulfilled" and self.fulfilled_at is not None:
            for way, since in (("phone", member.user.phone_changed_at), ("email", member.user.email_confirmed_at)):
                if since is not None and since > self.fulfilled_at:
                    info.pop(way, None)
        return info

    def _vouched_here(self, member):
        """Vouched for in person in THIS match's community, or holding a role there that vouches.

        Never the site-wide User.verified_via: an email link proves an inbox, not a person, and a
        "coordinator" mark can be minted in a community nobody else is in (communities.Vouch)."""
        if member.can_vouch:
            return True
        from apps.communities.models import Vouch

        return Vouch.objects.filter(community_id=self.need.community_id, user_id=member.user_id).exists()

    @staticmethod
    def _widest(*prefs):
        """The one preference that shares every way any of these does. So adding one never narrows another."""
        ways = [way for way in ("email", "phone") if way in prefs or "any" in prefs]
        return "any" if len(ways) == 2 else (ways or ["in_app"])[0]

    def shown_of(self, person, also=None):
        """What one of the two is shown of the other, `person`, before any block between them is looked at. With
        `also`, what it would be if `person` shared that way here as well: the share button asks this rule first,
        so it is never there for something the page wouldn't show."""
        if person == self.need.requester:
            return self._asker_as_shown_to(self.helper_member, also)
        own = self.offer.contact_pref if self.offer is not None else self.helper_contact_pref
        return self._contact_dict(self.helper_member, self._widest(own, self.helper_shares, also))

    def keeps_the_asker_from(self, helper):
        """Whether `helper` gets only the asker's name whatever the asker shares (_asker_as_shown_to)."""
        return self.need.category.coordinators_only_contact or not self._vouched_here(helper)

    def _asker_as_shown_to(self, helper, also=None):
        """The asker's side of the §8.2 reveal, as the helper gets it. One copy, so what the accept
        box says beforehand and what the page shows afterwards cannot disagree."""
        requester = self.need.requester
        # Communion at home (the founder's decision 2026-10-02, phone-codes.md): the asker's
        # number stays with the coordinators who arrange the visit; the helper sees the name.
        shared = self._widest(self.need.contact_pref, self.asker_shares, also)
        pref = "in_app" if self.need.category.coordinators_only_contact else shared
        shown = self._contact_dict(requester, pref)
        # A helper whom this community has not vouched for does not receive the asker's contact,
        # offer or not; a coordinator makes the introduction instead. Closes the gap
        # docs/ethics-and-safety.md names under "The stranger at the door"
        # (docs/specs/vouch-before-volunteer-reveal.md). Offers included on the founder's 17a
        # (2026-11-22): held for offer-less volunteers only, a stranger could post an offer and
        # propose it. Marked held only when it withholds something, so an asker who shares
        # nothing, or who left, keeps the usual line.
        if (shown.get("email") or shown.get("phone")) and not self._vouched_here(helper):
            held = self._contact_dict(requester, "in_app")
            held["vouch_pending"] = True
            return held
        return shown

    def what_a_yes_shares(self, viewer):
        """What the accept box may promise one of the two people, before either has the other's
        details. Words to choose between, never a detail, and never why the other person is held.

        `mine` is what the other person will get of the viewer's: "details"; "name", when the viewer
        shares no phone or email; "held", when they do but it waits for a coordinator; or
        "coordinators", when it never goes to whoever helps (communion at home). `theirs` is why the
        viewer will get only a name, when that is theirs to know: "vouch", until this community has
        vouched for them, or "coordinators". Otherwise it is empty.

        `overseen` is whether the coordinators can see the viewer's details too: what their own post shares,
        and never what they shared on the match page, which goes to the other person alone.
        """

        def reaches(info):
            return bool(info.get("email") or info.get("phone"))

        never_goes = self.need.category.coordinators_only_contact
        if viewer == self.need.requester:
            overseen = reaches(self._contact_dict(viewer, self.need.contact_pref))
            if not reaches(self._contact_dict(viewer, self._widest(self.need.contact_pref, self.asker_shares))):
                mine = "name"
            elif never_goes:
                mine = "coordinators"
            # Another community's helper is not vouched for here, and the asker's details still go
            # to them with the acceptance (apps/federation/outbox.py).
            elif getattr(self, "federated", None) is not None or reaches(self._asker_as_shown_to(self.helper_member)):
                mine = "details"
            else:
                mine = "held"
            return {"mine": mine, "theirs": "", "overseen": overseen}
        pref = self.offer.contact_pref if self.offer is not None else self.helper_contact_pref or "in_app"
        waits = "vouch" if self._asker_as_shown_to(viewer).get("vouch_pending") else ""
        return {
            "mine": "details" if reaches(self.shown_of(viewer)) else "name",
            "theirs": "coordinators" if never_goes else waits,
            "overseen": reaches(self._contact_dict(viewer, pref)),
        }

    def get_contact_info_for(self, requesting_member):
        """
        Contact revelation logic (UMI Protocol Section 8.2).
        Returns contact info ONLY if:
        1. The match is open for contact: accepted, or fulfilled less than two weeks ago (contact_open)
        2. Requesting member is a participant or a coordinator
        Returns None otherwise.

        Participants see the OTHER party's details. A coordinator (oversight)
        sees BOTH parties, exposed under a ``parties`` list on the returned dict
        while keeping the flat shape for backward compatibility.
        """
        if not self.contact_open:
            return None
        if requesting_member is None:
            return None
        from apps.moderation.services import is_blocked_between

        requester = self.need.requester
        requester_pref = self.need.contact_pref
        # The offering party is the offer owner, or — for an offer-less direct
        # volunteer match — the member who proposed it.
        if self.offer is not None:
            offering_member = self.offer.offerer
            offering_pref = self.offer.contact_pref
        else:
            offering_member = self.proposed_by
            offering_pref = self.helper_contact_pref or "in_app"

        is_requester = requester == requesting_member
        is_offerer = offering_member == requesting_member
        is_coordinator = requesting_member.is_coordinator

        if not (is_requester or is_offerer or is_coordinator):
            return None

        # Participants see the counterpart, and only the name once there is a block between them. What was
        # already seen cannot be taken back, and the match stands. The words are the ones for anyone who
        # shares only a name, so the page never says there is a block.
        if is_requester or is_offerer:
            if is_offerer and not is_requester:
                shown = self._asker_as_shown_to(requesting_member)
            else:
                shown = self.shown_of(offering_member) if offering_member else None
            # Last, after what either of them shared on the match page: a block always wins.
            if shown and offering_member and is_blocked_between(requester, offering_member):
                shown = {key: value for key, value in shown.items() if key not in ("email", "phone")}
                shown["preference"] = "in_app"
            return shown

        # Coordinator (not a participant): reveal both parties for oversight, except someone they share
        # a block with (the founder's call, 2026-10-13: another coordinator still sees them). The ask
        # and offer pages kept to that and this one did not. What is left out reads like anyone who
        # shares only a name, so the page never says there is a block.
        def overseen(person, pref, shared_here, other):
            info = self._contact_dict(person, "in_app" if is_blocked_between(requesting_member, person) else pref)
            # What someone shared on the match page is for the other person alone. A coordinator reads that it
            # was shared, because it changes whether there is a message to carry, and never what it was. It is
            # said whatever blocks there are, for the reason above.
            if shared_here:
                info["shared_with"] = other.display_name
            return info

        parties = [overseen(requester, requester_pref, self.asker_shares, offering_member)]
        if offering_member:
            parties.append(overseen(offering_member, offering_pref, self.helper_shares, requester))
        primary = dict(parties[0])
        primary["parties"] = parties
        return primary

    def coordinators_besides_the_two(self):
        """The coordinators here who aren't in this match, so one of them could carry a message.

        What the two of them read depends on whether there is one, and never on a block. A coordinator who
        shares a block with either is not asked (MatchUpdateView leaves them out), and words that changed with
        that would tell somebody about it.
        """
        from apps.communities.models import Member

        two = [person.pk for person in (self.need.requester, self.helper_member) if person is not None]
        return Member.coordinating(self.need.community_id).exclude(pk__in=two)

    def participants_seeing_only_a_name(self):
        """The participants whose §8.2 reveal is a bare name: no email, no phone, not left.

        The match page tells such a neighbor that a coordinator can pass a message along
        (templates/components/_contact_info_box.html), so the accept that produces one has to
        reach the coordinators too, or that sentence promises a person nobody has told.
        """
        seeing = []
        for participant in (self.need.requester, self.helper_member):
            if participant is None or participant in seeing:
                continue
            info = self.get_contact_info_for(participant)
            if info and not info.get("left") and not info.get("email") and not info.get("phone"):
                seeing.append(participant)
        return seeing


class OfferAsk(models.Model):
    """An asker asked an offer's owner to help with their need (the founder's key 156a).

    A notice and nothing more: no Match, no contact shared, the offer not bound. The offerer
    still proposes, so Protocol §8.6 stands. One row per need and offer, so the page can say
    "Asked" and a second tap sends nothing.
    """

    need = models.ForeignKey("needs.Need", on_delete=models.CASCADE, related_name="asks")
    offer = models.ForeignKey("offers.Offer", on_delete=models.CASCADE, related_name="asks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["need", "offer"], name="offer_ask_once_per_pair")]

    def __str__(self):
        return f"ask {self.need_id} -> {self.offer_id}"
