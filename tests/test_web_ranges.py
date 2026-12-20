from datetime import date

import pytest

from eng_insights.web.ranges import normalise_range_key, resolve_range

ANCHOR = date(2025, 3, 10)


@pytest.mark.parametrize(
    ("key", "since"),
    [("14d", date(2025, 2, 25)), ("90d", date(2024, 12, 11)), ("1y", date(2024, 3, 11))],
)
def test_presets_end_at_the_anchor(key, since):
    assert resolve_range(key, ANCHOR) == (since, date(2025, 3, 11))


def test_all_is_unbounded():
    assert resolve_range("all", ANCHOR) == (None, None)


@pytest.mark.parametrize("key", ["banana", "", None, "14D"])
def test_invalid_keys_use_the_default(key):
    assert normalise_range_key(key) == "90d"
    assert resolve_range(key, ANCHOR) == resolve_range("90d", ANCHOR)


def test_no_commits_is_unbounded():
    assert resolve_range("14d", None) == (None, None)
