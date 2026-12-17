"""P01-P24 log in and get the version order of the User Study II counterbalancing table.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import unittest
from types import SimpleNamespace

import _env  # noqa: F401  (sets up the test environment first)

from fastapi import HTTPException  # noqa: E402

from app import main  # noqa: E402

TABLE = {  # sequence: (order, participants), as in the study protocol
    1: ("ABC", [1, 7, 13, 19]),
    2: ("ACB", [2, 8, 14, 20]),
    3: ("BAC", [3, 9, 15, 21]),
    4: ("BCA", [4, 10, 16, 22]),
    5: ("CAB", [5, 11, 17, 23]),
    6: ("CBA", [6, 12, 18, 24]),
}


def login(code: str) -> dict:
    return main.login(main.LoginIn(code=code), SimpleNamespace(client=SimpleNamespace(host=f"test-{code}")))


class StudyCodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.check_config()
        main.init_db()

    def test_all_24_log_in_with_their_order(self):
        seen = set()
        for order, numbers in TABLE.values():
            for n in numbers:
                code = f"P{n:02d}"
                with self.subTest(code=code):
                    s = login(code)["study"]
                    self.assertEqual("".join(s["order"]), order)
                    self.assertEqual((s["step"], s["version"]), (0, order[0]))
                    seen.add(code)
        self.assertEqual(seen, {f"P{n:02d}" for n in range(1, 25)})

    def test_lowercase_and_spaces(self):
        self.assertEqual("".join(login(" p08 ")["study"]["order"]), "ACB")

    def test_other_codes_are_refused(self):
        for code in ("P25", "P00", "X01"):
            with self.subTest(code=code), self.assertRaises(HTTPException) as e:
                login(code)
            self.assertEqual(e.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
