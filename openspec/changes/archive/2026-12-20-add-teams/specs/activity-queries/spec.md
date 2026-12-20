## MODIFIED Requirements

### Requirement: Commit impact
The system SHALL give each counted commit an impact: log2(1 + lines) summed over its separate edits,
plus 2 for each changed file after the first. Generated and binary files do not count. Impact MUST be
returned with the files, edits and lines behind it. Only the team view totals it per person.

#### Scenario: Scattered beats bulk
- **WHEN** one commit adds 100 lines in one block and another changes 40 lines in 8 places across 3 files
- **THEN** their impacts are about 6.7 and 24.7

#### Scenario: Nothing to count
- **WHEN** a commit only moves files, or only changes generated or binary files
- **THEN** its impact is 0

#### Scenario: Edits not measured
- **WHEN** a commit was stored before edits were measured
- **THEN** each of its files counts as one edit and the result is marked as estimated
