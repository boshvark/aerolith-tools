"""Shared logic for turning inbox submissions into daily Aerolith word lists.

Runs on the macOS system Python (3.9) and on GitHub Actions, so it uses only
the standard library and avoids syntax newer than Python 3.9.

Submission format (one file per submission, lowercase is fine):

    #lexicon nwl23        optional; default comes from the repo's config file
    #date 2026-11-20      optional; default is today in the config time zone
    qaid
    zax
    --                    separator: missed words above, extra review words below
    oxazepam

Directives may appear anywhere and are case-insensitive; if one is repeated,
the last value wins (clients prepend a #date, which a typed #date overrides).
A line may hold several words separated by spaces or commas. The separator is
any line made only of dashes, including the en/em dashes that iOS Smart
Punctuation substitutes for "--".

Each daily list is kept without repeats, sorted by length and then
alphabetically; later submissions for the same day are merged in.
"""

from __future__ import annotations

import datetime
import os
import re
import subprocess
import unicodedata
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

try:
    import zoneinfo
except ImportError:  # pragma: no cover - Python < 3.9
    zoneinfo = None

INBOX_DIR = "inbox"
LISTS_DIR = "Aerolith"
CONFIG_FILE = "config"
WORD_STUDY_REPO_ENV = "WORD_STUDY_REPO"
DEFAULT_CONFIG = {"lexicon": "CSW24", "timezone": "America/New_York"}


def default_repo(fallback: Optional[str] = None) -> str:
    """Returns the word-study repo path from WORD_STUDY_REPO, or fallback."""
    env_path = os.environ.get(WORD_STUDY_REPO_ENV, "").strip()
    if env_path:
        return os.path.abspath(os.path.expanduser(env_path))
    if fallback is not None:
        return os.path.abspath(os.path.expanduser(fallback))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
_SEPARATOR_RE = re.compile(r"[-\u2010-\u2015\u2212]+")
_DIRECTIVE_RE = re.compile(r"#\s*([A-Za-z]+)\s*[:=]?\s*(.*)")
_TOKEN_SPLIT_RE = re.compile(r"[\s,;]+")
_WORD_RE = re.compile(r"[A-Z]+")
_LEXICON_RE = re.compile(r"[A-Z][A-Z0-9]*")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class SubmissionError(ValueError):
    """A submission could not be parsed. The message names the problem line."""


class Submission(NamedTuple):
    missed: List[str]
    review: List[str]  # Extra review words only; missed words are added later.
    lexicon: Optional[str]
    date: Optional[str]


def _normalize_line(line: str) -> str:
    return unicodedata.normalize("NFKC", line).translate(_INVISIBLE).strip()


def _parse_date(value: str) -> str:
    if not _DATE_RE.fullmatch(value):
        raise ValueError("expected YYYY-MM-DD")
    datetime.date.fromisoformat(value)  # Rejects 2026-02-30 and friends.
    return value


def parse_lexicon(value: str) -> str:
    lexicon = value.upper()
    if not _LEXICON_RE.fullmatch(lexicon):
        raise ValueError("expected letters and digits, like CSW24")
    return lexicon


def parse_submission(text: str, source: str = "<submission>") -> Submission:
    """Parses one submission. Raises SubmissionError on any malformed line."""
    missed: List[str] = []
    review: List[str] = []
    lexicon = None
    date = None
    seen_separator = False

    for number, raw in enumerate(text.splitlines(), start=1):
        line = _normalize_line(raw)
        where = "%s:%d" % (source, number)
        if not line:
            continue
        if _SEPARATOR_RE.fullmatch(line):
            if seen_separator:
                raise SubmissionError("%s: second '--' separator" % where)
            seen_separator = True
            continue
        if line.startswith("#"):
            match = _DIRECTIVE_RE.fullmatch(line)
            name = match.group(1).lower() if match else ""
            value = match.group(2).strip() if match else ""
            if name not in ("lexicon", "date"):
                raise SubmissionError(
                    "%s: unknown directive %r (expected #lexicon or #date)"
                    % (where, line))
            if not value:
                raise SubmissionError("%s: #%s needs a value" % (where, name))
            try:
                if name == "lexicon":
                    lexicon = parse_lexicon(value)
                else:
                    date = _parse_date(value)
            except ValueError as e:
                raise SubmissionError(
                    "%s: bad #%s %r: %s" % (where, name, value, e)) from None
            continue
        for token in _TOKEN_SPLIT_RE.split(line):
            if not token:
                continue
            word = token.upper()
            if not _WORD_RE.fullmatch(word):
                raise SubmissionError(
                    "%s: %r is not a word (letters A-Z only)" % (where, token))
            (review if seen_separator else missed).append(word)

    return Submission(missed, review, lexicon, date)


def sort_words(words: List[str]) -> List[str]:
    """Deduplicates by alphagram (keeping the first anagram alphabetically) and sorts by length, then alphabetically."""
    ordered = sorted(set(words), key=lambda word: (len(word), word))
    seen_alphagrams = set()
    result: List[str] = []
    for word in ordered:
        alphagram = "".join(sorted(word))
        if alphagram in seen_alphagrams:
            continue
        seen_alphagrams.add(alphagram)
        result.append(word)
    return result


def list_path(lexicon: str, kind: str, date: str) -> str:
    """Repo-relative path of a daily list, e.g. kind 'Missed' or 'Review'."""
    return os.path.join(
        LISTS_DIR, lexicon, kind, "Daily", date[:4],
        "%s-Aerolith-%s-%s-Daily.txt" % (date, lexicon, kind))


def read_config(repo: str) -> Dict[str, str]:
    config = dict(DEFAULT_CONFIG)
    path = os.path.join(repo, CONFIG_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for raw in f:
                line = raw.split("#", 1)[0].strip()
                if "=" in line:
                    key, value = line.split("=", 1)
                    config[key.strip().lower()] = value.strip()
    config["lexicon"] = parse_lexicon(config["lexicon"])
    return config


def today_in(timezone: str, now: Optional[datetime.datetime] = None) -> str:
    """Today's date (YYYY-MM-DD) in the given IANA time zone."""
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)
    if zoneinfo is not None:
        now = now.astimezone(zoneinfo.ZoneInfo(timezone))
    return now.date().isoformat()


def read_words(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def write_words(path: str, words: List[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(word + "\n" for word in words))


def inbox_files(repo: str) -> List[str]:
    """Repo-relative inbox files in submission order (clients name them by
    timestamp, so sorting by name sorts by time)."""
    inbox = os.path.join(repo, INBOX_DIR)
    if not os.path.isdir(inbox):
        return []
    return [os.path.join(INBOX_DIR, name) for name in sorted(os.listdir(inbox))
            if not name.startswith(".")
            and os.path.isfile(os.path.join(inbox, name))]


class ProcessResult(NamedTuple):
    processed: List[str]         # Inbox files consumed (and deleted).
    errors: List[str]            # One message per inbox file left in place.
    lists: Dict[str, int]        # Touched list path -> word count afterwards.


def process_inbox(repo: str,
                  now: Optional[datetime.datetime] = None) -> ProcessResult:
    """Merges every parseable inbox file into its daily lists.

    Files that fail to parse are left in the inbox and reported, so no words
    are ever dropped silently. Processed files are deleted.
    """
    config = read_config(repo)
    processed: List[str] = []
    errors: List[str] = []
    lists: Dict[str, int] = {}

    for rel in inbox_files(repo):
        path = os.path.join(repo, rel)
        try:
            with open(path, encoding="utf-8") as f:
                submission = parse_submission(f.read(), rel)
        except (SubmissionError, UnicodeDecodeError) as e:
            errors.append(str(e) if isinstance(e, SubmissionError)
                          else "%s: not UTF-8 text" % rel)
            continue

        lexicon = submission.lexicon or config["lexicon"]
        if not submission.missed and not submission.review:
            # E.g. the Shortcut was run with an empty clipboard. Keep the file
            # so the failure is visible rather than silently swallowed.
            errors.append("%s: no words in this submission (delete it from "
                          "inbox/ if that's expected)" % rel)
            continue
        date = submission.date or today_in(config["timezone"], now)
        updates: List[Tuple[str, List[str]]] = [
            ("Missed", submission.missed),
            ("Review", submission.missed + submission.review),
        ]
        for kind, new_words in updates:
            if not new_words:
                continue
            rel_list = list_path(lexicon, kind, date)
            list_file = os.path.join(repo, rel_list)
            words = sort_words(read_words(list_file) + new_words)
            write_words(list_file, words)
            lists[rel_list] = len(words)
        os.remove(path)
        processed.append(rel)

    return ProcessResult(processed, errors, lists)


# --- Git helpers shared by the GitHub Action and the Mac helper. ---


class GitError(RuntimeError):
    pass


def is_jj_repo(repo: str) -> bool:
    """Returns True when the repository is a colocated Jujutsu repository."""
    return os.path.isdir(os.path.join(repo, ".jj"))


def jj(repo: str, *args: str, check: bool = True) -> str:
    """Runs a jj command in repo and returns stripped stdout."""
    proc = subprocess.run(["jj", "-R", repo] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if check and proc.returncode != 0:
        raise GitError("jj %s failed:\n%s" % (" ".join(args),
                                               proc.stderr.strip()))
    return proc.stdout.strip()


def git(repo: str, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", "-C", repo] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if check and proc.returncode != 0:
        raise GitError("git %s failed:\n%s" % (" ".join(args),
                                                proc.stderr.strip()))
    return proc.stdout.strip()


def current_branch(repo: str) -> str:
    if is_jj_repo(repo):
        return "main"
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":
        raise GitError("not on a branch (detached HEAD); run: git checkout main")
    return branch


def _commit_and_push_jj(repo: str, message: str,
                        prepare: Callable[[], bool],
                        attempts: int = 4) -> bool:
    """Commits and pushes inbox/list updates using jj in a colocated repo."""
    branch = current_branch(repo)
    remote_rev = "%s@origin" % branch
    for attempt in range(attempts):
        jj(repo, "git", "fetch", "--remote", "origin")
        jj(repo, "new", remote_rev)
        if not prepare():
            return False
        paths = [p for p in (INBOX_DIR, LISTS_DIR)
                 if os.path.exists(os.path.join(repo, p))]
        if not paths or not jj(repo, "diff", "--summary", "--", *paths):
            return False
        jj(repo, "commit", "-m", message, "--", *paths)
        jj(repo, "bookmark", "set", branch, "-r", "@-")
        try:
            jj(repo, "git", "push", "--bookmark", branch)
            return True
        except GitError:
            # Abandon the unpushed attempt and reset the bookmark to origin.
            jj(repo, "abandon", "@-", check=False)
            jj(repo, "bookmark", "set", branch, "-r", remote_rev, check=False)
            jj(repo, "new", remote_rev, check=False)
            if attempt == attempts - 1:
                raise
    return False


def commit_and_push(repo: str, message: str,
                    prepare: Callable[[], bool], attempts: int = 4) -> bool:
    """Resets to the remote branch, runs prepare(), then commits and pushes.

    prepare() edits the working tree and returns whether there is anything to
    commit. If the push is rejected because someone else pushed first, the
    whole thing is redone on top of their commit, so prepare() must be safe
    to run again from a fresh tree. Returns whether a commit was pushed. If
    it finally fails, the clone is left reset to origin, not one commit ahead.

    Callers must make sure there are no local commits, tracked edits, or
    untracked files under inbox/ or Aerolith/ worth keeping: this
    hard-resets to origin.
    """
    if is_jj_repo(repo):
        return _commit_and_push_jj(repo, message, prepare, attempts=attempts)
    branch = current_branch(repo)
    for attempt in range(attempts):
        git(repo, "fetch", "--quiet", "origin", branch)
        git(repo, "reset", "--quiet", "--hard", "origin/" + branch)
        if not prepare():
            return False
        paths = [p for p in (INBOX_DIR, LISTS_DIR)
                 if os.path.exists(os.path.join(repo, p))
                 or git(repo, "ls-files", "--", p)]
        git(repo, "add", "--all", "--", *paths)
        if not git(repo, "status", "--porcelain", "--", *paths):
            return False
        git(repo, "commit", "--quiet", "-m", message)
        try:
            git(repo, "push", "--quiet", "origin", "HEAD:" + branch)
            return True
        except GitError:
            git(repo, "reset", "--quiet", "--hard", "origin/" + branch,
                check=False)
            if attempt == attempts - 1:
                raise
    return False
