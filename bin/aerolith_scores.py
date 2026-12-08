"""Fetch Aerolith daily challenge scores and sync them to Google Sheets.

Runs on macOS system Python (3.9+) and GitHub Actions. All Aerolith fetching,
parsing, merging, and JSON/CSV export uses only the Python standard library.
Writing directly to Google Sheets via a service account uses ``google-auth``
(installed in the GitHub Actions workflow).
"""

from __future__ import annotations

import concurrent.futures
import csv
import datetime
import html
import http.cookiejar
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

try:
    import zoneinfo
except ImportError:  # pragma: no cover - Python < 3.9
    zoneinfo = None

AEROLITH_BASE_URL = "https://aerolith.org"
DEFAULT_TIMEZONE = "America/New_York"
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

# Map each lexicon family to its current Aerolith ID, sheet name, and fallback IDs.
LEXICON_FAMILIES: Dict[str, Dict[str, Any]] = {
    "NWL": {
        "current_id": 24,
        "sheet_name": "NWL_Data",
        "fallback_ids": [24, 15, 9, 7],
    },
    "CSW": {
        "current_id": 25,
        "sheet_name": "CSW_Data",
        "fallback_ids": [25, 18, 12, 1],
    },
}

# List all Aerolith daily challenge IDs and their canonical names in display order.
CHALLENGES: List[Tuple[int, str]] = [
    (1, "Today's 2s"),
    (2, "Today's 3s"),
    (3, "Today's 4s"),
    (4, "Today's 5s"),
    (5, "Today's 6s"),
    (6, "Today's 7s"),
    (7, "Today's 8s"),
    (8, "Today's 9s"),
    (9, "Today's 10s"),
    (10, "Today's 11s"),
    (11, "Today's 12s"),
    (12, "Today's 13s"),
    (13, "Today's 14s"),
    (14, "Today's 15s"),
    (28, "All-time Bingo Toughies"),
    (29, "High Probability Toughies"),
    (15, "Week's Bingo Toughies"),
    (17, "Bingo Marathon"),
    (16, "Blank Bingos"),
    (18, "Common Words (short)"),
    (19, "Common Words (long)"),
    (20, "Word Builder (3-6)"),
    (21, "Word Builder (4-7)"),
    (22, "Word Builder (5-8)"),
]

WEEKS_BINGO_TOUGHIES_ID = 15
WEEKS_BINGO_TOUGHIES_ISOWEEKDAY = 2

CHALLENGE_ORDER: Dict[str, int] = {
    name: idx for idx, (_, name) in enumerate(CHALLENGES)
}
CHALLENGE_ID_TO_NAME: Dict[int, str] = {cid: name for cid, name in CHALLENGES}

# Map historical or apostrophe variants from stats.html to canonical names.
CHALLENGE_NAME_ALIASES: Dict[str, str] = {
    "Today's 2's": "Today's 2s",
    "Today's 3's": "Today's 3s",
    "Today's 4's": "Today's 4s",
    "Today's 5's": "Today's 5s",
    "Today's 6's": "Today's 6s",
    "Today's 7's": "Today's 7s",
    "Today's 8's": "Today's 8s",
    "Today's 9's": "Today's 9s",
    "Today's 10's": "Today's 10s",
    "Today's 11's": "Today's 11s",
    "Today's 12's": "Today's 12s",
    "Today's 13's": "Today's 13s",
    "Today's 14's": "Today's 14s",
    "Today's 15's": "Today's 15s",
}

DATA_COLUMNS: List[str] = [
    "Date",
    "Challenge",
    "Score",
    "Max Score",
    "Correct %",
    "Errors",
    "Time Remaining",
    "Rank",
    "Players",
    "Medal",
]

_CSRF_RE = re.compile(
    r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([^"\']+)["\']'
)
_USER_AGENT = "word-study-aerolith-scores/1.0"


class AerolithAuthError(RuntimeError):
    """Aerolith rejected the provided credentials or session."""


class ScoreEntry(NamedTuple):
    date: str
    challenge: str
    score: int
    max_score: int
    errors: Optional[int]
    time_remaining: int
    rank: Optional[int]
    players: Optional[int]
    medal: str

    @property
    def correct_pct(self) -> float:
        if self.max_score <= 0:
            return 0.0
        return round(self.score / self.max_score, 6)

    def to_row(self) -> List[Any]:
        """Converts this entry into a spreadsheet row matching DATA_COLUMNS."""
        return [
            self.date,
            self.challenge,
            self.score,
            self.max_score,
            self.correct_pct,
            "" if self.errors is None else self.errors,
            self.time_remaining,
            "" if self.rank is None else self.rank,
            "" if self.players is None else self.players,
            self.medal,
        ]

    def to_dict(self) -> Dict[str, Any]:
        """Converts this entry into a JSON-serializable dictionary."""
        return {
            "date": self.date,
            "challenge": self.challenge,
            "score": self.score,
            "max_score": self.max_score,
            "correct_pct": self.correct_pct,
            "errors": self.errors,
            "time_remaining": self.time_remaining,
            "rank": self.rank,
            "players": self.players,
            "medal": self.medal,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScoreEntry":
        """Builds a ScoreEntry from a JSON dictionary."""
        return cls(
            date=str(data["date"]),
            challenge=canonical_challenge_name(str(data["challenge"])),
            score=int(data["score"]),
            max_score=int(data["max_score"]),
            errors=None if data.get("errors") in (None, "") else int(data["errors"]),
            time_remaining=int(data["time_remaining"]),
            rank=None if data.get("rank") in (None, "") else int(data["rank"]),
            players=None if data.get("players") in (None, "") else int(data["players"]),
            medal=str(data.get("medal") or ""),
        )

    @classmethod
    def from_row(cls, row: Sequence[Any]) -> Optional["ScoreEntry"]:
        """Parses a spreadsheet row back into a ScoreEntry."""
        if len(row) < 7 or not str(row[0]).strip() or not str(row[1]).strip():
            return None
        padded = list(row) + [""] * (len(DATA_COLUMNS) - len(row))
        date_str = normalize_sheet_date(str(padded[0]).strip())
        if not date_str:
            return None
        return cls(
            date=date_str,
            challenge=canonical_challenge_name(str(padded[1]).strip()),
            score=int(float(padded[2])),
            max_score=int(float(padded[3])),
            errors=_parse_optional_int(padded[5]),
            time_remaining=int(float(padded[6])),
            rank=_parse_optional_int(padded[7]),
            players=_parse_optional_int(padded[8]),
            medal=str(padded[9]).strip(),
        )


def _parse_optional_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return int(float(text))


def normalize_sheet_date(value: str) -> str:
    """Normalizes YYYY-MM-DD or M/D/YYYY spreadsheet dates into YYYY-MM-DD."""
    text = value.strip()
    if not text:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    for fmt in ("%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def canonical_challenge_name(name: str) -> str:
    """Returns the canonical challenge name for a given Aerolith label."""
    return CHALLENGE_NAME_ALIASES.get(name, name)


def toughies_challenge_date(req_date: datetime.date) -> datetime.date:
    """Returns the Tuesday date used by Aerolith for Week's Bingo Toughies."""
    diff = req_date.isoweekday() - WEEKS_BINGO_TOUGHIES_ISOWEEKDAY
    if diff < 0:
        diff = 7 - abs(diff)
    return req_date - datetime.timedelta(days=diff)


def today_in_timezone(tz_name: str = DEFAULT_TIMEZONE) -> datetime.date:
    """Returns today's date in the requested IANA time zone."""
    if zoneinfo is not None:
        try:
            tz = zoneinfo.ZoneInfo(tz_name)
            return datetime.datetime.now(tz).date()
        except Exception:
            pass
    return datetime.date.today()


def _http_get_json(
    url: str,
    opener: Optional[urllib.request.OpenerDirector] = None,
    timeout: int = 20,
) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    fetch = opener.open if opener is not None else urllib.request.urlopen
    with fetch(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


def login_aerolith(username: str, password: str) -> urllib.request.OpenerDirector:
    """Logs into Aerolith via Django form auth and returns an authenticated opener."""
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
    login_url = f"{AEROLITH_BASE_URL}/accounts/login/"

    get_req = urllib.request.Request(login_url, headers={"User-Agent": _USER_AGENT})
    with opener.open(get_req, timeout=20) as resp:
        page_html = resp.read().decode("utf-8", errors="replace")

    match = _CSRF_RE.search(page_html)
    if not match:
        raise AerolithAuthError("Could not locate CSRF token on Aerolith login page.")
    csrf_token = html.unescape(match.group(1))

    form_data = urllib.parse.urlencode(
        {
            "csrfmiddlewaretoken": csrf_token,
            "username": username,
            "password": password,
            "next": "/wordwalls/stats/",
        }
    ).encode("utf-8")
    post_req = urllib.request.Request(
        login_url,
        data=form_data,
        headers={
            "User-Agent": _USER_AGENT,
            "Referer": login_url,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with opener.open(post_req, timeout=20) as resp:
        resp.read()

    has_session = any(cookie.name == "sessionid" for cookie in cookie_jar)
    if not has_session:
        raise AerolithAuthError(
            "Aerolith login failed. Verify your username and password."
        )
    return opener


def parse_leaderboard_entry(
    payload: Any,
    username: str,
    date_str: str,
    fallback_challenge_name: str,
) -> Optional[ScoreEntry]:
    """Extracts a single user's ScoreEntry from /wordwalls/api/challengers/ JSON."""
    if not isinstance(payload, dict):
        return None
    entries = payload.get("entries")
    if not isinstance(entries, list):
        return None
    target = username.lower()
    total_players = len(entries)
    challenge_name = canonical_challenge_name(
        str(payload.get("challengeName") or fallback_challenge_name)
    )
    max_score = int(payload.get("maxScore") or 0)

    for idx, item in enumerate(entries, start=1):
        if str(item.get("user") or "").lower() != target:
            continue
        medal = ""
        addl_raw = item.get("addl")
        if addl_raw:
            try:
                addl = json.loads(addl_raw) if isinstance(addl_raw, str) else addl_raw
                if isinstance(addl, dict):
                    medal = str(addl.get("medal") or "")
            except (ValueError, TypeError):
                medal = ""
        return ScoreEntry(
            date=date_str,
            challenge=challenge_name,
            score=int(item.get("score") or 0),
            max_score=max_score,
            errors=None if item.get("w") is None else int(item["w"]),
            time_remaining=int(item.get("tr") or 0),
            rank=idx,
            players=total_players,
            medal=medal,
        )
    return None


def fetch_challenger_entry(
    lexicon_ids: Sequence[int],
    challenge_id: int,
    date_str: str,
    username: str,
) -> Optional[ScoreEntry]:
    """Queries /wordwalls/api/challengers/ across candidate lexicon IDs."""
    fallback_name = CHALLENGE_ID_TO_NAME.get(challenge_id, f"Challenge {challenge_id}")
    for lexicon_id in lexicon_ids:
        url = (
            f"{AEROLITH_BASE_URL}/wordwalls/api/challengers/"
            f"?lexicon={lexicon_id}&challenge={challenge_id}&date={date_str}"
        )
        try:
            payload = _http_get_json(url)
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue
        entry = parse_leaderboard_entry(payload, username, date_str, fallback_name)
        if entry is not None:
            return entry
    return None


def fetch_backfill(
    username: str,
    password: str,
    lexicons: Sequence[str] = ("NWL", "CSW"),
    enrich: bool = True,
    max_workers: int = 4,
    progress: Optional[Callable[[str], None]] = None,
) -> Dict[str, List[ScoreEntry]]:
    """Fetches complete historical scores using the authenticated stats API."""
    log = progress or (lambda _msg: None)
    log("Logging into Aerolith...")
    opener = login_aerolith(username, password)

    results: Dict[str, List[ScoreEntry]] = {}
    for lex_key in lexicons:
        spec = LEXICON_FAMILIES[lex_key]
        current_id = int(spec["current_id"])
        fallback_ids = list(spec["fallback_ids"])
        base_entries: Dict[Tuple[str, str], Tuple[int, ScoreEntry]] = {}

        log(f"Fetching historical stats for {lex_key}...")
        for challenge_id, challenge_name in CHALLENGES:
            url = f"{AEROLITH_BASE_URL}/wordwalls/stats/api/{current_id}/{challenge_id}/"
            try:
                rows = _http_get_json(url, opener=opener)
            except urllib.error.HTTPError as exc:
                log(f"  Skipping {challenge_name} (HTTP {exc.code}).")
                continue
            if not isinstance(rows, list):
                continue
            for item in rows:
                date_str = str(item.get("Date") or "").strip()
                if not date_str:
                    continue
                entry = ScoreEntry(
                    date=date_str,
                    challenge=challenge_name,
                    score=int(item.get("Score") or 0),
                    max_score=int(item.get("maxScore") or 0),
                    errors=None,
                    time_remaining=int(item.get("timeRemaining") or 0),
                    rank=None,
                    players=None,
                    medal="",
                )
                base_entries[(date_str, challenge_name)] = (challenge_id, entry)

        log(f"  Found {len(base_entries)} historical {lex_key} entries.")

        if enrich and base_entries:
            log(
                f"  Enriching {len(base_entries)} {lex_key} entries with errors/rank/medals..."
            )
            items = list(base_entries.items())
            enriched_count = 0

            def _enrich_one(
                item: Tuple[Tuple[str, str], Tuple[int, ScoreEntry]]
            ) -> Tuple[Tuple[str, str], ScoreEntry]:
                key, (cid, base_entry) = item
                lb_entry = fetch_challenger_entry(
                    fallback_ids, cid, base_entry.date, username
                )
                if lb_entry is None:
                    return key, base_entry
                merged = ScoreEntry(
                    date=base_entry.date,
                    challenge=base_entry.challenge,
                    score=base_entry.score,
                    max_score=base_entry.max_score,
                    errors=lb_entry.errors,
                    time_remaining=base_entry.time_remaining,
                    rank=lb_entry.rank,
                    players=lb_entry.players,
                    medal=lb_entry.medal,
                )
                return key, merged

            final_map: Dict[Tuple[str, str], ScoreEntry] = {}
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(_enrich_one, item) for item in items]
                for idx, fut in enumerate(concurrent.futures.as_completed(futures), start=1):
                    key, merged_entry = fut.result()
                    final_map[key] = merged_entry
                    if merged_entry.errors is not None:
                        enriched_count += 1
                    if idx % 100 == 0 or idx == len(items):
                        log(f"    Processed {idx}/{len(items)} {lex_key} entries...")
            log(f"  Enriched {enriched_count}/{len(items)} {lex_key} entries.")
            results[lex_key] = sort_entries(final_map.values())
        else:
            results[lex_key] = sort_entries(entry for _, entry in base_entries.values())

    return results


def build_recent_queries(
    days: int,
    end_date: datetime.date,
    challenges: Sequence[Tuple[int, str]] = CHALLENGES,
) -> List[Tuple[int, str, str]]:
    """Builds deduplicated (challenge_id, challenge_name, date_str) query tuples."""
    if days < 1:
        raise ValueError("days must be >= 1")
    dates = [end_date - datetime.timedelta(days=offset) for offset in range(days)]
    queries: List[Tuple[int, str, str]] = []
    seen: set[Tuple[int, str]] = set()

    for challenge_id, challenge_name in challenges:
        for day in dates:
            effective_day = (
                toughies_challenge_date(day)
                if challenge_id == WEEKS_BINGO_TOUGHIES_ID
                else day
            )
            date_str = effective_day.isoformat()
            key = (challenge_id, date_str)
            if key in seen:
                continue
            seen.add(key)
            queries.append((challenge_id, challenge_name, date_str))
    return queries


def fetch_recent(
    username: str,
    days: int = 7,
    lexicons: Sequence[str] = ("NWL", "CSW"),
    end_date: Optional[datetime.date] = None,
    max_workers: int = 4,
    progress: Optional[Callable[[str], None]] = None,
) -> Dict[str, List[ScoreEntry]]:
    """Fetches recent scores without authentication via /wordwalls/api/challengers/."""
    log = progress or (lambda _msg: None)
    final_date = end_date or today_in_timezone()
    queries = build_recent_queries(days=days, end_date=final_date)
    results: Dict[str, List[ScoreEntry]] = {}

    for lex_key in lexicons:
        spec = LEXICON_FAMILIES[lex_key]
        current_id = int(spec["current_id"])
        log(
            f"Querying {len(queries)} {lex_key} leaderboards "
            f"(last {days} days through {final_date.isoformat()})..."
        )

        def _fetch_one(query: Tuple[int, str, str]) -> Optional[ScoreEntry]:
            cid, _cname, date_str = query
            return fetch_challenger_entry([current_id], cid, date_str, username)

        found: List[ScoreEntry] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            for entry in pool.map(_fetch_one, queries):
                if entry is not None:
                    found.append(entry)
        results[lex_key] = sort_entries(found)
        log(f"  Found {len(results[lex_key])} {lex_key} entries for {username}.")

    return results


def sort_entries(entries: Iterable[ScoreEntry]) -> List[ScoreEntry]:
    """Sorts entries chronologically and then by canonical challenge order."""
    return sorted(
        entries,
        key=lambda e: (e.date, CHALLENGE_ORDER.get(e.challenge, 999), e.challenge),
    )


def merge_entries(
    existing: Sequence[ScoreEntry],
    incoming: Sequence[ScoreEntry],
) -> Tuple[List[ScoreEntry], int, int]:
    """Merges incoming entries into existing ones, returning (merged, added, updated)."""
    by_key: Dict[Tuple[str, str], ScoreEntry] = {
        (entry.date, entry.challenge): entry for entry in existing
    }
    added = 0
    updated = 0

    for entry in incoming:
        key = (entry.date, entry.challenge)
        prev = by_key.get(key)
        if prev is None:
            by_key[key] = entry
            added += 1
            continue
        merged = ScoreEntry(
            date=entry.date,
            challenge=entry.challenge,
            score=entry.score,
            max_score=entry.max_score,
            errors=entry.errors if entry.errors is not None else prev.errors,
            time_remaining=entry.time_remaining,
            rank=entry.rank if entry.rank is not None else prev.rank,
            players=entry.players if entry.players is not None else prev.players,
            medal=entry.medal if entry.medal else prev.medal,
        )
        if merged != prev:
            by_key[key] = merged
            updated += 1

    return sort_entries(by_key.values()), added, updated


def save_json(data: Dict[str, List[ScoreEntry]], path: str) -> None:
    """Writes fetched lexicon scores to a JSON file."""
    payload = {
        lex: [entry.to_dict() for entry in entries] for lex, entries in data.items()
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def load_json(path: str) -> Dict[str, List[ScoreEntry]]:
    """Loads lexicon scores from a JSON file created by save_json."""
    with open(path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    return {
        lex: [ScoreEntry.from_dict(item) for item in items]
        for lex, items in raw.items()
    }


def entries_to_csv_text(entries: Sequence[ScoreEntry]) -> str:
    """Formats a list of ScoreEntry objects as CSV text with DATA_COLUMNS header."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(DATA_COLUMNS)
    for entry in entries:
        writer.writerow(entry.to_row())
    return buf.getvalue()


def _get_sheets_access_token() -> str:
    """Obtains a Google Sheets OAuth2 access token from a service account."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
    except ImportError as exc:
        raise RuntimeError(
            "google-auth and requests are required for direct Google Sheets syncing. "
            "Install them with: pip install google-auth requests"
        ) from exc

    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    sa_file = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if sa_json:
        info = json.loads(sa_json)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=[SHEETS_SCOPE]
        )
    elif sa_file:
        creds = service_account.Credentials.from_service_account_file(
            sa_file, scopes=[SHEETS_SCOPE]
        )
    else:
        raise RuntimeError(
            "Set GOOGLE_SERVICE_ACCOUNT_JSON or GOOGLE_APPLICATION_CREDENTIALS "
            "to write to Google Sheets."
        )

    creds.refresh(Request())
    return str(creds.token)


def _sheets_api_request(
    method: str,
    url: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
) -> Any:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": _USER_AGENT,
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def read_sheet_entries(
    spreadsheet_id: str,
    sheet_name: str,
    token: str,
) -> List[ScoreEntry]:
    """Reads all existing ScoreEntry rows from a Google Sheets tab."""
    range_ref = urllib.parse.quote(f"'{sheet_name}'!A2:J", safe="")
    url = f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_ref}"
    payload = _sheets_api_request("GET", url, token)
    entries: List[ScoreEntry] = []
    for row in payload.get("values", []):
        entry = ScoreEntry.from_row(row)
        if entry is not None:
            entries.append(entry)
    return entries


def write_sheet_entries(
    spreadsheet_id: str,
    sheet_name: str,
    entries: Sequence[ScoreEntry],
    token: str,
) -> None:
    """Rewrites a data tab cleanly with header and sorted ScoreEntry rows."""
    clear_range = urllib.parse.quote(f"'{sheet_name}'!A:J", safe="")
    clear_url = f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{clear_range}:clear"
    _sheets_api_request("POST", clear_url, token, body={})

    values = [DATA_COLUMNS] + [entry.to_row() for entry in entries]
    update_range = urllib.parse.quote(f"'{sheet_name}'!A1", safe="")
    update_url = (
        f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{update_range}"
        "?valueInputOption=USER_ENTERED"
    )
    _sheets_api_request(
        "PUT",
        update_url,
        token,
        body={"range": f"'{sheet_name}'!A1", "majorDimension": "ROWS", "values": values},
    )


def sync_to_google_sheet(
    spreadsheet_id: str,
    fetched: Dict[str, List[ScoreEntry]],
    dry_run: bool = False,
    progress: Optional[Callable[[str], None]] = None,
) -> Dict[str, Tuple[int, int, int]]:
    """Merges fetched entries into NWL_Data and CSW_Data tabs in Google Sheets."""
    log = progress or (lambda _msg: None)
    token = _get_sheets_access_token()
    summary: Dict[str, Tuple[int, int, int]] = {}

    for lex_key, incoming in fetched.items():
        sheet_name = LEXICON_FAMILIES[lex_key]["sheet_name"]
        existing = read_sheet_entries(spreadsheet_id, sheet_name, token)
        merged, added, updated = merge_entries(existing, incoming)
        summary[lex_key] = (len(merged), added, updated)
        log(
            f"{sheet_name}: {len(merged)} total rows "
            f"(+{added} added, ~{updated} updated)."
        )
        if not dry_run and (added > 0 or updated > 0 or (not existing and merged)):
            write_sheet_entries(spreadsheet_id, sheet_name, merged, token)
            log(f"  Wrote updated {sheet_name}.")
        elif dry_run:
            log(f"  Dry run: skipped writing {sheet_name}.")
        else:
            log(f"  No changes for {sheet_name}.")

    return summary
