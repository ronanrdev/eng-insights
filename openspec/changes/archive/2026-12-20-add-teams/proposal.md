## Why

Managers want to look at a team together: who is making substantial changes, and whose code keeps
being rewritten soon after it was written.

## What Changes

- An admin screen to create, rename and delete teams and choose their members.
- Sync measures rework: lines removed or replaced within 21 days of being written, and by whom.
- A team view that plots members on two measures, by default impact against rework.

**Change of rule:** impact was previously never totalled per person. The team view now does so, at the
owner's request. The contributor table still has no combined score.

## Capabilities

### New Capabilities
- `teams`: teams, their members, and the team view.

### Modified Capabilities
- `repo-ingestion`: measures recent lines.
- `activity-queries`: impact may be totalled in the team view.

## Impact

- New tables `teams` and `team_members`; new nullable column `commit_files.recent`.
- The next sync of an existing repository measures its whole history once.
