# Contributing to mergetally

## Layout

- `action.yml`: composite Action; runs `python3 -I main.py` with inputs passed
  only as environment variables.
- `main.py`, `gh_client.py`, `gh_collect.py`, `gh_normalize.py`: the GitHub
  layer. It reads the REST API with GET requests only, refuses redirects,
  follows pagination only on the same API host, stops at `max-requests`, and
  passes anything it could not read to the core as incomplete.
- `mt_*.py`: the pure core. It reads one normalized JSON document describing the
  updates of the default branch (changes, merged pull requests, reviews, rule
  suites, config) and returns findings plus a JSON artifact and a Markdown
  summary. It never calls GitHub. Every module is a single top-level file;
  modules import each other by plain name (for example
  `from mt_identity import same_actor`).

## Rules for the core (`mt_*.py`)

- Pure and deterministic: no I/O, no clock, no randomness, no global state.
- Standard library only, limited to: math, re, collections, collections.abc,
  dataclasses, typing, itertools, functools, json, string, decimal, fractions,
  statistics, bisect, heapq, enum, abc, operator, textwrap, copy, numbers,
  datetime (parsing only, `datetime.fromisoformat`), unicodedata.
- Inputs and outputs are plain JSON-style values: None, bool, int, float, str,
  list, and dict with str keys. Never return tuples, sets or custom objects.
- Any field may be null or missing; missing is treated like null, a value of
  the wrong type like null, and unknown fields are ignored. Functions never
  raise and never modify their arguments.
- bool is never accepted where an int is expected. Logins and SHAs compare
  case-insensitively.
- Missing or undecidable data yields UNKNOWN, never APPROVED.

## Core modules

| Module | API | Purpose |
| --- | --- | --- |
| mt_identity.py | `actor_known`, `same_login`, `same_actor`, `login_in`, `same_sha`, `compare_instants` | identity, SHA and timestamp helpers |
| mt_decisive.py | `decisive_reviews(reviews)` | each reviewer's latest decisive review |
| mt_approval.py | `qualifying_reviews(pull)`, `approval_code(pull)` | approval code of one pull request |
| mt_botrule.py | `bot_rule(pull, code, config)` | allowlisted bot merges and BOT_MERGE |
| mt_agentrule.py | `agent_rule(pull, code, config)` | AI agent pull requests approved by their requester |
| mt_codes.py | `severity(codes)`, `pull_codes(pull, config)` | severity table and all codes of one pull request |
| mt_change.py | `change_pull_numbers`, `find_pull`, `change_codes(change, pulls, config)` | codes of one change |
| mt_bypass.py | `bypass_codes(change, rule_suites)` | admin bypass from rule suites |
| mt_findings.py | `kept_changes`, `incomplete_collections`, `build_findings(doc)` | the findings output |
| mt_report.py | `render_json(output)`, `code_span(text)`, `render_summary(doc)` | JSON artifact and Markdown summary |

## Tests

From the repository root, with Python 3.11 or newer:

- `python3 -I tests/test_gh.py`: the GitHub layer, against a fake API.
- `python3 -I tests/test_contract.py`: replays recorded responses from a live
  test repository (`tests/contract/`) and checks the exact normalized input and
  report.
- `python3 -I tests/test_notlive.py`: fixture-only cases not tested live (admin
  bypass, merge queue, Copilot, Dependabot, Renovate).
- `pytest tests`: the core tests (`tests/test_mt_*.py`, pytest-style).

Contract data is scrubbed before it is committed: no tokens, personal logins,
ids, emails, commit signatures or original SHAs and times.
