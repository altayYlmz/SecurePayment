# HW3 — Broken access control and authentication

## 1. Vulnerable feature

SecurePayment (T3) lets customers order stationery and track simulated payments. Store staff share the checkout queue. The protected resources are the payment list, receipts, order notes and payment state transitions. The login form is in [index.html](../index.html) and [app.js](../app.js). The server enforces permissions in [app.py](../app.py), primarily in `dispatch`.

**Revision status.** The fixed implementation builds on `hw2-fixed`. The planned `hw3-vulnerable` revision has no commit or test results yet. Section 3 describes the expected behavior for that revision. Section 6 records the results observed on `hw3-fixed`.

The comparison covers three questions. Whose receipt may a customer read? Which roles may change a payment's status? When must the service pause sign-in attempts? HW2 already checks ownership and roles, so it cannot establish the first two failures.

## 2. Attacker

The registered scenario concerns a signed-in customer who wants another customer's payment information. A customer may read their own references, amounts, statuses and notes. Even on their own order, the customer has no authority to authorize, settle or refund a payment. The authentication scenario concerns a visitor who has yet to sign in. The service must limit how often it processes login attempts.

## 3. Exploit

**Planned comparison.** No exploit has been implemented or run. The middle column describes hypothetical outcomes for a local simulation with two synthetic customers, one staff account and a test payment. Only the right column contains observations.

| Scenario | Expected behavior on the planned vulnerable revision | Observed behavior on the fixed revision |
| --- | --- | --- |
| Broken object-level authorization (IDOR) | A customer could read a receipt belonging to the other customer, including its order note. | The owner and store staff could read the receipt. The other customer received HTTP 404 and saw no matching payment in the list or search results. |
| Missing role check | A customer could change the status of their own payment even though that action is reserved for staff. | The server returned HTTP 403 for each staff-only action. The payment remained in the `created` state. |
| Missing sign-in rate limit | The service would continue checking credentials after the account or source had used its sign-in allowance. | A full window returned HTTP 429 with `Retry-After`. The account check confirmed that password verification was skipped. Sign-in succeeded when the window expired. |

The first two scenarios isolate different permissions. Receipt access depends on who owns the record. Changing payment status also requires a staff role. For sign-in, the relevant evidence is whether the service pauses verification when the limit is reached, even if the submitted credentials are valid.

## 4. Impact

**Potential severity is High.** Disclosure of another customer's receipt would expose the order contents and delivery note. An unauthorized status change could make staff treat an unpaid order as paid or incorrectly record a refund. Unlimited sign-in attempts could increase the risk of account compromise and consume server resources. The simulator moves no real money. The fixed-version checks showed no unauthorized disclosure or payment change.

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
$env:HW2_LIVE = "1"
python -m unittest discover -v -s tests/security -p 'hw*.py'
~~~

### Fixed revision

At `hw3-fixed`, **3 application tests and 12 security tests passed** locally on Python 3.12.10, Node.js 24.11.1 and Edge. Seven of those tests cover HW3.

| Check | Observed result |
| --- | --- |
| Session requirement | Protected reads and writes returned 401 without a session. |
| Customer ownership | The other customer saw empty lists and a 404 for the receipt. |
| Role and record boundaries | Customer actions returned 403. Revoking staff membership took effect on the next request. A second staff account could neither read nor change a private manual payment. |
| Password storage | Two accounts with the same password had different salts. Both hashes verified. Invalid credentials issued no cookie. |
| Login limits | Seeded windows returned 429 before password verification. The account test observed one second remaining and a successful sign-in at expiry. The source limit applied independently. |
| Offline form | Edge rendered the store screen, signed out, cleared the password and displayed a simulated 37-second wait. |
| Live session | Edge signed in over HTTP and received an HttpOnly, SameSite=Strict cookie. The receipt showed the original note as text and the status stayed paid. After logout, the session check returned 401. |

[Server checks](../tests/security/hw3_access_control.py) call the WSGI application with isolated databases. [Form checks](../tests/security/hw3_signin.py) exercise the actual JavaScript in an offline page with simulated HTTP responses. The [live browser check](../tests/security/hw2_browser.mjs) uses a temporary loopback server. The [GitHub Actions workflow](../.github/workflows/security.yml) enables the same live check. Remote runs are listed in [Security checks](https://github.com/altayYlmz/SecurePayment/actions/workflows/security.yml).

### Evidence pending for the vulnerable revision

The comparison remains incomplete. The missing evidence consists of the vulnerable commit ID and source locations, the actual results for each scenario in Section 3, and the corresponding test output for both revisions. The local results above establish only how the fixed revision behaved.

## 7. Residual risk

The simulator assumes one store with a shared checkout queue. Multiple stores would need separate membership and store-specific filtering. Users sharing one address also share the source limit. The database and hashing helper are intended for local coursework. A deployment would need HTTPS and a capacity review.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. This revision includes the sign-in flow, server-side permission checks, automated tests and documentation. Individual contributions have not been confirmed.
