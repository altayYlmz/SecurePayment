"""Offline browser check of sign-in, logout and rate-limit feedback."""
from pathlib import Path
import tempfile
import unittest

from tests.browser import browser_path, render_page
from tests.client import call


class LoginUiTest(unittest.TestCase):
    def test_sign_in_and_wait_message(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            page = call("GET", "/")[2].decode()
            for name in ("app.js", "style.css"):
                (root / name).write_bytes(call("GET", "/" + name)[2])
                page = page.replace('"/' + name + '"', '"' + name + '"')
            page = page.replace("</html>", '<script src="form-test.js" defer></script></html>')
            (root / "index.html").write_text(page, encoding="utf8")
            (root / "form-test.js").write_text("""
                // Only HTTP is simulated. Exercise the real form and event handlers.
                const field = id => document.getElementById(id);
                const fixture = {name: 'demo', password: 'example fixture'};
                let logins = 0;
                window.fetch = async (path, options) => {
                  if (path === '/payments') return Response.json([]);
                  if (path === '/logout') return Response.json({logged_out: true});
                  if (path !== '/session' || options.method !== 'POST' ||
                      options.headers['X-Requested-With'] !== 'SecurePayment' ||
                      JSON.stringify(fixture) !== options.body) throw Error('Request mismatch');
                  if (++logins === 1) return Response.json({name:'demo', role:'store'});
                  return Response.json({}, {status:429, headers:{'Retry-After':'37'}});
                };
                const submit = () => {
                  field('username').value = fixture.name;
                  field('password').value = fixture.password;
                  field('signin').requestSubmit();
                };
                const ready = async () => {
                  for (let i = 0; i < 100 && document.querySelector('main').inert; i++) await new Promise(resolve => setTimeout(resolve, 5));
                  if (document.querySelector('main').inert) throw Error('Form stayed busy');
                };
                (async () => {
                  submit();
                  await ready();
                  if (field('desk').hidden || field('store-summary').hidden ||
                      field('account-label').textContent !== 'demo' || field('password').value) return;
                  field('exit').click();
                  await ready();
                  if (!field('desk').hidden || field('login').hidden) return;
                  submit();
                  await ready();
                  if (logins === 2 && field('feedback').textContent.includes('37') &&
                      !field('password').value && field('desk').hidden)
                    document.body.dataset.signinCheck = 'passed';
                })();
            """, encoding="utf8")
            dom = render_page(root, browser_path())
            self.assertIn(b'data-signin-check="passed"', dom, dom[:1400])
