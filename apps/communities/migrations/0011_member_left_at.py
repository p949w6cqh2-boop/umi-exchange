from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("communities", "0010_community_resets_enabled"),
    ]

    operations = [
        migrations.AddField(
            model_name="member",
            name="left_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
