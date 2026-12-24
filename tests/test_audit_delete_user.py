"""Deleting an account under production's grants, and what the audit log keeps (option 266).

Production runs the app as a role that may only SELECT and INSERT on `audit_auditlog`
(must-fix #1: migration 0002 and `restrict_audit_permissions`). `AuditLog.user` was SET_NULL, so
deleting an account issued an UPDATE on the audit table, which that role may not do, and the
admin's "delete user" failed in production. The audit row now keeps the account's number
(DO_NOTHING, no database constraint), so deleting an account never writes to the append-only
table at all.

`runtime_role` builds that role inside the test's own transaction, so it rolls back with it.
Every deletion here ends with `connection.check_constraints()`: Django's foreign keys are
deferred on Postgres, so a deletion that leaves a constrained reference behind fails only at
COMMIT, which a test never reaches, and production always does.
"""

import uuid
from contextlib import contextmanager
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.urls import reverse

from apps.audit.coordinator_activity import describe, events
from apps.audit.models import AuditLog

from .conftest import CommunityFactory, MemberFactory, UserFactory

User = get_user_model()


@pytest.fixture
def runtime_role(db, settings):
    """A role shaped like production's `umi_app`: every table in full, except the audit table,
    where `restrict_audit_permissions` leaves SELECT and INSERT."""
    name = f"umi_test_runtime_{uuid.uuid4().hex[:8]}"
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE ROLE "{name}" NOLOGIN')
        cursor.execute(f'GRANT "{name}" TO CURRENT_USER')
        cursor.execute(f'GRANT USAGE ON SCHEMA public TO "{name}"')
        cursor.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{name}"')
        cursor.execute(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{name}"')
    settings.AUDIT_DB_APP_ROLE = name
    out = StringIO()
    call_command("restrict_audit_permissions", stdout=out)
    # The command reports a failed REVOKE as a warning instead of raising, so read what it said.
    assert f"Revoked UPDATE/DELETE/TRUNCATE on audit_auditlog for {name}." in out.getvalue()
    return name


@contextmanager
def acting_as(role):
    """Run the block as `role`, the way production's app connects. Put anything that may fail in
    transaction.atomic() inside it, so RESET ROLE still runs on a usable transaction."""
    with connection.cursor() as cursor:
        cursor.execute(f'SET ROLE "{role}"')
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")


def signed_in_admin():
    admin = UserFactory(is_staff=True, is_superuser=True)
    client = Client()
    client.force_login(admin)
    return client


@pytest.mark.django_db
class TestDeletingAnAccount:
    def test_works_as_the_runtime_role(self, runtime_role):
        user = UserFactory()
        pk = user.pk
        AuditLog.log(user, "account.created", "user", uuid.uuid4())
        with acting_as(runtime_role), transaction.atomic():
            user.delete()
            connection.check_constraints()
        assert not User.objects.filter(pk=pk).exists()

    def test_the_admin_can_delete_an_account_as_the_runtime_role(self, runtime_role):
        """The failure as production met it: the admin's "delete user"."""
        client = signed_in_admin()
        user = UserFactory()
        pk = user.pk
        AuditLog.log(user, "account.created", "user", uuid.uuid4())
        with acting_as(runtime_role), transaction.atomic():
            response = client.post(reverse("admin:accounts_user_delete", args=[pk]), {"post": "yes"})
            connection.check_constraints()
        assert response.status_code == 302
        assert not User.objects.filter(pk=pk).exists()

    def test_the_audit_row_keeps_the_deleted_accounts_number(self):
        user = UserFactory()
        pk = user.pk
        resource = uuid.uuid4()
        AuditLog.log(user, "account.created", "user", resource)
        user.delete()
        connection.check_constraints()
        assert AuditLog.objects.get(resource_id=resource).user_id == pk

    def test_coordinator_activity_names_a_deleted_coordinator_a_former_member(self):
        """Clearing the number made a deleted coordinator's acts read as "the system"."""
        community = CommunityFactory()
        coordinator = MemberFactory(community=community, role="coordinator")
        reader = MemberFactory(community=community, role="coordinator")
        AuditLog.log(coordinator.user, "community.updated", "community", community.pk)
        coordinator.user.delete()
        connection.check_constraints()
        [row] = describe(events(community, reader), community)
        assert row["who"] == "a former member"


@pytest.mark.django_db
class TestTheAuditLogStaysAppendOnly:
    """Guards: the role above has production's shape, so the tests above prove something, and a
    row whose account is gone still reads in the admin."""

    def test_the_runtime_role_can_append(self, runtime_role):
        resource = uuid.uuid4()
        with acting_as(runtime_role), transaction.atomic():
            AuditLog.log(None, "system.check", "user", resource)
        assert AuditLog.objects.filter(resource_id=resource).exists()

    @pytest.mark.parametrize("sql", ["UPDATE audit_auditlog SET action = 'rewritten'", "DELETE FROM audit_auditlog"])
    def test_the_runtime_role_cannot_rewrite_or_erase(self, runtime_role, sql):
        AuditLog.log(None, "system.check", "user", uuid.uuid4())
        with acting_as(runtime_role):
            with pytest.raises(DatabaseError, match="permission denied for table audit_auditlog"):
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(sql)

    def test_the_audit_admin_reads_a_row_whose_account_is_gone(self):
        client = signed_in_admin()
        user = UserFactory()
        resource = uuid.uuid4()
        AuditLog.log(user, "account.created", "user", resource)
        user.delete()
        row = AuditLog.objects.get(resource_id=resource)
        assert client.get(reverse("admin:audit_auditlog_changelist")).status_code == 200
        assert client.get(reverse("admin:audit_auditlog_change", args=[row.pk])).status_code == 200
