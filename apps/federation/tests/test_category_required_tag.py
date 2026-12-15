"""A gated category takes no federated helper (the founder's key 402, 2026-12-15).

A helper from another community cannot hold this board's tag, so a proposal arriving over a link
for a need whose category requires one is refused. Federation is off in production; this keeps it
shut for these categories if it is ever turned on.
"""

import uuid

import pytest

from apps.federation import matching
from apps.federation.models import FederatedMatch
from apps.federation.tests.test_containment import _shared_need
from apps.tags.models import Tag

pytestmark = pytest.mark.django_db


def _propose(link, need):
    share = need.federated_shares.get()
    return matching.receive_proposal(
        link.peer,
        need_remote_uuid=str(share.remote_uuid),
        proposal_uuid=str(uuid.uuid4()),
        blind_token="peer-token-abc",
    )


def test_receive_proposal_refuses_a_gated_need(fed_settings, active_link, world):
    need = _shared_need(world, active_link)
    tag = Tag.objects.create(community=world.community, slug="safe-environment", label="Safe Environment")
    need.category.required_tag = tag
    need.category.save(update_fields=["required_tag"])

    result = _propose(active_link, need)

    assert result["status"] == "rejected"
    assert result["reason"] == "tag_required"
    assert not FederatedMatch.objects.filter(link=active_link, role="authority").exists()


def test_receive_proposal_still_accepts_an_ungated_need(fed_settings, active_link, world):
    need = _shared_need(world, active_link)

    result = _propose(active_link, need)

    assert result["status"] != "rejected"
    assert FederatedMatch.objects.filter(link=active_link, role="authority").count() == 1
