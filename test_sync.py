import csv
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from course_api import APIError, CSV_COLUMNS, CourseAPI
from storage import export_csv, synchronize


def spare(code, quantity=1):
    return (code, 'Муфта; большая "А"', "Описание", "CLUTCH",
            "AVAILABLE", "15.99", quantity, "2026-12-02")


class SyncTests(unittest.TestCase):
    def test_pagination_reads_until_empty(self):
        api = CourseAPI("http://localhost", "student20", "example", 20)
        first = spare("SP-1")
        second = spare("SP-2")
        pages = [[dict(zip(CSV_COLUMNS, row))] for row in (first, second)]
        with patch.object(api, "_json", side_effect=[*pages, []]) as request:
            self.assertEqual(api.spares(), {"SP-1": first, "SP-2": second})
        self.assertEqual(
            [call.args[1] for call in request.call_args_list],
            [f"/cms/spares?page={page}&size=10" for page in range(3)],
        )

    def test_second_period_preserves_missing_parts_and_updates_others(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "history.sqlite3"
            csv_path = Path(directory) / "spares.csv"
            initial = {code: spare(code) for code in ("SP-1", "SP-2")}
            updated = {"SP-2": spare("SP-2", 5), "SP-3": spare("SP-3")}
            self.assertEqual(synchronize(db_path, lambda: initial), (2, 2, 0, 0))
            self.assertEqual(synchronize(db_path, lambda: updated), (2, 1, 1, 1))
            self.assertEqual(synchronize(db_path, lambda: updated), (2, 0, 0, 0))

            def unavailable():
                raise APIError("CMS unavailable")

            with self.assertRaises(APIError):
                synchronize(db_path, unavailable)
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute(
                    "SELECT spareCode, active, removed_at IS NOT NULL FROM spares ORDER BY spareCode"
                ).fetchall(), [("SP-1", 0, 1), ("SP-2", 1, 0), ("SP-3", 1, 0)])

            payload, count = export_csv(db_path, csv_path)
            self.assertEqual(count, 3)
            self.assertEqual(payload, csv_path.read_bytes())
            text = payload.decode("utf-8")
            self.assertTrue(text.startswith("SP-1;"))
            self.assertNotIn("\r", text)
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
            self.assertEqual(rows[1], [str(value) for value in updated["SP-2"]])
            self.assertEqual(rows[0], [str(value) for value in initial["SP-1"]])

            returned = {**updated, "SP-1": spare("SP-1", 7)}
            self.assertEqual(synchronize(db_path, lambda: returned), (3, 0, 1, 0))
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute(
                    "SELECT active, quantity, removed_at FROM spares WHERE spareCode = 'SP-1'"
                ).fetchone(), (1, 7, None))
