"""Printing a magazine with nothing to print gives a clear message (409), not a server error.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import unittest
from unittest import mock

import _env  # noqa: F401  (sets up the test environment first)

from fastapi import HTTPException  # noqa: E402

from app import issues, main  # noqa: E402
from app.db import ex, now_iso, q1  # noqa: E402
from app.ranking import rank_magazine  # noqa: E402


class PrintEmpty(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.check_config()
        main.init_db()
        uid = ex("INSERT INTO users(code, created_at) VALUES (?,?)", ("EMPTY1", now_iso()))
        cls.user = q1("SELECT * FROM users WHERE id=?", (uid,))
        cls.mag = ex("INSERT INTO magazines(user_id, title, created_at) VALUES (?,?,?)", (uid, "Empty", now_iso()))

    def print_now(self):
        with self.assertRaises(HTTPException) as e:
            main.create_issue(self.mag, self.user)
        return e.exception

    def test_no_creators(self):
        e = self.print_now()
        self.assertEqual(e.status_code, 409)
        self.assertEqual(e.detail, "Add at least one creator before printing.")

    def test_only_a_private_creator(self):
        ex("INSERT INTO creators(username, status) VALUES (?,?)", ("hidden_person", "private"))
        ex("INSERT INTO subscriptions(magazine_id, username, created_at) VALUES (?,?,?)", (self.mag, "hidden_person", now_iso()))
        try:
            with mock.patch.object(issues, "scoring_left", return_value=0):
                e = self.print_now()
            self.assertEqual(e.status_code, 409)
            self.assertEqual(e.detail, "There is nothing to print yet: no post fits this magazine.")
            self.assertIsNone(q1("SELECT 1 FROM issues WHERE magazine_id=?", (self.mag,)))  # no empty issue saved
        finally:
            ex("DELETE FROM subscriptions WHERE magazine_id=?", (self.mag,))

    def test_empty_ranking_has_a_window_end(self):
        r = rank_magazine(q1("SELECT * FROM magazines WHERE id=?", (self.mag,)))
        self.assertEqual(r["selected"], [])
        self.assertIn("window_end", r)


if __name__ == "__main__":
    unittest.main()
