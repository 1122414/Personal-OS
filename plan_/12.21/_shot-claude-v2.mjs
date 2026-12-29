#!/usr/bin/env node
import { createRequire } from 'node:module';
import { mkdir, access } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = join(__dirname, 'preview-shots-claude-v2');
const html = resolve(__dirname, 'ui-preview-claude-v2.html');
const chrome =
  process.env.CHROME_PATH ||
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

async function loadPuppeteer() {
  try {
    return createRequire(import.meta.url)('puppeteer-core');
  } catch {
    return createRequire(join(__dirname, '_shot-deps/package.json'))('puppeteer-core');
  }
}

async function waitArt(page) {
  await page.evaluate(async () => {
    const imgs = [...document.images].filter((i) => i.src && !i.complete);
    await Promise.all(
      imgs.map(
        (img) =>
          new Promise((res) => {
            if (img.complete) return res();
            img.onload = img.onerror = () => res();
            setTimeout(res, 2500);
          }),
      ),
    );
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  });
  await new Promise((r) => setTimeout(r, 220));
}

async function clickDo(page, attr) {
  await page.evaluate((a) => {
    const el = document.querySelector(`[data-do="${a}"]`);
    if (!el) throw new Error('missing ' + a);
    el.click();
  }, attr);
  await waitArt(page);
}

async function shot(page, name) {
  await page.screenshot({
    path: join(outDir, name),
    type: 'png',
    captureBeyondViewport: false,
  });
  console.log('✓', name);
}

async function open(page, themeQuery = '') {
  const url = pathToFileURL(html).href + (themeQuery ? `?theme=${themeQuery}` : '');
  await page.goto(url, { waitUntil: 'networkidle0', timeout: 60000 });
  await waitArt(page);
  // dismiss any leftover
  await page.evaluate(() => {
    document.documentElement.style.setProperty('--glass', '0.72');
  });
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
  page.on('pageerror', (e) => console.error('PAGEERROR', e.message));

  // 01 tide desk
  await open(page, 'tide');
  await clickDo(page, 'go:desk');
  await shot(page, '01-desk-tide.png');

  // 02 crimson desk
  await open(page, 'crimson');
  await clickDo(page, 'go:desk');
  await shot(page, '02-desk-crimson.png');

  // 03 abyss desk + theme popover
  await open(page, 'abyss');
  await clickDo(page, 'go:desk');
  await clickDo(page, 'theme-menu');
  await waitArt(page);
  await shot(page, '03-desk-abyss.png');
  await page.keyboard.press('Escape');
  await waitArt(page);

  // Continue in day-ish theme for readability of other views — use tide
  await open(page, 'tide');

  // 04 dialog
  await clickDo(page, 'partner:yan');
  await waitArt(page);
  await shot(page, '04-dialog-receipt.png');

  // 05 mission
  await clickDo(page, 'go:mission:bay');
  await waitArt(page);
  // enable compare for richer shot
  await page.evaluate(() => {
    const b = document.querySelector('[data-do="compare"]');
    if (b) b.click();
  });
  await waitArt(page);
  await shot(page, '05-mission-overview.png');

  // 06 sessions
  await clickDo(page, 'go:desk');
  await clickDo(page, 'split-now');
  await waitArt(page);
  await shot(page, '06-split-sessions.png');

  // 07 todos
  await clickDo(page, 'go:todos');
  await waitArt(page);
  await shot(page, '07-todos.png');

  // 08 projects
  await clickDo(page, 'go:projects');
  await waitArt(page);
  await shot(page, '08-projects.png');

  // 09 library
  await clickDo(page, 'go:library');
  await waitArt(page);
  await page.evaluate(() => document.querySelector('[data-do="lib-tab:3"]')?.click());
  await waitArt(page);
  await page.evaluate(() => document.querySelector('[data-do="document:brief"]')?.click());
  await waitArt(page);
  await shot(page, '09-library.png');

  // 10 settings — channels + show review-ish by opening channels first then we want full modules visible via nav
  await clickDo(page, 'go:settings');
  await waitArt(page);
  await clickDo(page, 'set:channels');
  await waitArt(page);
  await shot(page, '10-settings.png');

  await browser.close();
  console.log('\n全部 10 张 →', outDir);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
