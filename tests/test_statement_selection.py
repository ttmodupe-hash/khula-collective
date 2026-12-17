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
                    statement_date TEXT, source TEXT, reference TEXT, attested_by INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE Users (user_id INTEGER PRIMARY KEY, role TEXT, is_active INTEGER);
                INSERT INTO Users VALUES (17, 'admin', 1);
                CREATE TABLE Admin_Actions (admin_user_id INTEGER, action_type TEXT, details TEXT);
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

    def counts(self):
        with sqlite3.connect(self.db) as conn:
            return tuple(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                         for table in ("Club_Balance_Snapshots", "Admin_Actions"))

    def save(self, cash, reserve, when, reference="fixture-report"):
        with patch.object(services, "club_statement_today", return_value=date(2026, 12, 15)):
            return services.save_club_balance(17, cash, reserve, when, reference, db_path=self.db)

    def test_attestation_rejects_missing_values_and_future_without_snapshot_or_audit(self):
        for args in ((None, 0, "2026-12-14"), (0, None, "2026-12-14"),
                     (0, 0, None), (" ", 0, "2026-12-14"), (0, "", "2026-12-14"),
                     (0, 0, " "), (0, 0, "2026-12-16"),
                     (0, 0, "2026-12-14", None), (0, 0, "2026-12-14", "")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.save(*args)
        self.assertEqual(self.counts(), (0, 0))

    def test_explicit_zero_saves_and_dates_keep_backfills_and_conflicts_safe(self):
        current = self.save(0, 0, date(2026, 12, 14))
        self.assertEqual(self.selected()["available"], Decimal("0.00"))
        self.save(100, 10, "2026-12-10")
        self.assertEqual(self.selected()["snapshot_id"], current)
        self.save(50, 10, "2026-12-14")
        self.assertEqual(self.selected(), {"status": "conflict", "as_of": "2026-12-14", "available": None})
        self.assertEqual(self.counts(), (3, 3))

    def test_admin_form_renders_blank_then_rejects_unentered_fields_with_real_save_validation(self):
        st = MagicMock()
        st.number_input.return_value = None
        st.date_input.return_value = None
        st.text_input.return_value = "fixture-report"
        st.checkbox.return_value = True
        st.form_submit_button.return_value = True
        st.session_state.user_id = 17
        real_save = services.save_club_balance
        def isolated_save(*args):
            return real_save(*args, db_path=self.db)
        with patch.object(services, "save_club_balance", side_effect=isolated_save) as save:
            services._render_bank_balance_attestation(st)
            save.assert_called_once_with(17, None, None, None, "fixture-report")
        self.assertEqual(st.number_input.call_count, 2)
        for call in st.number_input.call_args_list:
            self.assertIsNone(call.kwargs["value"])
        self.assertIsNone(st.date_input.call_args.kwargs["value"])
        st.error.assert_called_once()
        st.success.assert_not_called()
        st.rerun.assert_not_called()
        self.assertEqual(self.counts(), (0, 0))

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
