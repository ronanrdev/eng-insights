## Decisions

**Formula.** `impact = sum over edits of log2(1 + lines) + 2 x (files - 1)`. The logarithm makes a long
block count for much less than the same lines in many places. In `pallets/click` the median commit
scores about 6, the 90th percentile about 30 and the 99th about 120.

**Separate edits.** Changes with at most 6 unchanged lines between them are one edit, as in a normal
`git diff`. A replaced line counts once: an edit's lines are the larger of its added and deleted lines.

**Store measurements, not scores.** The formula can then change without reading any history again.

**Circle size.** Area is proportional to impact, on a fixed scale that stops growing at 100, so circles
compare across dates and repositories. A scale relative to the page would change when paging.

## Known limits

Mechanical changes to many files (reformatting, mass renames) score high. Impact says nothing
about quality or difficulty of thought.
