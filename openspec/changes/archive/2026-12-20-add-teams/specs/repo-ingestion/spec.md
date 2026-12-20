## ADDED Requirements

### Requirement: Measure recent lines
Sync SHALL store, for every changed file, how many of the lines a commit removed or replaced had been
written at most 21 days earlier, by author email. Generated and binary files are skipped.

#### Scenario: Age limit
- **WHEN** a line is replaced 21 days after it was written, and another 22 days after
- **THEN** only the first is recent

#### Scenario: Older database
- **WHEN** a repository stored before recent lines were measured is synced
- **THEN** its existing commits are measured, and no commit is duplicated
