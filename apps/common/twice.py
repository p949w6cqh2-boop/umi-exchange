"""The same post, sent twice, goes up once.

A second send is not always a second tap. When the answer to the first is lost on the way back, the page
tells the person to try again, and a browser on an open connection sends the form again by itself and
says nothing about it.
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

WITHIN = timedelta(minutes=10)


def save_once(form, member, posts, *also):
    """Save what this form holds, unless `member` sent the very same thing moments ago and it is still up.

    `posts` are theirs that are up now. The same means every field of the form, and `also` any the form
    works out for itself. Returns (post, True) for a new one and (the one already up, False) otherwise."""
    with transaction.atomic():
        # One at a time for each person, so that the second of two sends finds what the first one saved.
        type(member).objects.select_for_update().get(pk=member.pk)
        post = form.save(commit=False)
        same = {name: getattr(post, name) for name in (*form.Meta.fields, *also)}
        moments_ago = timezone.now() - WITHIN
        already_up = posts.filter(moderation_hidden=False, created_at__gte=moments_ago, **same).first()
        if already_up:
            return already_up, False
        post.save()
        return post, True
