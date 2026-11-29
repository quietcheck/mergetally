"""Assemble the findings output from one normalized document (B1, B2, B4, B5, C13)."""

from mt_bypass import bypass_codes
from mt_change import change_codes, change_pull_numbers, find_pull
from mt_codes import severity

_EVALUATED_KINDS = ("push", "pr_merge", "merge_queue_merge")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def kept_changes(doc):
    """Return the changes of doc after removing later duplicates of a non-null id."""
    seen = set()
    kept = []
    for item in _list(_dict(_dict(doc).get("changes")).get("items")):
        item = _dict(item)
        cid = item.get("id")
        if _is_int(cid):
            if cid in seen:
                continue
            seen.add(cid)
        kept.append(item)
    return kept


def incomplete_collections(doc):
    """Return the names of incomplete collections, e.g. ["changes", "pull #3 reviews"]."""
    d = _dict(doc)
    names = []
    if _dict(d.get("changes")).get("complete") is not True:
        names.append("changes")
    pulls_doc = _dict(d.get("pulls"))
    if pulls_doc.get("complete") is not True:
        names.append("pulls")
    suites = _dict(d.get("rule_suites"))
    if suites.get("checked") is True and suites.get("complete") is not True:
        names.append("rule_suites")
    pulls = _list(pulls_doc.get("items"))
    handled = set()
    for change in kept_changes(d):
        if change.get("kind") not in _EVALUATED_KINDS:
            continue
        for number in change_pull_numbers(change):
            if number in handled:
                continue
            handled.add(number)
            pull = find_pull(pulls, number)
            if pull is None:
                continue
            for part in ("assignees", "commits", "reviews"):
                if _dict(pull.get(part)).get("complete") is not True:
                    names.append(f"pull #{number} {part}")
    return names


def build_findings(doc):
    """Return {"status", "results", "counts", "notes"} for doc."""
    d = _dict(doc)
    pulls = _list(_dict(d.get("pulls")).get("items"))
    config = d.get("config")
    suites = d.get("rule_suites")
    results = []
    counts = {}
    notes = []
    for change in kept_changes(d):
        evaluated = change_codes(change, pulls, config)
        codes = sorted(set(evaluated["codes"]) | set(bypass_codes(change, suites)))
        for note in evaluated["notes"]:
            if note not in notes:
                notes.append(note)
        cid = change.get("id")
        kind = change.get("kind")
        after = change.get("after")
        results.append({
            "change_id": cid if _is_int(cid) else None,
            "kind": kind if isinstance(kind, str) else None,
            "after": after if isinstance(after, str) else None,
            "pull_numbers": change_pull_numbers(change),
            "codes": codes,
            "severity": severity(codes),
        })
        for code in codes:
            counts[code] = counts.get(code, 0) + 1
    unknown = any("UNKNOWN" in result["codes"] for result in results)
    status = "incomplete" if incomplete_collections(d) or unknown else "complete"
    return {"status": status, "results": results, "counts": counts, "notes": notes}
