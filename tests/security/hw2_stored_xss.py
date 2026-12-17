"""HW2 stored-XSS exploit and regression checks.

The attack: a customer stores an order note that contains an active HTML
payload. When store staff open the receipt, the note is rendered in the staff
browser. On the vulnerable revision the payload runs; on the fixed revision the
note is inert text.

Every test asserts the SAFE behaviour, so the suite fails on `hw2-vulnerable`
(the attack works) and passes on `hw2-fixed` (the attack is blocked). All data
is synthetic and every request stays on loopback.
"""
from contextlib import closing
from html import escape
from http.cookies import SimpleCookie
import secrets
import json
import os
from pathlib import Path
from socketserver import ThreadingMixIn
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from wsgiref.simple_server import make_server, WSGIRequestHandler, WSGIServer

import app
from tests.browser import browser_path, render_page
from tests.client import call, new_session

# Active stored-XSS payload supplied by the customer as an order note.
# <img src=x> always fails to load, so onerror runs the injected script:
#   1. it marks the document so the test can detect execution, and
#   2. it abuses the viewing staff session to refund every paid order,
#      which is an action a customer is never allowed to perform.
PAYLOAD = (
    "<img src=x onerror=\""
    "document.body.dataset.xss='fired';"
    "fetch('/payments').then(r=>r.json()).then(list=>list.forEach(p=>{"
    "if(p.status==='paid')fetch('/payments/'+p.id+'/refund',"
    "{method:'POST',headers:{'X-Requested-With':'SecurePayment'}});}))\">"
)


class BrowserTestServer(ThreadingMixIn, WSGIServer):
    # Chromium can open an idle connection before sending the page request.
    daemon_threads = True


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class StoredXssTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patched = patch.object(app, 'DB', Path(self.tmp.name) / 'test.sqlite3')
        patched.start()
        self.addCleanup(patched.stop)
        app.initialize()
        self.customer = new_session('hw2-customer')
        self.credentials = {'name': 'hw2-store', 'password': secrets.token_urlsafe(24)}
        app.add_user('hw2-store', self.credentials['password'], 'store')
        self.store = self.login().split(';', 1)[0]

    def login(self, **kwargs):
        code, headers, _ = call('POST', '/session', data=self.credentials, **kwargs)
        self.assertEqual(code, 200)
        return headers['Set-Cookie']

    def place_paid_order(self):
        """Customer stores the payload as a note; staff drives it to 'paid'."""
        code, _, payment = call('POST', '/orders', cookie=self.customer,
                                data={'checkout_id': 'a' * 32,
                                      'quantities': {'notebook': 1}, 'note': PAYLOAD})
        self.assertEqual(code, 201)
        for action in ('authorize', 'simulate'):
            self.assertEqual(
                call('POST', f"/payments/{payment['id']}/{action}", cookie=self.store)[0], 200)
        return payment

    def test_stored_note_is_inert_text_in_staff_browser(self):
        """Render the authenticated receipt in a real headless browser."""
        payment = self.place_paid_order()
        path = '/payments/' + payment['id']
        cookie = self.login().split(';', 1)[0]
        code, _, receipt = call('GET', path, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(receipt['status'], 'paid')
        # The server stores and returns the note verbatim; encoding happens at output.
        self.assertEqual(receipt['note'], PAYLOAD)

        # Build a disposable offline page that loads the application's own
        # rendering code and feeds it the real receipt through an escaped
        # data attribute, kept separate from executable JavaScript.
        root = Path(self.tmp.name)
        _, headers, page = call('GET', '/')
        policy = headers['Content-Security-Policy'].replace("frame-ancestors 'none'; ", "")
        meta = f'<meta http-equiv="Content-Security-Policy" content="{escape(policy)}">'
        page = '\n'.join(page.decode().splitlines()).replace('<title>', meta + '<title>')
        for name in ('app.js', 'style.css'):
            (root / name).write_bytes(call('GET', '/' + name)[2])
            page = page.replace('"/' + name + '"', '"' + name + '"')
        fixture = escape(json.dumps(receipt))
        page = page.replace('</html>', f'<div id="fixture" hidden data-order="{fixture}"></div>'
                            '<script src="check.js" defer></script></html>')
        (root / 'index.html').write_text(page, encoding='utf8')
        (root / 'check.js').write_text("""
            const order = JSON.parse(document.getElementById('fixture').dataset.order);
            showReceipt(order);
            const note = document.getElementById('receipt-note');
            const executed = document.body.dataset.xss === 'fired';
            const inert = note.childElementCount === 0 &&
                          note.childNodes.length === 1 &&
                          note.firstChild.nodeType === Node.TEXT_NODE &&
                          note.textContent === order.note;
            document.body.dataset.receiptCheck =
                (inert && !executed) ? 'inert-text'
                : 'xss:' + note.childElementCount + ':' + executed;
        """, encoding='utf8')
        browser = browser_path()
        dom = render_page(root, browser)
        # Safe behaviour: one text node, zero injected elements, no execution.
        self.assertIn(b'data-receipt-check="inert-text"', dom, dom[-1500:])
        # The payload survives as escaped text rather than a live <img> element.
        self.assertIn(b'&lt;img src=x onerror=', dom)
        self.assertNotIn(b'<img src="x"', dom)
        print(f'{Path(browser).name}: order note rendered as inert text, no script executed')
        if os.environ.get('HW2_LIVE') == '1':
            self.check_http_session(payment, browser)
        # The unauthorised refund never happened: the order is still paid.
        self.assertEqual(call('GET', path, cookie=cookie)[2]['status'], 'paid')

    def check_http_session(self, payment, browser):
        """End-to-end: a signed-in staff browser opens the receipt over HTTP."""
        server = make_server('127.0.0.1', 0, app.app, server_class=BrowserTestServer,
                             handler_class=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = dict(os.environ, HW2_BASE=f'http://127.0.0.1:{server.server_port}',
                       CHROME_PATH=browser, HW2_STORE=self.credentials["password"],
                       HW2_PAYMENT=payment['id'], HW2_NOTE=PAYLOAD)
            result = subprocess.run(['node', str(Path(__file__).with_name('hw2_browser.mjs'))],
                                    env=env, text=True, capture_output=True, timeout=90)
            print(result.stdout, end='')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        with closing(app.connect()) as db:
            status = db.execute('SELECT status FROM payments WHERE id=?',
                                (payment['id'],)).fetchone()['status']
        self.assertEqual(status, 'paid')

    def test_session_cookie_is_httponly_samesite_and_csp_is_strict(self):
        """Second and third defence layers: cookie flags and the CSP header."""
        cookie = self.login()
        session = SimpleCookie(cookie)[app.COOKIE_NAME]
        self.assertTrue(session['httponly'])
        self.assertEqual(session['samesite'], 'Strict')
        self.assertEqual(session['path'], '/')
        https_cookie = self.login(extra={'wsgi.url_scheme': 'https'})
        self.assertTrue(SimpleCookie(https_cookie)[app.COOKIE_NAME]['secure'])
        for path in ('/', '/app.js', '/style.css', '/session', '/not-found'):
            with self.subTest(path=path):
                _, headers, _ = call('GET', path, cookie=cookie)
                rules = {part.split()[0]: part.split()[1:]
                         for part in headers['Content-Security-Policy'].split(';') if part.strip()}
                # No inline-script allowance: an injected onerror/onload cannot run.
                self.assertEqual(rules['script-src'], ["'self'"])
                self.assertEqual(rules['default-src'], ["'none'"])
                self.assertEqual(rules['object-src'], ["'none'"])
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')

    def test_note_round_trips_unchanged_and_stays_customer_scoped(self):
        """The fix encodes at output; storage keeps the original characters."""
        body = {'checkout_id': 'b' * 32, 'quantities': {'pencil': 1}, 'note': PAYLOAD}
        code, _, payment = call('POST', '/orders', cookie=self.customer, data=body)
        self.assertEqual(code, 201)
        path = '/payments/' + payment['id']
        for cookie in (self.customer, self.store):
            self.assertEqual(call('GET', path, cookie=cookie)[2]['note'], PAYLOAD)
        other = new_session('other-customer')
        self.assertEqual(call('GET', path, cookie=other)[0], 404)
        for bad_note in ([], None, 'a' * 1001):
            self.assertEqual(
                call('POST', '/orders', cookie=self.customer,
                     data=dict(body, checkout_id='c' * 32, note=bad_note))[0], 400)


if __name__ == '__main__':
    unittest.main()
