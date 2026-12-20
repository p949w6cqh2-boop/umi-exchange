# #256 (the founder's "417", 2026-12-16): the ZIP moves from a plaintext column into two
# envelope columns, each value under its own data key (apps/people/crypto.py). One migration,
# so on Postgres the copy and the column drop commit together or not at all. Reversible: the
# backward step brings the plaintext column back and decrypts into it.

from django.db import migrations, models


def encrypt_existing(apps, schema_editor):
    from apps.people import crypto

    User = apps.get_model("accounts", "User")
    for user in User.objects.exclude(postal_code="").only("pk", "postal_code").iterator():
        enc, dek = crypto.envelope_encrypt_str(user.postal_code)
        User.objects.filter(pk=user.pk).update(postal_code_enc=enc, postal_code_enc_dek=dek)


def decrypt_back(apps, schema_editor):
    from apps.people import crypto

    User = apps.get_model("accounts", "User")
    qs = User.objects.filter(postal_code_enc__isnull=False).only("pk", "postal_code_enc", "postal_code_enc_dek")
    for user in qs.iterator():
        value = crypto.envelope_decrypt_str(bytes(user.postal_code_enc), bytes(user.postal_code_enc_dek))
        User.objects.filter(pk=user.pk).update(postal_code=value or "")


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0011_user_postal_code"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="postal_code_enc",
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="user",
            name="postal_code_enc_dek",
            field=models.BinaryField(blank=True, editable=False, null=True),
        ),
        migrations.RunPython(encrypt_existing, decrypt_back),
        migrations.RemoveField(
            model_name="user",
            name="postal_code",
        ),
    ]
