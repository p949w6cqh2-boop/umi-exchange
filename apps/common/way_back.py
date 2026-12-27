"""Sending someone back to the page they came from."""

from django.http import HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme


def way_back(request, typed):
    """A redirect to `typed` when it is a page of ours, else None: the caller has a page to fall back on.

    `typed` comes off a form, so it can be anything. url_has_allowed_host_and_scheme turns away other
    sites, the ones dressed up as a path too. A bare word gets past it, and redirect() then looked for
    a view by that name and crashed (2026-12-27), so a page of ours starts with a slash.
    """
    typed = typed or ""
    if typed.startswith("/") and url_has_allowed_host_and_scheme(
        typed, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return HttpResponseRedirect(typed)
    return None
