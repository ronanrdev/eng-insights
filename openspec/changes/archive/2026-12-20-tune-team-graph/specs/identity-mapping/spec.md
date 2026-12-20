## MODIFIED Requirements

### Requirement: Bot detection
The system SHALL flag an engineer as a bot when discovery first creates it and any of
its emails or its display name matches a bot pattern: email local part or name ending in
`[bot]`; email local part or name equal (case-insensitive) to `copilot`, `dependabot`, `renovate`,
`github-actions`, `greenkeeper`, or `snyk-bot`. Manual flag changes MUST persist and
MUST NOT be overridden by later discovery.

#### Scenario: Known bots are flagged
- **WHEN** discovery creates engineers for `49699333+dependabot[bot]@users.noreply.github.com` and `alice@example.com`
- **THEN** the dependabot engineer is flagged as a bot and Alice's is not

#### Scenario: Real-world bot accounts
- **WHEN** discovery sees `27856297+dependabot-preview[bot]@users.noreply.github.com`, `66853113+pre-commit-ci[bot]@users.noreply.github.com`, and `117423508+pre-commit-ci-lite[bot]@users.noreply.github.com`
- **THEN** each is mapped to a separate engineer flagged as a bot
- **AND** these are not name-merged into one another

#### Scenario: Manual override persists
- **WHEN** an engineer is manually marked as a bot (or unmarked) and discovery runs again
- **THEN** the manual setting is unchanged

#### Scenario: Copilot
- **WHEN** discovery sees `198982749+Copilot@users.noreply.github.com`
- **THEN** the engineer is flagged as a bot
