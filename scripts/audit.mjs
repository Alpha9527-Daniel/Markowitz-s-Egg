// 页面巡检：逐页检查横向溢出、控制台报错、图表容器是否真的渲染出 canvas
import puppeteer from 'puppeteer-core';

const BASE = process.argv[2] || 'http://127.0.0.1:1313';
const PATHS = ['/', '/macro/', '/macro/cycle/', '/macro/rate/', '/macro/liquidity/',
  '/macro/trade/', '/macro/fx/', '/macro/demographic/',
  '/equity/', '/equity/unlock/', '/bond/', '/commodity/', '/allocation/', '/thoughts/',
  '/macro/cycle/2026-11-23-three-cycle-models/', '/equity/industry/'];

const browser = await puppeteer.launch({
  executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new',
  args: ['--hide-scrollbars', '--disable-gpu'],
});

const rows = [];
for (const path of PATHS) {
  for (const width of [390, 1440]) {
    const page = await browser.newPage();
    const errors = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 120)); });
    page.on('pageerror', (e) => errors.push('pageerror: ' + String(e).slice(0, 120)));
    await page.setViewport({ width, height: 900 });
    await page.goto(BASE + path, { waitUntil: 'networkidle2', timeout: 60000 });
    await new Promise((r) => setTimeout(r, 1500));
    const info = await page.evaluate(() => {
      const de = document.documentElement;
      const charts = document.querySelectorAll('[data-chart-url], [data-chart], [data-eq-chart]');
      let rendered = 0;
      charts.forEach((el) => { if (el.querySelector('canvas')) rendered++; });
      return {
        overflow: de.scrollWidth - de.clientWidth,
        charts: charts.length,
        rendered,
        tall: de.scrollHeight,
      };
    });
    rows.push({ path, width, ...info, errors: errors.length ? errors.slice(0, 2) : '' });
    await page.close();
  }
}
await browser.close();

for (const r of rows) {
  const flag = (r.overflow > 1 ? ' OVERFLOW' : '') + (r.charts && r.rendered < r.charts ? ` CHART ${r.rendered}/${r.charts}` : '') + (r.errors ? ' ERR' : '');
  console.log(`${String(r.width).padStart(4)} ${r.path.padEnd(42)} overflow=${r.overflow} charts=${r.rendered}/${r.charts} h=${r.tall}${flag}`);
  if (r.errors) console.log('      ', r.errors);
}
