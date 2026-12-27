"""What test_every_page.py needs: every address there is, one of everything to open, and a way to read a page."""

import json
import re
import time
from datetime import timedelta
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import get_resolver
from django.utils import timezone

from apps.casework.middleware import SESSION_KEY, SESSION_USER_KEY
from apps.casework.models import CaseAccessGrant, CaseFile, FollowUp, WarmHandoff
from apps.communities.models import Category, Member, Resource, Vouch
from apps.matches.models import Match
from apps.moderation.models import Block, Flag
from apps.needs.models import Need
from apps.notifications.models import Notification
from apps.offers.models import Offer
from apps.pages.models import CommunityPage
from apps.people.models import Person
from apps.tags.models import MemberTag, Tag


def routes():
    """Every address of ours and the view behind it. Django's own admin looks after itself."""

    def walk(resolver, before=""):
        for entry in resolver.url_patterns:
            here = before + str(entry.pattern)
            if hasattr(entry, "url_patterns"):
                if not here.startswith("admin/"):
                    yield from walk(entry, here)
            else:
                yield here, entry.callback

    return sorted(walk(get_resolver()), key=lambda found: found[0])


# ── The town ──────────────────────────────────────────


def one_of_everything(w, note):
    """Adds to the casework world one of each thing an address can be about."""
    c, soon = w.community, timezone.now() + timedelta(days=20)
    for member in (w.admin, w.coordinator, w.coordinator2, w.plain, w.subject_member):
        Vouch.objects.create(community=c, user=member.user)
    rides = Category.objects.create(community=c, name="Rides", icon="x")
    Category.objects.create(community=c, name="Meals", icon="x")

    def need(who):
        return Need.objects.create(community=c, requester=who, category=rides, title="A ride", expires_at=soon)

    def offer(who):
        return Offer.objects.create(community=c, offerer=who, category=rides, title="My car", expires_at=soon)

    need_up = need(w.subject_member)
    w.need, w.offer = need(w.plain), offer(w.plain)
    offer(w.subject_member)
    w.new_match = Match.objects.create(need=need(w.subject_member), offer=offer(w.plain), proposed_by=w.plain)
    w.match = Match.objects.create(need=need(w.plain), offer=offer(w.subject_member), proposed_by=w.subject_member)
    Match.objects.filter(pk=w.match.pk).update(status="accepted")
    w.tag = MemberTag.objects.create(member=w.plain, tag=Tag.objects.create(community=c, slug="driver", label="Driver"))
    w.page = CommunityPage.objects.create(
        community=c, title="Safety", slug="safety", content_md="x", created_by=w.admin
    )
    w.report = Flag.objects.create(community=c, target_type="need", target_id=need_up.pk, reason="spam")
    Block.objects.create(community=c, blocker=w.subject_member, blocked=w.coordinator2)
    Resource.objects.create(community=c, title="Food bank", url="https://example.org", added_by=w.admin)
    for person in (w.admin_u, w.plain_u):
        Notification.objects.create(recipient=person, type="match_proposed", title="t", body="b")
    w.note = note
    w.follow_up = FollowUp.objects.create(
        case=w.case, created_by=w.admin, assigned_to=w.admin, title="Call", due_date=timezone.localdate()
    )
    # Whoever a case is handed to reads the hand-off first, and only then the case: the others see the case itself.
    w.handoff = WarmHandoff.objects.create(case=w.case, from_member=w.coordinator, to_member=w.coordinator2)
    w.grant = CaseAccessGrant.objects.create(case=w.case, member=w.coordinator2, granted_by=w.admin, reason="r")
    return w


def more_of_everything(w, how_many):
    """`how_many` more rows on every list there is."""
    c, now = w.community, timezone.now()
    soon, rides, start = now + timedelta(days=20), Category.objects.filter(community=c).first(), Member.objects.count()
    User = get_user_model()  # noqa: N806
    cook, _ = Tag.objects.get_or_create(community=c, slug="cook", label="Cook")
    for i in range(start, start + how_many):
        user = User.objects.create(username=f"neighbor{i}", password="!", verified_at=now)
        member = Member.objects.create(user=user, community=c, display_name=f"Neighbor {i}")
        Vouch.objects.create(community=c, user=user)
        up = {"community": c, "category": rides, "expires_at": soon}
        need = Need.objects.create(requester=member, title=f"Ask {i}", **up)
        offer = Offer.objects.create(offerer=member, title=f"Offer {i}", **up)
        mine, my_offer = (
            Need.objects.create(requester=w.plain, title=f"Mine {i}", **up),
            Offer.objects.create(offerer=w.plain, title=f"My offer {i}", **up),
        )
        Match.objects.create(need=mine, offer=offer, proposed_by=member)
        Match.objects.create(need=need, offer=my_offer, proposed_by=w.plain)
        for person in (w.admin_u, w.plain_u):
            Notification.objects.create(recipient=person, type="match_proposed", title=f"t{i}", body="b")
        Flag.objects.create(community=c, reporter=member, target_type="need", target_id=need.pk, reason="spam")
        MemberTag.objects.create(member=member, tag=cook, status="pending")
        Resource.objects.create(community=c, title=f"Place {i}", url="https://example.org", added_by=w.admin)
        page = CommunityPage.objects.create(
            community=c, title=f"Page {i}", slug=f"page-{i}", content_md="x", created_by=w.admin, status="published"
        )
        Flag.objects.create(community=c, reporter=member, target_type="page", target_id=page.pk, reason="spam")
        person = Person(created_in_community=c, created_by=w.admin)
        person.display_name = f"Person {i}"
        person.save()
        case = CaseFile.objects.create(
            community=c,
            subject_person=person,
            opened_by=w.admin,
            assigned_to=w.admin,
            consent=w.consent,
            sensitivity=CaseFile.SENS_STANDARD,
        )
        FollowUp.objects.create(
            case=case, created_by=w.admin, assigned_to=w.admin, title=f"Call {i}", due_date=timezone.localdate()
        )


def address(route, w):
    """A real address for this route. A piece it doesn't know is a KeyError: say here what that piece is."""
    about = (
        ("c/<slug:slug>/cases/followups/", w.follow_up),
        ("c/<slug:slug>/cases/", w.case),
        ("c/<slug:slug>/moderation/", w.report),
        ("c/<slug:slug>/tags/", w.tag),
        ("c/<slug:slug>/p/", w.page),
        ("c/<slug:slug>/needs/", w.need),
        ("c/<slug:slug>/offers/", w.offer),
        ("c/<slug:slug>/matches/<uuid:pk>/update", w.new_match),
        ("c/<slug:slug>/matches/", w.match),
        ("consent/", w.consent),
    )
    pieces = {
        "slug": w.community.slug,
        "pk": next((thing.pk for start, thing in about if route.startswith(start)), None) or w.need.pk,
        "page_slug": w.page.slug,
        "note_id": w.note.pk,
        "grant_id": w.grant.pk,
        "handoff_id": w.handoff.pk,
        "token": "set-password",
        "uidb64": "MQ",
    }
    return "/" + re.sub(r"<(?:\w+:)?(\w+)>", lambda piece: str(pieces[piece[1]]), route)


def browser(user, last_number=1):
    """Somebody signed in, with the case notes open to them if they have any. None is somebody signed out."""
    client = Client(REMOTE_ADDR=f"10.0.{last_number // 250}.{last_number % 250 + 1}", raise_request_exception=False)
    if user is not None:
        client.force_login(user)
        session = client.session
        session[SESSION_KEY], session[SESSION_USER_KEY] = time.time(), str(user.pk)
        session.save()
    return client


# ── Reading a page ────────────────────────────────────


class Page(HTMLParser):
    """`forms`: what each form on the page would send, by address. `nameless`: the boxes without a name.
    `plain`: the boxes nobody gave a look.

    A name is what a screen reader says when somebody lands on the box: a label tied to it, a label around
    it, or an aria-label. A placeholder isn't one, because it is gone once you type.

    A plain box has no edge here (the site's styles take the browser's away): white on a white card, and as
    wide as it likes on a phone. The little squares and circles are the browser's own and always show, and
    nobody is meant to find the box that catches robots."""

    NOT_BOXES = {"hidden", "submit", "button", "image", "reset"}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.forms, self._boxes, self._tied = {}, [], set()
        self._form = self._select = self._label = None
        self.feed(html)

    @property
    def nameless(self):
        return [box["what"] for box in self._boxes if not box["named"] and box["id"] not in self._tied]

    @property
    def plain(self):
        return [box["what"] for box in self._boxes if not box["dressed"]]

    def handle_starttag(self, tag, attrs):
        at = {name: value or "" for name, value in attrs}
        if at.get("hx-post") and tag != "form":
            try:
                sends = json.loads(at.get("hx-vals") or "{}")
            except ValueError:
                sends = {}
            self.forms.setdefault(("post", at["hx-post"]), {}).update({k: str(v) for k, v in sends.items()})
        if tag == "form":
            how = "post" if at.get("hx-post") else at.get("method", "get").lower()
            self._form = self.forms.setdefault((how, at.get("hx-post") or at.get("action", "")), {})
        elif tag == "label":
            self._label = {"for": at.get("for"), "words": "", "around": []}
        elif tag in ("input", "select", "textarea"):
            self._box(tag, at)
        elif tag == "option" and self._select and ("selected" in at or not self._form.get(self._select)):
            self._form[self._select] = at.get("value", "")
        elif tag == "button" and at.get("name") and self._form is not None:
            self._form.setdefault(at["name"], at.get("value", ""))

    def _box(self, tag, at):
        name, kind = at.get("name"), at.get("type", "text") if tag == "input" else tag
        if self._form is not None and name:
            if kind not in ("radio", "checkbox"):
                self._form.setdefault(name, at.get("value", "") or ("words" if tag == "textarea" else ""))
            elif "checked" in at or name not in self._form:
                self._form[name] = at.get("value", "on")
            self._select = name if tag == "select" else None
        if kind not in self.NOT_BOXES:
            said = any(at.get(word, "").strip() for word in ("aria-label", "aria-labelledby", "title"))
            box = {"what": f"{kind} {name or at.get('id') or '?'}", "id": at.get("id"), "named": said}
            shows_anyway = kind in ("checkbox", "radio") or at.get("tabindex") == "-1"
            box["dressed"] = shows_anyway or bool(at.get("class", "").strip())
            self._boxes.append(box)
            if self._label:
                self._label["around"].append(box)

    def handle_data(self, words):
        if self._label and not self._select:
            self._label["words"] += words

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        elif tag == "select":
            self._select = None
        elif tag == "label" and self._label:
            if self._label["words"].strip():
                self._tied.add(self._label["for"] or "")
                for box in self._label["around"]:
                    box["named"] = True
            self._label = None
