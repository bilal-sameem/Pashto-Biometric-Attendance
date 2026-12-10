"""Offline tests for SQLite insertion and duplicate prevention."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from db import get_connection, save_employees, save_attendance

class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.sqlite3"
        self.conn = get_connection(self.db_path)

    def tearDown(self):
        self.conn.close()
        self.temp_dir.cleanup()

    def test_employee_insert_and_update(self):
        user = SimpleNamespace(
            uid=7, user_id="EMP007", name="Test Employee",
            privilege=0, group_id="1", card=12345, password="do-not-store"
        )
        self.assertEqual(save_employees(self.conn, [user]), 1)
        self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM employees WHERE device_uid = 7"
        ).fetchone()
        self.assertEqual(row["user_id"], "EMP007")
        self.assertEqual(row["name"], "Test Employee")
        self.assertNotIn("password", row.keys())

        user.name = "Updated Name"
        self.assertEqual(save_employees(self.conn, [user]), 1)
        self.conn.commit()
        count = self.conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0]
        self.assertEqual(count, 1)
        updated = self.conn.execute(
            "SELECT name FROM employees WHERE device_uid = 7"
        ).fetchone()[0]
        self.assertEqual(updated, "Updated Name")

    def test_attendance_duplicate_prevention_and_fields(self):
        punch = SimpleNamespace(
            uid=7, user_id="EMP007",
            timestamp=datetime(2026, 12, 1, 8, 30, 15),
            status=0, punch=0
        )
        self.assertEqual(save_attendance(self.conn, [punch]), 1)
        self.conn.commit()
        self.assertEqual(save_attendance(self.conn, [punch]), 0)
        self.conn.commit()

        rows = self.conn.execute("SELECT * FROM attendance").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["user_id"], "EMP007")
        self.assertEqual(rows[0]["timestamp"], "2026-12-01 08:30:15")
        self.assertEqual(rows[0]["status"], 0)
        self.assertEqual(rows[0]["punch"], 0)
        self.assertEqual(rows[0]["device_uid"], 7)

    def test_duplicate_prevention_when_optional_fields_are_null(self):
        punch = SimpleNamespace(
            uid=8, user_id="EMP008",
            timestamp=datetime(2026, 12, 1, 9, 0, 0),
            status=None, punch=None
        )
        self.assertEqual(save_attendance(self.conn, [punch]), 1)
        self.assertEqual(save_attendance(self.conn, [punch]), 0)

    def test_punch_corrections_preserve_original_and_keep_history(self):
        punch = SimpleNamespace(uid=9, user_id="EMP009",
            timestamp=datetime(2026, 12, 5, 8, 30), status=0, punch=0)
        save_attendance(self.conn, [punch])
        self.conn.commit()
        punch_id = self.conn.execute("SELECT id FROM attendance").fetchone()[0]
        self.conn.execute("INSERT INTO punch_corrections(attendance_id,corrected_timestamp,reason,edited_by) VALUES(?,?,?,?)",
            (punch_id, "2026-12-05 08:15:00", "Supervisor correction", "admin"))
        self.conn.execute("INSERT INTO punch_corrections(attendance_id,corrected_timestamp,reason,edited_by) VALUES(?,?,?,?)",
            (punch_id, "2026-12-05 08:10:00", "Second correction", "admin"))
        self.conn.commit()
        original = self.conn.execute("SELECT timestamp FROM attendance WHERE id=?", (punch_id,)).fetchone()[0]
        corrections = self.conn.execute("SELECT corrected_timestamp FROM punch_corrections WHERE attendance_id=? ORDER BY id", (punch_id,)).fetchall()
        self.assertEqual(original, "2026-12-05 08:30:00")
        self.assertEqual(len(corrections), 2)
        self.assertEqual(corrections[-1][0], "2026-12-05 08:10:00")
        # Re-importing the original device punch must not alter its saved correction.
        self.assertEqual(save_attendance(self.conn, [punch]), 0)
        latest = self.conn.execute("SELECT corrected_timestamp FROM punch_corrections WHERE attendance_id=? ORDER BY id DESC LIMIT 1", (punch_id,)).fetchone()[0]
        self.assertEqual(latest, "2026-12-05 08:10:00")

if __name__ == "__main__":
    unittest.main(verbosity=2)
