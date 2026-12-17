// Real Chromium execution via CDP; Node 24.7+ and Chrome/Chromium, no npm dependencies.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtempSync, readFileSync, existsSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve, dirname} from 'node:path';

const base = process.env.HW2_BASE;
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
const candidates = [process.env.CHROME_PATH,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'];
const executable = candidates.find(p => p && existsSync(p));
assert.ok(executable, 'Install Chrome/Chromium or set CHROME_PATH');
const tempBase = resolve(tmpdir());
const profile = mkdtempSync(join(tempBase, 'hw2-chrome-'));
const chrome = spawn(executable, ['--headless=new', '--disable-gpu',
  '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0',
  '--remote-debugging-address=127.0.0.1', '--disable-background-networking',
  '--disable-extensions', `--user-data-dir=${profile}`, 'about:blank'],
  {stdio: 'ignore', windowsHide: true});
let launchError;
chrome.on('error', e => { launchError = e; });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
try {
  const activePort = join(profile, 'DevToolsActivePort');
  for (let i = 0; !existsSync(activePort) && i < 150; i++) {
    if (launchError) throw launchError;
    if (chrome.exitCode !== null) throw Error(`Chrome exited: ${chrome.exitCode}`);
    await sleep(100);
  }
  assert.ok(existsSync(activePort), 'Chrome debugging port did not start');
  const port = Number(readFileSync(activePort, 'utf8').split('\n')[0]);
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, {method:'PUT'})).json();
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (!pending.has(msg.id)) return;
    const {res, rej, timer} = pending.get(msg.id);
    pending.delete(msg.id); clearTimeout(timer);
    msg.error ? rej(Error(JSON.stringify(msg.error))) : res(msg.result);
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    const key = ++id;
    const timer = setTimeout(() => { pending.delete(key); rej(Error(`CDP timeout: ${method}`)); }, 15000);
    pending.set(key, {res, rej, timer});
    ws.send(JSON.stringify({id:key, method, params}));
  });
  const evaluate = async expression => {
    const data = await send('Runtime.evaluate', {expression, awaitPromise:true, returnByValue:true});
    if (data.exceptionDetails) throw Error(JSON.stringify(data.exceptionDetails));
    return data.result.value;
  };
  const until = async expression => {
    for (let i=0; i<100; i++) { if (await evaluate(expression)) return; await sleep(50); }
    throw Error(`Page condition timed out: ${expression}`);
  };
  await send('Page.enable');
  await send('Network.enable');
  await send('Page.navigate', {url:base});
  await until("document.readyState === 'complete' && typeof request === 'function'");
  await evaluate(`document.getElementById('username').value = 'hw2-store'; document.getElementById('password').value = ${JSON.stringify(process.env.HW2_STORE)}; document.querySelector('#signin button').click()`);
  await until("document.getElementById('login').hidden && !document.querySelector('main').inert");
  const cookies = (await send('Network.getCookies', {urls:[base]})).cookies;
  const session = cookies.find(c => c.name === 'sp_session');
  assert.ok(session, 'Login must create a real session cookie');
  assert.equal(session.httpOnly, true);
  assert.equal(session.sameSite, 'Strict');
  assert.equal(await evaluate("document.cookie.includes('sp_session=')"), false);
  const payment = process.env.HW2_PAYMENT;
  assert.match(payment, /^[0-9a-f]{32}$/);
  const readStatus = () => evaluate(`fetch('/payments/${payment}').then(r => r.json()).then(p => p.status)`);
  assert.equal(await readStatus(), 'paid');
  await evaluate("document.querySelector('.receipt').click()");
  await until("document.getElementById('detail').open && !document.querySelector('main').inert");
  const note = await evaluate(`(() => {
    const field = document.getElementById('receipt-note');
    return {text: field.textContent, elements: field.childElementCount,
            textOnly: field.childNodes.length === 1 && field.firstChild.nodeType === Node.TEXT_NODE};
  })()`);
  assert.equal(note.text, process.env.HW2_NOTE);
  assert.equal(note.elements, 0);
  assert.equal(note.textOnly, true);
  assert.equal(await evaluate("document.body.dataset.xss || 'none'"), 'none');
  // Give any injected onerror payload time to run its refund fetch, then
  // confirm nothing happened: the staff session performed no unauthorised action.
  await sleep(1200);
  assert.equal(await readStatus(), 'paid');
  console.log(JSON.stringify({literal_text: true, child_elements: note.elements,
    script_executed: false, payment_before: 'paid', payment_after: 'paid',
    httpOnly: session.httpOnly, sameSite: session.sameSite}));
  await evaluate("document.getElementById('detail').close(); document.getElementById('exit').click()");
  await until("!document.getElementById('login').hidden && !document.querySelector('main').inert");
  assert.equal(await evaluate("fetch('/session').then(r=>r.status)"), 401);
  console.log(JSON.stringify({stage:'logout', session_revoked:true}));
} finally {
  if (ws) ws.close();
  chrome.kill();
  await Promise.race([new Promise(r => chrome.once('exit', r)), sleep(3000)]);
  if (dirname(resolve(profile)) !== tempBase || !profile.includes('hw2-chrome-')) throw Error('Unexpected browser profile path');
  try { rmSync(profile, {recursive:true, force:true}); } catch { /* Chrome can briefly hold profile locks on Windows. */ }
}
