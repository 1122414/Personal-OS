#!/usr/bin/env node
/**
 * Personal OS Claude 原型 · 1440×900 高清验收截图
 * 依赖：本机 Google Chrome + 临时 puppeteer-core
 */
import { createRequire } from 'node:module';
import { mkdir, access } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { pathToFileURL } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = join(__dirname, 'preview-shots-claude');
const html = resolve(__dirname, 'ui-preview-claude.html');
const chrome =
  process.env.CHROME_PATH ||
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

async function loadPuppeteer() {
  try {
    return createRequire(import.meta.url)('puppeteer-core');
  } catch {
    const alt = createRequire(join(__dirname, '_shot-deps/package.json'));
    return alt('puppeteer-core');
  }
}

async function shot(page, name) {
  const file = join(outDir, name);
  await page.screenshot({ path: file, type: 'png', captureBeyondViewport: false });
  console.log('✓', name);
}

async function waitArt(page) {
  await page.evaluate(async () => {
    const imgs = [...document.querySelectorAll('img')].filter((i) => i.src && !i.complete);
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
  await new Promise((r) => setTimeout(r, 180));
}

async function clickDo(page, doAttr) {
  await page.evaluate((attr) => {
    const el = document.querySelector(`[data-do="${attr}"]`);
    if (!el) throw new Error('missing data-do=' + attr);
    el.click();
  }, doAttr);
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
    args: ['--hide-scrollbars', '--font-render-hinting=none', '--disable-lcd-text'],
  });
  const page = await browser.newPage();
  await page.goto(pathToFileURL(html).href, { waitUntil: 'networkidle0', timeout: 60000 });
  await waitArt(page);

  // 01 昼 · 工作台
  await clickDo(page, 'theme:day');
  await clickDo(page, 'go:desk');
  await shot(page, '01-desk-day.png');

  // 02 夜 · 工作台
  await clickDo(page, 'theme:night');
  await shot(page, '02-desk-night.png');

  // 03 暮 · 工作台 + 指令 Popover
  await clickDo(page, 'theme:dusk');
  await clickDo(page, 'pop:context');
  await waitArt(page);
  await shot(page, '03-desk-dusk.png');
  await page.keyboard.press('Escape');
  await waitArt(page);

  // 恢复昼主题作为后续截图底色
  await clickDo(page, 'theme:day');

  // 04 伙伴私聊 + 回执卡
  await clickDo(page, 'partner:yan');
  // 确保有回执：切换到砚后若消息不足，走 hash
  await page.evaluate(() => {
    location.hash = '#dialog';
  });
  await waitArt(page);
  // 若当前对话没有任务回执，打开带 bay 回执的砚对话（默认 messages 已含 job）
  await shot(page, '04-dialog-receipt.png');

  // 05 任务总览
  await clickDo(page, 'go:mission:bay');
  await waitArt(page);
  await shot(page, '05-mission-overview.png');

  // 06 双栏会话
  await clickDo(page, 'split-now');
  await waitArt(page);
  await shot(page, '06-split-sessions.png');

  // 07 待办
  await clickDo(page, 'go:todos');
  await waitArt(page);
  await shot(page, '07-todos.png');

  // 08 项目
  await clickDo(page, 'go:projects');
  await waitArt(page);
  await shot(page, '08-projects.png');

  // 09 资料库
  await clickDo(page, 'go:library');
  await waitArt(page);
  // 确保打开 AI 日报
  await page.evaluate(() => {
    const tab = document.querySelector('[data-do="lib-tab:3"]');
    if (tab) tab.click();
  });
  await waitArt(page);
  await page.evaluate(() => {
    const doc = document.querySelector('[data-do="document:brief"]');
    if (doc) doc.click();
  });
  await waitArt(page);
  await shot(page, '09-library.png');

  await browser.close();
  console.log('\n全部 9 张已写入', outDir);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
