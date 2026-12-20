import pytest

from eng_insights.web.validation import normalise_github_url


@pytest.mark.parametrize(
    "raw",
    [
        "https://github.com/pallets/click",
        "https://github.com/pallets/click/",
        "https://github.com/pallets/click.git",
        "https://github.com/pallets/click.git/",
        " https://github.com/Pallets/Click/ ",
        "https://GitHub.com/pallets/click",
    ],
)
def test_accepted_forms_normalise_to_one_url(raw):
    assert normalise_github_url(raw) == "https://github.com/pallets/click.git"


def test_dots_in_names_are_kept():
    assert normalise_github_url("https://github.com/a/b.js") == "https://github.com/a/b.js.git"


@pytest.mark.parametrize(
    "raw",
    [
        "", "   ", "file:///etc", "git@github.com:a/b.git", "https://example.com/a/b",
        "http://github.com/a/b", "https://github.com/a", "https://github.com/a/b/tree/main",
        "https://github.com/a/b?x=1", "https://github.com.evil.com/a/b",
        "https://user:secret@github.com/a/b", "https://github.com/../..",
        "https://github.com/a/.git", "--upload-pack=x", "https://github.com/a/b\nx",
    ],
)  # fmt: skip
def test_rejected_forms(raw):
    with pytest.raises(ValueError) as err:
        normalise_github_url(raw)
    assert "secret" not in str(err.value)
