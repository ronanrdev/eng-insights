## ADDED Requirements

### Requirement: Team activity
`/activity` SHALL accept `team`, and then show only that team's members. It combines with the other
filters and is kept in links. An unknown team is ignored.

#### Scenario: One team
- **WHEN** `team=1` is given
- **THEN** only commits by members of team 1 are shown
