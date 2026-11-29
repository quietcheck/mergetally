"""Admin bypass codes of one change from rule suites (C12). Uses mt_identity."""

from mt_identity import same_sha


def bypass_codes(change, rule_suites):
    """Return [], ["ADMIN_BYPASS"] or ["BYPASS_NOT_CHECKED"] for one change."""
    suites = rule_suites if isinstance(rule_suites, dict) else {}
    if suites.get("checked") is not True:
        return ["BYPASS_NOT_CHECKED"]
    after = change.get("after") if isinstance(change, dict) else None
    items = suites.get("items")
    matching = [
        suite for suite in (items if isinstance(items, list) else [])
        if isinstance(suite, dict) and same_sha(after, suite.get("after_sha"))
    ]
    results = [suite.get("result") for suite in matching]
    if "bypass" in results:
        return ["ADMIN_BYPASS"]
    if any(result not in ("pass", "fail") for result in results):
        return ["BYPASS_NOT_CHECKED"]
    if suites.get("complete") is not True and not matching:
        return ["BYPASS_NOT_CHECKED"]
    return []
