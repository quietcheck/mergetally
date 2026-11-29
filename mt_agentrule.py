"""AI coding agent pull requests (C11). Uses mt_identity and mt_approval."""

from mt_approval import qualifying_reviews
from mt_identity import actor_known, login_in, same_actor

_DEFAULT_AGENTS = ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def agent_rule(pull, code, config):
    """Return [], ["REQUESTER_UNKNOWN"] or ["POSSIBLY_SELF_APPROVED"] for an agent pull request."""
    pull = _dict(pull)
    agents = _dict(config).get("agent_logins")
    agents = agents if isinstance(agents, list) else _DEFAULT_AGENTS
    author = _dict(pull.get("author"))
    if code != "APPROVED" or not login_in(author.get("login"), agents):
        return []
    assignees = _dict(pull.get("assignees"))
    commits = _dict(pull.get("commits"))
    known = [a for a in _list(assignees.get("items")) if actor_known(a)]
    authors = [_dict(c).get("author") for c in _list(commits.get("items"))]
    co_logins = [name for c in _list(commits.get("items"))
                 for name in _list(_dict(c).get("co_author_logins"))
                 if isinstance(name, str) and name]
    if assignees.get("complete") is not True or commits.get("complete") is not True \
            or (not known and not co_logins):
        return ["REQUESTER_UNKNOWN"]
    approvers = [_dict(_dict(pull.get("reviews")).get("items")[i]).get("user")
                 for i in qualifying_reviews(pull)]
    if not approvers:
        return []
    for approver in approvers:
        matched = (any(same_actor(approver, a) for a in known)
                   or any(same_actor(approver, a) for a in authors)
                   or login_in(_dict(approver).get("login"), co_logins))
        if not matched:
            return []
    return ["POSSIBLY_SELF_APPROVED"]
