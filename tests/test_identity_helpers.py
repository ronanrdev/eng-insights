import pytest

from eng_insights.identity import looks_like_bot, noreply_username, normalise_email


def test_normalise_email_matches_sqlite_lower():
    assert normalise_email(" Alice@Example.COM ") == "alice@example.com"
    assert normalise_email("É@X.com") == "É@x.com"


@pytest.mark.parametrize(
    ("email", "username"),
    [
        ("1234+Alice@users.noreply.github.com", "alice"),
        ("alice@Users.NoReply.GitHub.com", "alice"),
        ("1+dependabot[bot]@users.noreply.github.com", "dependabot[bot]"),
        ("alice@example.com", None),
        ("alice@users.noreply.github.com.evil.com", None),
        ("", None),
    ],
)
def test_noreply_username(email, username):
    assert noreply_username(email) == username


@pytest.mark.parametrize(
    ("name", "email", "expected"),
    [
        ("x", "49699333+dependabot[bot]@users.noreply.github.com", True),
        ("Copilot", "198982749+Copilot@users.noreply.github.com", True),
        ("x", "66853113+pre-commit-ci[bot]@users.noreply.github.com", True),
        ("Custom[bot]", "a@example.com", True),
        ("Renovate", "a@example.com", True),
        ("x", "GitHub-Actions@github.com", True),
        ("snyk-bot", "", True),
        ("Alice", "alice@example.com", False),
        ("Abbott", "bot@example.com", False),
        ("Dependabot Fan", "fan@example.com", False),
    ],
)
def test_looks_like_bot(name, email, expected):
    assert looks_like_bot(name, email) is expected
