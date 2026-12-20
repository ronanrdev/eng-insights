from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from eng_insights.git import run_git, stream_git
from eng_insights.ingestion.classify import is_generated_path
from eng_insights.models import CommitRecord, FileChange

log = logging.getLogger("eng_insights.gitlog")

LOG_FORMAT = "%x1e%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%B%x1f"
# A record separator only counts when a sha follows: messages may contain control characters.
_RECORD_START = re.compile(r"\x1e(?=[0-9a-z]{40,64}\x1f)")

_HUNK = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")
# A normal git diff shows changes with at most this many unchanged lines between them together.
_MAX_GAP = 6


def _normalise(path: str) -> str:
    return path.replace("//", "/").lstrip("/")


def parse_rename_path(raw: str) -> tuple[str, str]:
    if " => " not in raw:
        raise ValueError(f"not a rename path: {raw!r}")
    if "{" in raw and "}" in raw:
        start = raw.index("{")
        end = raw.index("}", start)
        prefix, inner, suffix = raw[:start], raw[start + 1 : end], raw[end + 1 :]
        old_part, new_part = inner.split(" => ", 1)
        old, new = prefix + old_part + suffix, prefix + new_part + suffix
    else:
        old, new = raw.split(" => ", 1)
    return _normalise(old), _normalise(new)


def parse_numstat_line(line: str) -> FileChange:
    parts = line.split("\t", 2)
    if len(parts) != 3:
        raise ValueError(f"bad numstat line: {line!r}")
    added_s, deleted_s, raw_path = parts
    is_rename = " => " in raw_path
    old_path: str | None = None
    path = raw_path
    if is_rename:
        old_path, path = parse_rename_path(raw_path)
    if added_s == "-" and deleted_s == "-":
        return FileChange(
            path=path,
            added=None,
            deleted=None,
            is_binary=True,
            is_generated=True,
            is_rename=is_rename,
            old_path=old_path,
        )
    return FileChange(
        path=path,
        added=int(added_s),
        deleted=int(deleted_s),
        is_binary=False,
        is_generated=is_generated_path(path),
        is_rename=is_rename,
        old_path=old_path,
    )


def parse_git_log(output: str) -> list[CommitRecord]:
    commits: list[CommitRecord] = []
    for chunk in _RECORD_START.split(output):
        if not chunk.strip():
            continue
        parts = chunk.split("\x1f", 5)
        if len(parts) != 6 or "\x1f" not in parts[5]:
            raise ValueError(f"malformed git log record: {chunk[:80]!r}")
        sha, parents, name, email, date, rest = parts
        # Git quotes control characters in paths, so the last separator always ends the message.
        message, stats = rest.rsplit("\x1f", 1)
        authored_at = datetime.fromisoformat(date).astimezone(UTC).isoformat()
        files = tuple(parse_numstat_line(line) for line in stats.split("\n") if line.strip())
        commits.append(
            CommitRecord(
                sha=sha,
                parents=tuple(parents.split()),
                author_name=name,
                author_email=email,
                authored_at=authored_at,
                message=message.strip(),
                files=files,
            )
        )
    return commits


def read_commits(repo_path: Path, rev_range: str | None = None) -> list[CommitRecord]:
    output = run_git(
        [
            "-c",
            "core.quotepath=false",
            "log",
            "-M",
            "--numstat",
            f"--format={LOG_FORMAT}",
            rev_range or "HEAD",
        ],
        cwd=repo_path,
    )
    commits = parse_git_log(output)
    edits = read_edits(repo_path, rev_range)
    return [_with_edits(commit, edits.get(commit.sha, [])) for commit in commits]


def parse_edits(lines: Iterable[bytes]) -> dict[str, list[tuple[int, ...]]]:
    """For each commit, the lines changed at each separate place in each file, in diff order.

    Expects patches without context (`-U0`), where every line of file content starts with
    `+`, `-` or a backslash and so cannot be mistaken for a header. A replaced line counts once.
    """
    commits: dict[str, list[list[list[int]]]] = {}
    files: list[list[list[int]]] = []
    header = None
    end: int | None = None  # the old-file line after the previous hunk
    for line in lines:
        if line.startswith(b"\x1e"):
            files = commits[line[1:].strip().decode()] = []
            header = None
        elif line.startswith(b"diff --git "):
            # Turning a file into a symlink gives two patches with the same header, but is one file.
            if line != header:
                files.append([])
            header, end = line, None
        elif match := _HUNK.match(line):
            start, deleted, added = (1 if g is None else int(g) for g in match.groups())
            start += deleted == 0  # a pure insertion names the line before it
            if end is not None and start - end <= _MAX_GAP:
                files[-1][-1][0] += added
                files[-1][-1][1] += deleted
            else:
                files[-1].append([added, deleted])
            end = start + deleted
    return {
        sha: [tuple(max(added, deleted) for added, deleted in edits) for edits in changed]
        for sha, changed in commits.items()
    }


def read_edits(repo_path: Path, rev_range: str | None = None) -> dict[str, list[tuple[int, ...]]]:
    # The options undo anything in the user's git settings that would change the patch format.
    return parse_edits(
        stream_git(
            [
                "-c", "log.showSignature=false", "log", "-M", "-p", "-U0", "--inter-hunk-context=0",
                "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short",
                "--format=%x1e%H", rev_range or "HEAD",
            ],
            cwd=repo_path,
        )
    )  # fmt: skip


def _with_edits(commit: CommitRecord, edits: list[tuple[int, ...]]) -> CommitRecord:
    """Both git commands list a commit's files in the same order."""
    if len(edits) != len(commit.files):
        log.warning("%s: cannot tell its edits apart; counting one per file", commit.sha)
        edits = [(max(f.added or 0, f.deleted or 0),) for f in commit.files]
    files = tuple(replace(f, edits=e) for f, e in zip(commit.files, edits, strict=True))
    return replace(commit, files=files)
