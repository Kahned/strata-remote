// Headless client debugger: drives Edge through the Strata Remote proxy and
// reports every API request the app makes, console output, and page probes.
// Usage: node debug-client.mjs <url-with-k> [chatHint]
const { chromium } = require('D:/Strata/harness/node_modules/playwright-core');
const fs = require('fs');

const URL = process.argv[2];
const POLL_NOISE = /\/api\/(native|tasks|agent\/pending|native\/downloads|monitor|hardware|skills|setup|runtime|image-models|model-providers|workspaces|engine|models|serving)/;

(async () => {
  const browser = await chromium.launch({
    executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless: true,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const ctx = await browser.newContext({ viewport: { width: 420, height: 900 } });
  const page = await ctx.newPage();
  // log every fetch/XHR the app itself issues, before app scripts run
  await page.addInitScript(() => {
    const of_ = window.fetch;
    window.fetch = function (...a) {
      const u = typeof a[0] === 'string' ? a[0] : (a[0] && a[0].url) || '?';
      const m = (a[1] && a[1].method) || (a[0] && a[0].method) || 'GET';
      if (u.includes('/api/')) console.log('FETCH', m, String(u).slice(0, 120));
      return of_.apply(this, a);
    };
  });

  const apiLog = [];
  page.on('request', (r) => {
    const u = r.url();
    if (u.includes('/api/') && !POLL_NOISE.test(u)) apiLog.push(`>> ${r.method()} ${u.replace(URL, '')}`);
  });
  page.on('response', (r) => {
    const u = r.url();
    if (u.includes('/api/') && !POLL_NOISE.test(u)) {
      const line = apiLog.reverse().find((l) => l.includes(u.replace(URL, '')));
      if (line) apiLog[apiLog.indexOf(line)] = line + ` <- ${r.status()}`;
    }
  });
  page.on('console', (m) => {
    const t = m.text();
    if (t.length < 300 && !/Download the React DevTools/.test(t)) console.log(`[console.${m.type()}]`, t);
  });

  console.log('== goto', URL);
  await page.goto(URL, { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForTimeout(7000);

  const probes = await page.evaluate(() => ({
    origin: location.origin,
    onLine: navigator.onLine,
    visible: document.visibilityState,
    windowToken: typeof globalThis.__STRATA_WINDOW_TOKEN__,
    hostGlobal: typeof globalThis.__STRATA_HOST__,
    metaToken: !!document.querySelector('meta[name="strata-token"]'),
  }));
  console.log('== probes:', JSON.stringify(probes));

  // composer structure
  const composer = await page.evaluate(() => {
    const ta = document.querySelector('textarea');
    if (ta) return { tag: 'textarea', html: ta.outerHTML.slice(0, 300) };
    const ce = document.querySelector('[contenteditable="true"]');
    if (ce) return { tag: 'contenteditable', html: ce.outerHTML.slice(0, 300) };
    return { tag: 'none', html: document.body.innerHTML.slice(-600) };
  });
  console.log('== composer:', JSON.stringify(composer));

  const buttons = await page.evaluate(() =>
    [...document.querySelectorAll('button')].map((b) => b.getAttribute('aria-label') || b.textContent.trim()).filter(Boolean).slice(0, 30));
  console.log('== buttons:', JSON.stringify(buttons));

  apiLog.length = 0;  // focus on what happens at send time
  const sent = await page.evaluate(() => {
    const ta = document.querySelector('textarea') || document.querySelector('[contenteditable="true"]');
    if (!ta) return 'no composer';
    if (ta.tagName === 'TEXTAREA') {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, 'ping from headless debugger');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      return 'typed';
    }
    ta.focus();
    document.execCommand('insertText', false, 'ping from headless debugger');
    return 'typed-ce';
  });
  console.log('== composer fill:', sent);
  await page.waitForTimeout(500);
  await page.keyboard.press('Enter');
  await page.waitForTimeout(3000);
  // if Enter did not submit, click the send button too
  const clicked = await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) =>
      /send/i.test(x.getAttribute('aria-label') || '') || x.type === 'submit');
    if (b) { b.click(); return b.getAttribute('aria-label') || b.type; }
    return null;
  });
  console.log('== clicked send button:', clicked);
  await page.waitForTimeout(6000);

  console.log('== api activity at send time:');
  for (const l of apiLog) console.log('  ', l);
  if (!apiLog.length) console.log('   (none — app issued no request)');

  const after = await page.evaluate(() => {
    const card = document.querySelector('.unsent-message');
    return card ? card.textContent.slice(0, 200) : 'no unsent card';
  });
  console.log('== unsent card:', after);

  await browser.close();
})().catch((e) => { console.error('DEBUG FAILED:', e.message); process.exit(1); });