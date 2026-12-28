"""A page leaves nothing of itself in the browser: whoever sits down there next could read it (787, 2026-12-28)."""

import json
import re

import pytest
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_no_page_keeps_a_copy_of_itself():
    page = Client().get(reverse("privacy")).content.decode()
    config = json.loads(re.search(r"""name="htmx-config" content='([^']+)'""", page)[1])
    assert config == {"historyCacheSize": 0, "refreshOnHistoryMiss": True}
    # The setting and the clearing come first: htmx reads its settings when it starts.
    assert page.index('name="htmx-config"') < page.index("js/htmx.min")
    assert page.index('removeItem("htmx-history-cache")') < page.index("js/htmx.min")
