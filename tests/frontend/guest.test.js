import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, mkdirSync, copyFileSync, rmSync, writeFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { execFileSync } from 'node:child_process'
import { guestPage, publicScenes } from '../../src/guest/page.js'

const read = name => readFileSync(new URL('../../src/' + name, import.meta.url), 'utf8')
const template = read('guest/house.html')
const sample = 'data:image/png;base64,iVBORw0KGgo='

test('guest export defaults to an independent local page without private assets, storage or requests', () => {
  const output = guestPage(template, { 'Qing-Room': 'private-photo', 'Yan-Room': 'private-photo', memory: 'private-note' })
  assert.deepEqual(publicScenes, ['Guest', 'Lounge'])
  assert.doesNotMatch(output, /<img|private-photo|private-note|<!-- scene|data:image|\/api|mcp|https?:|fetch\(|localStorage|document\.cookie|sessionStorage|XMLHttpRequest|window\.|postMessage|\.innerHTML|\.outerHTML|eval\(/)
  assert.match(output, /default-src 'none'; img-src data:; connect-src 'none'/)
  // The shared export may run alone. The owner workbench must not mount or preload it.
  const desk = readdirSync(new URL('../../src/desk', import.meta.url)).filter(file => /\.jsx?$/.test(file))
  for (const file of desk) {
    assert.doesNotMatch(read('desk/' + file), /GuestPreview|\.\.\/guest\/|guestPage|<iframe|\bGuest\b/)
  }
})

test('guest art is limited to the two public scenes and cannot insert markup or a remote URL', () => {
  const output = guestPage(template, { Guest: sample, Lounge: sample, 'Qing-Yan': 'secret' })
  assert.equal(output.match(/<img /g).length, 2)
  assert.doesNotMatch(output, /secret/)
  for (const Guest of ['https://example.invalid', 'data:image/svg+xml,<svg/>', sample + '" onerror="attack', true]) {
    assert.throws(() => guestPage(template, { Guest }), /PNG/)
  }
})


test('the island package contains only reviewed scenes and refuses unexpected files on repeat exports', t => {
  const dir = mkdtempSync(join(tmpdir(), 'guest-export-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  for (const path of ['scripts', 'src/private-theme', 'src/guest']) mkdirSync(join(dir, path), { recursive: true })
  for (const path of ['scripts/export-guest.mjs', 'src/guest/house.html', 'src/guest/page.js']) {
    copyFileSync(new URL('../../' + path, import.meta.url), join(dir, path))
  }
  writeFileSync(join(dir, 'package.json'), '{"type":"module"}')
  const png = Buffer.from(sample.split(',')[1], 'base64')
  for (const scene of ['Guest', 'Lounge', 'Qing-Room']) writeFileSync(join(dir, 'src/private-theme', scene + '.png'), png)
  const build = () => execFileSync(process.execPath, ['scripts/export-guest.mjs', '--for-island'], { cwd: dir, stdio: 'pipe' })
  const folder = join(dir, 'build/guest/public-house')
  build()
  build()
  assert.deepEqual(readdirSync(folder).sort(), ['Guest.png', 'Lounge.png'])
  assert.deepEqual(readFileSync(join(folder, 'Guest.png')), png)
  writeFileSync(join(folder, 'notes.md'), 'leave this here')
  assert.throws(build, /其他文件/)
  assert.equal(readFileSync(join(folder, 'notes.md'), 'utf8'), 'leave this here')
})
