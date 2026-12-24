"""Reports made before 0005 get the person they are about. A migration of its own: Postgres won't alter
a table and fill it in one transaction."""

from django.db import migrations
from django.db.models import OuterRef, Subquery


def fill_in(apps, schema_editor):
    reports = apps.get_model("moderation", "Flag").objects.filter(about__isnull=True, reporter__isnull=False)
    people = apps.get_model("communities", "Member").objects
    # A post that is already gone names nobody any more, and stays empty.
    for target_type, posts, owner in (
        ("member", people, "pk"),
        ("need", apps.get_model("needs", "Need").objects, "requester_id"),
        ("offer", apps.get_model("offers", "Offer").objects, "offerer_id"),
    ):
        reports.filter(target_type=target_type).update(
            about_id=Subquery(posts.filter(pk=OuterRef("target_id")).values(owner)[:1])
        )


class Migration(migrations.Migration):
    dependencies = [
        ("communities", "0011_member_left_at"),
        ("moderation", "0005_who_a_report_is_about"),
        ("needs", "0007_hidden_on_leave"),
        ("offers", "0007_offer_neighborhood"),
    ]

    operations = [migrations.RunPython(fill_in, migrations.RunPython.noop)]
