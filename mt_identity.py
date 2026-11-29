"""Identity, SHA and timestamp helpers for the normalized mergetally input (A9, A10, A11)."""

from datetime import datetime


def _login(value):
    """Return value if it is a non-empty str, else None."""
    return value if isinstance(value, str) and value else None


def _id(value):
    """Return value if it is an int and not a bool, else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _instant(value):
    """Return the aware datetime for value, or None if it is unusable."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def actor_known(actor):
    """Return True when actor is a dict with an int id or a non-empty str login."""
    if not isinstance(actor, dict):
        return False
    return _id(actor.get("id")) is not None or _login(actor.get("login")) is not None


def same_login(a, b):
    """Return True when a and b are non-empty strs equal under str.casefold()."""
    left, right = _login(a), _login(b)
    return left is not None and right is not None and left.casefold() == right.casefold()


def same_actor(a, b):
    """Return True when two actors are the same person (ids decide when both present, else logins)."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    id_a, id_b = _id(a.get("id")), _id(b.get("id"))
    if id_a is not None and id_b is not None:
        return id_a == id_b
    return same_login(a.get("login"), b.get("login"))


def login_in(login, logins):
    """Return True when login matches (same_login) some entry of the list logins."""
    return isinstance(logins, list) and any(same_login(login, entry) for entry in logins)


def same_sha(a, b):
    """Return True when a and b are non-empty strs equal ignoring case."""
    return isinstance(a, str) and isinstance(b, str) and bool(a) and bool(b) and a.casefold() == b.casefold()


def compare_instants(a, b):
    """Compare two ISO 8601 timestamps with a zone: -1, 0 or 1, or None if either is unusable."""
    left, right = _instant(a), _instant(b)
    if left is None or right is None:
        return None
    if left < right:
        return -1
    if left > right:
        return 1
    return 0
