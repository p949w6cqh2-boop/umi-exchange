"""CSP stage 1 (option 303): script-src drops 'unsafe-inline' for a per-response nonce.

Every inline <script> carries the response's nonce, and no template uses an inline event handler
(onclick=, onsubmit=, onerror=, ...) or a javascript: link, which CSP blocks once 'unsafe-inline' is
gone. The confirm prompts, the print and back buttons and the offer picker's close button now go
through static/js/actions.js; the CDN fallback for htmx and Alpine is a nonce'd listener.
Stage 2, Alpine's CSP build and dropping 'unsafe-eval', is a change of its own.
"""

import base64
import hashlib
import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
TAG = re.compile(r"<[a-zA-Z][^>]*>")
HANDLER = re.compile(r"\son[a-z]+\s*=", re.IGNORECASE)
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>")
# Django and HTML comments never reach a browser as markup, so they are blanked before a scan.
COMMENTS = re.compile(r"(?s:{%\s*comment\s*%}.*?{%\s*endcomment\s*%})|(?s:<!--.*?-->)|{#.*?#}")
NONCE_ASKED = 'nonce="{{ request.csp_nonce }}"'


def script_src(response):
    header = response["Content-Security-Policy"]
    directive = next(d.strip() for d in header.split(";") if d.strip().startswith("script-src"))
    return directive.split()[1:]


def nonce_of(response):
    nonces = [s[len("'nonce-") : -1] for s in script_src(response) if s.startswith("'nonce-")]
    assert len(nonces) == 1, script_src(response)
    return nonces[0]


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/auth/login/", "/auth/register/", "/no-such-page/"])
def test_inline_scripts_carry_the_responses_nonce(client, path):
    response = client.get(path)
    assert "'unsafe-inline'" not in script_src(response)
    nonce = nonce_of(response)
    inline = INLINE_SCRIPT.findall(response.content.decode())
    assert inline, "these pages have inline scripts; finding none means the check is blind"
    for tag in inline:
        assert f'nonce="{nonce}"' in tag, tag


@pytest.mark.django_db
def test_each_response_gets_its_own_nonce(client):
    assert nonce_of(client.get("/auth/login/")) != nonce_of(client.get("/auth/login/"))


def template_tags():
    """Every tag in every template as (path:line, tag), with comments blanked (lines kept)."""
    for path in sorted(TEMPLATES.rglob("*.html")):
        raw = path.read_text(encoding="utf-8")
        text = COMMENTS.sub(lambda m: "\n" * m.group().count("\n"), raw)
        for match in TAG.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            yield f"{path.relative_to(TEMPLATES)}:{line}", match.group()


def test_no_template_uses_an_inline_handler_or_a_javascript_link():
    offenders = [where for where, tag in template_tags() if HANDLER.search(tag) or "javascript:" in tag]
    assert offenders == []


def test_every_inline_script_in_the_templates_asks_for_the_nonce():
    """Reaches what the rendered test above cannot sign in to see (the tags pages), and any inline
    script added later. Its limit: a script inside an htmx partial passes here and still fails in
    the browser, because the page keeps its first response's nonce and a partial's never matches."""
    scripts = [(where, tag) for where, tag in template_tags() if INLINE_SCRIPT.fullmatch(tag)]
    assert len(scripts) >= 5, "five inline scripts were known on 2026-12-12; fewer means a blind scan"
    assert [where for where, tag in scripts if NONCE_ASKED not in tag] == []


def test_the_cdn_fallback_scripts_say_where_to_fall_back_to():
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    for local in ("js/htmx.min.js", "js/alpine-csp.min.js"):
        tag = next(t for t in TAG.findall(base) if local in t)
        assert 'data-fallback-src="https://unpkg.com/' in tag, tag
        assert 'data-fallback-integrity="sha384-' in tag, tag


@pytest.mark.parametrize("name", ["htmx.min.js", "alpine-csp.min.js"])
def test_our_copy_is_the_makers_copy(name):
    """Every page runs our own copy of these two, and the page names the fingerprint of the maker's. They must be one
    and the same file: nobody reads a script this small and this dense, so this is what would tell a changed one."""
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    said = re.search(r'data-fallback-integrity="sha384-([^"]+)"', base[base.index(f"js/{name}") :])[1]
    ours = hashlib.sha384((TEMPLATES.parent / "static/js" / name).read_bytes()).digest()
    assert base64.b64encode(ours).decode() == said
