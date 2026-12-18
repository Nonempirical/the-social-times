"""The archive: every printed issue of a participant, with the topics and creators it printed, searchable.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import json
import unittest

import _env  # noqa: F401  (sets up the test environment first)

from app import issues, main  # noqa: E402
from app.db import ex, now_iso  # noqa: E402


def user(code: str) -> int:
    return ex("INSERT INTO users(code, created_at) VALUES (?,?)", (code, now_iso()))


def magazine(user_id: int, title: str) -> int:
    return ex("INSERT INTO magazines(user_id, title, created_at) VALUES (?,?,?)", (user_id, title, now_iso()))


def post(sc: str, username: str, caption: str, topics: list[str]):
    ex("INSERT INTO posts(shortcode, username, taken_at, caption) VALUES (?,?,?,?)", (sc, username, now_iso(), caption))
    ex("INSERT INTO post_labels(shortcode, kind, topics) VALUES (?,?,?)", (sc, "photo", json.dumps(topics)))


def issue(mag_id: int, number: int, created: str, posts: list[tuple[str, str]], hidden: bool = False) -> int:
    details = {"posts": [{"shortcode": sc, "username": u} for sc, u in posts]}
    return ex("INSERT INTO issues(magazine_id, number, created_at, pdf_file, thumb_file, n_posts, details, hidden_at)"
              " VALUES (?,?,?,?,?,?,?,?)", (mag_id, number, created, f"x{number}.pdf", f"x{number}.png", len(posts),
                                            json.dumps(details), now_iso() if hidden else None))


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.check_config()
        main.init_db()
        cls.me = user("ARCH1")
        other = user("ARCH2")
        family, friends = magazine(cls.me, "Family"), magazine(cls.me, "Friends")
        post("a1", "anna", "Our wedding day! Lovely bouquet", ["life_events", "everyday"])
        post("a2", "bo", "Ski trip in the Alps", ["holiday_updates"])
        post("a3", "anna", "Sunday 100% lazy", ["everyday", "local"])  # "local" is read as news
        post("a4", "cleo", "Garden update", ["hobbies"])
        cls.no1 = issue(family, 1, "2026-10-03T08:00:00+00:00", [("a1", "anna"), ("a3", "anna")])
        cls.no2 = issue(family, 2, "2026-11-07T08:00:00+00:00", [("a2", "bo"), ("a3", "anna")])
        cls.hidden = issue(friends, 1, "2026-11-20T08:00:00+00:00", [("a4", "cleo")], hidden=True)
        cls.foreign = issue(magazine(other, "Not mine"), 1, "2026-12-01T08:00:00+00:00", [("a4", "cleo")])

    def ids(self, text: str = "") -> list[int]:
        return [e["id"] for e in issues.archive_entries(self.me, text)]

    def test_newest_first_without_hidden_or_foreign(self):
        self.assertEqual(self.ids(), [self.no2, self.no1])

    def test_tags_and_creators(self):
        no1 = next(e for e in issues.archive_entries(self.me) if e["id"] == self.no1)
        self.assertEqual(no1["tags"], [{"key": "everyday", "n": 2}, {"key": "life_events", "n": 1}, {"key": "news", "n": 1}])
        self.assertEqual(no1["creators"], ["anna"])
        self.assertEqual(no1["magazine_title"], "Family")
        self.assertIn("thumb_url", no1)

    def test_search_captions_and_creators(self):
        self.assertEqual(self.ids("wedding"), [self.no1])
        self.assertEqual(self.ids("SKI"), [self.no2])
        self.assertEqual(self.ids("@bo"), [self.no2])  # the creator only, not "bouquet"
        self.assertEqual(self.ids("bo"), [self.no2, self.no1])
        self.assertEqual(self.ids("anna"), [self.no2, self.no1])
        self.assertEqual(self.ids("garden"), [])  # only in a hidden and a foreign issue

    def test_search_wildcards_are_literal(self):
        self.assertEqual(self.ids("100%"), [self.no2, self.no1])
        self.assertEqual(self.ids("%"), [self.no2, self.no1])
        self.assertEqual(self.ids("_"), [])


if __name__ == "__main__":
    unittest.main()
