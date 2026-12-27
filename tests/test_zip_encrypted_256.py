"""A person's ZIP code is stored encrypted, each under its own key (#256, the founder's "417",
2026-12-16).

The ZIP (#210) puts nearby help first and is never shown to anyone. It was the one personal
field the nearby feature added in plaintext. It now follows the envelope pattern the case
notes use (apps/people/crypto.py): a fresh data key per value, wrapped by the key-encryption
key, so destroying the wrapped key destroys the ZIP. Nothing searches by ZIP (every read is in
Python: apps/needs/views.py, apps/offers/views.py, apps/matches/views.py), so no blind index.
"""

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection

from apps.accounts.models import User
from apps.people import crypto
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _hermetic_key(settings):
    settings.ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.ENCRYPTION_KEYS = []


def _row(user):
    with connection.cursor() as cur:
        cur.execute("SELECT * FROM accounts_user WHERE id = %s", [user.pk])
        cols = [c.name for c in cur.description]
        return dict(zip(cols, cur.fetchone(), strict=True))


def test_no_plaintext_zip_column_and_no_plaintext_in_the_row():
    user = UserFactory()
    user.postal_code = "10001"
    user.save()
    row = _row(user)
    assert "postal_code" not in row
    for value in row.values():
        if isinstance(value, (bytes, memoryview)):
            assert b"10001" not in bytes(value)
        else:
            assert "10001" not in str(value)


def test_zip_round_trips():
    user = UserFactory()
    user.postal_code = "10001"
    user.save()
    user.refresh_from_db()
    assert user.postal_code == "10001"


def test_blank_zip_stores_nothing_and_reads_as_empty_string():
    user = UserFactory()
    user.postal_code = "10001"
    user.save()
    user.postal_code = ""
    user.save()
    user.refresh_from_db()
    assert user.postal_code_enc is None and user.postal_code_enc_dek is None
    assert user.postal_code == ""
    assert UserFactory().postal_code == ""


def test_each_zip_has_its_own_key():
    a, b = UserFactory(), UserFactory()
    for u in (a, b):
        u.postal_code = "10001"
        u.save()
    a.refresh_from_db()
    b.refresh_from_db()
    assert bytes(a.postal_code_enc) != bytes(b.postal_code_enc)
    assert crypto.unwrap_dek(bytes(a.postal_code_enc_dek)) != crypto.unwrap_dek(bytes(b.postal_code_enc_dek))


def test_destroying_the_wrapped_key_destroys_the_zip():
    user = UserFactory()
    user.postal_code = "10001"
    user.save()
    User.objects.filter(pk=user.pk).update(postal_code_enc_dek=None)
    user.refresh_from_db()
    with pytest.raises(ValueError):
        _ = user.postal_code


def test_rotating_the_key_keeps_the_zip_readable(settings):
    user = UserFactory()
    user.postal_code = "10001"
    user.save()
    old_key = settings.ENCRYPTION_KEY
    new_key = Fernet.generate_key().decode()
    settings.ENCRYPTION_KEYS = [new_key, old_key]
    call_command("rotate_keks")
    settings.ENCRYPTION_KEYS = [new_key]  # the old key retired
    user.refresh_from_db()
    assert user.postal_code == "10001"


def test_settings_form_saves_the_zip_encrypted():
    from apps.accounts.forms import ProfileForm

    user = UserFactory()
    data = {"email": user.email or "", "phone": "", "postal_code": "10001-1234", "email_notifications": "on"}
    form = ProfileForm(data=data, instance=user)
    assert form.is_valid(), form.errors
    form.save()
    user.refresh_from_db()
    assert user.postal_code == "10001"
    assert user.postal_code_enc is not None


def test_migration_encrypts_existing_zips_and_reverses():
    """Run 0012 backward and forward on a real row: a ZIP stored in plaintext before the
    change reads back the same after it, and the backward step restores the plaintext.

    Forward means up to the newest table, not only to 0012: `User` is read as it is today, so
    it needs every column added since (0013 was the first)."""
    from django.db.migrations.executor import MigrationExecutor

    user = UserFactory()
    before = [("accounts", "0011_user_postal_code")]

    executor = MigrationExecutor(connection)
    after = executor.loader.graph.leaf_nodes("accounts")
    executor.migrate(before)
    try:
        with connection.cursor() as cur:
            cur.execute("UPDATE accounts_user SET postal_code = %s WHERE id = %s", ["10001", user.pk])
        executor = MigrationExecutor(connection)
        executor.migrate(after)
        user = User.objects.get(pk=user.pk)
        assert user.postal_code == "10001"
        assert "postal_code" not in _row(user)

        executor = MigrationExecutor(connection)
        executor.migrate(before)
        with connection.cursor() as cur:
            cur.execute("SELECT postal_code FROM accounts_user WHERE id = %s", [user.pk])
            assert cur.fetchone()[0] == "10001"
    finally:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
