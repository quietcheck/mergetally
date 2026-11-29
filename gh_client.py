"""Read-only GitHub REST client for the mergetally github/ layer.

Safety rules:
- GET only. Redirects are refused, so the token never travels to another URL.
- Pagination follows Link rel="next" only when it points at the same API origin.
  A full page without a next link is double-checked, never taken as the end.
- Every request counts against a fixed budget and a per-request time limit;
  when either runs out, callers see a failure and mark the data incomplete.
- Error values never contain the token or response bodies.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_BODY = 20 * 1024 * 1024
TIMEOUT = 30  # per socket operation
# Body read limit. Connect and headers are bounded only by TIMEOUT per socket
# operation, and one read may overrun by up to TIMEOUT; acceptable for GitHub.
REQUEST_SECONDS = 90
RUN_SECONDS = 20 * 60  # total time for all requests of one client
CHUNK = 64 * 1024
MAX_WAIT = 60
PER_PAGE = 100
MAX_RECORDING = 50 * 1024 * 1024
USER_AGENT = "mergetally-action"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _TooSlow(Exception):
    pass


def _read_limited(stream):
    """Read at most MAX_BODY + 1 bytes, giving up after REQUEST_SECONDS."""
    deadline = time.monotonic() + REQUEST_SECONDS
    parts = []
    size = 0
    while size <= MAX_BODY:
        if time.monotonic() > deadline:
            raise _TooSlow()
        piece = stream.read(min(CHUNK, MAX_BODY + 1 - size))
        if not piece:
            break
        parts.append(piece)
        size += len(piece)
    return b"".join(parts)


def _default_opener(*extra_handlers):
    opener = urllib.request.build_opener(_NoRedirect(), *extra_handlers)

    def fetch(url, headers):
        request = urllib.request.Request(url, method="GET")
        for name, value in headers.items():
            request.add_unredirected_header(name, value)
        try:
            with opener.open(request, timeout=TIMEOUT) as response:
                return response.status, _lower(response.headers), _read_limited(response)
        except urllib.error.HTTPError as error:
            # Error bodies are never used; do not read them.
            headers = _lower(error.headers)
            error.close()
            return error.code, headers, b""

    return fetch


def _lower(headers):
    if headers is None:
        return {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def parse_link_next(value):
    """Return the URL of rel="next" in a Link header, or None."""
    if not isinstance(value, str):
        return None
    for part in value.split(","):
        pieces = part.strip().split(";")
        if len(pieces) < 2:
            continue
        target = pieces[0].strip()
        if not (target.startswith("<") and target.endswith(">")):
            continue
        rels = [p.strip() for p in pieces[1:]]
        if 'rel="next"' in rels or "rel=next" in rels:
            return target[1:-1]
    return None


def _origin(url):
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if port is None:
        port = 443 if scheme == "https" else None
    return (scheme, (parts.hostname or "").lower(), port, parts.username, parts.password)


class Client:
    """GitHub REST GETs with a request budget.

    fetch(url, headers) -> (status, lowercased headers, body bytes) can be
    replaced in tests. sleep is replaceable too.
    """

    def __init__(self, api_url, token, budget, fetch=None, sleep=None):
        api_url = api_url.rstrip("/")
        parts = urllib.parse.urlsplit(api_url)
        if (parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment
                or parts.username or parts.password):
            raise ValueError("API URL must be an https URL without credentials, query or fragment")
        self.api_url = api_url
        self._path_prefix = parts.path
        self._token = token
        self.budget = budget
        self.used = 0
        # A slow or throttled API must not hold the runner for hours: past this point every
        # further request is refused like an exhausted budget, so the data becomes incomplete.
        self._clock = time.monotonic
        self.deadline = self._clock() + RUN_SECONDS
        self.errors = []
        self._fetch = fetch or _default_opener()
        self._sleep = sleep or time.sleep
        self.recording = None  # list of raw responses when enabled (record-input)
        self._recorded_bytes = 0

    def _headers(self):
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        return headers

    def url(self, path, params=None):
        segments = []
        for seg in path.strip("/").split("/"):
            if seg in ("", ".", ".."):
                # Never let a value climb out of its path position.
                segments.append(seg.replace(".", "%2E") or "%2F")
                continue
            segments.append(urllib.parse.quote(seg, safe=""))
        url = self.api_url + "/" + "/".join(segments)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return url

    def same_api(self, url):
        if not isinstance(url, str) or _origin(url) is None or _origin(url) != _origin(self.api_url):
            return False
        path = urllib.parse.urlsplit(url).path
        return self._path_prefix == "" or path == self._path_prefix or path.startswith(self._path_prefix + "/")

    def _note(self, what, status):
        entry = what + ": " + str(status)
        if entry not in self.errors:
            self.errors.append(entry)

    def get_url(self, url, what):
        """GET one URL. Returns (data, headers) or (None, None) on any failure."""
        if not self.same_api(url):
            self._note(what, "refused URL outside the API")
            return None, None
        waited = False
        while True:
            if self.used >= self.budget:
                self._note(what, "request budget exhausted")
                return None, None
            if self._clock() >= self.deadline:
                self._note(what, "run time limit reached")
                return None, None
            self.used += 1
            try:
                status, headers, body = self._fetch(url, self._headers())
            except _TooSlow:
                self._note(what, "request timed out")
                return None, None
            except Exception as error:
                self._note(what, "network error " + type(error).__name__)
                return None, None
            self._record(url, status, headers, body)
            if status in (403, 429) and not waited:
                wait = _rate_wait(headers)
                if wait is not None and self._clock() + wait < self.deadline:
                    waited = True
                    self._sleep(wait)
                    continue
            if status != 200:
                self._note(what, "HTTP " + str(status))
                return None, None
            if body is None or len(body) > MAX_BODY:
                self._note(what, "response too large")
                return None, None
            try:
                return json.loads(body.decode("utf-8")), headers or {}
            except (ValueError, UnicodeDecodeError, RecursionError, MemoryError):
                self._note(what, "invalid JSON")
                return None, None

    def _record(self, url, status, headers, body):
        """Keep the raw response for contract tests: path and query only, never headers except Link."""
        if self.recording is None:
            return
        size = len(body or b"")
        if self._recorded_bytes + size > MAX_RECORDING:
            if not self.recording or self.recording[-1] != "truncated":
                self.recording.append("truncated")
            return
        self._recorded_bytes += size
        parts = urllib.parse.urlsplit(url)
        link = (headers or {}).get("link")
        if isinstance(link, str):
            link = link.replace(self.api_url, "")
        try:
            data = json.loads((body or b"").decode("utf-8")) if status == 200 else None
        except (ValueError, UnicodeDecodeError, RecursionError, MemoryError):
            data = None
        self.recording.append({"path": parts.path[len(self._path_prefix):], "query": parts.query,
                               "status": status, "link": link, "body": data})

    def get(self, path, params=None, what=None):
        data, _ = self.get_url(self.url(path, params), what or path)
        return data

    def _next(self, headers, what):
        """Return (next URL or None, ok)."""
        url = parse_link_next(headers.get("link"))
        if url is not None and not self.same_api(url):
            self._note(what, "refused next page outside the API")
            return None, False
        return url, True

    def paginate(self, path, params, what, max_items, key=None):
        """Page-numbered list. Returns (items, complete).

        complete is False on any failure, on a page of the wrong shape, or when
        more than max_items would be needed. A full page without a next link is
        checked by asking for the following page explicitly; if that page is
        not empty the list is incomplete. key picks a list out of an object.
        """
        params = dict(params or {})
        params["per_page"] = PER_PAGE
        url = self.url(path, params)
        page_number = 1
        items = []
        while True:
            data, headers = self.get_url(url, what)
            if data is None:
                return items, False
            page = data.get(key) if key and isinstance(data, dict) else data
            if not isinstance(page, list):
                self._note(what, "unexpected response shape")
                return items, False
            items.extend(page)
            if len(items) > max_items:
                self._note(what, "more than " + str(max_items) + " items")
                return items[:max_items], False
            nxt, ok = self._next(headers, what)
            if not ok:
                return items, False
            if nxt is None:
                if len(page) < PER_PAGE:
                    return items, True
                probe = dict(params)
                probe["page"] = page_number + 1
                data, _ = self.get_url(self.url(path, probe), what)
                extra = data.get(key) if key and isinstance(data, dict) else data
                if extra == []:
                    return items, True
                self._note(what, "full page without a next link")
                return items, False
            url = nxt
            page_number += 1

    def paginate_until(self, path, params, what, max_items, stop):
        """Cursor-paginated list, newest first, ending at the first item for which stop(item) is true.

        Returns (items before that item, complete, stopped). The rest of that
        page, and the next page if the stop item was the last one, must all be
        stop items too; otherwise the order cannot be trusted and complete is
        False. A misplaced item two or more pages later is not detected; this
        relies on GitHub returning the list sorted.
        """
        params = dict(params or {})
        params["per_page"] = PER_PAGE
        url = self.url(path, params)
        items = []
        while True:
            data, headers = self.get_url(url, what)
            if data is None:
                return items, False, False
            if not isinstance(data, list):
                self._note(what, "unexpected response shape")
                return items, False, False
            nxt, ok = self._next(headers, what)
            if not ok:
                return items, False, False
            for position, item in enumerate(data):
                if stop(item):
                    rest = data[position + 1:]
                    if not all(stop(other) for other in rest):
                        self._note(what, "items out of order")
                        return items, False, True
                    if not rest and nxt is not None:
                        following, _ = self.get_url(nxt, what)
                        if not isinstance(following, list) or not all(stop(other) for other in following):
                            self._note(what, "items out of order or unreadable after the window")
                            return items, False, True
                    return items, True, True
                items.append(item)
                if len(items) > max_items:
                    self._note(what, "more than " + str(max_items) + " items")
                    return items[:max_items], False, False
            if nxt is None:
                if len(data) >= PER_PAGE:
                    self._note(what, "full page without a next link")
                    return items, False, False
                return items, True, False
            url = nxt


def _rate_wait(headers):
    """Seconds to wait before one retry, or None when the limit is not short-lived."""
    headers = headers or {}
    retry = headers.get("retry-after")
    if retry is not None:
        try:
            seconds = int(retry)
        except ValueError:
            return None
        return seconds if 0 <= seconds <= MAX_WAIT else None
    if headers.get("x-ratelimit-remaining") == "0":
        try:
            reset = int(headers.get("x-ratelimit-reset", ""))
        except ValueError:
            return None
        seconds = reset - int(time.time()) + 1
        return max(seconds, 1) if seconds <= MAX_WAIT else None
    return None
