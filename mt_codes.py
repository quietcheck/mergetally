"""Severity of codes (B2, B3) and all codes of one pull request (C6-C11)."""

from mt_agentrule import agent_rule
from mt_approval import approval_code
from mt_botrule import bot_rule

_LEVEL = {
    "NO_APPROVAL": "flag", "STALE_APPROVAL": "flag", "BOT_ONLY_APPROVAL": "flag",
    "DIRECT_PUSH": "flag", "FORCE_PUSH": "flag", "BOT_MERGE": "flag",
    "ALLOWLISTED_BOT_MERGE": "ok", "POSSIBLY_SELF_APPROVED": "warning",
    "REQUESTER_UNKNOWN": "warning", "ADMIN_BYPASS": "warning",
    "BYPASS_NOT_CHECKED": "unknown", "UNKNOWN": "unknown", "APPROVED": "ok",
}
_RANK = {"ok": 0, "unknown": 1, "warning": 2, "flag": 3}


def severity(codes):
    """Return the worst severity of codes: "flag", "warning", "unknown" or "ok"."""
    best = "ok"
    for code in codes if isinstance(codes, list) else []:
        level = _LEVEL.get(code) if isinstance(code, str) else None
        if level is not None and _RANK[level] > _RANK[best]:
            best = level
    return best


def pull_codes(pull, config):
    """Return the sorted codes of one pull request: approval code, bot rule, then agent rule."""
    pull = pull if isinstance(pull, dict) else {}
    config = config if isinstance(config, dict) else {}
    codes = bot_rule(pull, approval_code(pull), config)
    codes = codes + agent_rule(pull, codes[0], config)
    return sorted(set(codes))
