"""How much work a commit's change looks like, from its files, separate edits and lines."""

from __future__ import annotations

import math
from collections.abc import Sequence

EXTRA_FILE = 2


def impact(files: Sequence[Sequence[int]]) -> float:
    """Score a commit given the lines changed at each separate edit, file by file.

    Each edit adds log2(1 + lines), so a long block counts for far less than the same lines spread
    over many places. Each file after the first adds EXTRA_FILE. Files whose content did not
    change, such as pure moves, are ignored.
    """
    changed = [edits for edits in files if any(edits)]
    return sum(math.log2(1 + lines) for edits in changed for lines in edits) + EXTRA_FILE * max(
        len(changed) - 1, 0
    )
