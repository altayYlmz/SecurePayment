"""Local-only payment simulator. Run with Python 3.10 or newer."""
import argparse
from getpass import getpass
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs
from uuid import uuid4
from wsgiref.simple_server import make_server

import config
import passwords

DB = Path(__file__).with_name("hw3.sqlite3")
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts (
    account_key TEXT NOT NULL, source_key TEXT NOT NULL, attempted_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS attempt_time ON login_attempts(attempted_at);
CREATE INDEX IF NOT EXISTS attempt_account ON login_attempts(account_key, attempted_at);
CREATE INDEX IF NOT EXISTS attempt_source ON login_attempts(source_key, attempted_at);
CREATE TABLE IF NOT EXISTS store_accounts (
    name TEXT PRIMARY KEY REFERENCES accounts(name)
);
CREATE TABLE IF NOT EXISTS payments (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(name),
    reference TEXT NOT NULL, amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
    currency TEXT NOT NULL CHECK(currency = 'TRY'),
    status TEXT NOT NULL CHECK(status IN ('created','authorized','paid','refunded')),
    UNIQUE(owner, reference)
);
CREATE TABLE IF NOT EXISTS orders (
    owner TEXT NOT NULL REFERENCES accounts(name),
    checkout_id TEXT NOT NULL,
    payment_id TEXT NOT NULL UNIQUE REFERENCES payments(id),
    items_json TEXT NOT NULL,
    PRIMARY KEY(owner, checkout_id)
);
CREATE TABLE IF NOT EXISTS order_notes (
    payment_id TEXT PRIMARY KEY REFERENCES payments(id), note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(name),
    expires_at INTEGER NOT NULL
);
"""
SESSION_TTL = 3600
LOGIN_WINDOW = 60
ACCOUNT_LIMIT = 5
SOURCE_LIMIT = 20
USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
COOKIE_NAME = "sp_session"
# No 'unsafe-inline' for scripts: even if markup were injected, the browser
# refuses to run inline event handlers. Second defence layer behind encoding.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
)
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}


def session_cookie(value, env, expired=False):
    cookie = SimpleCookie()
    cookie[COOKIE_NAME] = value
    cookie[COOKIE_NAME]["path"] = "/"
    # HttpOnly hides the session from document.cookie (so XSS cannot steal it);
    # SameSite=Strict keeps it off cross-site requests. Third defence layer.
    cookie[COOKIE_NAME]["httponly"] = True
    cookie[COOKIE_NAME]["samesite"] = "Strict"
    cookie[COOKIE_NAME]["max-age"] = 0 if expired else SESSION_TTL
    if env.get("wsgi.url_scheme") == "https":
        cookie[COOKIE_NAME]["secure"] = True
    return cookie.output(header="").strip()


def cookie_token(env):
    cookie = SimpleCookie()
    try:
        cookie.load(env.get("HTTP_COOKIE", ""))
        return cookie[COOKIE_NAME].value if COOKIE_NAME in cookie else ""
    except CookieError:
        return ""


CATALOG = {
    "notebook": {"name": "Keten kapaklı defter", "description": "A5, çizgisiz, 160 sayfa", "unit_minor": 24990},
    "pencil": {"name": "Mekanik kalem", "description": "0,7 mm, metal gövde", "unit_minor": 15990},
    "case": {"name": "Kanvas kalemlik", "description": "Fermuarlı, doğal kanvas", "unit_minor": 12990},
}
STEPS = {"authorize": ("created", "authorized"), "simulate": ("authorized", "paid"),
         "refund": ("paid", "refunded")}


class ApiError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


def acquirer_authorization():
    """Bearer header for the simulated acquirer settlement API.

    The key is deployment configuration, never a request input. In the local
    sandbox it may be absent, in which case settlement runs offline.
    """
    key = config.ACQUIRER_API_KEY
    return {"Authorization": f"Bearer {key}"} if key else {}


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize():
    with closing(connect()) as db:
        db.executescript(SCHEMA)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def add_user(name, password, role="customer"):
    if not USERNAME.fullmatch(name) or role not in ("customer", "store"):
        raise ValueError("Invalid username or role")
    encoded = passwords.hash_password(password)
    with closing(connect()) as db, db:
        db.execute("INSERT INTO accounts VALUES (?, ?)", (name, encoded))
        if role == "store":
            db.execute("INSERT INTO store_accounts VALUES (?)", (name,))


def reserve_login(db, name, env):
    """Reserve a slot atomically, independently of a later login rollback."""
    db.execute("BEGIN IMMEDIATE")
    now = int(time.time())
    db.execute("DELETE FROM login_attempts WHERE attempted_at<=?", (now - LOGIN_WINDOW,))
    account = digest(name)
    source = digest(env.get("REMOTE_ADDR") or "local")
    retry = 0
    for column, key, limit in (("account_key", account, ACCOUNT_LIMIT),
                               ("source_key", source, SOURCE_LIMIT)):
        row = db.execute(
            f"SELECT COUNT(*) AS total, MIN(attempted_at) AS oldest FROM login_attempts WHERE {column}=?",
            (key,),
        ).fetchone()
        if row["total"] >= limit:
            retry = max(retry, row["oldest"] + LOGIN_WINDOW - now)
    if retry:
        env["retry_after"] = str(retry)
        raise ApiError(429, "Too many login attempts")
    db.execute("INSERT INTO login_attempts VALUES (?,?,?)", (account, source, now))
    db.commit()


def login(db, env, session_id):
    obj = body(env)
    if set(obj) != {"name", "password"}:
        raise ApiError(400, "Expected username and password")
    name, password = obj["name"], obj["password"]
    if (not isinstance(name, str) or not USERNAME.fullmatch(name)
            or not isinstance(password, str) or not 1 <= len(password) <= 128
            or re.search(r"[\ud800-\udfff]", password)):
        raise ApiError(400, "Invalid login format")
    reserve_login(db, name, env)
    row = db.execute("SELECT password_hash FROM accounts WHERE name=?", (name,)).fetchone()
    try:
        valid = passwords.verify(password, row["password_hash"] if row else None)
    except RuntimeError:
        raise ApiError(503, "Sign-in temporarily unavailable") from None
    if not valid:
        raise ApiError(401, "Invalid username or password")
    db.execute("DELETE FROM sessions WHERE digest=? OR expires_at<=?",
               (digest(session_id), int(time.time())))
    fresh = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES (?,?,?)",
               (digest(fresh), name, int(time.time()) + SESSION_TTL))
    env["response_cookie"] = session_cookie(fresh, env)
    return fresh


def body(env):
    try:
        size = int(env.get("CONTENT_LENGTH") or 0)
        if not 0 <= size <= 4096:
            raise ApiError(413, "Request too large")
        if not size:
            return {}
        if env.get("CONTENT_TYPE", "").split(";")[0].strip() != "application/json":
            raise ApiError(415, "Use application/json")
        obj = json.loads(env["wsgi.input"].read(size))
        if isinstance(obj, dict):
            return obj
    except (ValueError, RecursionError):
        pass
    raise ApiError(400, "Expected a JSON object")


def create_order(db, owner, obj):
    if set(obj) not in ({"checkout_id", "quantities"}, {"checkout_id", "quantities", "note"}):
        raise ApiError(400, "Expected checkout_id and quantities")
    note = obj.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise ApiError(400, "Order note must contain at most 1000 characters")
    checkout_id, quantities = obj["checkout_id"], obj["quantities"]
    if not isinstance(checkout_id, str) or not re.fullmatch(r"[0-9a-f]{32}", checkout_id):
        raise ApiError(400, "Invalid checkout ID")
    if not isinstance(quantities, dict) or not quantities or quantities.keys() - CATALOG.keys():
        raise ApiError(400, "Select at least one known product")
    if any(type(qty) is not int or not 1 <= qty <= 20 for qty in quantities.values()):
        raise ApiError(400, "Each quantity must be between 1 and 20")
    existing = db.execute(
        "SELECT payments.*, orders.items_json FROM payments "
        "JOIN orders ON orders.payment_id=payments.id "
        "WHERE orders.owner=? AND orders.checkout_id=?", (owner, checkout_id),
    ).fetchone()
    if existing:
        result = dict(existing)
        result["items"] = json.loads(result.pop("items_json"))
        if {item["sku"]: item["quantity"] for item in result["items"]} != quantities:
            raise ApiError(409, "Checkout already used for a different cart")
        saved = db.execute("SELECT note FROM order_notes WHERE payment_id=?", (result["id"],)).fetchone()
        result["note"] = saved["note"] if saved else ""
        if result["note"] != note:
            raise ApiError(409, "Checkout already used with a different note")
        return 200, result
    items = [
        {"sku": sku, "name": CATALOG[sku]["name"], "quantity": qty,
         "unit_minor": CATALOG[sku]["unit_minor"]}
        for sku, qty in quantities.items()
    ]
    amount = sum(item["unit_minor"] * item["quantity"] for item in items)
    payment_id = uuid4().hex
    reference = "SIP-" + payment_id.upper()
    db.execute("INSERT INTO payments VALUES (?,?,?,?,?,'created')",
               (payment_id, owner, reference, amount, "TRY"))
    db.execute("INSERT INTO orders VALUES (?,?,?,?)",
               (owner, checkout_id, payment_id, json.dumps(items)))
    db.execute("INSERT INTO order_notes VALUES (?,?)", (payment_id, note))
    payment = db.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
    return 201, {**dict(payment), "items": items, "note": note}


def dispatch(db, env):
    method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
    session_id = cookie_token(env)
    if method == "POST":
        if env.get("HTTP_X_REQUESTED_WITH") != "SecurePayment":
            raise ApiError(403, "Same-origin application request required")
        origin = env.get("HTTP_ORIGIN")
        expected_origin = env.get("wsgi.url_scheme", "http") + "://" + env.get("HTTP_HOST", "")
        if origin and origin != expected_origin:
            raise ApiError(403, "Cross-origin request denied")
    signing_in = path == "/session" and method == "POST"
    if signing_in:
        session_id = login(db, env, session_id)
    else:
        # Keep authorization and the operation in one database snapshot.
        db.execute("BEGIN IMMEDIATE" if method == "POST" else "BEGIN")
    # Re-read the role on every request. The cookie only identifies a session.
    account = db.execute(
        "SELECT sessions.owner AS name, store_accounts.name IS NOT NULL AS is_store "
        "FROM sessions LEFT JOIN store_accounts ON store_accounts.name=sessions.owner "
        "WHERE sessions.digest=? AND sessions.expires_at>?",
        (digest(session_id), int(time.time())),
    ).fetchone()
    if account is None:
        raise ApiError(401, "Valid session required")
    owner = account["name"]
    is_store = bool(account["is_store"])
    # Store staff share the checkout queue. Manual payments stay private to their owner.
    visible = "(owner=? OR (? AND EXISTS(SELECT 1 FROM orders WHERE payment_id=payments.id)))"
    scope = (owner, is_store)
    if method == "POST" and path == "/logout":
        db.execute("DELETE FROM sessions WHERE digest=?", (digest(session_id),))
        env["response_cookie"] = session_cookie("", env, expired=True)
        return 200, {"logged_out": True}
    if signing_in or (method == "GET" and path == "/session"):
        return 200, {"name": owner, "role": "store" if is_store else "customer"}
    if method == "GET" and path == "/catalog":
        return 200, [{"sku": sku, **product} for sku, product in CATALOG.items()]
    if method == "POST" and path == "/orders":
        if is_store:
            raise ApiError(403, "Checkout requires a customer account")
        return create_order(db, owner, body(env))
    if method == "GET" and path == "/payments":
        query = parse_qs(env["QUERY_STRING"], keep_blank_values=True)
        if not query:
            rows = db.execute(f"SELECT * FROM payments WHERE {visible} ORDER BY rowid DESC", scope)
        elif set(query) == {"reference"} and len(query["reference"]) == 1:
            rows = db.execute(f"SELECT * FROM payments WHERE {visible} AND reference=?",
                              (*scope, query["reference"][0]))
        else:
            raise ApiError(400, "Expected a single reference filter")
        return 200, [dict(row) for row in rows]
    if method == "POST" and path == "/payments":
        if not is_store:
            raise ApiError(403, "Manual payments require a store account")
        obj = body(env)
        if set(obj) != {"reference", "amount_minor", "currency"}:
            raise ApiError(400, "Expected reference, amount_minor and currency")
        ref, amount = obj["reference"], obj["amount_minor"]
        if not isinstance(ref, str) or not ref.strip() or len(ref) > 80:
            raise ApiError(400, "Reference must contain 1 to 80 characters")
        if type(amount) is not int or not 1 <= amount <= 100000000 or obj["currency"] != "TRY":
            raise ApiError(400, "Expected 1 to 100000000 kurus and currency TRY")
        pid = uuid4().hex
        inserted = db.execute("INSERT INTO payments VALUES (?,?,?,?,?,'created') "
                              "ON CONFLICT(owner,reference) DO NOTHING",
                              (pid, owner, ref, amount, "TRY")).rowcount
        row = db.execute("SELECT * FROM payments WHERE owner=? AND reference=?", (owner, ref)).fetchone()
        if row["amount_minor"] != amount:
            raise ApiError(409, "Reference already used for a different payment")
        return (201 if inserted else 200), dict(row)
    match = re.fullmatch(r"/payments/([0-9a-f]{32})(?:/(authorize|simulate|refund))?", path)
    if not match:
        raise ApiError(404, "Unknown route")
    pid, action = match.groups()
    if method != ("POST" if action else "GET"):
        raise ApiError(405, "Unsupported method")
    if action:
        if not is_store:
            raise ApiError(403, "Payment actions require a store account")
        if body(env):
            raise ApiError(400, "Action accepts no parameters")
        before, after = STEPS[action]
        changed = db.execute(f"UPDATE payments SET status=? WHERE {visible} AND id=? AND status=?",
                             (after, *scope, pid, before)).rowcount
    row = db.execute(f"SELECT * FROM payments WHERE {visible} AND id=?", (*scope, pid)).fetchone()
    if row is None:
        raise ApiError(404, "Payment not found")
    if action and not changed:
        raise ApiError(409, "Action requires status " + before)
    result = dict(row)
    if not action:
        order = db.execute("SELECT items_json FROM orders WHERE owner=? AND payment_id=?",
                           (result["owner"], pid)).fetchone()
        if order:
            result["items"] = json.loads(order["items_json"])
            saved = db.execute("SELECT note FROM order_notes WHERE payment_id=?", (pid,)).fetchone()
            result["note"] = saved["note"] if saved else ""
    return 200, result


def app(env, start_response):
    asset = ASSETS.get(env["PATH_INFO"])
    if env["REQUEST_METHOD"] == "GET" and asset:
        name, mime = asset
        code, content_type = 200, mime + "; charset=utf-8"
        output = Path(__file__).with_name(name).read_bytes()
    else:
        try:
            with closing(connect()) as db, db:
                code, result = dispatch(db, env)
        except ApiError as err:
            code, result = err.code, {"error": err.message}
        content_type = "application/json"
        output = json.dumps(result).encode()
    headers = [
        ("Content-Type", content_type), ("Content-Length", str(len(output))),
        ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ("Content-Security-Policy", CSP),
    ]
    if code == 429:
        headers.append(("Retry-After", env["retry_after"]))
    if "response_cookie" in env:
        headers.append(("Set-Cookie", env["response_cookie"]))
    start_response(f"{code} {HTTPStatus(code).phrase}", headers)
    return [output]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["add-user", "serve"])
    parser.add_argument("name", nargs="?")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--role", choices=["customer", "store"], default="customer")
    args = parser.parse_args()
    initialize()
    if args.command == "add-user":
        if not args.name:
            parser.error("Usage: python app.py add-user NAME")
        try:
            password = getpass("New password (12-128 characters): ")
            if password != getpass("Repeat password: "):
                parser.error("Passwords do not match")
            add_user(args.name, password, args.role)
            print("Created", args.role, args.name)
        except (ValueError, RuntimeError) as exc:
            parser.exit(1, str(exc) + "\n")
        except sqlite3.IntegrityError:
            parser.exit(1, "Account already exists. Choose a new name.\n")
    else:
        settlement = "configured" if acquirer_authorization() else "offline sandbox"
        with make_server("127.0.0.1", args.port, app) as server:
            print(f"SecurePayment sandbox listening at http://127.0.0.1:{server.server_port} "
                  f"(acquirer settlement: {settlement})", flush=True)
            server.serve_forever()
