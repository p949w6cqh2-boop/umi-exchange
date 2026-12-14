"""CSP stage 2 (option 303): script-src drops 'unsafe-eval' for Alpine's CSP build.

The standard Alpine build turns every x-* expression into code with the Function constructor, so
script-src had to allow 'unsafe-eval', and any HTML that reached the page carrying Alpine directives
(a stored note, a swapped partial) could run whatever it said. The CSP build (@alpinejs/csp, the same
3.13.5) never compiles code: it looks each expression up as ONE name in the component's scope and
reads it, or calls it if it is a function. So every component is registered in
static/js/alpine-components.js, every directive names a property or a method there, and server values
reach a component through data- attributes, never through template text inside an expression.

What these tests hold, because the browser only warns (it does not fail) when an expression is not a
bare name: every Alpine expression in the templates is one name, x-model is absent (the CSP build
cannot assign through it), every x-data names a registered component, every name used is defined in
the components file, and base.html loads the CSP build, components first.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
COMPONENTS = ROOT / "static" / "js" / "alpine-components.js"
CSP_BUILD = ROOT / "static" / "js" / "alpine-csp.min.js"

# Django and HTML comments never reach a browser as markup, so they are blanked before a scan.
COMMENTS = re.compile(r"(?s:{%\s*comment\s*%}.*?{%\s*endcomment\s*%})|(?s:<!--.*?-->)|{#.*?#}")
# An Alpine directive that evaluates its value. x-transition, x-cloak and x-ignore take no
# expression; x-ref's value is a plain name already and is checked with the rest.
DIRECTIVE = re.compile(
    r"""(?<=\s)(?P<name>x-(?:data|show|text|html|init|effect|if|for|model|modelable|ref|bind:[\w.-]+|on:[\w.:-]+)"""
    r"""|:[a-zA-Z][\w.-]*|@[a-zA-Z][\w.:-]*)\s*=\s*(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)')"""
)
ONE_NAME = re.compile(r"[A-Za-z_$][\w$]*")
REGISTERED = re.compile(r"""Alpine\.data\(\s*["'](\w+)["']""")
# A property, a getter or a method defined in the components file: `name:`, `get name(`, `name(`.
DEFINED = re.compile(r"""(?:^|[\s{,])(?:get\s+)?([A-Za-z_$][\w$]*)\s*(?::|\()""", re.MULTILINE)
ALPINE_MAGICS = {"$el", "$refs", "$event", "$dispatch", "$nextTick", "$root", "$data", "$id"}


def directives():
    """Every evaluated Alpine directive in every template as (path:line, attribute, value)."""
    for path in sorted(TEMPLATES.rglob("*.html")):
        raw = path.read_text(encoding="utf-8")
        text = COMMENTS.sub(lambda m: "\n" * m.group().count("\n"), raw)
        for match in DIRECTIVE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            value = match.group("dq") if match.group("dq") is not None else match.group("sq")
            yield f"{path.relative_to(TEMPLATES)}:{line}", match.group("name"), value


@pytest.mark.django_db
def test_script_src_no_longer_allows_eval(client):
    csp = client.get("/").headers.get("Content-Security-Policy", "")
    script_src = next(d.split()[1:] for d in csp.split(";") if d.strip().startswith("script-src"))
    assert "'unsafe-eval'" not in script_src
    assert "'unsafe-inline'" not in script_src


def test_the_scan_sees_the_templates_alpine():
    """A control: an empty scan would pass every test below. 77 directive lines were counted on
    2026-12-14 across 12 templates; far fewer means the pattern stopped matching."""
    found = list(directives())
    assert len(found) >= 60, len(found)
    assert sum(1 for _, name, _ in found if name == "x-data") >= 15


def test_every_alpine_expression_is_one_name():
    offenders = [
        f"{where} {name}={value!r}"
        for where, name, value in directives()
        if not (name == "x-data" and value == "") and not ONE_NAME.fullmatch(value)
    ]
    assert offenders == []


def test_no_template_uses_x_model():
    """The CSP build writes x-model back as `<name> = __placeholder`, which is not one name, so a
    bound field would read but never write. A change handler on the component does the job."""
    assert [where for where, name, _ in directives() if name == "x-model"] == []


def test_every_x_data_names_a_registered_component():
    registered = set(REGISTERED.findall(COMPONENTS.read_text(encoding="utf-8")))
    used = {(where, value) for where, name, value in directives() if name == "x-data" and value}
    assert used, "no x-data found"
    assert [f"{where} {value}" for where, value in sorted(used) if value not in registered] == []


def test_every_name_a_template_uses_is_defined_in_the_components_file():
    """Crude on purpose (a regex over the file, not a parse): it catches a typo or a name left
    behind by a rename, which the browser would only report as a console warning."""
    defined = set(DEFINED.findall(COMPONENTS.read_text(encoding="utf-8")))
    missing = [
        f"{where} {name}={value!r}"
        for where, name, value in directives()
        if name not in ("x-data", "x-ref") and value not in defined and value not in ALPINE_MAGICS
    ]
    assert missing == []


def test_base_loads_the_csp_build_with_the_components_first():
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    components = base.index("js/alpine-components.js")
    build = base.index("js/alpine-csp.min.js")
    assert components < build, "components must register before Alpine starts"
    assert "js/alpine.min.js" not in base, "the eval build must not load"
    tag = base[base.rindex("<script", 0, build) : base.index("</script>", build)]
    assert 'data-fallback-src="https://unpkg.com/@alpinejs/csp@3.13.5/dist/cdn.min.js"' in tag, tag
    assert 'data-fallback-integrity="sha384-' in tag, tag


def test_the_vendored_file_is_the_csp_build():
    text = CSP_BUILD.read_text(encoding="utf-8")
    assert "CSP-friendly build" in text
    assert "new Function" not in text and "new AsyncFunction" not in text
