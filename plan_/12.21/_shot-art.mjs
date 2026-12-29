#!/usr/bin/env node
import { createRequire } from 'node:module';
import { mkdir, access } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = join(__dirname, 'preview-shots-art');
const html = resolve(__dirname, 'ui-preview-art.html');
const chrome = process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

async function loadPuppeteer() {
  const alt = createRequire(join(__dirname, '_shot-deps/package.json'));
  return alt('puppeteer-core');
}

async function waitArt(page) {
  await page.evaluate(async () => {
    const imgs = [...document.querySelectorAll('img')].filter(i => i.src && !i.complete);
    await Promise.all(imgs.map(img => new Promise(res => {
      if (img.complete) return res();
      img.onload = img.onerror = () => res();
      setTimeout(res, 2000);
    })));
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  });
  await new Promise(r => setTimeout(r, 320));
}

async function shot(page, name) {
  await page.screenshot({ path: join(outDir, name), type: 'png', captureBeyondViewport: false });
  console.log('✓', name);
}

async function clickDo(page, attr) {
  await page.evaluate(a => {
    const el = document.querySelector(`[data-do="${a}"]`);
    if (!el) throw new Error('missing ' + a);
    el.click();
  }, attr);
  await waitArt(page);
}

async function main() {
  await access(html);
  await access(chrome);
  await mkdir(outDir, { recursive: true });
  const puppeteer = await loadPuppeteer();
  const browser = await puppeteer.launch({
    executablePath: chrome,
    headless: 'new',
    defaultViewport: { width: 1440, height: 900, deviceScaleFactor: 2 },
    args: ['--hide-scrollbars', '--font-render-hinting=none'],
  });
  const page = await browser.newPage();
  const url = pathToFileURL(html).href;

  // 01 晴海青瓷
  await page.goto(url + '?theme=cove', { waitUntil: 'domcontentloaded' });
  await waitArt(page);
  await shot(page, '01-desk-cove.png');

  // 02 日落映画
  await page.goto(url + '?theme=amber', { waitUntil: 'domcontentloaded' });
  await waitArt(page);
  await shot(page, '02-desk-amber.png');

  // 03 月潮漆夜 + 展开单一主题浮层
  await page.goto(url + '?theme=lantern', { waitUntil: 'domcontentloaded' });
  await waitArt(page);
  await clickDo(page, 'theme-menu');
  await shot(page, '03-desk-lantern.png');

  // 回到晴海青瓷截工作视图
  await page.goto(url + '?theme=cove', { waitUntil: 'domcontentloaded' });
  await waitArt(page);
  await clickDo(page, 'partner:yan');
  await shot(page, '04-dialog-receipt.png');

  await clickDo(page, 'go:mission:bay');
  await shot(page, '05-mission-overview.png');

  await clickDo(page, 'go:desk');
  await clickDo(page, 'split-now');
  await shot(page, '06-split-sessions.png');

  await clickDo(page, 'go:todos');
  await shot(page, '07-todos.png');

  await clickDo(page, 'go:projects');
  await shot(page, '08-projects.png');

  await clickDo(page, 'go:library');
  await shot(page, '09-library.png');

  await clickDo(page, 'go:settings');
  await clickDo(page, 'set:channels');
  await shot(page, '10-settings.png');

  await browser.close();
}

main().catch(err => { console.error(err); process.exit(1); });
