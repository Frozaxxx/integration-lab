import csv
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import astuple
from pathlib import Path
from unittest.mock import patch

from parts_sync.application import SyncResult, export_report, synchronize
from parts_sync.domain import Spare
from parts_sync.infrastructure.course_api import APIError, API_FIELDS, CourseAPI
from parts_sync.infrastructure.csv_report import CsvReport
from parts_sync.infrastructure.sqlite_inventory import SQLiteInventory


def spare(code, quantity=1):
    return Spare(code, 'Муфта; большая "А"', "Описание", "CLUTCH",
                 "AVAILABLE", "15.99", quantity, "2026-12-02")


class SyncTests(unittest.TestCase):
    def test_pagination_reads_until_empty(self):
        api = CourseAPI("http://localhost", "student20", "example", 20)
        first = spare("SP-1")
        second = spare("SP-2")
        pages = [[dict(zip(API_FIELDS, astuple(row)))] for row in (first, second)]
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
            repository = SQLiteInventory(db_path)
            initial = {code: spare(code) for code in ("SP-1", "SP-2")}
            updated = {"SP-2": spare("SP-2", 5), "SP-3": spare("SP-3")}
            source = CourseAPI("http://localhost", "student20", "example", 20)
            with patch.object(source, "spares", return_value=initial):
                self.assertEqual(synchronize(source, repository), SyncResult(2, 2, 0, 0))

            # Reproduce the schema that is present in copies from the first period.
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute("ALTER TABLE spares ADD COLUMN first_seen_at TEXT NOT NULL DEFAULT ''")
                db.execute("ALTER TABLE spares ADD COLUMN last_seen_at TEXT NOT NULL DEFAULT ''")
                db.execute("ALTER TABLE spares ADD COLUMN removed_at TEXT")

            with patch.object(source, "spares", side_effect=APIError("CMS unavailable")):
                with self.assertRaises(APIError):
                    synchronize(source, repository)
            with closing(sqlite3.connect(db_path)) as db:
                self.assertIn("first_seen_at", {row[1] for row in db.execute("PRAGMA table_info(spares)")})

            with patch.object(source, "spares", return_value=updated):
                self.assertEqual(synchronize(source, repository), SyncResult(2, 1, 1, 1))
                self.assertEqual(synchronize(source, repository), SyncResult(2, 0, 0, 0))
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(
                    [row[1] for row in db.execute("PRAGMA table_info(spares)")],
                    [*API_FIELDS, "active"],
                )
                self.assertEqual(db.execute(
                    "SELECT spareCode, active FROM spares ORDER BY spareCode"
                ).fetchall(), [("SP-1", 0), ("SP-2", 1), ("SP-3", 1)])

            payload, count = export_report(repository, CsvReport(csv_path))
            self.assertEqual(count, 3)
            self.assertEqual(payload, csv_path.read_bytes())
            text = payload.decode("utf-8")
            self.assertTrue(text.startswith("SP-1;"))
            self.assertNotIn("\r", text)
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=";"))
            self.assertEqual(rows[1], [str(value) for value in astuple(updated["SP-2"])])
            self.assertEqual(rows[0], [str(value) for value in astuple(initial["SP-1"])])

            returned = {**updated, "SP-1": spare("SP-1", 7)}
            with patch.object(source, "spares", return_value=returned):
                self.assertEqual(synchronize(source, repository), SyncResult(3, 0, 1, 0))
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute(
                    "SELECT active, quantity FROM spares WHERE spareCode = 'SP-1'"
                ).fetchone(), (1, 7))
