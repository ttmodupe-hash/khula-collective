import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import khula_member_services as services


class StatementSelectionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = str(Path(self.folder.name) / "statements.sqlite")
        with sqlite3.connect(self.db) as conn:
            conn.executescript("""
                CREATE TABLE Club_Balance_Snapshots (
                    snapshot_id INTEGER PRIMARY KEY, balance_zar REAL, reserved_zar REAL,
                    statement_date TEXT, source TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE Savings_Goals (
                    goal_id INTEGER PRIMARY KEY, name TEXT, target_zar REAL, target_date TEXT
                );
                INSERT INTO Savings_Goals(name,target_zar) VALUES ('Goal A',9000),('Goal B',9000);
            """)

    def add_statement(self, when, cash, reserve):
        with sqlite3.connect(self.db) as conn:
            return conn.execute(
                "INSERT INTO Club_Balance_Snapshots "
                "(balance_zar,reserved_zar,statement_date,source) VALUES (?,?,?,'manual_admin')",
                (cash, reserve, when),
            ).lastrowid

    def selected(self):
        return services.latest_club_balance(self.db, today=date(2026, 12, 15))

    def test_late_historical_upload_does_not_replace_current_statement(self):
        current = self.add_statement("2026-12-14", 10000, 8000)
        self.add_statement("2026-11-30", 16000, 0)
        self.add_statement("2026-12-10", 16000, 0)
        snapshot = self.selected()
        self.assertEqual(snapshot["snapshot_id"], current)
        self.assertEqual(snapshot["available"], Decimal("2000.00"))
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM Club_Balance_Snapshots").fetchone()[0], 3)

    def test_conflict_holds_latest_without_falling_back(self):
        self.add_statement("2026-12-13", 20000, 0)
        self.add_statement("2026-12-14", 10000, 8000)
        self.add_statement("2026-12-14", 10000, 100)
        self.assertEqual(self.selected(), {"status": "conflict", "as_of": "2026-12-14", "available": None})
        self.assertIn("disagree", services.club_balance_hold_reason(self.selected()))
        self.add_statement("2026-12-15", 10000, 8000)
        self.assertEqual(self.selected()["available"], Decimal("2000.00"))

    def test_identical_reattestations_do_not_create_disagreement(self):
        self.add_statement("2026-12-14", 10000, 8000)
        self.add_statement("2026-12-14", 10000, 8000)
        self.assertEqual(self.selected()["available"], Decimal("2000.00"))

    def test_day_14_is_fresh_and_day_15_is_not_in_south_africa(self):
        self.add_statement("2026-12-01", 10000, 100)
        day14 = services.club_statement_today(datetime(2026, 12, 15, 21, 59, tzinfo=timezone.utc))
        day15 = services.club_statement_today(datetime(2026, 12, 15, 22, tzinfo=timezone.utc))
        self.assertEqual(services.latest_club_balance(self.db, today=day14)["status"], "fresh")
        stale = services.latest_club_balance(self.db, today=day15)
        self.assertEqual(stale["status"], "stale")
        self.assertIsNone(stale["available"])

    def test_future_invalid_and_negative_evidence(self):
        self.add_statement("2026-12-16", 999999, 0)
        self.add_statement("not-a-statement-date", 8000, 0)
        self.assertEqual(self.selected()["status"], "invalid")
        self.add_statement("2026-12-14", -100, 0)
        self.assertEqual(self.selected()["status"], "invalid")
        self.assertIsNone(self.selected()["available"])

    def test_two_targets_do_not_reuse_one_pool_as_funded_progress(self):
        self.add_statement("2026-12-14", 10000, 8000)
        st = MagicMock()
        st.session_state.role = "member"
        with patch.dict(sys.modules, {"streamlit": st}), patch.object(services, "DB_PATH", self.db), \
                patch.object(services, "latest_club_balance", return_value=self.selected()):
            services.render_club_goals()
        st.progress.assert_not_called()
        self.assertEqual(st.write.call_count, 2)
        st.write.assert_called_with("Target R9,000.00")
        self.assertTrue(any("R2,000.00" in call.args[0] for call in st.caption.call_args_list))


if __name__ == "__main__":
    unittest.main()
