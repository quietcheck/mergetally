"""Bot pull requests (C10). Uses mt_identity."""

from mt_identity import login_in

DEFAULT_AGENTS = ["Copilot", "copilot-swe-agent", "copilot-swe-agent[bot]"]


def bot_rule(pull, code, config):
    """Apply the bot rule to approval code; return [code], ["ALLOWLISTED_BOT_MERGE"], ["ALLOWLISTED_BOT_MERGE", "UNKNOWN"] or [code, "BOT_MERGE"]."""
    pull = pull if isinstance(pull, dict) else {}
    cfg = config if isinstance(config, dict) else {}
    allow = cfg.get("allow_bots")
    agents = cfg.get("agent_logins")
    if not isinstance(agents, list):
        agents = DEFAULT_AGENTS
    author = pull.get("author")
    if not isinstance(author, dict) or author.get("type") != "Bot" or code == "APPROVED":
        return [code]
    commits = pull.get("commits") if isinstance(pull.get("commits"), dict) else {}
    items = commits.get("items") if isinstance(commits.get("items"), list) else []
    allowed = (login_in(author.get("login"), allow) and not login_in(author.get("login"), agents)
               and commits.get("complete") is True and len(items) > 0)
    for item in items:
        item = item if isinstance(item, dict) else {}
        commit_author = item.get("author") if isinstance(item.get("author"), dict) else {}
        co_authors = item.get("co_author_logins") if isinstance(item.get("co_author_logins"), list) else []
        allowed = allowed and login_in(commit_author.get("login"), allow)
        allowed = allowed and all(login_in(entry, allow) for entry in co_authors)
    if not allowed:
        return [code, "BOT_MERGE"]
    if code == "UNKNOWN":
        return ["ALLOWLISTED_BOT_MERGE", "UNKNOWN"]
    return ["ALLOWLISTED_BOT_MERGE"]
