## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: Axis scale
The team graph SHALL draw total impact and commits on a logarithmic axis by default and say so, and offer
an even scale with `scale=even`.

#### Scenario: Even scale
- **WHEN** `scale=even` is given
- **THEN** both axes are linear
