## ADDED Requirements

### Requirement: Measure separate edits
Sync SHALL store, for every changed file, the number of lines changed at each separate edit.
Changes with at most 6 unchanged lines between them form one edit, and a replaced line counts once.

#### Scenario: Scattered and nearby changes
- **WHEN** a commit changes two neighbouring lines and one line far away in the same file
- **THEN** two edits are stored, of 2 lines and 1 line

#### Scenario: Older database
- **WHEN** a repository stored before edits were measured is synced
- **THEN** its existing commits are measured, and no commit is duplicated
