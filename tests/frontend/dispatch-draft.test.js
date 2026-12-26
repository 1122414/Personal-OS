import test from 'node:test'
import assert from 'node:assert/strict'
import { chatScope, closeDispatch, dispatchSource, navigationIntent, scopeKey, selectChatProject, updateDispatch } from '../../src/desk/dispatchDraft.js'

const blank = { files: [], checks: [], pending: null, mode: 'single' }
const a = { files: [{ name: 'a.txt' }], checks: [{ path: 'a.md' }], mode: 'pair',
  peerAssignment: 'A only', takeover: true, grantId: 'grant-a', member: 'A' }

test('B01/B02 dispatch fields stay with source and project across A, B and standalone', () => {
  const sources = [{}, { todo: { id: '1' } }, { recordId: '1' }, { intelligenceId: '1' }, { chatKey: '1' }].map(dispatchSource)
  assert.equal(new Set(sources).size, sources.length)
  let book = updateDispatch({}, 'manual', 'A', blank, a)
  for (const project of ['B', '']) {
    book = updateDispatch(book, 'manual', project, blank, { goal: project })
    assert.deepEqual(book.manual.forms[scopeKey(project)], { ...blank, goal: project, request: null })
  }
  assert.equal(book.manual.forms[scopeKey('A')].files, a.files)
  book = updateDispatch(book, sources[1], 'A', blank, { goal: 'todo' })
  assert.deepEqual(book[sources[1]].forms[scopeKey('A')].files, [])
  book = closeDispatch(book, 'manual', 'A', null, true)
  assert.equal(book.manual.forms[scopeKey('A')], undefined)
  assert.equal(book.manual.forms[scopeKey('B')].goal, 'B')
})

test('B01 private attachments and message choices stay with the selected project and owner', () => {
  const owner = 'private:qing'
  const initial = { text: 'first', files: a.files, choice: 'kimi' }
  let items = selectChatProject({ [owner]: initial }, owner, 'A', 'one')
  assert.equal(items[chatScope(items, owner)].text, 'first')
  items = selectChatProject(items, owner, 'B', 'two')
  assert.deepEqual(items[chatScope(items, owner)], { id: 'two', projectId: 'B' })
  assert.equal(items[chatScope(items, 'private:yan')], undefined)
  items = selectChatProject(items, owner, '', 'three')
  assert.equal(items[owner].files, undefined)
  items = selectChatProject(items, owner, 'A', 'four')
  assert.deepEqual(items[chatScope(items, owner)], { ...initial, projectId: 'A', id: 'one' })
})

test('B02 retries keep the request key until edited and cannot clear another attempt', () => {
  const req = { id: 'submit-1', body: 'body' }
  let book = updateDispatch({}, 'manual', 'A', blank, { ...a, request: req, pending: req.id })
  assert.equal(updateDispatch(book, 'manual', 'A', blank, {}), book)
  assert.equal(closeDispatch(book, 'manual', 'A', 'stale', true), book)
  book = closeDispatch(book, 'manual', 'A', req.id, false)
  assert.equal(book.manual.forms[scopeKey('A')].request, req)
  book = updateDispatch(book, 'manual', 'A', blank, { files: [{ name: 'a.txt' }] })
  assert.equal(book.manual.forms[scopeKey('A')].request, null)
  assert.equal(closeDispatch(book, 'manual', 'A', req.id, true), book)
})

test('B03 late results cannot take over after navigation, including a round trip', () => {
  const intent = navigationIntent()
  const active = intent.capture()
  assert.ok(active())
  intent.move()
  assert.ok(!active())
  const other = intent.capture()
  intent.move()
  assert.ok(!active() && !other())
  assert.ok(intent.capture()())
})
