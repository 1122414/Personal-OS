import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { guestPage, publicScenes } from '../../src/guest/page.js'

const read = name => readFileSync(new URL('../../src/' + name, import.meta.url), 'utf8')
const template = read('guest/house.html')
const sample = 'data:image/png;base64,iVBORw0KGgo='

test('guest export defaults to an independent local page without private assets, storage or requests', () => {
  const output = guestPage(template, { 'Qing-Room': 'private-photo', 'Yan-Room': 'private-photo', memory: 'private-note' })
  assert.deepEqual(publicScenes, ['Guest', 'Lounge'])
  assert.doesNotMatch(output, /<img|private-photo|private-note|<!-- scene|data:image|\/api|mcp|https?:|fetch\(|localStorage|document\.cookie|sessionStorage|XMLHttpRequest|window\.|postMessage|\.innerHTML|\.outerHTML|eval\(/)
  assert.match(output, /default-src 'none'; img-src data:; connect-src 'none'/)
  assert.match(read('desk/GuestPreview.jsx'), /sandbox="allow-scripts" referrerPolicy="no-referrer" srcDoc=/)
})

test('guest art is limited to the two public scenes and cannot insert markup or a remote URL', () => {
  const output = guestPage(template, { Guest: sample, Lounge: sample, 'Qing-Yan': 'secret' })
  assert.equal(output.match(/<img /g).length, 2)
  assert.doesNotMatch(output, /secret/)
  for (const Guest of ['https://example.invalid', 'data:image/svg+xml,<svg/>', sample + '" onerror="attack', true]) {
    assert.throws(() => guestPage(template, { Guest }), /PNG/)
  }
})
