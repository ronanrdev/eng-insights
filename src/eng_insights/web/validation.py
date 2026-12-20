"""Validation of user-submitted repository URLs."""

from __future__ import annotations

import re

_GITHUB_URL = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", re.IGNORECASE
)
_NOT_NAMES = {".", "..", ".git"}


def normalise_github_url(raw: str) -> str:
    """Return `https://github.com/<owner>/<repo>.git` in lowercase, or raise ValueError.

    The error never echoes the input, which could contain credentials.
    """
    match = _GITHUB_URL.fullmatch(raw.strip())
    if match is None or _NOT_NAMES & set(match.groups()):
        raise ValueError("Enter a GitHub repository URL like https://github.com/owner/repo")
    owner, repo = match.group(1).lower(), match.group(2).lower()
    return f"https://github.com/{owner}/{repo}.git"
