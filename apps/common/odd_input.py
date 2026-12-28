"""One place that turns away the empty byte.

Postgres can't keep one in a text, so a search or a reason that held one ended in "Something went
wrong" (2026-12-27). Form fields refuse it by themselves; this covers what the views read straight off
the address or a form, now and later. Nobody can type one: it comes from a broken program, and that
gets a plain 400.
"""

from django.core.exceptions import BadRequest
from django.http import UnreadablePostError

EMPTY_BYTE = "\x00"


class NoEmptyByteMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self.has_one(request.GET) or (request.method == "POST" and self.has_one(self.form_of(request))):
            raise BadRequest("An empty byte in the request.")
        return self.get_response(request)

    @staticmethod
    def has_one(boxes):
        return any(EMPTY_BYTE in text for name, values in boxes.lists() for text in (name, *values))

    @staticmethod
    def form_of(request):
        """The form that came with it. Empty for anything else, JSON too, whose body stays unread."""
        try:
            return request.POST
        except UnreadablePostError:  # they hung up halfway; whoever reads it next finds out the same
            return request.GET
