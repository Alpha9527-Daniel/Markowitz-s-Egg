// 截图工具：按需截取页面（可指定视口、滚动位置），用于设计复查
// 用法：node scripts/shot.mjs <url> <out.png> [width] [height] [scrollY]
import puppeteer from 'puppeteer-core';

const [url, out, w = '1440', h = '900', scrollY = '0'] = process.argv.slice(2);
if (!url || !out) {
  console.error('usage: node scripts/shot.mjs <url> <out.png> [w] [h] [scrollY]');
  process.exit(1);
}

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: 'new',
  args: ['--hide-scrollbars', '--disable-gpu'],
});
const page = await browser.newPage();
await page.setViewport({ width: Number(w), height: Number(h), deviceScaleFactor: 1 });
await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, 1200));
if (Number(scrollY) > 0) {
  await page.evaluate((y) => window.scrollTo(0, y), Number(scrollY));
  await new Promise((r) => setTimeout(r, 600));
}
await page.screenshot({ path: out });
const metrics = await page.evaluate(() => ({
  scrollWidth: document.documentElement.scrollWidth,
  clientWidth: document.documentElement.clientWidth,
  scrollHeight: document.documentElement.scrollHeight,
}));
console.log(JSON.stringify(metrics));
await browser.close();
