## Why

Totals hide the rhythm of the work. People want to see who changed what on which day, and how
substantial each commit was, at a glance.

## What Changes

- Sync measures the separate edits in each file; older databases are filled in on their next sync.
- Every counted commit gets an impact, from its files, separate edits and lines changed.
- An activity page covering every repository, and one per repository: a row per person, a column per
  day, a circle per commit sized by impact.

Impact describes one commit. It is never added up per person, so the contributor table keeps its
rule against combined scores.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `repo-ingestion`: measures separate edits.
- `activity-queries`: commit impact.
- `web-ui`: the activity grid.

## Impact

- New nullable column `commit_files.edits` (JSON list of line counts), added to existing databases.
- The first sync of an existing repository rereads its whole local history once.
