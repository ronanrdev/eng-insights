## Why

One person with two emails shows up as two points on the team graph. Joining them needed the command
line. Managers also want to see the day-by-day activity of one team.

## What Changes

- An admin page to join people who appear twice, and to separate an email again or rename someone.
- A team filter on the activity page.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `identity-mapping`: joining and separating people in the web UI.
- `web-ui`: the activity page can show one team.

## Impact

- New routes under `/admin/people`. No schema changes.
