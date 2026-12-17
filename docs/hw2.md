# HW2 — Stored cross-site scripting (XSS)

## 1. Vulnerable feature

SecurePayment (T3) lets a customer attach a free-text **order note** at checkout.
The note is stored with the order and shown again on the receipt, which both the
customer and store staff open from the payment list. The security boundary is the
point where the **staff browser renders text that a customer controls**.

At tag `hw2-vulnerable` the note is written into the receipt as raw HTML:

- Input field: `index.html`, the `#order-note` textarea.
- Storage: `app.py`, `create_order` saves the note unchanged in `order_notes`.
- Vulnerable sink: `app.js`, in `showReceipt`, `note.innerHTML = detail.note;`.

Two further weaknesses at `hw2-vulnerable` remove the defences that would have
contained the bug:

- `app.py`, `CSP` includes `script-src 'self' 'unsafe-inline'`, which permits
  injected inline event handlers to execute.
- `app.py`, `session_cookie` sets neither `HttpOnly` nor `SameSite`, so the
  session cookie is readable from JavaScript and sent on cross-site requests.

## 2. Attacker

The attacker is an authenticated **customer** — the role that controls the note.
Our threat model treats a signed-in customer as untrusted input to the staff
interface: a customer may place orders and read their own receipts, but must not
be able to control the content or behaviour of the shared staff panel. Store staff
hold extra authority — they authorize, settle and refund simulated payments. The
attacker's goal is to run code in a staff session and use that authority, for
example to refund paid orders or to steal the staff session cookie.

## 3. Exploit

Run locally with synthetic accounts only (`hw2-customer`, `hw2-store`).

1. As the customer, create an order whose note is the payload:

   ```html
   <img src=x onerror="document.body.dataset.xss='fired';fetch('/payments').then(r=>r.json()).then(list=>list.forEach(p=>{if(p.status==='paid')fetch('/payments/'+p.id+'/refund',{method:'POST',headers:{'X-Requested-With':'SecurePayment'}});}))">
   ```

2. Staff authorize and settle the order, so it reaches status `paid`.
3. Staff open the receipt. `<img src=x>` fails to load, `onerror` runs in the
   staff session, and it refunds every paid order it can see.

**Expected (safe):** the note shows as literal text; no element is created and no
script runs. **Actual at `hw2-vulnerable`:** the note becomes a live `<img>`
element, the script executes, and the paid order flips to `refunded`. Because the
cookie has no `HttpOnly`, the same payload could instead read `document.cookie`
and exfiltrate the staff session.

Run the exploit test from the repository root:

```powershell
$env:HW2_LIVE = "1"
python -m unittest discover -v -s tests/security -p "hw2_*.py"
```

(Set `CHROME_PATH` to Chrome/Chromium if Edge is the default browser.)

## 4. Impact

A customer achieves script execution inside a **staff** session, so the impact is
the staff role's authority, not the customer's:

- **Integrity / money:** unauthorized `refund` (and `authorize`/`simulate`)
  transitions on the shared payment queue. The test shows a `paid` order becoming
  `refunded` with no staff action.
- **Confidentiality / account takeover:** with no `HttpOnly`, the session cookie
  is readable from JavaScript and can be exfiltrated, enabling full session
  hijack of a staff account.

**Rating: High.** It crosses a privilege boundary (customer → staff) in a payment
system and allows state-changing actions and session theft. It is not Critical
here only because the simulator moves no real money and runs on loopback with
synthetic data.

## 5. Fix

See the diff between `hw2-vulnerable` and `hw2-fixed`. Three defence layers:

1. **Context-aware output encoding (root cause).** `app.js` assigns the note with
   `note.textContent = detail.note;` instead of `innerHTML`. The DOM text API
   treats the value as data, so `<img …>` becomes visible characters and never a
   node. This removes the injection itself; the API, not a blacklist, enforces it.
2. **Content-Security-Policy (containment).** `app.py` sends
   `script-src 'self'` (no `'unsafe-inline'`) with `default-src 'none'` on every
   HTML, static, API and error response. Even if an inline handler were injected,
   the browser refuses to run it.
3. **HttpOnly / SameSite cookies (blast-radius).** `app.py`'s `session_cookie`
   sets `HttpOnly`, `SameSite=Strict` and `Path=/` (plus `Secure` on HTTPS). Script
   cannot read the session cookie, and it is not sent on cross-site requests.
   State-changing requests also require the `X-Requested-With` header and a
   matching `Origin`.

The root-cause fix is layer 1; layers 2 and 3 are defence in depth that keep a
future output-handling mistake from becoming code execution or session theft.

## 6. Verification

Test: `tests/security/hw2_stored_xss.py`. Pattern: the test asserts the **safe**
behaviour, so it **fails on `hw2-vulnerable`** and **passes on `hw2-fixed`**.

- `test_stored_note_is_inert_text_in_staff_browser` loads the application's own
  `showReceipt` with the real authenticated receipt in headless Chrome. It asserts
  the note is one text node with zero child elements, that `data-xss` was never
  set (no execution), and that the payload appears escaped (`&lt;img …`) in the
  DOM. With `HW2_LIVE=1` it also drives a real loopback HTTP session: staff sign
  in, open the receipt, and the order must still be `paid` afterwards, with the
  session cookie `HttpOnly`/`SameSite=Strict` and unreadable from `document.cookie`.
- `test_session_cookie_is_httponly_samesite_and_csp_is_strict` asserts the cookie
  flags and the strict CSP directives on every response.
- `test_note_round_trips_unchanged_and_stays_customer_scoped` confirms encoding is
  applied at output only: storage preserves the original characters and account
  scoping still returns 404 to other customers.

On `hw2-vulnerable` these assertions fail (live `<img>`, refunded order, readable
cookie). On `hw2-fixed` they pass. Because the vulnerable revision deliberately
fails the safety assertions, **CI is red at `hw2-vulnerable` by design and green at
`hw2-fixed`**.

CI: [Security checks workflow](https://github.com/altayYlmz/SecurePayment/actions/workflows/security.yml)
(the green run is the one for the `hw2-fixed` commit).

## 7. Residual risk

The checks cover the order-note receipt path. A new surface — an HTML email, a PDF
export or another view of customer text — would need its own context-aware
encoding and its own test. A script served from the same origin is still trusted
by `script-src 'self'`. The simulator uses HTTP on loopback; a deployment needs
HTTPS, which also activates the cookie `Secure` flag. With more time we would add a
lint/CI guard that rejects `innerHTML`/`insertAdjacentHTML` on user-controlled
values and extend the browser test to each rendered field.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. The HW2 work covers the
order-note checkout flow, the stored-XSS exploit and test, the three-layer fix,
session handling and this write-up. Individual responsibilities for this revision
have not been separately confirmed.
