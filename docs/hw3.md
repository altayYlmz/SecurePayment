# HW3 — Broken access control and authentication

## 1. Vulnerable feature

SecurePayment (T3) lets customers order stationery and track simulated payments,
while store staff share a checkout queue and authorize, settle and refund
payments. The protected resources are the payment list, individual receipts,
order notes and payment state transitions, plus the sign-in endpoint. The server
is the only place these rules can be enforced; the browser is untrusted.

At tag `hw3-vulnerable` the enforcement in `app.py` (`dispatch`) and the password
helper `passwords.py` are deliberately broken in four places:

- **IDOR / no object-level authorization** — `app.py`, `dispatch`:
  `visible = "1=1"` with `scope = ()`, so every read and update matches all rows
  regardless of owner.
- **Missing role check / no function-level authorization** — `app.py`, the
  `if action:` branch no longer checks `is_store` before authorize/settle/refund.
- **Weak password storage** — `passwords.py`, `hash_password` returns an
  unsalted `sha256(password)` digest.
- **No rate limiting** — `app.py`, `login` no longer calls `reserve_login`, so
  the per-account and per-source windows are never enforced.

## 2. Attacker

Per our registered threat model, the attacker is a signed-in **customer** who
wants another customer's payment information or staff-only powers, and — for the
auth weaknesses — an unauthenticated visitor who can read a leaked accounts table
or spray passwords at the login endpoint. A customer may read only their own
references, amounts, statuses and notes, and may never authorize, settle or
refund. The service must also store passwords so a database leak is not a
password leak, and must throttle sign-in attempts.

## 3. Exploit

Run locally with synthetic accounts only. The automated test
`tests/security/hw3_access_control.py` reproduces every case; the flows below map
to its assertions.

| # | Attack | Payload / steps | Expected (safe) | Actual at `hw3-vulnerable` |
| --- | --- | --- | --- | --- |
| 1 | **IDOR** | As customer `bob`, `GET /payments/<alice_payment_id>` and `GET /payments?reference=<alice_ref>` | 404 and empty list | 200 with Alice's full record; her payment also appears in Bob's list |
| 2 | **Missing role check** | As customer `alice`, `POST /payments/<id>/authorize` (also `simulate`, `refund`) | 403, status unchanged | 200, the payment transitions — a customer moved a payment staff should control |
| 3 | **Weak password storage** | Create two accounts with the same password, read `accounts.password_hash` | Different per-account salted Argon2id hashes | Identical, unsalted `sha256` digests (reversible by rainbow table) |
| 4 | **No rate limiting** | Submit more than `ACCOUNT_LIMIT` (5) / `SOURCE_LIMIT` (20) sign-ins in the 60 s window | 429 with `Retry-After`, hashing skipped | Every attempt is processed; no 429, unlimited password guessing |

Run the exploit test from the repository root:

```powershell
python -m unittest discover -v -s tests/security -p "hw3_*.py"
```

## 4. Impact

- **Confidentiality (IDOR):** any customer reads any other customer's receipts,
  including order contents and delivery notes, across account boundaries.
- **Integrity / money (missing role check):** a customer can authorize, settle
  or refund payments — fabricating "paid" orders or forcing refunds on the shared
  queue without any staff action.
- **Account takeover (weak storage + no rate limiting):** a leaked accounts table
  is trivially reversed, and the login endpoint allows unlimited guessing, so
  credentials and sessions are exposed.

**Rating: High.** Two independent paths cross the customer→staff privilege
boundary in a payment system and allow state-changing actions, and the auth
weaknesses expose credentials. It is not Critical only because the simulator
moves no real money and runs on loopback with synthetic data.

## 5. Fix

See the diff between `hw3-vulnerable` and `hw3-fixed`. The fix restores the three
required defences; they are enforced server-side on every request.

### Server-side authorization on every request

The server derives identity and role from the session on each request and never
trusts the client. Ownership is expressed once and reused for every read and
update:

```python
visible = "(owner=? OR (? AND EXISTS(SELECT 1 FROM orders WHERE payment_id=payments.id)))"
scope = (owner, is_store)
```

Lists, exact-reference searches, detail reads and status updates all apply this
condition, so an out-of-scope receipt returns 404 and an out-of-scope list omits
the row (fixes IDOR). The `if action:` branch again requires `is_store` before
any authorize/settle/refund and returns 403 otherwise (fixes the missing role
check). Authorization and the database operation share one transaction, and the
role is re-read every request so revoking staff membership takes effect on the
next call. A missing session returns 401.

| Operation | Customer | Store staff |
| --- | --- | --- |
| View account and catalog, sign out | Own session | Own session |
| Place an order | Own account | Denied |
| List, search and open receipts | Own records | Checkout queue and own manual payments |
| Create a manual payment | Denied | Own account |
| Authorize, settle or refund | Denied | Visible payments in the required prior state |

### Argon2id for passwords

`passwords.py` generates a random 16-byte salt per account and derives the hash
with the built-in Node.js Argon2id (`derive.mjs`: 19 MiB, two passes, one lane,
32-byte tag). The database stores a versioned `$argon2id$...` string with the
parameters and salt; verification is constant-time. Two accounts with the same
password get different hashes, and unknown accounts incur the same work and the
same generic 401 as a wrong password.

### Rate limiting

`login` calls `reserve_login`, which enforces two rolling 60-second limits in
SQLite: five attempts per account and twenty per source address. A slot is
reserved in its own transaction *before* hashing, so a failed login cannot roll
the count back, and when either limit is full the server returns 429 with
`Retry-After` and skips password verification.

Session hygiene carries over from HW2: login rotates the session id, only its
digest is stored, cookies are `HttpOnly; SameSite=Strict` (`Secure` on HTTPS),
logout revokes the session, and writes require the `X-Requested-With` header and
a matching `Origin`.

## 6. Verification

Tests: `tests/security/hw3_access_control.py` (server checks against the WSGI app
with isolated databases) and `tests/security/hw3_signin.py` (the real sign-in
JavaScript in an offline page). Pattern: both assert the **safe** behaviour, so
they **fail on `hw3-vulnerable`** and **pass on `hw3-fixed`**.

| Check | Observed at `hw3-fixed` | Observed at `hw3-vulnerable` |
| --- | --- | --- |
| Session required | 401 without a session | 401 (authentication intact) |
| Customer scope (IDOR) | Other customer: empty list, 404 receipt | 200 receipt, row leaks into list |
| Role boundary | Customer actions 403; revocation applies next request | Customer action 200, payment changes |
| Manual-payment scope | Second staff: 404, cannot act | 200, reads/acts on another's payment |
| Password storage | Distinct `$argon2id$...` salted hashes | Identical unsalted `sha256` digests |
| Login limits | 429 with `Retry-After`, hashing skipped | No 429, every attempt processed |

Locally (Python 3.12.10, Node.js, Chrome): at `hw3-fixed`, **3 application tests
and all security tests pass**; at `hw3-vulnerable`, the four attacks above make
the corresponding assertions fail. Because the vulnerable revision deliberately
fails the safety assertions, **CI is red at `hw3-vulnerable` by design and green
at `hw3-fixed`**.

CI: [Security checks workflow](https://github.com/altayYlmz/SecurePayment/actions/workflows/security.yml)
(the green run is the one for the `hw3-fixed` commit).

## 7. Residual risk

The simulator assumes one store with a shared checkout queue; multiple stores
would need per-store membership and filtering. Users behind one address share the
source limit. The Argon2id parameters and the SQLite store are tuned for local
coursework; a deployment needs HTTPS (which also enables the cookie `Secure`
flag) and a capacity review of the hashing cost. With more time we would add
brute-force lockout telemetry and property tests over the authorization matrix.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. The HW3 work covers the
broken-access-control and authentication exploit, the four-part fix (server-side
authorization, Argon2id, rate limiting and session hygiene), the automated tests
and this write-up. Individual responsibilities for this revision have not been
separately confirmed.
