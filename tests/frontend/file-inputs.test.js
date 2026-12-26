import assert from 'node:assert/strict'
import test from 'node:test'
import { canAttach, fileFields, fileMessage, fileProblem, transferFiles } from '../../src/desk/fileInputs.js'

const file = { name: '截图.png', size: 100, type: 'image/png' }

test('only explicit uploads or pasted files attach, pasted text remains editable', () => {
  assert.deepEqual(transferFiles({ files: [file] }), [file])
  assert.deepEqual(transferFiles({ items: [{ kind: 'string' }, { kind: 'file', getAsFile: () => file }] }), [file])
  assert.deepEqual(transferFiles({ items: [{ kind: 'string' }] }), [])
  assert.deepEqual(fileFields([]), {})
  assert.equal(fileFields([file]).attachments[0], file)
  assert.equal(fileMessage('  ', []), '')
  assert.equal(fileMessage(' 看图 ', [file]), '看图')
  assert.match(fileMessage('', [file]), /附件/)
})

test('picker enforces attachment limits consistently for drop, paste and browse', () => {
  assert.equal(fileProblem([file, { name: '说明.md', size: 1000 }]), '')
  assert.match(fileProblem([file, { ...file, size: 12 * 1024 * 1024 }]), /12 MB/)
  assert.match(fileProblem(new Array(7).fill(file)), /最多/)
  assert.match(fileProblem([{ ...file, size: 0 }]), /空/)
  assert.match(fileProblem([{ name: 'file.bin', size: 100 }]), /不支持/)
  assert.equal(canAttach('codex') && canAttach('kimi'), true)
  assert.equal(canAttach('multica'), false)
})
