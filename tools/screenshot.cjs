// Dev tool: capture screenshots of the phone UI and the Strata UI
// (used for the README). Needs a Chromium-family browser and a
// playwright-core installation (any path; see PLAYWRIGHT_CORE env).
//
//   node tools/screenshot.cjs [remoteUrl] [strataUrl]
//
// PLAYWRIGHT_CORE=/path/to/playwright-core  BROWSER=/path/to/msedge.exe
const pwPath = process.env.PLAYWRIGHT_CORE || 'playwright-core';
const { chromium } = require(pwPath);

const REMOTE = process.argv[2] || 'http://127.0.0.1:8765/';
const STRATA = process.argv[3];

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.BROWSER ||
      'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless: true,
  });
  const ctx = await browser.newContext({
    viewport: { width: 420, height: 900 },
    deviceScaleFactor: 2,
  });
  const page = await ctx.newPage();
  await page.goto(REMOTE, { waitUntil: 'load' });
  await page.waitForTimeout(1200);
  const path = require('path');
  const out = (name) => path.join(__dirname, '..', 'docs', name);
  await page.screenshot({ path: out('screenshot-remote.png') });
  console.log('saved', out('screenshot-remote.png'));
  if (STRATA) {
    await page.goto(STRATA, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(9000);
    await page.screenshot({ path: out('screenshot-strata-phone.png') });
    console.log('saved', out('screenshot-strata-phone.png'));
  }
  await browser.close();
})().catch((e) => { console.error('screenshot failed:', e.message); process.exit(1); });