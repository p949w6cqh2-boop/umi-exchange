"""One clock on every page. A case said "14:05" where the rest of the site says "2:05 PM"."""

import re
from pathlib import Path

from django.conf import settings

TWENTY_FOUR = re.compile(r"\|(?:date|time):\"[^\"]*\b[HG]:i")


def test_no_page_tells_the_time_in_another_clock():
    pages = list((Path(settings.BASE_DIR) / "templates").rglob("*.html"))
    assert len(pages) > 100 and TWENTY_FOUR.search('{{ note.occurred_at|date:"M j, Y H:i" }}'), "it can find one"
    others = [f"{page.name}: {found[0]}" for page in pages if (found := TWENTY_FOUR.findall(page.read_text()))]
    assert others == []
