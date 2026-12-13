"""HW3 fixed-only assertions. All accounts and records are temporary."""
from contextlib import closing
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

import app
import passwords
from tests.client import call, new_session


class AccessControlTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        database = patch.object(app, "DB", Path(tmp.name) / "hw3.sqlite3")
        database.start()
        self.addCleanup(database.stop)
        app.initialize()

    def test_private_endpoints_require_session(self):
        receipt = "/payments/" + "a" * 32
        for path in ("/session", "/catalog", "/payments", "/payments?reference=test", receipt):
            with self.subTest(path=path):
                self.assertEqual(call("GET", path)[0], 401)
        for path in ("/orders", "/payments", "/logout", *(receipt + "/" + a for a in app.STEPS)):
            with self.subTest(path=path):
                self.assertEqual(call("POST", path)[0], 401)

    def test_customer_scope_and_store_role_revocation(self):
        alice, bob = new_session("alice"), new_session("bob")
        staff = new_session("clerk", "store")
        order = {"checkout_id": "1" * 32, "quantities": {"case": 1}}
        code, _, payment = call("POST", "/orders", cookie=alice, data=order)
        self.assertEqual(code, 201)
        path = "/payments/" + payment["id"]
        for cookie in (alice, staff):
            self.assertEqual(call("GET", path, cookie=cookie)[2], payment)
        self.assertEqual(call("GET", "/payments", cookie=bob)[2], [])
        self.assertEqual(call("GET", "/payments?reference=" + payment["reference"], cookie=bob)[2], [])
        self.assertEqual(call("GET", path, cookie=bob)[0], 404)
        for action in app.STEPS:
            self.assertEqual(call("POST", path + "/" + action, cookie=alice)[0], 403)
        self.assertEqual(call("GET", path, cookie=alice)[2]["status"], "created")
        with closing(app.connect()) as db, db:
            db.execute("DELETE FROM store_accounts WHERE name=?", ("clerk",))
        self.assertEqual(call("GET", "/session", cookie=staff)[2]["role"], "customer")
        self.assertEqual(call("GET", path, cookie=staff)[0], 404)
        self.assertEqual(call("POST", path + "/authorize", cookie=staff)[0], 403)
        self.assertEqual(call("GET", path, cookie=alice)[2]["status"], "created")

    def test_manual_payment_scope_even_between_staff(self):
        first, second = new_session("first", "store"), new_session("second", "store")
        data = {"reference": "desk-1", "amount_minor": 800, "currency": "TRY"}
        code, _, payment = call("POST", "/payments", cookie=first, data=data)
        self.assertEqual(code, 201)
        path = "/payments/" + payment["id"]
        self.assertEqual(call("GET", "/payments", cookie=second)[2], [])
        self.assertEqual(call("GET", path, cookie=second)[0], 404)
        self.assertEqual(call("POST", path + "/authorize", cookie=second)[0], 404)
        self.assertEqual(call("GET", path, cookie=first)[2], payment)

    def test_salted_argon2id_and_generic_login_errors(self):
        password = secrets.token_urlsafe(24) + " \u015f"
        app.add_user("one", password)
        app.add_user("two", password)
        with closing(app.connect()) as db:
            hashes = [r[0] for r in db.execute("SELECT password_hash FROM accounts")]
        self.assertNotEqual(hashes[0].split("$")[4], hashes[1].split("$")[4])
        for encoded in hashes:
            self.assertTrue(encoded.startswith("$argon2id$v=19$m=19456,t=2,p=1$"))
            self.assertNotIn(password, encoded)
            self.assertTrue(passwords.verify(password, encoded))
        self.assertRaises(ValueError, app.add_user, "short", "short")
        responses = []
        for name in ("one", "unknown"):
            code, headers, result = call("POST", "/session", data={"name": name, "password": "mismatch"})
            self.assertEqual(code, 401)
            self.assertNotIn("Set-Cookie", headers)
            responses.append(result)
        self.assertEqual(*responses)
        data = {"name": "one", "password": password}
        self.assertEqual(call("POST", "/session", data=dict(data, role="store"))[0], 400)
        self.assertEqual(call("POST", "/session", data=data)[2], {"name": "one", "role": "customer"})

    def test_account_limit_and_expiration(self):
        data = {"name": "demo", "password": secrets.token_urlsafe(24)}
        app.add_user(**data)
        # Seed the window directly so the check needs only one sign-in at each boundary.
        with patch.object(app.time, "time", return_value=1000):
            with closing(app.connect()) as db:
                for _ in range(app.ACCOUNT_LIMIT - 1):
                    app.reserve_login(db, "demo", {"REMOTE_ADDR": "192.0.2.1"})
            self.assertEqual(call("POST", "/session", data={"name": "demo", "password": "mismatch"})[0], 401)
        with patch.object(app.time, "time", return_value=1059), patch.object(passwords, "verify") as verify:
            code, headers, _ = call("POST", "/session", data=data)
            self.assertEqual(code, 429)
            self.assertEqual(headers["Retry-After"], "1")
            self.assertNotIn("Set-Cookie", headers)
            verify.assert_not_called()
        with patch.object(app.time, "time", return_value=1060):
            self.assertEqual(call("POST", "/session", data=data)[0], 200)

    def test_source_limit_is_independent_of_username(self):
        data = {"name": "sample", "password": secrets.token_urlsafe(24)}
        app.add_user(**data)
        with patch.object(app.time, "time", return_value=2000):
            with closing(app.connect()) as db, db:
                db.executemany("INSERT INTO login_attempts VALUES (?, ?, ?)",
                               [(app.digest(str(i)), app.digest("127.0.0.1"), 2000)
                                for i in range(app.SOURCE_LIMIT)])
            code, headers, _ = call("POST", "/session", data=data)
            self.assertEqual(code, 429)
            self.assertEqual(headers["Retry-After"], "60")
            self.assertEqual(call("POST", "/session", data=data, extra={"REMOTE_ADDR": "192.0.2.2"})[0], 200)
