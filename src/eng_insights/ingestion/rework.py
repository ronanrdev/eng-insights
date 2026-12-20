"""Find how much of the code each commit removed or replaced had only just been written."""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from eng_insights.git import GitError, run_git
from eng_insights.identity import normalise_email
from eng_insights.models import CommitRecord, FileChange

log = logging.getLogger("eng_insights.rework")

RECENT = timedelta(days=21)
_WORKERS = 6
# `git blame --incremental` starts each block of lines with: sha, old line, new line, line count.
_BLOCK = re.compile(r"^([0-9a-f]{40,64}) \d+ \d+ (\d+)$", re.MULTILINE)

Origin = tuple[str, datetime]  # author email and time


def measure_recent(
    repo_path: Path, commits: Sequence[CommitRecord], known: Mapping[str, Origin] | None = None
) -> list[CommitRecord]:
    """Fill in `recent` for every file. `known` holds authors of commits not in `commits`."""
    origins = dict(known or {}) | {
        c.sha: (normalise_email(c.author_email), datetime.fromisoformat(c.authored_at))
        for c in commits
    }
    touched: dict[str, list[datetime]] = defaultdict(list)
    for commit in commits:
        for change in commit.files:
            touched[change.path].append(origins[commit.sha][1])

    def may_hold_recent_lines(commit: CommitRecord, path: str) -> bool:
        """Skip git for files nobody else touched lately, which is most of a long history."""
        if known:  # earlier commits are not in `touched`
            return True
        when = origins[commit.sha][1]
        # Every commit that renamed the file here is listed under its new path too.
        return sum(abs(when - other) <= RECENT for other in touched[path]) > (
            path in {f.path for f in commit.files}
        )

    def measure(commit: CommitRecord, change: FileChange) -> dict[str, int]:
        path = change.old_path or change.path
        if change.is_generated or not change.removed or not commit.parents:
            return {}
        if not may_hold_recent_lines(commit, path):
            return {}
        return _recent_lines(repo_path, commit, path, change.removed, origins)

    with ThreadPoolExecutor(_WORKERS) as pool:
        pending = [[pool.submit(measure, c, f) for f in c.files] for c in commits]
        return [
            replace(c, files=tuple(
                replace(f, recent=result.result())
                for f, result in zip(c.files, results, strict=True)
            ))
            for c, results in zip(commits, pending, strict=True)
        ]  # fmt: skip


def _recent_lines(
    repo_path: Path,
    commit: CommitRecord,
    path: str,
    removed: Sequence[tuple[int, int]],
    origins: Mapping[str, Origin],
) -> dict[str, int]:
    when = datetime.fromisoformat(commit.authored_at)
    ranges = [arg for start, count in removed for arg in ("-L", f"{start},+{count}")]
    try:
        output = run_git(
            [
                "-c", "blame.ignoreRevsFile=", "blame", "--incremental",
                f"--since={(when - RECENT).isoformat()}", *ranges, commit.parents[0], "--", path,
            ],
            cwd=repo_path,
        )  # fmt: skip
    except GitError as exc:  # for example a submodule, which has no lines to blame
        log.info("%s: cannot tell how old the lines of %s are: %s", commit.sha, path, exc)
        return {}
    lines: Counter[str] = Counter()
    for sha, count in _BLOCK.findall(output):
        origin = origins.get(sha)
        # Rebasing can leave a line dated slightly after the commit that replaced it.
        if origin and abs(when - origin[1]) <= RECENT:
            lines[origin[0]] += int(count)
    return dict(lines)
