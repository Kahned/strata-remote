// Dev tool: capture the README screenshot of the Strata UI at a phone
// viewport. Needs a Chromium-family browser and a playwright-core
// installation (any path; see PLAYWRIGHT_CORE env).
//
//   node tools/screenshot.cjs <strataUrl>
//
// PLAYWRIGHT_CORE=/path/to/playwright-core  BROWSER=/path/to/msedge.exe
const pwPath = process.env.PLAYWRIGHT_CORE || 'playwright-core';
const { chromium } = require(pwPath);
const path = require('path');

const STRATA = process.argv[2];
if (!STRATA) {
  console.error('usage: node tools/screenshot.cjs <strataUrl>');
  process.exit(1);
}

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
  await page.goto(STRATA, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(9000);
  const out = path.join(__dirname, '..', 'docs', 'screenshot-strata-phone.png');
  await page.screenshot({ path: out });
  console.log('saved', out);
  await browser.close();
})().catch((e) => { console.error('screenshot failed:', e.message); process.exit(1); });