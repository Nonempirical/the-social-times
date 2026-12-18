"""Mailing lists: invite first, issues only to confirmed addresses, never twice, unsubscribe stops them.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _env  # noqa: F401  (sets up the test environment first)

from fastapi import HTTPException  # noqa: E402

from app import config, issues, mailer, main  # noqa: E402
from app.db import ex, now_iso, q, q1  # noqa: E402

REAL_DELIVER = mailer.deliver


def make_user(code: str, name: str = "", lang: str = "") -> dict:
    uid = ex("INSERT INTO users(code, name, lang, created_at) VALUES (?,?,?,?)", (code, name, lang, now_iso()))
    return q1("SELECT * FROM users WHERE id=?", (uid,))


def make_issue(mag_id: int, number: int, pdf: bytes = b"%PDF-1.4 test") -> int:
    rel = f"mailtest/mag{mag_id}_no{number}.pdf"
    (config.ISSUE_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
    (config.ISSUE_DIR / rel).write_bytes(pdf)
    return ex("INSERT INTO issues(magazine_id, number, created_at, pdf_file, thumb_file, n_posts, details)"
              " VALUES (?,?,?,?,?,?,?)", (mag_id, number, now_iso(), rel, "x.png", 0, json.dumps({"posts": []})))


class Mailing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.check_config()
        main.init_db()
        cls.mode = mock.patch.object(config, "MAIL_MODE", "log")
        cls.mode.start()

    @classmethod
    def tearDownClass(cls):
        cls.mode.stop()

    def setUp(self):
        self.sent = []
        patcher = mock.patch.object(mailer, "deliver", side_effect=lambda *a, **k: self.sent.append((a, k)))
        patcher.start()
        self.addCleanup(patcher.stop)
        n = len(q("SELECT id FROM users"))
        self.me = make_user(f"MAIL{n}", "Filip", "sv")
        self.mag = ex("INSERT INTO magazines(user_id, title, created_at) VALUES (?,?,?)", (self.me["id"], "Family", now_iso()))

    def add(self, email: str) -> dict:
        return main.add_recipient(self.mag, main.RecipientIn(email=email), self.me)

    def confirm(self, rid: int):
        main.mail_confirm(q1("SELECT token FROM mail_recipients WHERE id=?", (rid,))["token"])

    def test_adding_sends_one_invite_in_the_participants_language(self):
        r = self.add(" Mormor@Example.com ")
        self.assertEqual((r["email"], r["status"]), ("mormor@example.com", "pending"))
        self.assertEqual(len(self.sent), 1)
        to, subject, text = self.sent[0][0][:3]
        self.assertEqual(to, "mormor@example.com")
        self.assertIn("Vill du få", subject)  # Swedish, like the participant
        self.assertIn("Filip", text)
        self.assertIn("/api/mail/confirm/", text)
        self.assertEqual(len(self.sent[0][0]), 4)  # no attachment in an invite

    def test_invalid_duplicate_and_too_many(self):
        with self.assertRaises(HTTPException) as e:
            self.add("not-an-address")
        self.assertEqual(e.exception.status_code, 422)
        self.add("a@example.com")
        with self.assertRaises(HTTPException) as e:
            self.add("A@example.com")
        self.assertEqual(e.exception.status_code, 409)
        with mock.patch.object(config, "MAIL_MAX_RECIPIENTS", 2):
            self.add("b@example.com")
            with self.assertRaises(HTTPException) as e:
                self.add("c@example.com")
            self.assertEqual(e.exception.status_code, 409)

    def test_invite_again_only_after_a_day(self):
        r = self.add("a@example.com")
        with self.assertRaises(HTTPException) as e:
            main.reinvite_recipient(self.mag, r["id"], self.me)
        self.assertEqual(e.exception.status_code, 429)
        day_ago = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(timespec="seconds")
        ex("UPDATE mail_recipients SET invited_at=? WHERE id=?", (day_ago, r["id"]))
        main.reinvite_recipient(self.mag, r["id"], self.me)
        self.assertEqual(len(self.sent), 2)

    def test_opening_the_link_does_not_confirm_only_the_button_does(self):
        r = self.add("a@example.com")
        token = q1("SELECT token FROM mail_recipients WHERE id=?", (r["id"],))["token"]
        page = main.mail_confirm_page(token)
        self.assertIn(b"<form method=\"post\">", page.body)
        self.assertEqual(q1("SELECT status FROM mail_recipients WHERE id=?", (r["id"],))["status"], "pending")
        main.mail_confirm(token)
        self.assertEqual(q1("SELECT status FROM mail_recipients WHERE id=?", (r["id"],))["status"], "active")
        self.assertEqual(main.mail_confirm_page("no-such-token").status_code, 404)

    def test_issue_goes_to_confirmed_addresses_once_with_the_pdf(self):
        yes, maybe = self.add("yes@example.com"), self.add("maybe@example.com")
        self.confirm(yes["id"])
        issue = make_issue(self.mag, 1)
        self.sent.clear()
        self.assertEqual(mailer.send_issue(issue), {"sent": 1, "failed": 0})
        to, subject, text, _, attachment, unsub = self.sent[0][0]
        self.assertEqual(to, "yes@example.com")
        self.assertEqual(subject, "Family nr 1")
        self.assertEqual(attachment, ("Family_No1.pdf", b"%PDF-1.4 test"))
        self.assertIn("/api/mail/unsubscribe/", unsub)
        self.assertIn(unsub, text)
        self.assertEqual(mailer.send_issue(issue), {"sent": 0, "failed": 0})  # not twice
        self.assertEqual(mailer.send_issue(issue, only_new=False), {"sent": 1, "failed": 0})  # "send again"
        self.assertNotIn("maybe@example.com", [s[0][0] for s in self.sent])
        self.assertTrue(maybe)

    def test_big_pdf_is_sent_as_a_link(self):
        self.confirm(self.add("a@example.com")["id"])
        issue = make_issue(self.mag, 1, b"%PDF" + b"x" * 2048)
        self.sent.clear()
        with mock.patch.object(config, "MAIL_MAX_ATTACH_MB", 0.001):
            mailer.send_issue(issue)
        args = self.sent[0][0]
        self.assertIsNone(args[4])
        self.assertIn(f"/api/issues/{issue}/pdf?e=", args[2])

    def test_a_failing_address_is_recorded_and_retried_later(self):
        a, b = self.add("a@example.com"), self.add("b@example.com")
        self.confirm(a["id"])
        self.confirm(b["id"])
        issue = make_issue(self.mag, 1)

        def flaky(to, *args, **kw):
            if to == "a@example.com":
                raise RuntimeError("mailbox full")
            self.sent.append(((to, *args), kw))
        with mock.patch.object(mailer, "deliver", side_effect=flaky):
            self.assertEqual(mailer.send_issue(issue), {"sent": 1, "failed": 1})
        self.assertEqual(q1("SELECT error FROM issue_mails WHERE recipient_id=?", (a["id"],))["error"], "mailbox full")
        self.sent.clear()
        self.assertEqual(mailer.send_issue(issue), {"sent": 1, "failed": 0})  # only the one that failed
        self.assertEqual(self.sent[0][0][0], "a@example.com")

    def test_unsubscribe_stops_issues(self):
        r = self.add("a@example.com")
        self.confirm(r["id"])
        main.mail_unsubscribe(q1("SELECT token FROM mail_recipients WHERE id=?", (r["id"],))["token"])
        self.sent.clear()
        self.assertEqual(mailer.send_issue(make_issue(self.mag, 1)), {"sent": 0, "failed": 0})
        with self.assertRaises(HTTPException) as e:
            main.mail_issue(make_issue(self.mag, 2), main.MailIssueIn(), self.me)
        self.assertEqual(e.exception.status_code, 409)

    def test_printing_mails_the_issue_only_when_switched_on(self):
        self.confirm(self.add("a@example.com")["id"])
        issue = make_issue(self.mag, 1)
        with mock.patch.object(mailer, "send_issue_later") as later:
            self.assertFalse(issues.mail_new_issue(self.mag, issue))
            main.update_magazine(self.mag, main.MagazineIn(auto_mail=True), self.me)
            self.assertTrue(issues.mail_new_issue(self.mag, issue))
            later.assert_called_once_with(issue)

    def test_other_participants_cannot_touch_the_list_or_mail_the_issue(self):
        r = self.add("a@example.com")
        self.confirm(r["id"])
        issue = make_issue(self.mag, 1)
        other = make_user(f"OTHER{self.me['id']}")
        for call in (lambda: main.list_recipients(self.mag, other),
                     lambda: main.add_recipient(self.mag, main.RecipientIn(email="x@example.com"), other),
                     lambda: main.remove_recipient(self.mag, r["id"], other),
                     lambda: main.mail_issue(issue, main.MailIssueIn(), other)):
            with self.subTest(call=call), self.assertRaises(HTTPException) as e:
                call()
            self.assertEqual(e.exception.status_code, 404)

    def test_deleting_the_magazine_deletes_the_list(self):
        r = self.add("a@example.com")
        main.delete_magazine(self.mag, self.me)
        self.assertIsNone(q1("SELECT 1 FROM mail_recipients WHERE id=?", (r["id"],)))

    def test_switched_off_hides_everything(self):
        with mock.patch.object(config, "MAIL_MODE", ""):
            with self.assertRaises(HTTPException) as e:
                main.list_recipients(self.mag, self.me)
            self.assertEqual(e.exception.status_code, 404)
            self.assertIsNone(main.magazine_public(q1("SELECT * FROM magazines WHERE id=?", (self.mag,)))["mail"])
            self.assertIsNone(main.status()["mail"])

    def test_log_mode_writes_an_eml_file(self):
        before = set(config.OUTBOX_DIR.glob("*.eml")) if config.OUTBOX_DIR.exists() else set()
        REAL_DELIVER("a@example.com", "Hej", "text", "<p>html</p>", ("x.pdf", b"%PDF"), "http://x/unsub")
        new = set(config.OUTBOX_DIR.glob("*.eml")) - before
        self.assertEqual(len(new), 1)
        raw = new.pop().read_text()
        self.assertIn("List-Unsubscribe: <http://x/unsub>", raw)
        self.assertIn('filename="x.pdf"', raw)


if __name__ == "__main__":
    unittest.main()
