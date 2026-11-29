"""JSON artifact and Markdown summary (D1-D4)."""

import json
import unicodedata

from mt_change import find_pull
from mt_findings import build_findings, incomplete_collections, kept_changes

_ENDING = [
    "APPROVED means a person approved the final commit of the pull request. It does not check that the merged content matches the reviewed content.",
    "",
    "mergetally does not check whether the approver had write access at review time or was a required code owner.",
    "",
    "Agent work committed under a personal account looks like that person's work.",
]


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def render_json(output):
    """Return the JSON artifact text for output (sorted keys, indent 2, non-ASCII kept, final newline)."""
    return json.dumps(output, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def code_span(text):
    """Return text cleaned and wrapped in backticks for a Markdown table cell, or "-"."""
    if not isinstance(text, str):
        return "-"
    chars = []
    for ch in text:
        if ch in "\r\n\t\u2028\u2029":
            chars.append(" ")
        elif ch == "`":
            chars.append("'")
        elif unicodedata.category(ch) not in ("Cc", "Cf"):
            chars.append(ch)
    cleaned = "".join(chars)[:200].replace("|", "\\|")
    return "`" + cleaned + "`" if cleaned else "-"


def render_summary(doc):
    """Return the Markdown summary for the normalized document doc."""
    doc = _dict(doc)
    out = build_findings(doc)
    results = out["results"]
    status = out["status"]
    pulls = _list(_dict(doc.get("pulls")).get("items"))
    lines = ["# mergetally report (data: " + status + ")"]
    if status == "incomplete":
        names = ", ".join(incomplete_collections(doc)) or "none"
        unknown = sum(1 for r in results if "UNKNOWN" in r["codes"])
        lines.append("Some data could not be read. Incomplete collections: " + names
                     + ". Changes with UNKNOWN: " + str(unknown) + ".")
    sev = [r["severity"] for r in results]
    lines += ["", "Changes: " + str(len(results)) + " (flag " + str(sev.count("flag"))
              + ", warning " + str(sev.count("warning")) + ", unknown " + str(sev.count("unknown"))
              + ", ok " + str(sev.count("ok")) + ")", "", "Counts:"]
    counts = out["counts"]
    lines += ["- " + code + ": " + str(counts[code]) for code in sorted(counts)] or ["- none"]
    lines.append("")
    if not results:
        lines.append("No changes to the default branch were found in this window.")
    else:
        lines += ["| change | pull requests | codes | severity |", "| --- | --- | --- | --- |"]
        for result, item in zip(results, kept_changes(doc)):
            cid = result["change_id"]
            change = ("-" if cid is None else str(cid)) + " " + code_span(result["kind"]) + " " \
                + code_span(result["after"]) + " by " + code_span(_dict(item.get("actor")).get("login"))
            pieces = []
            for number in result["pull_numbers"]:
                piece = "#" + str(number)
                pull = find_pull(pulls, number)
                if pull is not None and isinstance(pull.get("title"), str):
                    piece += " " + code_span(pull["title"])
                pieces.append(piece)
            pull_cell = ", ".join(pieces) or "-"
            code_cell = ", ".join(result["codes"]) or "-"
            lines.append("| " + change + " | " + pull_cell + " | " + code_cell + " | "
                         + result["severity"] + " |")
    lines.append("")
    if out["notes"]:
        lines += ["Note: " + note for note in out["notes"]] + [""]
    if _dict(doc.get("rule_suites")).get("checked") is not True:
        ending = _ENDING + ["", "Admin bypasses were not checked (set `bypass-token` to a token with Administration: Read-only)."]
    else:
        ending = _ENDING
    lines += ending
    return "\n".join(lines) + "\n"
