// 页面巡检：逐页检查横向溢出、控制台报错、图表容器是否真的渲染出 canvas
import puppeteer from 'puppeteer-core';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// Hugo 会把站点挂在 baseURL 的 path 下，巡检基址要跟着它走，否则每页都是 404。
const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const cfgText = readFileSync(join(ROOT, 'hugo.toml'), 'utf8');
const m = cfgText.match(/^\s*baseURL\s*=\s*['"]([^'"]+)['"]/m);
const PREFIX = m ? new URL(m[1]).pathname.replace(/\/$/, '') : '';
let BASE = (process.argv[2] || 'http://127.0.0.1:1313').replace(/\/$/, '');
if (PREFIX && !BASE.endsWith(PREFIX)) BASE += PREFIX;

// 不把浏览器路径写死：本机 Chrome / Edge / Linux 都试一遍，也可用 CHROME_PATH 覆盖
function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    process.env.LOCALAPPDATA ? `${process.env.LOCALAPPDATA}/Google/Chrome/Application/chrome.exe` : '',
    'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ].filter(Boolean);
  const found = candidates.find((p) => existsSync(p));
  if (!found) throw new Error('找不到 Chrome / Edge，请设置 CHROME_PATH 环境变量');
  return found;
}
// 栏目页面从 data/site.json 派生，独立页面（关于/标签/指数等）也写在同一份配置里，
// 避免巡检名单与真实导航各维护一份、漏掉新增页面。
const siteData = JSON.parse(readFileSync(join(ROOT, 'data', 'site.json'), 'utf8'));
const PATHS = ['/'];
for (const sec of siteData.sections) {
  PATHS.push(`/${sec.slug}/`);
  for (const sub of sec.subs || []) PATHS.push(`/${sec.slug}/${sub.slug}/`);
}
for (const extra of siteData.auditExtraPaths || []) {
  if (!PATHS.includes(extra)) PATHS.push(extra);
}

// GitHub Actions 的 Ubuntu 23.10+ 通过 AppArmor 禁用了非特权 user namespaces，
// Chromium 自带沙箱会直接以 FATAL: No usable sandbox 退出；巡检只访问本机静态站点，
// Linux 下关闭沙箱即可（本机 Windows/macOS 保持默认沙箱）。
const launchArgs = ['--hide-scrollbars', '--disable-gpu'];
if (process.platform === 'linux') launchArgs.push('--no-sandbox', '--disable-setuid-sandbox');

const browser = await puppeteer.launch({
  executablePath: findChrome(),
  headless: 'new',
  args: launchArgs,
});

const rows = [];
for (const path of PATHS) {
  // 默认桌面两档；--mobile 额外加 390px 冒烟，覆盖手机浏览器（CI 巡检启用）
  const widths = process.argv.includes('--mobile') ? [1280, 1920, 390] : [1280, 1920];
  for (const width of widths) {
    const page = await browser.newPage();
    const errors = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 120)); });
    page.on('pageerror', (e) => errors.push('pageerror: ' + String(e).slice(0, 120)));
    await page.setViewport({ width, height: 900 });
    await page.goto(BASE + path, { waitUntil: 'networkidle2', timeout: 60000 });
    // ECharts 现在按需动态加载，等所有图表容器出 canvas（或出可见失败占位）再判定
    await page.waitForFunction(() => {
      const els = Array.from(document.querySelectorAll('[data-chart-url], [data-sd-chart]'));
      if (!els.length) return true;
      return els.every((el) => el.querySelector('canvas') || el.querySelector('.chart-fallback'));
    }, { timeout: 20000 }).catch(() => {});
    await new Promise((r) => setTimeout(r, 500));
    const info = await page.evaluate(() => {
      const de = document.documentElement;
      const charts = document.querySelectorAll('[data-chart-url], [data-chart], [data-eq-chart], [data-sd-chart]');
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

let bad = 0;
for (const r of rows) {
  const flag = (r.overflow > 1 ? ' OVERFLOW' : '') + (r.charts && r.rendered < r.charts ? ` CHART ${r.rendered}/${r.charts}` : '') + (r.errors ? ' ERR' : '');
  if (flag) bad++;
  console.log(`${String(r.width).padStart(4)} ${r.path.padEnd(42)} overflow=${r.overflow} charts=${r.rendered}/${r.charts} h=${r.tall}${flag}`);
  if (r.errors) console.log('      ', r.errors);
}
console.log(`audit: ${rows.length} 个页面视图，${bad} 个有问题`);
// CI 必须靠退出码失败：只打印不返回非 0 会让巡检形同虚设
if (bad) process.exitCode = 1;
