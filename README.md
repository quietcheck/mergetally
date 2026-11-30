# mergetally

A report-only GitHub Action. Once a week (or whenever you run it) it lists
every update of your repository's default branch in a chosen window and says,
for each one, whether a person other than the author approved the final
commit of the merged pull request. Direct pushes, force pushes, stale
approvals, bot-only approvals and bot merges are flagged. Anything it could not
read is reported as unknown, never as approved.

"Approved" here means: a GitHub user account other than the pull request's
author submitted an approving review on the exact commit that was merged,
before the merge. mergetally does not check whether that person had write
access at the time or was a required code owner.

It only reads your repository and blocks nothing. The report goes only to the
job summary and to a JSON file you can keep as an artifact.

## Why use it

Branch protection and rulesets prevent unreviewed merges where they are set
up, but they do not give you a record of what actually landed, and they do not
cover a repository where protection is missing, was off for a while, or was
bypassed. Rule insights and the audit log list events, and OpenSSF Scorecard
gives a score over recent commits. mergetally gives one line per update of the
default branch, including direct and force pushes, with a plain verdict on
whether a person other than the author approved what was merged. It suits small
teams that want supporting evidence of two-person review (for example for
SOC 2 or ISO 27001 change management) without a paid compliance platform. If
you already use one that checks pull request reviews, you may not need this.

The report is not signed, and workflow artifacts expire (90 days by default,
often less). If you use the reports as evidence, copy `mergetally.json` to
wherever you keep records, and treat it as one input to your review, not as a
certificate.

## Quick start

Add this file to your repository as `.github/workflows/mergetally.yml`:

```yaml
name: mergetally
on:
  schedule:
    - cron: "17 3 * * 1"     # every Monday at 03:17 UTC
  workflow_dispatch:          # adds a "Run workflow" button; manual runs use the same days value
permissions:
  contents: read
  pull-requests: read
jobs:
  report:
    runs-on: ubuntu-24.04
    steps:
      - id: tally
        uses: quietcheck/mergetally@v0
        with:
          days: "8"           # one day of overlap between weekly runs
          allow-bots: dependabot[bot]
      - uses: actions/upload-artifact@v4
        with:
          name: mergetally
          path: ${{ steps.tally.outputs.dir }}
```

The Action analyzes the repository the workflow runs in and uses the
workflow's own `GITHUB_TOKEN` automatically; you do not pass a token.

`@v0` points to v0.1.1 and is not moved by later releases (v0.1.2 changed only
the Marketplace listing, not the code). For supply-chain safety, pin both
`uses:` lines to a full commit SHA instead, keeping the version as a comment:

```yaml
      - id: tally
        uses: quietcheck/mergetally@<40-character SHA>   # v0.1.1
        ...
      - uses: actions/upload-artifact@<40-character SHA>  # v4.x.y
```

The SHA of each mergetally release is on this repository's Releases page (the
commit the release tag points to); for `actions/upload-artifact`, take it from
that project's Releases page the same way.

After a run, open the run's page: the table is in the job summary, and the
`mergetally` artifact holds `mergetally.json`.

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `days` | `7` | How many days back from the start of the run to look, 1 to 90. |
| `allow-bots` | empty | Bot logins whose pull requests may merge without a human approval, separated by commas or new lines, for example `dependabot[bot], renovate[bot]`. A listed bot's pull request is ok only if every commit in it is also by listed bots. |
| `agent-logins` | empty | Logins of AI coding agents. Empty means `Copilot`, `copilot-swe-agent` and `copilot-swe-agent[bot]`. |
| `bypass-token` | empty | Optional token to check admin bypasses of rulesets (see below). |
| `max-requests` | `900` | Upper limit on GitHub API requests per run, 10 to 5000. |
| `record-input` | `false` | `true` also writes `normalized-input.json` and `raw-responses.json` to a separate folder (output `debug-dir`) for troubleshooting. Emails, git names and signatures are removed, but logins, titles, pull request descriptions and commit messages remain: do not upload them from a public repository. Accepts `true`, `false` or empty. |
| `github-token` | `${{ github.token }}` | Token for reading the repository. Leave it unset. |

Any input outside its allowed values (for example `days: "0"` or
`record-input: "yes"`) fails the step with exit code 2 before anything is read.

## Outputs

| Output | Meaning |
| --- | --- |
| `status` | `complete`, or `incomplete` when some data could not be read (see below). |
| `json-path` | Path of `mergetally.json`. |
| `dir` | Folder holding `mergetally.json`; upload it with `actions/upload-artifact`. |
| `debug-dir` | Folder holding the `record-input` files, or empty. |

## Reading the report

Each row is one update of the default branch: its id, kind, the commit the
branch moved to, who made it, the pull requests it belongs to, its codes, and
its severity. The severity is the worst of the row's codes, in this order:
flag (needs attention), then warning, then unknown (check by hand), then ok.

| Code | Severity | Meaning |
| --- | --- | --- |
| `APPROVED` | ok | Someone other than the author approved the final commit before the merge. |
| `ALLOWLISTED_BOT_MERGE` | ok | A pull request by a bot in `allow-bots`, merged without a human approval. |
| `NO_APPROVAL` | flag | Merged without an approval by someone other than the author. |
| `STALE_APPROVAL` | flag | The approval was for an earlier commit; new commits were pushed and merged without a fresh approval. |
| `BOT_ONLY_APPROVAL` | flag | The only approvals came from bots. |
| `BOT_MERGE` | flag | A pull request by a bot that is not in `allow-bots`, merged without a human approval. |
| `DIRECT_PUSH` | flag | Pushed straight to the default branch, not through a merged pull request. |
| `FORCE_PUSH` | flag | The default branch was force-pushed; history before it may have been rewritten. |
| `POSSIBLY_SELF_APPROVED` | warning | An AI agent's pull request was approved only by the person who asked the agent for it. |
| `REQUESTER_UNKNOWN` | warning | An AI agent's pull request was approved, but who asked for it could not be determined. |
| `ADMIN_BYPASS` | warning | An admin bypassed a ruleset for this update. |
| `BYPASS_NOT_CHECKED` | unknown | Bypasses were not checked (no `bypass-token`, or their data was incomplete). |
| `UNKNOWN` | unknown | Something needed for the decision could not be read; see the table below. |

A row with only `APPROVED` and `BYPASS_NOT_CHECKED` is approved; its severity
is "unknown" only because bypasses were not checked. `BYPASS_NOT_CHECKED` alone
does not make the status incomplete.

A row of kind `push` that also lists a pull request is a direct push that
contained that pull request's commits, so GitHub marked the pull request
merged. The row gets `DIRECT_PUSH` plus that pull request's approval code.
Open pull requests, and pull requests whose commits landed through another one
(see "Behavior and limits"), have no row of their own.

### When a row is UNKNOWN or the status is incomplete

`status: incomplete` means at least one row is `UNKNOWN` or some list could
not be read in full. The notes in the JSON file, and the "Data collection"
section of the summary, say why.

| Cause | What you see | What to do |
| --- | --- | --- |
| Force push | `FORCE_PUSH, UNKNOWN`; note "history before a force push may be incomplete" | Find out who force-pushed and why; compare with your previous report. |
| Update of an unrecognized kind | kind is empty (for example the branch's very first commit) | Open the commit (`after`) on GitHub and check how it got there. |
| Budget or time limit | Data collection note "request budget exhausted" or "run time limit reached" | Raise `max-requests` or shorten `days`, and run again. |
| Missing permission or API error | Data collection note with an HTTP status, for example 403 | Check the workflow's `permissions:` block and run again. |
| A merge commit that belongs to no merged pull request | Data collection note "a landed commit belongs to no merged pull request" | Open the change on GitHub and check where that commit came from. |
| Deleted user or missing review data | `UNKNOWN` on a pull request row | Open the pull request and check its reviews by hand. |

### The JSON file

`mergetally.json` has:

- `status`: `complete` or `incomplete`.
- `results`: one object per row, oldest update first, with `change_id` (GitHub's id for the update), `kind` (`push`,
  `pr_merge`, `merge_queue_merge`, `force_push`, or null if unrecognized),
  `after` (the commit the branch moved to), `pull_numbers`, `codes` (sorted)
  and `severity`.
- `counts`: for each code that appears, the number of rows that have it.
- `notes`: why the report is incomplete, if it is.

A window with no updates gives an empty `results` list, status `complete`, and
still writes the file and the artifact.

## Checking admin bypasses

Rulesets can let admins bypass required reviews. To report those bypasses,
someone with admin access to the repository:

1. Creates a fine-grained personal access token (profile picture > Settings >
   Developer settings > Personal access tokens > Fine-grained tokens): resource
   owner your organization (or you), repository access only this repository,
   repository permission **Administration: Read-only**, and a short expiry.
2. Saves it as a repository secret (repository Settings > Secrets and
   variables > Actions > New repository secret), for example
   `MERGETALLY_BYPASS_TOKEN`.
3. Adds one line to the existing `with:` block of the mergetally step, keeping
   `days` at 28 or less:
   ```yaml
        with:
          days: "8"
          allow-bots: dependabot[bot]
          bypass-token: ${{ secrets.MERGETALLY_BYPASS_TOKEN }}
   ```

The workflow's `permissions:` block does not change. If the token is expired,
revoked or missing the permission, the run still finishes: rows say
`BYPASS_NOT_CHECKED`, the status is `incomplete`, and the Data collection
section shows the HTTP error. Fine-grained tokens expire, so put a reminder in
your calendar to replace the secret before the expiry date; a report that
suddenly turns `incomplete` with an HTTP 401 note usually means the token
expired. GitHub keeps bypass records (rule suites) for
about a month, so with a `bypass-token` the window is limited to 28 days; a
longer `days` marks the bypass data incomplete. Rulesets are available on public
repositories and on GitHub Team and Enterprise plans; without rulesets there is
nothing to bypass.

## Behavior and limits

- It runs only on `schedule` and `workflow_dispatch`. On any other event (for
  example `pull_request`) the step fails with exit code 2 and does nothing, so it
  never runs on code from a pull request.
- It needs a Linux or macOS runner with Python 3.11 or newer (`ubuntu-24.04` has
  it). With an older Python the step fails with exit code 2. Windows runners are
  not supported. It needs no checkout and has no dependencies.
- A finished run always exits 0, even when rows are flagged. Use the `status`
  output or the JSON file if you want a later step to act on the result.
- The window is the `days` before the moment the run starts. Scheduled runs
  often start a few minutes late, so with `days` equal to the schedule's interval
  two reports can leave a small gap. Use one extra day, as in the quick start;
  rows that appear in two reports have the same `change_id`.
- Each commit that lands costs one API request, and each merged pull request
  about four more (the pull request, its commits, its reviews, sometimes its
  events), so a large merge (up to 250 commits) uses a large part of
  `max-requests`. Requests also stop after 20 minutes. When either limit is
  reached, the rest is reported as unknown and the status is `incomplete`.
- If a commit that landed with a pull request merge cannot be tied to a merged
  pull request, the whole update is reported as unknown rather than judged by the
  other commits.
- If pull request B contains pull request A's commits and B is merged, the
  update is credited to B. A is not listed, because GitHub reports only B for
  those commits.
- `contents: read` and `pull-requests: read` are enough for every request the
  Action makes with `GITHUB_TOKEN`. If a permission is missing, the affected data
  is reported as unknown.
- The Action sends only GET requests to the GitHub API, refuses redirects,
  follows pagination only on the same API host, and prints no logins or titles
  to the log.

## Tested live in v0.1

Merge, squash and rebase merges, stale and dismissed approvals, unreviewed and
self-merged pull requests, direct pushes and force pushes were tested on a live
repository, and the recorded responses are replayed as contract tests. Admin
bypass, merge queue merges, Copilot agent pull requests, and Dependabot or
Renovate pull requests (including `allow-bots`) are covered by test fixtures
only.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the code layout, rules and tests.

## Security

Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).

## License

MIT. mergetally is free to use. A paid org-wide edition is being considered.
