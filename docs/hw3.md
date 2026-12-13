# HW3 — Broken access control and authentication

## 1. Vulnerable feature

SecurePayment (T3) lets customers order stationery and track simulated payments. Store staff share the checkout queue. The protected resources are the payment list, receipts, order notes and payment state transitions. The login form is in [index.html](../index.html) and [app.js](../app.js). The server enforces permissions in [app.py](../app.py), primarily in `dispatch`.

This report describes the fixed implementation built on `hw2-fixed`. There is no vulnerable HW3 revision.

## 2. Attacker

The registered scenario concerns a signed-in customer who wants another customer's payment information. The customer is allowed to read their own references, amounts, statuses and notes. The store's authority to authorize, settle or refund payments is a separate permission.

## 3. Exploit

No exploit was implemented or run. The tests below check the required permissions and authentication controls using temporary accounts and synthetic orders. They provide no before-and-after exploit comparison.

## 4. Impact

**Potential severity is High.** Disclosure of another customer's receipt would expose the order contents and delivery note. An unauthorized status change could make staff treat an unpaid order as paid or incorrectly record a refund. The simulator moves no real money. No data disclosure or unauthorized payment change was observed in the checks.

## 5. Fix

### Server-side permissions

HW3 retains the ownership filters and store checks from HW2. It replaces access keys with password login and a server-side session. Only the three static assets and sign-in are public. For every protected request, the server resolves the session digest, expiry, account and current role from SQLite. Authorization and the related database operation share a transaction. A role change applies on the next request, even with an existing cookie.

| Operation | Customer | Store staff |
| --- | --- | --- |
| View account and catalog, sign out | Own session | Own session |
| Place an order | Own account | Denied |
| List, search and open receipts | Own records | Checkout queue and own manual payments |
| Create a manual payment | Denied | Own account |
| Authorize, settle or refund | Denied | Visible payments in the required prior state |

The server derives ownership from the session. Lists, exact-reference searches, detail reads and payment updates use the same visibility condition. The update also requires the current status to match the requested transition. A missing session returns 401. Role denials return 403. An out-of-scope receipt returns 404. A list omits out-of-scope records.

### Passwords and sessions

The local account command reads a password twice without echoing it. [passwords.py](../passwords.py) generates a random 16-byte salt per account. [derive.mjs](../derive.mjs) uses the built-in Node.js Argon2id implementation with 19 MiB of memory, two passes, one lane and a 32-byte result. The helper receives input over stdin. The database stores a versioned hash with parameters and salt. Verification uses a constant-time comparison. Unknown accounts incur the same hashing work and receive the same 401 message as incorrect passwords.

A successful login replaces the previous session identifier. Only the digest of the random session identifier is stored. Cookies use HttpOnly and SameSite=Strict, with Secure added for HTTPS. Sign-out revokes the session. The server also checks the application header and rejects mismatched origins on writes.

### Sign-in limits

`reserve_login` enforces two rolling 60-second limits in SQLite. Each account has five slots and each source address has twenty. Both successful and unsuccessful well-formed attempts count. The source comes from the WSGI connection. A transaction reserves a slot before hashing so a failed login cannot roll back the count. When either limit is full the server returns 429 with Retry-After in seconds. The UI displays the wait time.

## 6. Verification

Run from the repository root with Python 3.10+, Node.js 24.7+ and Edge, Chrome or Chromium.

~~~powershell
python -m unittest discover -v
python -m unittest discover -v -s tests/security -p 'hw*.py'
~~~

Local results on Python 3.12.10, Node.js 24.11.1 and Edge were **3 application tests and 12 security tests passed**, including seven HW3 tests.

| Check | Observed result |
| --- | --- |
| Session requirement | Protected reads and writes returned 401 without a session. |
| Customer ownership | The other customer saw empty lists and a 404 for the receipt. |
| Role and record boundaries | Customer actions returned 403. Revoking staff membership took effect on the next request. A second staff account could neither read nor change a private manual payment. |
| Password storage | Two accounts with the same password had different salts. Both hashes verified. Invalid credentials issued no cookie. |
| Login limits | Seeded windows returned 429 before password verification. The account test observed one second remaining and a successful sign-in at expiry. The source limit applied independently. |
| Browser | Edge rendered the store screen, signed out, cleared the password and displayed a simulated 37-second wait. |

[Server checks](../tests/security/hw3_access_control.py) call the WSGI application with isolated databases. [Form checks](../tests/security/hw3_signin.py) exercise the actual JavaScript in an offline page with simulated HTTP responses. [GitHub Actions](../.github/workflows/security.yml) also enables a live HTTP browser check. Local loopback access for that additional check was denied (EACCES). A remote CI result has not been verified.

## 7. Residual risk

The simulator assumes one store with a shared checkout queue. Multiple stores would need separate membership and store-specific filtering. Users sharing one address also share the source limit. The database and hashing helper are intended for local coursework. A deployment would need HTTPS and a capacity review.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. This revision includes the sign-in flow, server-side permission checks, automated tests and documentation. Individual contributions have not been confirmed.
