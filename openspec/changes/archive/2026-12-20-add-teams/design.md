## Decisions

**Rework is about your own code.** `rework = own lines under 21 days old that were replaced or deleted /
lines changed`. Fixing a colleague's recent code is help, so it counts against nobody. The database
stores recent lines by author email, so other definitions need no new measurement.

**`git blame` on the removed lines**, limited to the last 21 days, and skipped for files that nobody else
touched in that time. On `pallets/click` (3,400 commits) this takes about 8 seconds and matched an
unrestricted blame on 500 random file changes.

**A commit counts for at most 100 impact in a total.** Otherwise one automatic reformat outweighs months
of work.

**Good is always up and right.** Measures where less is better have a flipped axis. The dividing lines are
the team's medians, so they say nothing about whether the team as a whole does well.

## Known limits

Small steps show more rework than the same work squashed. Reviews, mentoring and design are invisible.
There is no authentication: anyone who can open the UI can edit teams.
