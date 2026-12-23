"""His key 467 (2026-12-23): the privacy page promised erasure and nothing erased an account."""

import json
from io import StringIO

import pytest
from cryptography.fernet import Fernet
from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import CharField, JSONField, TextField

from apps.audit.models import AuditLog
from apps.holds.models import LegalHold
from apps.moderation.models import Block, Flag
from apps.notifications.models import Notification
from apps.people.models import Person
from tests.conftest import (
    CategoryFactory,
    CommunityFactory,
    MatchFactory,
    MemberFactory,
    NeedFactory,
    OfferFactory,
)

pytestmark = pytest.mark.django_db

MARK = "Zebulon"  # in every field this person could have filled in


@pytest.fixture(autouse=True)
def _keys(settings):
    settings.ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.BLIND_INDEX_KEY = Fernet.generate_key().decode()


@pytest.fixture
def world():
    community = CommunityFactory()
    category = CategoryFactory(community=community)
    helper = MemberFactory(community=community, display_name="Ruth")
    coordinator = MemberFactory(community=community, role="coordinator", display_name="Anne")
    leaver = MemberFactory(community=community, display_name=f"{MARK} Smith")
    user = leaver.user
    user.username, user.email, user.phone = f"{MARK}1", f"{MARK}@example.com", "555-0100"
    user.first_name = user.last_name = MARK
    user.postal_code = "19122"
    user.save()
    common = {"community": community, "category": category}
    need = NeedFactory(requester=leaver, title=f"{MARK} needs a ride", description=MARK, neighborhood=MARK, **common)
    need.on_behalf_of_name = MARK
    need.save()
    offer = OfferFactory(offerer=leaver, title=f"{MARK} can cook", description=MARK, **common)
    match = MatchFactory(need=need, offer=None, proposed_by=helper, notes=f"I know {MARK}", status="proposed")
    Flag.objects.create(
        community=community, reporter=leaver, target_type="member", target_id=helper.pk, reason="other", detail=MARK
    )
    Block.objects.create(community=community, blocker=leaver, blocked=helper, reason=MARK)
    Notification.objects.create(recipient=user, type="match_proposed", title=MARK, body=MARK)
    Notification.objects.create(
        recipient=helper.user,
        type="match_accepted",
        title="Yes",
        body=f"{MARK} Smith said yes.",
        link=f"/c/{community.slug}/",
    )
    return {
        "community": community,
        "user": user,
        "member": leaver,
        "helper": helper,
        "coordinator": coordinator,
        "need": need,
        "offer": offer,
        "match": match,
    }


def _erase(user, *extra):
    out = StringIO()
    call_command("erase_account", "--user", str(user.pk), *extra, stdout=out)
    return out.getvalue()


def _rows_holding(text):
    """Every text or JSON column in the app's own tables, so a new field cannot be forgotten."""
    hits = []
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if isinstance(field, (CharField, TextField, JSONField)):
                for value in model._base_manager.values_list(field.attname, flat=True):
                    if text.lower() in (json.dumps(value) if not isinstance(value, str) else value).lower():
                        hits.append(f"{model.__name__}.{field.name}")
    return sorted(set(hits))


def test_nothing_they_wrote_or_are_called_is_left_in_any_column(world):
    assert "User.username" in _rows_holding(MARK) and "Need.title" in _rows_holding(MARK)  # the control
    _erase(world["user"], "--confirm")
    assert _rows_holding(MARK) == []
    user = type(world["user"]).objects.get(pk=world["user"].pk)
    assert (user.email, user.phone, user.postal_code_enc, user.postal_code_enc_dek) == (None, "", None, None)
    assert user.is_active is False and user.has_usable_password() is False
    need = type(world["need"]).objects.get(pk=world["need"].pk)
    assert need.on_behalf_of is None and need.on_behalf_of_dek is None and need.moderation_hidden


def test_without_confirm_it_changes_nothing(world):
    before = _rows_holding(MARK)
    assert "Nothing has been erased" in _erase(world["user"])
    assert _rows_holding(MARK) == before
    assert not AuditLog.objects.filter(action="account.erased").exists()


def test_the_neighbor_is_told_and_the_audit_row_holds_no_details(world):
    _erase(world["user"], "--confirm")
    assert Notification.objects.filter(recipient=world["helper"].user, type="match_cancelled").exists()
    row = AuditLog.objects.get(action="account.erased")
    assert row.resource_id == world["user"].pk and MARK not in json.dumps(row.details)


def test_their_linked_record_is_shredded_too(world):
    person = Person(created_in_community=world["community"], created_by=world["coordinator"], linked_user=world["user"])
    person.display_name = MARK
    person.save()
    _erase(world["user"], "--confirm")
    person.refresh_from_db()
    assert person.display_name is None and person.name_bidx is None


@pytest.mark.parametrize("scope", ["all", "community", "need"])
def test_a_legal_hold_stops_it(world, scope):
    target = {} if scope == "all" else {scope: world[scope]}
    LegalHold.objects.create(scope=scope, reference="matter 1", **target)
    before = _rows_holding(MARK)
    with pytest.raises(CommandError, match="legal hold"):
        _erase(world["user"], "--confirm")
    assert _rows_holding(MARK) == before


def test_the_last_admin_and_staff_are_refused(world):
    world["member"].role = "admin"
    world["member"].save()
    with pytest.raises(CommandError, match="only admin"):
        _erase(world["user"], "--confirm")
    world["member"].role = "member"
    world["member"].save()
    world["user"].is_staff = True
    world["user"].save()
    with pytest.raises(CommandError, match="staff"):
        _erase(world["user"], "--confirm")


def test_someone_who_was_already_removed_can_still_be_erased(world):
    from apps.moderation.services import remove_member

    remove_member(world["member"], by=world["coordinator"])
    _erase(world["user"], "--confirm")
    assert _rows_holding(MARK) == []


def test_running_it_twice_is_safe(world):
    _erase(world["user"], "--confirm")
    _erase(world["user"], "--confirm")
    assert _rows_holding(MARK) == []


def test_another_neighbors_words_are_untouched(world):
    own = NeedFactory(community=world["community"], category=world["need"].category, requester=world["helper"])
    title = own.title
    _erase(world["user"], "--confirm")
    own.refresh_from_db()
    world["helper"].refresh_from_db()
    assert own.title == title and world["helper"].display_name == "Ruth" and world["helper"].is_active
