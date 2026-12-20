import test from 'node:test'
import assert from 'node:assert/strict'
import { assignmentText, grouping, indexDesk, panes, restoreLayout } from '../../src/desk/layout.js'
import { agentNotices } from '../../src/liveRuns.js'

const mission = { id: 'a', goal: '改进访客页', peer_assignment: '给两条文案', status: 'Running' }
const data = {
  projects: [{ id: 'x', name: '三天世界' }, { id: 'y', name: '三天世界' }],
  missions: [mission],
  tasks: [
    { id: 'a1', project_id: 'x', mission_id: 'a', role: 'writer', agent_id: 'Codex' },
    { id: 'a2', project_id: 'x', mission_id: 'a', role: 'peer', agent_id: 'Kimi' },
    { id: 'b', project_id: 'y', title: '访客须知' },
    { id: 'gone', project_id: 'x', title: '跳过', archived_at: '2026' },
  ],
  agent_runs: [{ id: 'r', task_id: 'a1', mission_id: 'a', status: 'Running' }],
}

test('layout restore drops missing or duplicate sessions, clamps widths and tolerates corrupt values', () => {
  const { tasks } = indexDesk(data)
  assert.deepEqual(restoreLayout({ ids: ['gone', 'a1', 'a1', 'a2', 'b'], active: 'x', ratio: -1 }, tasks),
    { ids: ['a1', 'a2'], active: 'a1', ratio: 32, zoom: false })
  assert.equal(restoreLayout({ ids: 'old', ratio: '60' }, tasks).ratio, 50)
  assert.equal(restoreLayout(null, tasks).ids.length, 0)
})

test('workbench swaps panes, focuses one, keeps its identity and never duplicates a task', () => {
  let value = restoreLayout({ ids: ['a1'], ratio: 40 }, indexDesk(data).tasks)
  const apply = action => { value = panes(value, action) }
  apply({ type: 'select', id: 'a2', alongside: true })
  apply({ type: 'swap' })
  assert.deepEqual(value, { ids: ['a2', 'a1'], active: 'a2', ratio: 60, zoom: false })
  apply({ type: 'zoom' })
  apply({ type: 'select', id: 'a1' })
  assert.equal(value.zoom, true)
  assert.deepEqual(value.ids, ['a2', 'a1'])
  apply({ type: 'select', id: 'b' })
  assert.deepEqual(value.ids, ['a2', 'b'])
  apply({ type: 'close', id: 'b' })
  assert.equal(value.active, 'a2')
  assert.equal(value.zoom, false)
  apply({ type: 'pair', ids: ['a1', 'a1'] })
  assert.deepEqual(value.ids, ['a1'])
})

test('same name projects remain separate and a goal finds the two related sessions', () => {
  const { tasks, projects } = indexDesk(data)
  const found = query => grouping([...tasks.values()], projects, query)
  assert.equal(found('三天世界').length, 2)
  assert.deepEqual(found('访客页')[0].items.map(t => t.title), ['改进访客页', '给两条文案'])
  assert.equal(found('kimi')[0].items[0].id, 'a2')
  assert.equal(tasks.get('a1').runs[0].id, 'r')
  assert.equal(tasks.get('b').mission, undefined)
})

test('synthesis shows the user goal or correction, separate from internal context', () => {
  const task = { mission: { ...mission, messages: [{ revision: 2, target: 'goal', text: '保留旧布局' }] } }
  const run = { role: 'writer', step: '整合独立建议', message: '原始参考资料', revision: 1 }
  assert.equal(assignmentText(task, run), mission.goal)
  assert.equal(assignmentText(task, { ...run, revision: 2 }), '保留旧布局')
  assert.equal(assignmentText(task, { ...run, role: 'peer' }), mission.peer_assignment)
  assert.equal(assignmentText({}, run), '原始参考资料')
})

test('only one terminal notice per mission, no intermediate worker alerts', () => {
  const intermediate = { ...data, agent_runs: [{ ...data.agent_runs[0], status: 'Finished' }] }
  assert.deepEqual(agentNotices(data, intermediate), [])
  const final = { ...intermediate, missions: [{ ...mission, status: 'Ready', note: '核对副本' }] }
  assert.deepEqual(agentNotices(data, final), [{ taskId: 'a', title: mission.goal, body: '核对副本' }])
  assert.deepEqual(agentNotices(final, final), [])
  assert.deepEqual(agentNotices(null, final), [])
})
