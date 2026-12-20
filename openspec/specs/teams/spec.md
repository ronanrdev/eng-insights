# teams Specification

## Purpose

Let a person group engineers into teams and compare a team's members on a few measures.

## Requirements

### Requirement: Manage teams
`/admin/teams` SHALL let a user create, rename and delete teams and choose their members. Names are unique
ignoring case. A person can be in several teams. Deleting a team keeps its people and commits.

#### Scenario: Create a team
- **WHEN** the user creates "Core" and chooses two people
- **THEN** "Core" is listed with 2 people

#### Scenario: Name already used
- **WHEN** the user creates "core" while "Core" exists
- **THEN** an error is shown and nothing changes

#### Scenario: Merged people
- **WHEN** a team member is merged into another engineer
- **THEN** the surviving engineer is in the team

### Requirement: Member measures
For a period, the system SHALL give each member, across all repositories: total impact (at most 100 per
commit), median impact per commit, commits, active days, and rework. Rework is the percentage of the
member's changed lines that replaced or deleted their own code written at most 21 days earlier.
It is not given to members with fewer than 100 changed lines.

#### Scenario: Only own code is rework
- **WHEN** a person changes 128 lines, replacing 32 recent lines of their own and 64 of a colleague's
- **THEN** their rework is 25%

#### Scenario: Too little code
- **WHEN** a member changed 99 lines in the period
- **THEN** they have no rework value, and they are named beneath the rework graph instead of plotted

### Requirement: Team graph
`/teams/{id}` SHALL plot each member with commits in the period on two measures, by default impact
against rework, with a choice of measures for each axis. Measures where less is better are flipped, so the
better side is always right and up. Lines mark the team's medians, and a table lists every member.

#### Scenario: Default axes
- **WHEN** a team is opened
- **THEN** high impact and low rework is the top right corner

#### Scenario: Other axes
- **WHEN** commits and active days are chosen
- **THEN** the graph shows those measures

#### Scenario: Member without commits
- **WHEN** a member has no commits in the period
- **THEN** they are in the table but not on the graph

### Requirement: Axis scale
The team graph SHALL draw total impact and commits on a logarithmic axis by default and say so, and offer
an even scale with `scale=even`.

#### Scenario: Even scale
- **WHEN** `scale=even` is given
- **THEN** both axes are linear
