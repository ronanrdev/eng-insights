## ADDED Requirements

### Requirement: Join and separate people in the web UI
`/admin/people` SHALL list everyone with their emails and commit count, and let a user join two or more
entries after choosing which one to keep, or separate one email from a person who has several, or rename someone.

#### Scenario: Join two entries
- **WHEN** the user chooses two entries, keeps the first and confirms
- **THEN** the first has the commits, emails and teams of both, and the second is gone

#### Scenario: Too few chosen
- **WHEN** the user joins with fewer than two entries chosen
- **THEN** an error is shown and nothing changes

#### Scenario: An entry has gone
- **WHEN** one of the chosen entries no longer exists when the user confirms
- **THEN** an error is shown and nothing changes

#### Scenario: Separate an email
- **WHEN** the user separates an email from a person with two
- **THEN** the email becomes its own person

#### Scenario: Rename
- **WHEN** the user renames a person
- **THEN** the new name is shown everywhere
