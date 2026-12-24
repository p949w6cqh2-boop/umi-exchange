"""What people read here is spelled the American way (the founder's standing rule; 580, 2026-12-23).

tests/test_spelling_neighbor.py holds one word everywhere, comments and docs included. This one holds the other
British spellings in the text a person can see: the pages, and the messages and labels in the code. Code
comments, docstrings and docs are not read here.

"cancelled" is left out on purpose: American dictionaries take it beside "canceled", and it is also the name the
database stores for a match that ended that way.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUR = "col|hon|fav|lab|harb|behavi|hum|rum|sav|flav|endeav|vap|od|parl|arm|splend|cand|vig|tum|savi"
ISE = (
    "organ|recogn|real|apolog|author|priorit|minim|maxim|summar|custom|final|categor|personal|special|normal|"
    "critic|util|anonym|standard|central|local|optim|capital|synchron|memor|mobil|stabil|general|formal|legal|"
    "sympath|scrutin|equal|item|random|modern|victim"
)
BRITISH = re.compile(
    rf"\b(?:un|re|dis|mis|de)?(?:(?:{OUR})our(?:s|ed|ing|ful|able|ably|ite|ites|al|er|ers|ist)?"
    rf"|(?:{ISE})is(?:e|es|ed|er|ers|ing|ation|ations|ational)|(?:anal|paral|catal)ys(?:e|ed|er|ers|ing)"
    r"|centres?|theatres?|metres?|litres?|fibres?|licence[sd]?|defence|offences?|pretence|practis(?:e|ed|es|ing)"
    r"|judgements?|acknowledgements?|grey(?:s|ed|ish)?|fulfil|fulfils|fulfilment|enrol|enrols|enrolment|labelled|labelling"
    r"|travell(?:ed|er|ers|ing)|counsell(?:ed|or|ors|ing)|modell(?:ed|ing)|skilful|instalments?|catalogues?|queueing|cheques?"
    r"|programmes?|whilst|amongst|learnt|ageing|sceptical|cosy|enquir(?:y|ies|e|ed|ing)|postcodes?)\b",
    re.IGNORECASE,
)


def _page_text():
    """The templates with their comments taken out: (where, line)."""
    for path in sorted((ROOT / "templates").rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        text = re.sub(
            r"{%\s*comment\b.*?endcomment\s*%}|<!--.*?-->", lambda m: "\n" * m.group().count("\n"), text, flags=re.S
        )
        for number, line in enumerate(re.sub(r"{#.*?#}", "", text).split("\n"), 1):
            yield f"{path.relative_to(ROOT).as_posix()}:{number}", line


def _code_text():
    """Every string in the app's Python that is not a docstring: messages, labels, form help."""
    for path in sorted([*(ROOT / "apps").rglob("*.py"), *(ROOT / "config").rglob("*.py")]):
        if {"tests", "migrations"} & set(path.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                yield f"{path.relative_to(ROOT).as_posix()}:{node.lineno}", node.value


def test_the_word_list_catches_british_and_leaves_american_alone():
    """A control: a list that matched nothing would pass the check below for the wrong reason."""
    for word in ("colours", "honoured", "organisation", "recognise", "authorised", "labour", "judgement", "grey"):
        assert BRITISH.search(f"a {word} b"), word
    for word in (
        "colors",
        "honored",
        "organization",
        "judgment",
        "gray",
        "hour",
        "four",
        "your",
        "promise",
        "exercise",
    ):
        assert not BRITISH.search(f"a {word} b"), word


def test_the_walk_reads_pages_and_messages():
    pages, code = list(_page_text()), list(_code_text())
    assert any("Appearance" in line for where, line in pages if where.startswith("templates/communities/settings.html"))
    assert any("Match cancelled." in text for where, text in code if where.startswith("apps/matches/views.py"))


def test_nothing_a_person_reads_is_spelled_the_british_way():
    hits = [
        f"{where} {found.group()}" for where, text in [*_page_text(), *_code_text()] for found in BRITISH.finditer(text)
    ]
    assert not hits, f"{len(hits)} British spellings a person can see: {hits}"
