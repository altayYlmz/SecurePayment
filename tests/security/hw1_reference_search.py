import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
from tests.client import call, new_session

import app


class ReferenceSearchTest(unittest.TestCase):
    def test_reference_is_literal_and_results_are_account_scoped(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            app, "DB", Path(directory) / "payments.sqlite3"
        ):
            app.initialize()
            cookie = new_session("customer-a")
            new_session("customer-b")
            reference = "Ali's 50%_discount + gift"
            payments = (
                ("a" * 32, "customer-a", reference, 1250),
                ("b" * 32, "customer-b", reference, 2400),
                ("c" * 32, "customer-a", "Ali's 50XXdiscount + gift", 1500),
            )
            with app.closing(app.connect()) as db, db:
                db.executemany("INSERT INTO payments VALUES (?, ?, ?, ?, 'TRY', 'created')", payments)

            cases = (
                (reference, ["a" * 32]),
                ("SIP-MISSING", []),
                ("Ali's 50%_discount", []),
            )
            for candidate, expected in cases:
                with self.subTest(reference=candidate):
                    path = "/payments?" + urlencode({"reference": candidate})
                    status, _, result = call("GET", path, cookie=cookie)
                    self.assertEqual(status, 200)
                    self.assertEqual([row["id"] for row in result], expected)
