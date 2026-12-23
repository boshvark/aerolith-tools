"""Tests for the word-study scripts. Run: python3 -m unittest discover tests"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin")
sys.path.insert(0, BIN)
import aerolith  # noqa: E402

M = "Aerolith/CSW24/Missed/Daily/2026/2026-11-20-Aerolith-CSW24-Missed-Daily.txt"
R = "Aerolith/CSW24/Review/Daily/2026/2026-11-20-Aerolith-CSW24-Review-Daily.txt"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class ParseTest(unittest.TestCase):

    def test_missed_and_review_keep_typed_order(self):
        s = aerolith.parse_submission("zax\nqaid\n--\noxazepam\naa\n")
        self.assertEqual(s.missed, ["ZAX", "QAID"])
        self.assertEqual(s.review, ["OXAZEPAM", "AA"])
        self.assertIsNone(s.lexicon)
        self.assertIsNone(s.date)

    def test_no_separator_means_all_missed(self):
        s = aerolith.parse_submission("zax\n")
        self.assertEqual((s.missed, s.review), (["ZAX"], []))

    def test_only_review_words(self):
        s = aerolith.parse_submission("--\nzax\n")
        self.assertEqual((s.missed, s.review), ([], ["ZAX"]))

    def test_directives_case_insensitive_and_last_wins(self):
        s = aerolith.parse_submission(
            "#date 2026-11-20\n#Lexicon nwl23\n# date: 2026-11-19\nzax\n")
        self.assertEqual(s.lexicon, "NWL23")
        self.assertEqual(s.date, "2026-11-19")

    def test_smart_punctuation_dashes_are_separators(self):
        for sep in ("--", "-", "\u2014", "\u2013", "\u2014-", "---"):
            s = aerolith.parse_submission("zax\n%s\naa\n" % sep)
            self.assertEqual((s.missed, s.review), (["ZAX"], ["AA"]), sep)

    def test_several_words_per_line_and_messy_whitespace(self):
        s = aerolith.parse_submission(
            "  Zax, qaid ;aa\u00a0za\u200b\r\n\n\t--\r\nxu\n")
        self.assertEqual(s.missed, ["ZAX", "QAID", "AA", "ZA"])
        self.assertEqual(s.review, ["XU"])

    def test_errors_name_the_line(self):
        cases = {
            "zax\n#lexcon nwl23\n": "unknown directive",
            "#date\n": "needs a value",
            "#date 2026-02-30\n": "bad #date",
            "#date 11/20/2026\n": "bad #date",
            "#lexicon csw-24\n": "bad #lexicon",
            "zax\nqa1d\n": "not a word",
            "zax\n--\naa\n--\n": "second",
        }
        for text, expected in cases.items():
            with self.assertRaises(aerolith.SubmissionError) as cm:
                aerolith.parse_submission(text, "f.txt")
            self.assertIn(expected, str(cm.exception), text)
            self.assertIn("f.txt:", str(cm.exception), text)


class EmptySubmissionTest(unittest.TestCase):

    def test_wordless_file_is_an_error_and_kept(self):
        with tempfile.TemporaryDirectory() as repo:
            write(os.path.join(repo, "inbox", "1.txt"), "#date 2026-11-20\n--\n")
            result = aerolith.process_inbox(repo)
            self.assertEqual(result.processed, [])
            self.assertIn("no words", result.errors[0])
            self.assertTrue(os.path.exists(os.path.join(repo, "inbox/1.txt")))


class SortTest(unittest.TestCase):

    def test_sorted_by_length_then_alphabetically_without_repeats(self):
        self.assertEqual(
            aerolith.sort_words(["ZAX", "QAID", "AA", "ZA", "ZAX", "AB", "QI"]),
            ["AA", "AB", "QI", "ZA", "ZAX", "QAID"])

    def test_deduplicates_anagrams_keeping_first_alphabetically(self):
        self.assertEqual(
            aerolith.sort_words(["TIAR", "RAIT", "AIRT", "ARTI", "REALISE", "EARLIES", "ZAX"]),
            ["ZAX", "AIRT", "EARLIES"])

    def test_existing_unsorted_list_is_resorted_on_merge(self):
        with tempfile.TemporaryDirectory() as repo:
            write(os.path.join(repo, M), "QAID\nZAX\n")
            write(os.path.join(repo, "inbox", "1.txt"),
                  "#date 2026-11-20\nza\n")
            aerolith.process_inbox(repo)
            self.assertEqual(read(os.path.join(repo, M)), "ZA\nZAX\nQAID\n")


class PathAndConfigTest(unittest.TestCase):

    def test_list_path(self):
        self.assertEqual(aerolith.list_path("CSW24", "Missed", "2026-11-20"), M)
        self.assertEqual(aerolith.list_path("CSW24", "Review", "2026-11-20"), R)

    def test_config_defaults_and_overrides(self):
        with tempfile.TemporaryDirectory() as repo:
            self.assertEqual(aerolith.read_config(repo)["lexicon"], "CSW24")
            write(os.path.join(repo, "config"),
                  "# comment\nlexicon = nwl23  # trailing\n")
            config = aerolith.read_config(repo)
            self.assertEqual(config["lexicon"], "NWL23")
            self.assertEqual(config["timezone"], "America/New_York")

    def test_today_in_time_zone(self):
        # 03:00 UTC on Nov 21 is still Nov 20 in New York.
        now = datetime.datetime(2026, 11, 21, 3, 0,
                                tzinfo=datetime.timezone.utc)
        self.assertEqual(aerolith.today_in("America/New_York", now),
                         "2026-11-20")
        self.assertEqual(aerolith.today_in("UTC", now), "2026-11-21")


class ProcessInboxTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        write(os.path.join(self.repo, "inbox", ".gitkeep"), "")

    def tearDown(self):
        self._tmp.cleanup()

    def inbox(self, name, text):
        write(os.path.join(self.repo, "inbox", name), text)

    def test_review_is_missed_plus_extras_deduped(self):
        self.inbox("1.txt", "#date 2026-11-20\nzax\nqaid\nzax\n--\naa\nqaid\n")
        result = aerolith.process_inbox(self.repo)
        self.assertEqual(result.processed, ["inbox/1.txt"])
        self.assertEqual(result.errors, [])
        self.assertEqual(read(os.path.join(self.repo, M)), "ZAX\nQAID\n")
        self.assertEqual(read(os.path.join(self.repo, R)), "AA\nZAX\nQAID\n")
        self.assertEqual(result.lists, {M: 2, R: 3})
        self.assertEqual(os.listdir(os.path.join(self.repo, "inbox")),
                         [".gitkeep"])

    def test_merges_files_sorted(self):
        self.inbox("20261120-090000-b.txt", "#date 2026-11-20\nqaid\n--\nxu\n")
        self.inbox("20261120-080000-a.txt", "#date 2026-11-20\nzax\n")
        self.inbox("20261120-100000-c.txt", "#date 2026-11-20\n--\nzax\naa\n")
        aerolith.process_inbox(self.repo)
        self.assertEqual(read(os.path.join(self.repo, M)), "ZAX\nQAID\n")
        self.assertEqual(read(os.path.join(self.repo, R)),
                         "AA\nXU\nZAX\nQAID\n")

    def test_review_only_submission_does_not_create_missed(self):
        self.inbox("1.txt", "#date 2026-11-20\n--\naa\n")
        aerolith.process_inbox(self.repo)
        self.assertFalse(os.path.exists(os.path.join(self.repo, M)))
        self.assertEqual(read(os.path.join(self.repo, R)), "AA\n")

    def test_lexicon_override_and_default_date(self):
        self.inbox("1.txt", "#lexicon nwl23\nzax\n")
        now = datetime.datetime(2026, 11, 21, 3, 0,
                                tzinfo=datetime.timezone.utc)
        result = aerolith.process_inbox(self.repo, now)
        path = ("Aerolith/NWL23/Missed/Daily/2026/"
                "2026-11-20-Aerolith-NWL23-Missed-Daily.txt")
        self.assertIn(path, result.lists)

    def test_bad_file_stays_and_others_are_processed(self):
        self.inbox("1.txt", "#date 2026-11-20\nzax\n")
        self.inbox("2.txt", "#date 2026-11-20\nqa1d\n")
        with open(os.path.join(self.repo, "inbox", "3.bin"), "wb") as f:
            f.write(b"\xff\xfe\x00")
        result = aerolith.process_inbox(self.repo)
        self.assertEqual(result.processed, ["inbox/1.txt"])
        self.assertEqual(len(result.errors), 2)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "inbox/2.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "inbox/3.bin")))


def run(*cmd, cwd=None, check=True, input=None, env=None):
    child_env = os.environ.copy()
    child_env.pop(aerolith.WORD_STUDY_REPO_ENV, None)
    if env:
        child_env.update(env)
    proc = subprocess.run(list(cmd), cwd=cwd, input=input, env=child_env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if check and proc.returncode != 0:
        raise AssertionError("%s failed (%d):\n%s\n%s" % (
            cmd, proc.returncode, proc.stdout, proc.stderr))
    return proc


class EndToEndTest(unittest.TestCase):
    """Real git: a bare 'GitHub' remote, a Mac clone, and an Action clone."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = self._tmp.name
        self.remote = os.path.join(tmp, "remote.git")
        run("git", "init", "--quiet", "--bare", "-b", "main", self.remote)
        seed = os.path.join(tmp, "seed")
        run("git", "clone", "--quiet", self.remote, seed)
        # Copy the real scripts and seed a data repo layout.
        for rel in ("bin/aerolith.py", "bin/aerolith-submit",
                    "bin/process-inbox", "bin/import-legacy", ".gitignore"):
            write(os.path.join(seed, rel), read(os.path.join(ROOT, rel)))
            os.chmod(os.path.join(seed, rel),
                     os.stat(os.path.join(ROOT, rel)).st_mode)
        write(os.path.join(seed, "config"),
              "lexicon=CSW24\ntimezone=America/New_York\n")
        write(os.path.join(seed, "inbox", ".gitkeep"), "")
        self.git_identity(seed)
        run("git", "add", "-A", cwd=seed)
        run("git", "commit", "--quiet", "-m", "seed", cwd=seed)
        run("git", "push", "--quiet", "origin", "main", cwd=seed)
        self.mac = self.clone("mac")
        self.action = self.clone("action")

    def tearDown(self):
        self._tmp.cleanup()

    def git_identity(self, repo):
        run("git", "config", "user.name", "Test", cwd=repo)
        run("git", "config", "user.email", "test@example.com", cwd=repo)

    def clone(self, name):
        path = os.path.join(self._tmp.name, name)
        run("git", "clone", "--quiet", self.remote, path)
        self.git_identity(path)
        return path

    def remote_file(self, rel):
        proc = run("git", "--git-dir", self.remote, "show", "main:" + rel,
                   check=False)
        if proc.returncode == 0:
            self.assertTrue(proc.stdout.endswith("\n"), rel)
            proc.stdout = proc.stdout[:-1]
        return proc

    def phone_submit(self, name, text):
        """What the Shortcut does: create one new inbox file on GitHub."""
        phone = self.clone("phone-" + name)
        write(os.path.join(phone, "inbox", name), text)
        run("git", "add", "-A", cwd=phone)
        run("git", "commit", "--quiet", "-m", "phone", cwd=phone)
        run("git", "push", "--quiet", "origin", "main", cwd=phone)

    def submit(self, *args, check=True):
        return run(os.path.join(self.mac, "bin", "aerolith-submit"), *args,
                   cwd=self.mac, check=check)

    def test_mac_submit_creates_lists_and_clears_draft(self):
        write(os.path.join(self.mac, "Draft.txt"),
              "#date 2026-11-20\nzax\n--\naa\n")
        out = self.submit().stdout
        self.assertIn("Updated lists", out)
        self.assertEqual(self.remote_file(M).stdout, "ZAX")
        self.assertEqual(self.remote_file(R).stdout, "AA\nZAX")
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")), "")
        self.assertIn("zax", read(os.path.join(self.mac, ".Draft.last.txt")))
        self.assertEqual(read(os.path.join(self.mac, M)), "ZAX\n")
        tree = run("git", "--git-dir", self.remote, "ls-tree", "-r",
                   "--name-only", "main", "inbox").stdout.split()
        self.assertEqual(tree, ["inbox/.gitkeep"])

    def test_mac_submit_uses_local_date_by_default(self):
        write(os.path.join(self.mac, "Draft.txt"), "zax\n")
        self.submit()
        today = datetime.date.today().isoformat()
        rel = aerolith.list_path("CSW24", "Missed", today)
        self.assertEqual(self.remote_file(rel).stdout, "ZAX")

    def test_bad_draft_is_rejected_and_left_alone(self):
        write(os.path.join(self.mac, "Draft.txt"), "zax\nqa1d\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("qa1d", proc.stderr)
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")),
                         "zax\nqa1d\n")
        self.assertEqual(self.remote_file(M).returncode, 128)

    def test_check_only(self):
        write(os.path.join(self.mac, "Draft.txt"), "zax\n--\naa\nxu\n")
        out = self.submit("--check").stdout
        self.assertIn("1 missed, 2 extra review", out)
        self.assertEqual(self.remote_file(M).returncode, 128)

    def test_refuses_with_unpushed_commit(self):
        write(os.path.join(self.mac, "notes.md"), "x")
        run("git", "add", "notes.md", cwd=self.mac)
        run("git", "commit", "--quiet", "-m", "local", cwd=self.mac)
        write(os.path.join(self.mac, "Draft.txt"), "zax\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("local commits", proc.stderr)
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")), "zax\n")

    def test_refuses_with_tracked_edits(self):
        write(os.path.join(self.mac, "config"), "lexicon=NWL23\n")
        write(os.path.join(self.mac, "Draft.txt"), "zax\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("uncommitted", proc.stderr)
        self.assertEqual(read(os.path.join(self.mac, "config")),
                         "lexicon=NWL23\n")

    def test_phone_then_action_then_mac_merge(self):
        self.phone_submit("20261120-080000-phone.txt",
                          "#date 2026-11-20\nzax\n\u2014\nxu\n")
        run(os.path.join(self.action, "bin", "process-inbox"), "--push",
            cwd=self.action)
        self.assertEqual(self.remote_file(M).stdout, "ZAX")
        write(os.path.join(self.mac, "Draft.txt"),
              "#date 2026-11-20\nqaid\n--\naa\n")
        self.submit()
        self.assertEqual(self.remote_file(M).stdout, "ZAX\nQAID")
        self.assertEqual(self.remote_file(R).stdout, "AA\nXU\nZAX\nQAID")

    def test_mac_also_processes_pending_phone_submission(self):
        # E.g. the Action hasn't run yet: the Mac picks up the phone file too.
        self.phone_submit("20261120-080000-phone.txt",
                          "#date 2026-11-20\nzax\n")
        write(os.path.join(self.mac, "Draft.txt"), "#date 2026-11-20\nqaid\n")
        self.submit()
        self.assertEqual(self.remote_file(M).stdout, "ZAX\nQAID")

    def test_action_retries_when_push_races(self):
        self.phone_submit("20261120-080000-a.txt", "#date 2026-11-20\nzax\n")
        # The Action clone is now stale; another submission lands meanwhile.
        run("git", "fetch", "--quiet", cwd=self.action)
        self.phone_submit("20261120-090000-b.txt", "#date 2026-11-20\nqaid\n")
        calls = []
        real_git = aerolith.git

        def racing_git(repo, *args, **kwargs):
            # Before the first push, sneak in a competing commit.
            if args[:1] == ("push",) and not calls:
                calls.append(1)
                self.phone_submit("20261120-100000-c.txt",
                                  "#date 2026-11-20\naa\n")
            return real_git(repo, *args, **kwargs)

        aerolith.git = racing_git
        try:
            pushed = aerolith.commit_and_push(
                self.action, "Process inbox",
                lambda: bool(aerolith.process_inbox(self.action).processed))
        finally:
            aerolith.git = real_git
        self.assertTrue(pushed)
        self.assertEqual(self.remote_file(M).stdout, "AA\nZAX\nQAID")

    def test_wordless_phone_file_on_fresh_repo_fails_cleanly(self):
        self.phone_submit("1.txt", "#date 2026-11-20\n")
        proc = run(os.path.join(self.action, "bin", "process-inbox"),
                   "--push", cwd=self.action, check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no words", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.remote_file("inbox/1.txt").returncode, 0)

    def test_failed_push_leaves_clone_at_origin(self):
        write(os.path.join(self.mac, "Draft.txt"), "zax\n")
        run("git", "remote", "set-url", "--push", "origin", "/nonexistent",
            cwd=self.mac)
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")), "zax\n")
        self.assertEqual(run("git", "rev-list", "origin/main..HEAD",
                             cwd=self.mac).stdout, "")
        # Once the remote works again, the helper isn't wedged.
        run("git", "remote", "set-url", "--push", "origin", self.remote,
            cwd=self.mac)
        self.submit()
        today = datetime.date.today().isoformat()
        self.assertEqual(self.remote_file(
            aerolith.list_path("CSW24", "Missed", today)).stdout, "ZAX")

    def test_missing_file_argument_is_an_error(self):
        proc = self.submit("nope.txt", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not found", proc.stderr)

    def test_refuses_with_untracked_list_files(self):
        write(os.path.join(self.mac, M), "IMPORTED\n")
        write(os.path.join(self.mac, "Draft.txt"), "#date 2026-11-20\nzax\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("new files", proc.stderr)
        self.assertEqual(read(os.path.join(self.mac, M)), "IMPORTED\n")

    def test_refuses_on_detached_head(self):
        run("git", "checkout", "--quiet", "--detach", cwd=self.mac)
        write(os.path.join(self.mac, "Draft.txt"), "zax\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("detached", proc.stderr)

    def test_action_exits_1_but_pushes_good_files(self):
        self.phone_submit("1.txt", "#date 2026-11-20\nzax\n")
        self.phone_submit("2.txt", "#date 2026-11-20\nqa1d\n")
        proc = run(os.path.join(self.action, "bin", "process-inbox"),
                   "--push", cwd=self.action, check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("qa1d", proc.stderr)
        self.assertEqual(self.remote_file(M).stdout, "ZAX")
        self.assertEqual(self.remote_file("inbox/2.txt").returncode, 0)

    def test_colocated_jj_submit_and_guards(self):
        if not shutil.which("jj"):
            self.skipTest("jj is not installed")
        run("jj", "git", "init", "--colocate", self.mac)
        run("jj", "-R", self.mac, "bookmark", "track", "main@origin")

        # Submitting a draft should succeed even though jj detaches Git HEAD.
        write(os.path.join(self.mac, "Draft.txt"),
              "#date 2026-11-20\nzax\n--\naa\n")
        self.submit()
        self.assertEqual(self.remote_file(M).stdout, "ZAX")
        self.assertEqual(self.remote_file(R).stdout, "AA\nZAX")
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")), "")

        # Unpushed local jj commits should be refused without touching Draft.txt.
        write(os.path.join(self.mac, "local.txt"), "hello\n")
        run("jj", "-R", self.mac, "commit", "-m", "Add local test file.")
        run("jj", "-R", self.mac, "bookmark", "set", "main", "-r", "@-")
        write(os.path.join(self.mac, "Draft.txt"), "#date 2026-11-20\nqaid\n")
        proc = self.submit(check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("aren't pushed", proc.stderr)
        self.assertEqual(read(os.path.join(self.mac, "Draft.txt")),
                         "#date 2026-11-20\nqaid\n")

    def test_split_repo_via_env_var_and_flag(self):
        # Running scripts from aerolith-tools/bin against a separate data repo via WORD_STUDY_REPO.
        write(os.path.join(self.mac, "Draft.txt"),
              "#date 2026-11-20\nzax\n--\naa\n")
        run(os.path.join(BIN, "aerolith-submit"),
            env={aerolith.WORD_STUDY_REPO_ENV: self.mac})
        self.assertEqual(self.remote_file(M).stdout, "ZAX")
        self.assertEqual(self.remote_file(R).stdout, "AA\nZAX")

        # Running process-inbox from aerolith-tools/bin with --repo against self.action.
        self.phone_submit("split.txt", "#date 2026-11-20\nqaid\n")
        run(os.path.join(BIN, "process-inbox"), "--repo", self.action, "--push")
        self.assertEqual(self.remote_file(M).stdout, "ZAX\nQAID")


class ImportLegacyTest(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = self._tmp.name
        self.repo = os.path.join(tmp, "repo")
        os.makedirs(self.repo)
        self.old = os.path.join(tmp, "Drive", "Study", "CSW24", "Aerolith")
        base = os.path.join(self.old, "Missed", "Daily")
        write(os.path.join(base, "Pass1",
                           "Aerolith-Missed-Daily-Pass1-2026-11-20.txt"),
              "ZAX\nQAID\n")
        write(os.path.join(base, "Review",
                           "Aerolith-Missed-Daily-Review-2026-11-20.txt"),
              "AA\n")  # Not a superset of Pass1: must be copied as is.
        write(os.path.join(base, "Pass2",
                           "Aerolith-Missed-Daily-Pass2-2026-11-20.txt"), "X\n")
        write(os.path.join(base, "Pass1", "notes.txt"), "x")

    def tearDown(self):
        self._tmp.cleanup()

    def importer(self, *args, check=True):
        return run(os.path.join(BIN, "import-legacy"), "--repo", self.repo,
                   *args, check=check)

    def test_preview_writes_nothing(self):
        out = self.importer(self.old).stdout
        self.assertIn("would add " + M, out)
        self.assertIn("ignored", out)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "Aerolith")))

    def test_apply_sorts_uppercases_and_dedupes(self):
        old = os.path.join(self.old, "Missed", "Daily", "Pass1",
                           "Aerolith-Missed-Daily-Pass1-2026-11-21.txt")
        write(old, "qaid\nZAX\n\nAA\nZAX\n")
        self.importer(self.old, "--apply")
        new = aerolith.list_path("CSW24", "Missed", "2026-11-21")
        self.assertEqual(read(os.path.join(self.repo, new)), "AA\nZAX\nQAID\n")
        # The old file itself is never modified.
        self.assertEqual(read(old), "qaid\nZAX\n\nAA\nZAX\n")

    def test_apply_is_idempotent(self):
        self.importer(self.old, "--apply")
        self.assertEqual(read(os.path.join(self.repo, M)), "ZAX\nQAID\n")
        self.assertEqual(read(os.path.join(self.repo, R)), "AA\n")
        out = self.importer(self.old + "/", "--apply").stdout
        self.assertIn("0 added, 2 already imported, 0 conflicts", out)

    def test_conflict_is_not_overwritten(self):
        write(os.path.join(self.repo, M), "OTHER\n")
        proc = self.importer(self.old, "--apply", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("CONFLICT", proc.stdout)
        self.assertEqual(read(os.path.join(self.repo, M)), "OTHER\n")

    def test_bad_lexicon_flag_is_rejected(self):
        proc = self.importer(self.old, "--lexicon", "csw-24", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "Aerolith")))

    def test_lexicon_from_path_or_flag(self):
        self.importer(self.old, "--apply", "--lexicon", "nwl23")
        self.assertTrue(os.path.exists(os.path.join(
            self.repo, "Aerolith/NWL23/Missed/Daily/2026/"
            "2026-11-20-Aerolith-NWL23-Missed-Daily.txt")))
        proc = self.importer(os.path.dirname(self.old), check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("--lexicon", proc.stderr)


if __name__ == "__main__":
    unittest.main()
