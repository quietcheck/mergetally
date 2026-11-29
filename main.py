"""mergetally Action entry point.

Inputs arrive only through environment variables (never interpolated into a
shell script). Nothing from GitHub's data is printed to the log: logins and
titles appear only in the escaped Markdown summary and in the JSON file.
"""

import os
import sys

if sys.version_info < (3, 11):
    sys.stderr.write("mergetally needs Python 3.11 or newer (use ubuntu-24.04 or actions/setup-python).\n")
    sys.exit(2)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gh_client  # noqa: E402
import gh_collect  # noqa: E402
from mt_findings import build_findings  # noqa: E402
from mt_report import render_json, render_summary  # noqa: E402

ALLOWED_EVENTS = ("schedule", "workflow_dispatch")
MAX_DAYS = 90
SUMMARY_LIMIT = 900_000  # GitHub caps a step summary at 1 MiB
NO_CHANGES = "No changes to the default branch were found in this window."
_REPO_PART = "A-Za-z0-9._-"


def fail(message):
    sys.stderr.write("mergetally: " + message + "\n")
    sys.exit(2)


def parse_days(text):
    try:
        days = int(text)
    except (TypeError, ValueError):
        fail("input 'days' must be a whole number")
    if not 1 <= days <= MAX_DAYS:
        fail("input 'days' must be between 1 and " + str(MAX_DAYS))
    return days


def parse_budget(text):
    try:
        budget = int(text)
    except (TypeError, ValueError):
        fail("input 'max-requests' must be a whole number")
    if not 10 <= budget <= 5000:
        fail("input 'max-requests' must be between 10 and 5000")
    return budget


def parse_flag(text, name):
    value = (text or "").strip().lower()
    if value not in ("true", "false", ""):
        fail("input '" + name + "' must be true, false or empty")
    return value == "true"


# Fields a troubleshooting recording never keeps: the core does not read them, and they hold
# personal data (emails, git names) or credentials (clone tokens, signatures).
def redact(value, key=""):
    if isinstance(value, list):
        return [redact(item, key) for item in value]
    if not isinstance(value, dict):
        return value
    out = {}
    git_identity = key in ("author", "committer", "tagger") and "date" in value
    for k, v in value.items():
        if k in ("email", "temp_clone_token", "verification") or (git_identity and k == "name"):
            out[k] = None
        else:
            out[k] = redact(v, k)
    return out


def split_repo(text):
    import re
    match = re.fullmatch(r"([" + _REPO_PART + r"]+)/([" + _REPO_PART + r"]+)", text or "")
    if match is None or match.group(1) in (".", "..") or match.group(2) in (".", ".."):
        fail("GITHUB_REPOSITORY is missing or malformed")
    return match.group(1), match.group(2)


def collection_section(notes, errors):
    if not notes and not errors:
        return ""
    lines = ["", "## Data collection", ""]
    for text in notes + errors:
        lines.append("- " + text)
    return "\n".join(lines) + "\n"


def run(env, now, fetch=None, sleep=None):
    """Return (doc, output, summary). Separated from main() for tests."""
    event = env.get("GITHUB_EVENT_NAME", "")
    if event not in ALLOWED_EVENTS:
        fail("runs only on schedule or workflow_dispatch events; this run was started by another event")
    owner, name = split_repo(env.get("GITHUB_REPOSITORY"))
    days = parse_days(env.get("INPUT_DAYS", "7"))
    budget = parse_budget(env.get("INPUT_MAX_REQUESTS", "900"))
    token = env.get("INPUT_GITHUB_TOKEN", "")
    if not token:
        fail("input 'github-token' is empty")
    api_url = env.get("GITHUB_API_URL", "https://api.github.com")
    try:
        client = gh_client.Client(api_url, token, budget, fetch=fetch, sleep=sleep)
        suites = None
        bypass_token = env.get("INPUT_BYPASS_TOKEN", "")
        if bypass_token:
            suites = gh_client.Client(api_url, bypass_token, 100, fetch=fetch, sleep=sleep)
    except ValueError:
        fail("GITHUB_API_URL must be an https URL")
    config = {
        "allow_bots": gh_collect.parse_logins(env.get("INPUT_ALLOW_BOTS", ""), []),
        "agent_logins": gh_collect.parse_logins(env.get("INPUT_AGENT_LOGINS", ""),
                                                gh_collect.DEFAULT_AGENT_LOGINS),
    }
    if parse_flag(env.get("INPUT_RECORD_INPUT", "false"), "record-input"):
        client.recording = []
        if suites is not None:
            suites.recording = []
    collector = gh_collect.Collector(client, owner, name, config, suites)
    try:
        doc = collector.collect(days, now)
    except Exception as error:  # never a traceback, never a clean report
        collector.notes.append("collection stopped by an internal error (" + type(error).__name__
                               + "); nothing evaluated")
        doc = gh_collect.empty_doc(owner, name, days, now, config, suites is not None)
    output = build_findings(doc)
    errors = list(client.errors) + (list(suites.errors) if suites is not None else [])
    summary = render_summary(doc)
    changes = doc.get("changes") if isinstance(doc.get("changes"), dict) else {}
    if not output["results"] and changes.get("complete") is not True:
        # Nothing was found because nothing could be read, not because nothing happened.
        summary = summary.replace(NO_CHANGES, "No changes could be read; see Data collection below.")
    extra = collection_section(collector.notes, errors)
    summary = summary + extra
    if len(summary.encode("utf-8")) > SUMMARY_LIMIT:
        head = "# mergetally report (data: " + output["status"] + ")\n\n"
        summary = (head + "The full table is too large for a step summary; see the JSON file.\n"
                   + "Results: " + str(len(output["results"])) + "\n" + extra)
    run.last_recording = {"main": client.recording, "bypass": suites.recording if suites is not None else None}
    return doc, output, summary, client.used


def _append(path, text):
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def main():
    env = dict(os.environ)
    doc, output, summary, used = run(env, gh_collect.now_utc())
    base = env.get("RUNNER_TEMP") or "."
    out_dir = os.path.join(base, "mergetally")
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "mergetally.json")
    with open(json_path, "w", encoding="utf-8") as handle:
        handle.write(render_json(output))
    debug_dir = ""
    if parse_flag(env.get("INPUT_RECORD_INPUT", "false"), "record-input"):
        import json
        # A separate folder, so uploading `dir` never publishes the recording by accident.
        debug_dir = os.path.join(base, "mergetally-debug")
        os.makedirs(debug_dir, exist_ok=True)
        with open(os.path.join(debug_dir, "normalized-input.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
        with open(os.path.join(debug_dir, "raw-responses.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps(redact(getattr(run, "last_recording", None)), ensure_ascii=False) + "\n")
    if env.get("GITHUB_STEP_SUMMARY"):
        _append(env["GITHUB_STEP_SUMMARY"], summary)
    if env.get("GITHUB_OUTPUT"):
        _append(env["GITHUB_OUTPUT"], "status=" + output["status"] + "\njson-path=" + json_path + "\n"
                + "dir=" + out_dir + "\ndebug-dir=" + debug_dir + "\n")
    # Only fixed words and integers reach the log.
    counts = ", ".join(code + " " + str(output["counts"][code]) for code in sorted(output["counts"])) or "none"
    print("mergetally: status " + output["status"] + "; changes " + str(len(output["results"]))
          + "; codes: " + counts + "; requests " + str(used))


if __name__ == "__main__":
    main()
