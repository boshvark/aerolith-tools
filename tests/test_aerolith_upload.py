"""Unit tests for Aerolith saved-list upload helpers."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
)

import aerolith_upload as uploader


class TestAerolithUpload(unittest.TestCase):
    def test_encode_multipart_form_contains_fields_and_file(self) -> None:
        body, content_type = uploader.encode_multipart_form(
            fields={"lexicon": "25"},
            file_field="file",
            filename="2026-12-13-Aerolith-CSW24-Review-Daily.txt",
            file_bytes=b"QAID\nZAX\n",
        )
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        text = body.decode("utf-8")
        self.assertIn('name="lexicon"\r\n\r\n25\r\n', text)
        self.assertIn(
            'name="file"; filename="2026-12-13-Aerolith-CSW24-Review-Daily.txt"',
            text,
        )
        self.assertIn("QAID\nZAX\n", text)

    def test_resolve_target_date_explicit_and_yesterday(self) -> None:
        self.assertEqual(
            uploader.resolve_target_date("2026-12-10", False, "America/New_York"),
            "2026-12-10",
        )
        with self.assertRaises(ValueError):
            uploader.resolve_target_date("2026-12-10", True, "America/New_York")
        with self.assertRaises(ValueError):
            uploader.resolve_target_dates("2026-12-10", False, 3, "America/New_York")
        with self.assertRaises(ValueError):
            uploader.resolve_target_dates(None, False, 0, "America/New_York")
        past = uploader.resolve_target_dates(None, False, 3, "America/New_York")
        self.assertEqual(len(past), 3)
        self.assertEqual(past, sorted(past))

    def test_find_saved_list_and_unstarted_check(self) -> None:
        saved = [
            {"id": 101, "name": "2026-12-12-Aerolith-CSW24-Review-Daily", "goneThruOnce": False, "questionIndex": 0},
            {"id": 102, "name": "2026-12-11-Aerolith-CSW24-Review-Daily", "goneThruOnce": False, "questionIndex": 15},
            {"id": 103, "name": "2026-12-10-Aerolith-CSW24-Review-Daily", "goneThruOnce": True, "questionIndex": 0},
        ]
        found = uploader.find_saved_list_by_name(
            saved, "2026-12-12-Aerolith-CSW24-Review-Daily"
        )
        self.assertIsNotNone(found)
        assert found is not None
        self.assertTrue(uploader.is_list_unstarted(found))
        self.assertFalse(uploader.is_list_unstarted(saved[1]))
        self.assertFalse(uploader.is_list_unstarted(saved[2]))


if __name__ == "__main__":
    unittest.main()
