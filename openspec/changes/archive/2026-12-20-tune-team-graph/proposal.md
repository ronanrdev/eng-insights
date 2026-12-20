## Why

Trying the team graph on `vitejs/vite` (10,061 commits) showed three problems: GitHub's Copilot counted as
a person, someone with 84 changed lines landed in the worst corner, and one very active person squashed
everyone else against the left edge.

## What Changes

- Copilot is recognised as a bot.
- Rework is only given to people with at least 100 changed lines. In Vite, every reading above 15% came
  from someone below that. People left off the graph are named beneath it.
- Total impact and commits use a logarithmic axis, with a switch to an even scale.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `identity-mapping`: one more known bot.
- `teams`: minimum code for rework, and axis scale.

## Impact

- People already stored keep their bot flag: Copilot needs marking once in existing databases.
