## ADDED Requirements

### Requirement: Activity grid
`GET /repos/{id}/activity` SHALL show a row per person with commits in the window, a column per UTC day,
and in each cell one circle per commit whose area reflects its impact on a fixed scale. `days` (`14`, `28`,
`90`; default `14`) and `end` (a date; default the latest counted commit) choose the window, and links
move to earlier and later windows. The page explains how impact is worked out and what it cannot tell.

#### Scenario: Several commits in a day
- **WHEN** a person has three commits on one day
- **THEN** that cell shows three circles

#### Scenario: Commit details
- **WHEN** the user points at a circle or focuses it with the keyboard
- **THEN** the subject, time, impact, files, edits and lines are shown

#### Scenario: Invalid parameters
- **WHEN** `days=banana` or `end=banana` is given
- **THEN** the default is used rather than an error

### Requirement: Activity across repositories
`GET /activity` SHALL show the same grid for every repository together, one row per person, with the
repository named in each commit's details. `repo` (repeatable) narrows it to chosen repositories. A commit
present in several repositories, such as a fork, is shown once.

#### Scenario: Person working in two repositories
- **WHEN** a person commits to two repositories on one day and `/activity` is opened
- **THEN** they have one row, and that day's cell shows both commits

#### Scenario: Repository filter
- **WHEN** `repo=1` is given
- **THEN** only commits from repository 1 are shown
