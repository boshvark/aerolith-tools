"""Unit tests for Aerolith daily score fetching and merging."""

from __future__ import annotations

import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
)

import aerolith_scores as scores


class TestAerolithScores(unittest.TestCase):
    def test_toughies_challenge_date_maps_to_tuesday(self) -> None:
        # Monday Dec 7, 2026 should map back to Tuesday Dec 1, 2026.
        self.assertEqual(
            scores.toughies_challenge_date(datetime.date(2026, 12, 7)),
            datetime.date(2026, 12, 1),
        )
        # Tuesday Dec 8, 2026 should map to itself.
        self.assertEqual(
            scores.toughies_challenge_date(datetime.date(2026, 12, 8)),
            datetime.date(2026, 12, 8),
        )
        # Wednesday Dec 9, 2026 should map back to Tuesday Dec 8, 2026.
        self.assertEqual(
            scores.toughies_challenge_date(datetime.date(2026, 12, 9)),
            datetime.date(2026, 12, 8),
        )

    def test_build_recent_queries_deduplicates_weekly_toughies(self) -> None:
        queries = scores.build_recent_queries(
            days=7,
            end_date=datetime.date(2026, 12, 7),
            challenges=[(6, "Today's 7s"), (15, "Week's Bingo Toughies")],
        )
        sevens = [q for q in queries if q[0] == 6]
        toughies = [q for q in queries if q[0] == 15]
        self.assertEqual(len(sevens), 7)
        # Dec 1 (Tue) through Dec 7 (Mon) all map to Tuesday Dec 1.
        self.assertEqual(toughies, [(15, "Week's Bingo Toughies", "2026-12-01")])

    def test_parse_leaderboard_entry_extracts_user_and_medal(self) -> None:
        payload = {
            "maxScore": 60,
            "challengeName": "Today's 7s",
            "lexicon": "CSW24",
            "entries": [
                {"user": "alice", "score": 60, "tr": 90, "w": 0, "addl": '{"medal": "Gold"}'},
                {"user": "Boshvark", "score": 54, "tr": 0, "w": 2, "addl": '{"medal": "Silver"}'},
            ],
        }
        entry = scores.parse_leaderboard_entry(
            payload, "boshvark", "2026-12-07", "Today's 7s"
        )
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry.score, 54)
        self.assertEqual(entry.max_score, 60)
        self.assertAlmostEqual(entry.correct_pct, 0.9)
        self.assertEqual(entry.errors, 2)
        self.assertEqual(entry.time_remaining, 0)
        self.assertEqual(entry.rank, 2)
        self.assertEqual(entry.players, 2)
        self.assertEqual(entry.medal, "Silver")

    def test_merge_entries_deduplicates_and_preserves_enrichment(self) -> None:
        existing = [
            scores.ScoreEntry(
                date="2026-12-05",
                challenge="Today's 7s",
                score=50,
                max_score=60,
                errors=None,
                time_remaining=0,
                rank=None,
                players=None,
                medal="",
            ),
        ]
        incoming = [
            scores.ScoreEntry(
                date="2026-12-05",
                challenge="Today's 7s",
                score=50,
                max_score=60,
                errors=3,
                time_remaining=0,
                rank=4,
                players=40,
                medal="",
            ),
            scores.ScoreEntry(
                date="2026-12-06",
                challenge="Today's 3s",
                score=50,
                max_score=50,
                errors=0,
                time_remaining=70,
                rank=1,
                players=35,
                medal="Gold",
            ),
        ]
        merged, added, updated = scores.merge_entries(existing, incoming)
        self.assertEqual(added, 1)
        self.assertEqual(updated, 1)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].date, "2026-12-05")
        self.assertEqual(merged[0].errors, 3)
        self.assertEqual(merged[0].rank, 4)
        self.assertEqual(merged[1].date, "2026-12-06")
        self.assertEqual(merged[1].medal, "Gold")

    def test_row_and_json_roundtrip(self) -> None:
        original = scores.ScoreEntry(
            date="2026-12-07",
            challenge="All-time Bingo Toughies",
            score=42,
            max_score=60,
            errors=1,
            time_remaining=0,
            rank=2,
            players=9,
            medal="Silver",
        )
        parsed = scores.ScoreEntry.from_row(original.to_row())
        self.assertEqual(parsed, original)

        # Verify M/D/YYYY dates read back from Google Sheets normalize to ISO format.
        us_row = ["12/7/2026"] + original.to_row()[1:]
        self.assertEqual(scores.ScoreEntry.from_row(us_row), original)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "scores.json")
            scores.save_json({"CSW": [original]}, path)
            loaded = scores.load_json(path)
            self.assertEqual(loaded, {"CSW": [original]})


if __name__ == "__main__":
    unittest.main()
