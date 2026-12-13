# HW2 — Stored cross-site scripting (XSS)

## 1. Vulnerable feature

SecurePayment (T3) lets a customer add an order note at checkout. The customer and store staff can read it later by selecting the order reference. The important boundary is where the store browser displays text supplied by a customer.

This report covers the fixed implementation only. The field is in `index.html` (line 18). The server stores the note in `app.py` (line 176) and includes it in the receipt (line 290). The browser renders it in `showReceipt` in `app.js` (lines 88–113).

## 2. Attacker

The customer controls the note. Store staff have additional permissions to authorize, settle and refund simulated payments. The security requirement is that a customer can communicate delivery instructions without controlling the content or behavior of the staff interface.

## 3. Exploit

No exploit was created or run for this revision. There is no `hw2-vulnerable` tag. The regression test uses ordinary formatting characters, quotation marks, Turkish letters and a line break. It checks how the browser interprets the saved note.

## 4. Impact

**Potential severity in the simulator is High.** A loss of control over the staff interface could compromise the integrity of the shared payment queue. No unauthorized action or financial loss was observed. All accounts, orders and amounts in the tests are synthetic.

## 5. Fix

- The receipt assigns the stored string to `note.textContent` in `app.js` (line 109). This creates text directly. The API can preserve the original characters without applying HTML encoding twice.
- `app.py` (lines 47–50 and 311) sends a Content-Security-Policy header on the HTML, static files, API responses and handled errors. Scripts, styles and connections are restricted to the same origin. Inline scripts have no allowance. The page loads `app.js` and `style.css` as separate files.
- The browser exchanges an access key for a random session identifier. The server stores its digest and sets a one-hour cookie with `HttpOnly`, `SameSite=Strict` and `Path=/`. HTTPS adds `Secure`. Login rotates the session and logout revokes it. Cookie-authenticated writes require the application header and reject a mismatched Origin.

## 6. Verification

Run from the repository root with Python 3.10+ and Edge, Chrome or Chromium installed.

```powershell
python -m unittest discover -v
python -m unittest discover -v -s tests/security -p 'hw2_*.py'
```

The test creates a customer order in a temporary SQLite database and processes it as a simulated store payment. It reads the receipt through an authenticated store request. A temporary offline page loads the application's own rendering function and passes it the returned receipt. The test checks the DOM inside the open dialog.

The note below should appear exactly as entered, including both tags.

```text
Hediye: <b>Ali & Ayşe</b> "özel"
İkinci satır
```

| Local check | Observed result |
| --- | --- |
| Stored text compared with the text in Edge | Exact match, including the line break |
| Children of the receipt note | One text node and zero HTML elements |
| Payment status read before and after rendering | `paid` both times |
| Receipt requested by another customer | HTTP 404 |
| Header and session checks | CSP, cookie attributes, rotation, expiry and logout passed |
| Test totals | Three application tests and four HW2 tests passed |

The DOM assertion is the key evidence. If the browser formatted the name in bold, a child element would exist and the test would fail. The unchanged payment status is a consistency check. This test does not establish the result of an attempted attack.

[Security checks](../.github/workflows/security.yml) sets `HW2_LIVE=1` to add a real HTTP session check using Node.js and Chrome. It signs in as staff, inspects the browser cookie, opens the receipt, reads the payment status and signs out. The local environment blocked loopback connections. No successful remote run has been verified.

## 7. Residual risk

These checks cover the order receipt. A future HTML email, a PDF export or a new user interface would need its own output handling and tests. A script served by the same origin would still be trusted by the current policy. The simulator uses HTTP on loopback. Deployment would require HTTPS and review of session handling.

## 8. Contribution

The registered pair is Mehmet Altay Yılmaz and Serhat Er. The HW2 work includes the order-note flow, session handling, browser checks and documentation. Individual responsibilities for this revision have not been confirmed.
