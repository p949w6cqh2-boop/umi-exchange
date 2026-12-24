"""The site's own log, with the people taken out.

A log line is there to say what broke. It can carry somebody along with it: an email address in a mail
error, the private half of a link in a page's address, or the whole row that Postgres prints under a save
it refused. ``NoNames`` cuts those out of the finished line, traceback included, and every handler in
config/settings/production.py uses it.

docker/Caddyfile.prod does the same for the web server's log. The privacy page promises both, and
tests/test_the_server_log_names_nobody.py holds them to it.
"""

import logging
import re

# Addresses whose last part lets in whoever holds it. The web server's file cuts the same ones, and the
# test above walks the whole address list, so a new one cannot be added and forgotten.
PRIVATE_LINKS = ("/auth/verify/", "/auth/email/confirm/", "/auth/password/reset/")

_RULES = (
    # Under the reason, Postgres prints the value that clashed or the row it refused, line breaks and all,
    # so everything from there to the next part of the traceback goes.
    (
        re.compile(
            r"((?:DETAIL|CONTEXT):\s+(?:Key \([^)]*\)=|Failing row contains )?).*?"
            r"(?=\n+(?:The above exception was|During handling of the above|Traceback \(most recent)|\Z)",
            re.DOTALL,
        ),
        r"\1(cut)",
    ),
    # The line of the query it stopped at, with the values written into it.
    (re.compile(r"(LINE \d+:).*"), r"\1 (cut)"),
    (re.compile(rf"({'|'.join(map(re.escape, PRIVATE_LINKS))})[^\s'\"<>]+"), r"\1(cut)"),
    # Whatever follows the question mark in a page's address: search words, codes, where to go next.
    (re.compile(r"(?<=[\w/-])\?[^\s'\"]+"), "?(cut)"),
    (re.compile(r"(?<![\w.+'-])[\w.+'-]+@[\w-]+(?:\.[\w-]+)+"), "(cut)"),
)


class NoNames(logging.Formatter):
    """A log formatter that leaves out who it was. See the note at the top of this file."""

    def format(self, record):
        line = super().format(record)
        for pattern, instead in _RULES:
            line = pattern.sub(instead, line)
        return line
