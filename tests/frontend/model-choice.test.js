import test from 'node:test'
import assert from 'node:assert/strict'
import { choicesFor, choiceLabel, modelChoice, modelDefault, routeChoices, selectEffort } from '../../src/modelChoice.js'
import { routeLabel } from '../../src/desk/layout.js'
import { EMPTY_DRAFT, learningDraftReducer } from '../../src/learning/state.js'

const catalog = {
  default: 'astra',
  models: [
    { id: 'astra', efforts: ['low', 'high', 'max', 'ultra', 'persistent'] },
    { id: 'sol', efforts: ['low', 'high'] },
    { id: 'fast', efforts: [] },
  ],
}
const main = { model: 'astra', effort: 'persistent' }
const peer = { model: 'k3', effort: 'max' }
const planner = { model: 'sol', effort: 'high' }

test('a delayed learning answer cannot clear a newly selected level', () => {
  const pending = learningDraftReducer({ ...EMPTY_DRAFT, text: 'one' }, { type: 'sending', requestId: 'first' })
  const next = learningDraftReducer(pending, { type: 'choice', choice: main })
  const settled = learningDraftReducer(next, { type: 'settled', revision: pending.revision, saved: true })
  assert.deepEqual(settled.choice, main)
  assert.equal(settled.requestId, null)
  assert.equal(settled.text, 'one')
})

test('explicit effort pins the advertised default, changing to a smaller model drops unsupported levels', () => {
  assert.deepEqual(selectEffort('codex', modelChoice(), catalog, 'persistent'), main)
  assert.deepEqual(selectEffort('codex', modelChoice(), catalog, ''), modelChoice())
  assert.deepEqual(choicesFor('codex', { model: 'sol' }, catalog).efforts, ['low', 'high'])
  assert.deepEqual(choicesFor('kimi', { model: 'fast' }, catalog, { efforts: ['max'] }).efforts, [])
  assert.deepEqual(choicesFor('codex', { model: 'private' }, catalog).efforts, [])
})

test('on-demand CLI selection works offline without merging an embedded Cursor effort', () => {
  const cli = { efforts: ['low', 'high'] }
  assert.deepEqual(choicesFor('cursor', modelChoice(), null, cli).efforts, [])
  assert.deepEqual(choicesFor('cursor', { model: 'm[effort=high]' }, null, cli).efforts, [])
  assert.deepEqual(choicesFor('cursor', { model: 'm[context=1m]' }, null, cli).efforts, cli.efforts)
  assert.deepEqual(choicesFor('workbuddy', modelChoice(), null, cli).efforts, cli.efforts)
})

test('independent defaults are copied, inactive roles do not enter a request or saved profile', () => {
  const settings = { model_defaults: { codex: main, kimi: peer } }
  const picked = modelDefault(settings, 'codex')
  picked.effort = 'low'
  assert.equal(settings.model_defaults.codex.effort, 'persistent')
  assert.deepEqual(modelDefault(settings, 'other'), { model: '', effort: '' })
  assert.deepEqual(routeChoices('single', main, peer, planner), main)
  const pair = { ...main, peer_model: 'k3', peer_effort: 'max' }
  for (const mode of ['pair', 'review']) assert.deepEqual(routeChoices(mode, main, peer, planner), pair)
  assert.deepEqual(routeChoices('auto', main, peer, planner), { ...pair, planner_model: 'sol', planner_effort: 'high' })
})

test('saved roles and individual run history show the exact effort alongside the model', () => {
  const selection = { mode: 'auto', runtime: 'codex', peer_runtime: 'kimi', ...routeChoices('auto', main, peer, planner) }
  const label = routeLabel({ selection }, [{ id: 'codex', label: 'Codex' }, { id: 'kimi', label: 'Kimi' }])
  assert.match(label, /Codex astra Persistent · Kimi k3 Max · 负责人 sol High/)
  assert.equal(choiceLabel({ model: 'demo', effort: 'xhigh' }), 'demo · XHigh')
  assert.equal(choiceLabel({}, '沿用通道'), '沿用通道')
})
