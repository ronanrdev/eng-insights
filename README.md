# eng-insights

Internal tool that surfaces git activity per engineer and team as **conversation
starters, not a leaderboard**. It syncs git repositories,
matches commits to people, and shows the results in a local web UI and on the command line.

## Layout

```
openspec/
  config.yaml                         project context for OpenSpec
  specs/                              specs of finished changes
  changes/                            proposal, spec scenarios, design, tasks per change
src/eng_insights/                     the package; web/ is the local web UI
tests/                                tests encoding the spec scenarios
CONVENTIONS.md                        rules the local model must follow
scripts/aider-task.sh                 runs one task through Aider + Ollama
.aider.model.settings.yml             sets the Ollama context window for Aider
```

## One-time setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install pytest ruff
git init && git add -A && git commit -m "Planner: spec, stubs, tests"

# OpenSpec: run init first, then merge in this repo's config and change folder.
# If init already created openspec/config.yaml, merge the `context:` and `rules:`
# blocks from this repo's copy into it instead of overwriting.
openspec init --tools claude
openspec validate add-repo-ingestion
```

`pytest` works without installing the package (`pythonpath = src` in `pyproject.toml`).
Requires Python 3.11+ and git 2.32+.

## The implementation loop (local model)

Make sure Ollama is running with the model pulled, then work through
`openspec/changes/add-repo-ingestion/tasks.md` in order, one task per session:

| Task | Source file | Test command |
|---|---|---|
| 2.1 | `src/eng_insights/ingestion/classify.py` | `pytest tests/test_classify.py` |
| 3.1 | `src/eng_insights/git.py` | `pytest tests/test_git_helpers.py` |
| 4.1 | `src/eng_insights/ingestion/gitlog.py` | `pytest tests/test_gitlog_parse.py -k "rename_path or numstat_line"` |
| 4.2 | `src/eng_insights/ingestion/gitlog.py` | `pytest tests/test_gitlog_parse.py` |
| 4.3 | `src/eng_insights/ingestion/gitlog.py` | `pytest tests/test_gitlog_read.py` |
| 5.1 | `src/eng_insights/db.py` | `pytest tests/test_db.py` |
| 6.1 | `src/eng_insights/ingestion/clone.py` | `pytest tests/test_clone.py` |
| 7.1 | `src/eng_insights/ingestion/sync.py` | `pytest tests/test_sync.py` |
| 8.1 | `src/eng_insights/cli.py` | `pytest tests/test_cli.py` |

Example (task 2.1):

```bash
scripts/aider-task.sh src/eng_insights/ingestion/classify.py tests/test_classify.py
# task 4.1 (optional third argument is a pytest -k expression):
scripts/aider-task.sh src/eng_insights/ingestion/gitlog.py tests/test_gitlog_parse.py "rename_path or numstat_line"
```

Or run Aider by hand:

```bash
export OLLAMA_API_BASE=http://127.0.0.1:11434
aider --model ollama_chat/qwen2.5-coder:14b --edit-format whole \
  --read CONVENTIONS.md --read openspec/changes/add-repo-ingestion/design.md \
  --read tests/test_classify.py \
  --test-cmd "python3 -m pytest tests/test_classify.py -x -q" --auto-test \
  src/eng_insights/ingestion/classify.py
```

(Flags are from Aider's docs as of writing; confirm with `aider --help`.)

### Rules of the loop

1. After each task run the task's tests yourself. Do not trust the model's "done".
2. Commit when green: `git commit -am "task 2.1"`.
3. If the model fails the same task three times, stop and send the failing output
   to the frontier model instead of letting it thrash. Usually the fix is a
   clearer docstring, not a bigger model.
4. Never let the local model edit `tests/`, `models.py`, or the `SCHEMA` constant.
   `git diff --stat -- tests` should always be empty.

## Review and archive

When `pytest` is fully green and `ruff check src` is clean, hand the diff to the
frontier model to review against the scenarios in
`openspec/changes/add-repo-ingestion/specs/repo-ingestion/spec.md`. Then:

```bash
openspec validate add-repo-ingestion
openspec archive add-repo-ingestion
```

## Using it

```bash
export GITHUB_TOKEN=...          # only needed for private repos; only sent to github.com
python3 -m eng_insights add-repo https://github.com/your-org/your-repo.git
python3 -m eng_insights sync
python3 -m eng_insights report leaderboard --since 2026-01-01   # also: weekly, recent
python3 -m eng_insights engineers list                          # also: merge, unmerge, rename, mark-bot
```

Run these from the repo root with `PYTHONPATH=src` (or `pip install -e .`).

## Web UI

```bash
pip install -e '.[dev,web]'
eng-insights demo-db demo.db      # made-up data
eng-insights serve --db demo.db   # http://127.0.0.1:8000
```

**Activity** shows every repository together: a row per person, a column per day and a circle per
commit, sized by impact. Each repository also has an overview and its own **Activity by day** page. Impact adds log2(1 + lines) for every separate edit, plus 2
for every file after the first (`reports/impact.py`). Databases from before this was added fill in the
missing measurements on their next sync.

**Admin** creates teams and chooses who is in them. **Teams** plots a team's members on two measures, by
default total impact against rework: the share of changed lines that replaced the person's own code from
the last 21 days. See `reports/team.py`.

## Not built yet

A page for correcting engineers, co-author trailers, PR and review
data, non-default branches, and authentication (the web UI is for localhost only).
