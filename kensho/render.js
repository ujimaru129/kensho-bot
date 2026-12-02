// JS で描画されるページ用：Playwright で開いて本文とリンクを JSON で返す
const { chromium } = require('playwright');
(async () => {
  const url = process.argv[2];
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: 'ja-JP' });
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(2500);
    const out = await page.evaluate(() => ({
      url: location.href,
      title: document.title,
      text: document.body ? document.body.innerText : '',
      links: [...document.querySelectorAll('a[href]')].slice(0, 300)
        .map(a => [a.innerText.trim().slice(0, 60), a.href]),
    }));
    process.stdout.write(JSON.stringify(out));
  } finally {
    await browser.close();
  }
})().catch(e => { process.stderr.write(String(e)); process.exit(1); });
