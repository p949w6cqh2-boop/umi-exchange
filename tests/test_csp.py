"""M-16: the Content-Security-Policy was configured (flat CSP_* in production.py)
but never emitted — django-csp 4.x reads a CONTENT_SECURITY_POLICY dict and the
`csp` app/middleware were never wired in, so no CSP header was sent and
`check --deploy` reported clean the whole time. These tests assert the header is
actually present, so a silent no-op can't recur."""

import pytest


@pytest.mark.django_db
def test_csp_header_present_with_core_directives(client):
    resp = client.get("/")
    csp = resp.headers.get("Content-Security-Policy", "")

    assert csp, "Content-Security-Policy header must be present on responses"
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


@pytest.mark.django_db
def test_csp_permits_what_the_app_loads(client):
    """The enforced policy must permit what the app actually uses in the browser,
    or it breaks the app. Verified against real console behavior. Since CSP stage 1
    (option 303) inline scripts (the toast system, the CDN fallback) run on the
    response's nonce, so script-src no longer carries 'unsafe-inline'; Alpine's
    expression eval still needs 'unsafe-eval' until stage 2 (Alpine's CSP build);
    the CDN fallbacks need unpkg; Tailwind needs style-src 'unsafe-inline'; QR codes
    need img-src data:."""
    csp = client.get("/").headers.get("Content-Security-Policy", "")
    script_src = next(d.split()[1:] for d in csp.split(";") if d.strip().startswith("script-src"))

    # script-src carries the app's current reality (see the settings comment)
    assert script_src[0] == "'self'"
    assert any(source.startswith("'nonce-") for source in script_src)
    assert "https://unpkg.com" in script_src
    assert "'unsafe-eval'" in script_src  # until stage 2
    assert "'unsafe-inline'" not in script_src
    assert "style-src 'self' 'unsafe-inline'" in csp  # Tailwind inline
    assert "img-src 'self' data:" in csp  # inline QR codes
