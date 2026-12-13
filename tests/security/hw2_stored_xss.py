"""Fixed-only checks with inert formatting and disposable accounts."""
from contextlib import closing
from html import escape
from http.cookies import SimpleCookie
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from wsgiref.simple_server import make_server, WSGIRequestHandler

import app

NOTE = 'Hediye: <b>Ali & Ayşe</b> "özel"\nİkinci satır'


def browser_path():
    candidates = [os.environ.get('CHROME_PATH'),
                  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
                  'C:/Program Files/Google/Chrome/Application/chrome.exe',
                  shutil.which('google-chrome'), shutil.which('chromium'), shutil.which('chromium-browser')]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise RuntimeError('Set CHROME_PATH to Chrome, Chromium or Edge')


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
        self.customer = app.add_user('hw2-customer')
        self.store = app.add_user('hw2-store', 'store')

    def call(self, method, path, *, token='', cookie='', data=None, extra=None):
        payload = json.dumps(data).encode() if data is not None else b''
        env = {'REQUEST_METHOD':method, 'PATH_INFO':path, 'QUERY_STRING':'',
               'HTTP_AUTHORIZATION':'Bearer ' + token if token else '',
               'HTTP_COOKIE':cookie, 'CONTENT_TYPE':'application/json',
               'CONTENT_LENGTH':str(len(payload)), 'wsgi.input':BytesIO(payload),
               'wsgi.url_scheme':'http', 'HTTP_HOST':'127.0.0.1:8000',
               'HTTP_X_REQUESTED_WITH':'SecurePayment'}
        env.update(extra or {})
        response = []
        raw = b''.join(app.app(env, lambda status, headers: response.append((status, dict(headers)))))
        status, headers = response[0]
        return int(status.split()[0]), headers, json.loads(raw) if headers['Content-Type'].startswith('application/json') else raw

    def login(self, **kwargs):
        code, headers, _ = self.call('POST', '/session', data={'token':self.store}, **kwargs)
        self.assertEqual(code, 200)
        return headers['Set-Cookie']

    def test_receipt_is_text_in_staff_browser(self):
        code, _, payment = self.call('POST', '/orders', token=self.customer,
                                    data={'checkout_id':'a'*32, 'quantities':{'notebook':1}, 'note':NOTE})
        self.assertEqual(code, 201)
        for action in ('authorize', 'simulate'):
            self.assertEqual(self.call('POST', f"/payments/{payment['id']}/{action}", token=self.store)[0], 200)
        path = '/payments/' + payment['id']
        cookie = self.login().split(';', 1)[0]
        code, _, receipt = self.call('GET', path, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(receipt['status'], 'paid')
        self.assertEqual(receipt['note'], NOTE)

        # Render the authenticated WSGI response in a disposable offline page.
        # Keep data in an escaped HTML attribute, separate from executable JS.
        root = Path(self.tmp.name)
        _, headers, page = self.call('GET', '/')
        policy = headers['Content-Security-Policy'].replace("frame-ancestors 'none'; ", "")
        meta = f'<meta http-equiv="Content-Security-Policy" content="{escape(policy)}">'
        page = page.decode().splitlines()
        page = '\n'.join(page).replace('<title>', meta + '<title>')
        for name in ('app.js', 'style.css'):
            (root / name).write_bytes(self.call('GET', '/' + name)[2])
            page = page.replace('"/' + name + '"', '"' + name + '"')
        fixture = escape(json.dumps(receipt))
        page = page.replace('</html>', f'<div id="fixture" hidden data-order="{fixture}"></div>'
                            '<script src="check.js" defer></script></html>')
        (root / 'index.html').write_text(page, encoding='utf8')
        (root / 'check.js').write_text("""
            const order = JSON.parse(document.getElementById('fixture').dataset.order);
            showReceipt(order);
            const note = document.getElementById('receipt-note');
            if (document.getElementById('detail').open && note.textContent === order.note &&
                note.childNodes.length === 1 && note.firstChild.nodeType === Node.TEXT_NODE) {
              document.body.dataset.receiptCheck = 'literal-text';
            }
        """, encoding='utf8')
        browser = browser_path()
        result = subprocess.run([
            browser, '--headless=new', '--disable-gpu', '--no-first-run',
            '--no-default-browser-check', '--disable-background-networking', '--disable-extensions',
            '--user-data-dir=' + str(root / 'profile'), '--dump-dom', (root / 'index.html').as_uri()
        ], input=b'', capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr[-1000:])
        dom = result.stdout
        self.assertIn(b'data-receipt-check="literal-text"', dom, dom[-1200:])
        self.assertIn(b'&lt;b&gt;Ali &amp; Ay', dom)
        print(f'{Path(browser).name}: exact note, one text node, zero HTML elements')
        if os.environ.get('HW2_LIVE') == '1':
            self.check_http_session(payment, browser)
        self.assertEqual(self.call('GET', path, cookie=cookie)[2]['status'], 'paid')

    def check_http_session(self, payment, browser):
        server = make_server('127.0.0.1', 0, app.app, handler_class=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = dict(os.environ, HW2_BASE=f'http://127.0.0.1:{server.server_port}',
                       CHROME_PATH=browser, HW2_STORE=self.store, HW2_PAYMENT=payment['id'], HW2_NOTE=NOTE)
            result = subprocess.run(['node', str(Path(__file__).with_name('hw2_browser.mjs'))],
                                    env=env, text=True, capture_output=True, timeout=90)
            print(result.stdout, end='')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        with closing(app.connect()) as db:
            status = db.execute('SELECT status FROM payments WHERE id=?', (payment['id'],)).fetchone()['status']
        self.assertEqual(status, 'paid')

    def test_real_session_cookie_flags_and_headers(self):
        cookie = self.login()
        jar = SimpleCookie(cookie)
        session = jar[app.COOKIE_NAME]
        self.assertTrue(session['httponly'])
        self.assertEqual(session['samesite'], 'Strict')
        self.assertEqual(session['path'], '/')
        self.assertEqual(self.call('GET', '/session', cookie=cookie)[0], 200)
        https_cookie = self.login(extra={'wsgi.url_scheme':'https'})
        self.assertTrue(SimpleCookie(https_cookie)[app.COOKIE_NAME]['secure'])
        for path in ('/', '/app.js', '/style.css', '/session', '/not-found'):
            with self.subTest(path=path):
                code, headers, _ = self.call('GET', path, cookie=cookie)
                self.assertEqual(code, 404 if path == '/not-found' else 200)
                policy = headers['Content-Security-Policy']
                rules = {part.split()[0]: part.split()[1:] for part in policy.split(';') if part.strip()}
                for directive in ('default-src', 'object-src', 'base-uri', 'frame-ancestors'):
                    self.assertEqual(rules[directive], ["'none'"])
                for directive in ('script-src', 'style-src', 'connect-src', 'form-action'):
                    self.assertEqual(rules[directive], ["'self'"])
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')

    def test_session_rotation_logout_expiry_and_cross_origin(self):
        first = self.login()
        second = self.login(cookie=first)
        self.assertNotEqual(first, second)
        self.assertEqual(self.call('POST', '/session', cookie=second, data={'token':''})[0], 400)
        self.assertEqual(self.call('GET', '/session', cookie=first)[0], 401)
        self.assertEqual(self.call('POST', '/logout', cookie=second, extra={'HTTP_ORIGIN':'https://example.invalid'})[0], 403)
        self.assertEqual(self.call('POST', '/logout', cookie=second, extra={'HTTP_X_REQUESTED_WITH':''})[0], 403)
        self.assertEqual(self.call('POST', '/logout', cookie=second)[0], 200)
        self.assertEqual(self.call('GET', '/session', cookie=second)[0], 401)
        third = self.login()
        with patch.object(app.time, 'time', return_value=time.time()+app.SESSION_TTL+1):
            self.assertEqual(self.call('GET', '/session', cookie=third)[0], 401)

    def test_plain_text_note_round_trip_and_idempotency(self):
        note = NOTE
        body = {'checkout_id':'b'*32, 'quantities':{'pencil':1}, 'note':note}
        code, _, payment = self.call('POST', '/orders', token=self.customer, data=body)
        self.assertEqual(code, 201)
        path = '/payments/' + payment['id']
        for token in (self.customer, self.store):
            self.assertEqual(self.call('GET', path, token=token)[2]['note'], note)
        other = app.add_user('other-customer')
        self.assertEqual(self.call('GET', path, token=other)[0], 404)
        self.assertEqual(self.call('POST', '/orders', token=self.customer, data=body)[0], 200)
        self.assertEqual(self.call('POST', '/orders', token=self.customer, data=dict(body, note='changed'))[0], 409)
        for bad_note in ([], None, 'a'*1001):
            self.assertEqual(self.call('POST', '/orders', token=self.customer, data=dict(body, note=bad_note))[0], 400)


if __name__ == '__main__':
    unittest.main()
