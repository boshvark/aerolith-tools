"""Upload daily Review/Missed word lists to Aerolith's My Saved Lists.

Uses only the Python standard library (Python 3.9+). Reuses the Django form
login helper from aerolith_scores.py and path/config helpers from aerolith.py.
"""

from __future__ import annotations

import datetime
import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import aerolith
import aerolith_scores as scores

# Map lexicon names used in word-study to Aerolith's numeric lexicon IDs.
LEXICON_NAME_TO_ID: Dict[str, int] = {
    "NWL23": 24,
    "CSW24": 25,
    "FRA24": 23,
    "RD29": 27,
    "OSPS52": 29,
    "FISE2": 10,
}

DEFAULT_ALL_LEXICONS: Tuple[str, ...] = ("CSW24", "NWL23")
_USER_AGENT = "word-study-aerolith-upload/1.0"


class UploadError(RuntimeError):
    """Aerolith rejected or failed a saved-list upload operation."""


def _cookie_value(opener: urllib.request.OpenerDirector, name: str) -> str:
    """Extracts a named cookie value from an OpenerDirector's cookie jar."""
    for handler in opener.handlers:
        jar = getattr(handler, "cookiejar", None)
        if isinstance(jar, http.cookiejar.CookieJar):
            for cookie in jar:
                if cookie.name == name:
                    return str(cookie.value)
    return ""


def encode_multipart_form(
    fields: Dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str = "text/plain; charset=utf-8",
) -> Tuple[bytes, str]:
    """Builds a multipart/form-data payload and returns (body_bytes, content_type_header)."""
    boundary = f"----wordstudy{uuid.uuid4().hex}"
    chunks: List[bytes] = []

    for key, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8")
        )
        chunks.append(f"{value}\r\n".encode("utf-8"))

    safe_name = filename.replace('"', "")
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{safe_name}"\r\n'
        ).encode("utf-8")
    )
    chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    chunks.append(file_bytes)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def list_saved_lists(
    opener: urllib.request.OpenerDirector,
    lexicon: str,
) -> List[Dict[str, Any]]:
    """Fetches the authenticated user's saved lists for a lexicon from Aerolith."""
    query = urllib.parse.urlencode({"lexicon": lexicon})
    url = f"{scores.AEROLITH_BASE_URL}/base/api/saved_lists/?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with opener.open(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    lists = payload.get("lists", [])
    return lists if isinstance(lists, list) else []


def find_saved_list_by_name(
    saved_lists: Sequence[Dict[str, Any]],
    list_name: str,
) -> Optional[Dict[str, Any]]:
    """Finds a saved list dictionary matching the given list name."""
    for item in saved_lists:
        if str(item.get("name") or "") == list_name:
            return item
    return None


def is_list_unstarted(saved_list: Dict[str, Any]) -> bool:
    """Returns True when a saved list has not been studied yet in Aerolith."""
    gone_thru = bool(saved_list.get("goneThruOnce", False))
    question_index = int(saved_list.get("questionIndex") or 0)
    return (not gone_thru) and question_index == 0


def delete_saved_list(
    opener: urllib.request.OpenerDirector,
    list_id: int,
) -> None:
    """Deletes a saved list on Aerolith by numeric ID."""
    csrf_token = _cookie_value(opener, "csrftoken")
    url = f"{scores.AEROLITH_BASE_URL}/base/api/saved_list/{list_id}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "X-CSRFToken": csrf_token,
            "Referer": f"{scores.AEROLITH_BASE_URL}/wordwalls/",
        },
        method="DELETE",
    )
    try:
        with opener.open(req, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace").strip()
        raise UploadError(f"Failed to delete list {list_id} (HTTP {exc.code}): {body}") from exc


def upload_word_list_file(
    opener: urllib.request.OpenerDirector,
    lexicon: str,
    file_path: str,
    replace: bool = False,
    force_replace: bool = False,
    progress: Optional[Callable[[str], None]] = None,
) -> str:
    """Uploads a local .txt word list to Aerolith's My Saved Lists.

    Returns one of: "uploaded", "replaced", "skipped_exists", "skipped_started".
    """
    log = progress or (lambda _msg: None)
    lex_upper = lexicon.upper()
    lex_id = LEXICON_NAME_TO_ID.get(lex_upper)
    if lex_id is None:
        raise UploadError(f"Unsupported lexicon for Aerolith upload: {lex_upper}")

    filename = os.path.basename(file_path)
    list_name, _ext = os.path.splitext(filename)

    existing_lists = list_saved_lists(opener, lex_upper)
    existing = find_saved_list_by_name(existing_lists, list_name)
    replaced = False
    if existing is not None:
        if not replace and not force_replace:
            log(f"  {list_name} ({lex_upper}): already exists in Aerolith; skipping.")
            return "skipped_exists"
        if not force_replace and not is_list_unstarted(existing):
            log(
                f"  {list_name} ({lex_upper}): already started in Aerolith; "
                "skipping (use --force-replace to overwrite)."
            )
            return "skipped_started"
        list_id = int(existing["id"])
        log(f"  Deleting existing unstarted list {list_name} (id={list_id})...")
        delete_saved_list(opener, list_id)
        replaced = True

    with open(file_path, "rb") as handle:
        file_bytes = handle.read()

    body, content_type = encode_multipart_form(
        fields={"lexicon": str(lex_id)},
        file_field="file",
        filename=filename,
        file_bytes=file_bytes,
    )
    csrf_token = _cookie_value(opener, "csrftoken")
    url = f"{scores.AEROLITH_BASE_URL}/wordwalls/ajax_upload/"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": _USER_AGENT,
            "Content-Type": content_type,
            "X-CSRFToken": csrf_token,
            "Referer": f"{scores.AEROLITH_BASE_URL}/wordwalls/",
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=30) as resp:
            resp_text = resp.read().decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace").strip()
        raise UploadError(
            f"Upload of {filename} failed (HTTP {exc.code}): {err_text}"
        ) from exc

    status = "replaced" if replaced else "uploaded"
    log(f"  {list_name} ({lex_upper}): {status} ({resp_text}).")
    return status


def resolve_target_dates(
    date_arg: Optional[str],
    yesterday: bool,
    past_days: Optional[int],
    timezone_name: str,
) -> List[str]:
    """Resolves one or more YYYY-MM-DD target dates from CLI flags."""
    selected = sum(bool(flag) for flag in (date_arg, yesterday, past_days is not None))
    if selected > 1:
        raise ValueError("Specify at most one of --date, --yesterday, or --past-days.")
    if date_arg:
        return [datetime.date.fromisoformat(date_arg).isoformat()]
    today_date = datetime.date.fromisoformat(aerolith.today_in(timezone_name))
    if yesterday:
        return [(today_date - datetime.timedelta(days=1)).isoformat()]
    if past_days is not None:
        if past_days < 1:
            raise ValueError("--past-days must be >= 1.")
        # Return completed days oldest-first (today - past_days .. today - 1).
        return [
            (today_date - datetime.timedelta(days=offset)).isoformat()
            for offset in range(past_days, 0, -1)
        ]
    return [today_date.isoformat()]


def resolve_target_date(
    date_arg: Optional[str],
    yesterday: bool,
    timezone_name: str,
) -> str:
    """Resolves a single YYYY-MM-DD target date from CLI flags and config timezone."""
    return resolve_target_dates(date_arg, yesterday, None, timezone_name)[0]


def resolve_list_file(
    repo: str,
    lexicon: str,
    kind: str,
    date_str: str,
) -> str:
    """Returns the full path to a daily Missed or Review list in the repo."""
    rel = aerolith.list_path(lexicon.upper(), kind, date_str)
    return os.path.join(repo, rel)
