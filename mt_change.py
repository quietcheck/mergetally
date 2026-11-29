"""Codes of one change from its kind and its pull requests (C1-C4, B4). Uses mt_codes."""

from mt_codes import pull_codes


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def change_pull_numbers(change):
    """Return the int entries of change["pull_numbers"] in order (bools and other types dropped)."""
    if not isinstance(change, dict) or not isinstance(change.get("pull_numbers"), list):
        return []
    return [n for n in change["pull_numbers"] if _is_int(n)]


def _matches(pulls, number):
    """Return every dict in pulls whose int "number" equals number."""
    if not isinstance(pulls, list) or not _is_int(number):
        return []
    return [p for p in pulls if isinstance(p, dict) and _is_int(p.get("number")) and p["number"] == number]


def find_pull(pulls, number):
    """Return the first pull dict in the list pulls whose number equals number, else None."""
    hits = _matches(pulls, number)
    return hits[0] if hits else None


def change_codes(change, pulls, config):
    """Return {"codes": sorted codes, "notes": [str]} for one change (bypass excluded)."""
    change = change if isinstance(change, dict) else {}
    kind = change.get("kind")
    numbers = change_pull_numbers(change)
    codes = set()
    notes = []
    evaluate = False
    if kind == "push":
        codes.add("DIRECT_PUSH")
        evaluate = True
    elif kind == "force_push":
        codes.update(["FORCE_PUSH", "UNKNOWN"])
        notes.append("history before a force push may be incomplete")
    elif kind in ("pr_merge", "merge_queue_merge"):
        evaluate = True
        if not numbers:
            codes.add("UNKNOWN")
    else:
        codes.add("UNKNOWN")
    if change.get("pulls_mapped") is not True:
        codes.add("UNKNOWN")
    if evaluate:
        for number in numbers:
            hits = _matches(pulls, number)
            if len(hits) == 1:
                codes.update(pull_codes(hits[0], config))
            else:
                codes.add("UNKNOWN")
    return {"codes": sorted(codes), "notes": notes}
