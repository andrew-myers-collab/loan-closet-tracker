import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from loancloset import cli, core
from helpers import T0, new_db, ready_item, state


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.base = ["--db", self.db, "--today", "2026-03-02"]

    def tearDown(self):
        self.tmp.cleanup()

    def r(self, *argv):
        return run(*self.base, *argv)

    def test_exit_codes(self):
        self.assertEqual(self.r("status")[0], 2)  # no file yet
        self.assertEqual(self.r("init")[0], 0)
        self.assertEqual(self.r("add", "W-001", "--category", "walker")[0], 0)
        self.assertEqual(self.r("checkout", "W-001", "--borrower", "B-017")[0], 1)  # CLO001
        self.assertEqual(self.r("checkout", "NOPE", "--borrower", "B-017")[0], 2)
        self.assertEqual(self.r("add", "W-009", "--category", "sofa")[0], 2)
        self.assertEqual(self.r("inspect", "W-001", "--fail")[0], 2)  # no reason
        self.assertEqual(self.r("bogus")[0], 2)
        self.assertEqual(run("--today", "yesterday", "status")[0], 2)
        self.assertEqual(self.r("checkout", "W-001", "--borrower", "B-017", "--days", "0")[0], 2)

    def test_full_flow_through_the_command_line(self):
        self.r("init")
        self.r("add", "W-001", "--category", "walker")
        code, out, _ = self.r("clean", "W-001", "--done",
                              "wipe frame and handles, wipe grips,wipe feet and wheels,dry")
        self.assertEqual(code, 0)
        self.assertIn("now needs inspection", out)
        self.assertEqual(self.r("inspect", "W-001", "--pass")[0], 0)
        code, out, _ = self.r("checkout", "W-001", "--borrower", "B-017")
        self.assertEqual((code, out), (0, "W-001 is lent to B-017, due May 01.\n"))
        code, out, _ = self.r("return", "W-001")
        self.assertIn("now needs cleaning", out)
        code, out, _ = self.r("clean", "W-001", "--list")
        self.assertEqual(out.count("[ ]"), 4)
        code, out, _ = self.r("history", "W-001")
        self.assertIn("Mar 02: lent to B-017, due May 01", out)

    def test_demo(self):
        code, out, _ = run("demo")
        self.assertEqual(code, 0)
        self.assertIn("Loan closet, today Jun 01, 2026", out)
        self.assertIn("walker: 3 ready, 2 on loan, 1 waiting for cleaning", out)
        self.assertIn("Overdue: W-004 with B-017, 45 days. W-009 with B-022, 10 days.", out)
        self.assertIn("W-002 cannot go out: it is waiting for cleaning "
                      "(2 of 4 steps done).", out)

    def test_plain_output_has_no_table_names_or_json(self):
        run("--db", self.db, "init")
        text = ""
        for argv in (["add", "W-001", "--category", "walker"], ["status"], ["overdue"],
                     ["history", "W-001"], ["checkout", "W-001", "--borrower", "B-017"],
                     ["checkout", "NOPE", "--borrower", "B-017"]):
            _, out, err = self.r(*argv)
            text += out + err
        _, out, _ = run("demo")
        text += out
        for bad in ("{", "}", "loan_id", "item_id", "SELECT", "sqlite", "Traceback"):
            self.assertNotIn(bad, text)

    def test_rollback_leaves_state_unchanged(self):
        db = new_db()
        self.addCleanup(db.close)
        ready_item(db)
        with mock.patch.object(core, "log_event", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                core.checkout(db, T0, "W-001", "B-017")
        self.assertEqual(state(db, "W-001"), "ready")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 0)
        # A failed return keeps the loan open and the item on loan.
        core.checkout(db, T0, "W-001", "B-017")
        with mock.patch.object(core, "log_event", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                core.return_item(db, T0, "W-001")
        self.assertEqual(state(db, "W-001"), "on_loan")
        self.assertIsNone(db.execute("SELECT back_date FROM loans").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
