import test from 'node:test'
import assert from 'node:assert/strict'
import { assignmentText, attentionGroups, attentionNote, deliveryBrief, goalTitle, grouping, indexDesk, panes, restoreLayout, unlistedFiles } from '../../src/desk/layout.js'
import { agentNotices } from '../../src/liveRuns.js'

test('task labels retain distinct instructions at the end and never split a code point', () => {
  const base = '检查展览页面在 Mac 和手机上的布局，保留原来的所有样式。\n'
  assert.equal(goalTitle('   晴\n  看地图  '), '晴 看地图')
  assert.match(goalTitle(base + '展示地图', 18), /….*展示地图$/)
  assert.match(goalTitle(base + '隐藏地图', 18), /….*隐藏地图$/)
  assert.equal(goalTitle('甲🌊🌊🌊🌊🌊🌊乙', 6), '甲🌊…🌊🌊乙')
})

const mission = { id: 'a', goal: '改进访客页', peer_assignment: '给两条文案', status: 'Running' }

test('morning deliveries count only pending verified timestamps since 20:00 local time', () => {
  const now = new Date(2026, 2, 1, 8)
  const at = new Date(2026, 1, 28, 20).toISOString()
  const items = ['WaitingInput','Ready','NeedsReview','Blocked','Running','Accepted','Canceled'].map(status =>
    ({ status, evidence: { at } }))
  const brief = deliveryBrief(items, now)
  assert.equal(brief.overnight, 2)
  assert.equal(brief.summary, '1 项待回复 · 1 项检查通过 · 1 项需亲自核对 · 1 项受阻 · 1 项推进中')
  assert.equal(deliveryBrief(items, new Date(2026, 2, 1, 12)).overnight, 0)
  const ready = items[1]
  assert.equal(deliveryBrief([{ ...ready, trial: true }, { status: 'NeedsReview' },
    { ...ready, evidence: { at: new Date(2026, 1, 28, 19, 59).toISOString() } },
    { ...ready, evidence: { at: new Date(2026, 2, 1, 9).toISOString() } }], now).overnight, 0)
})

test('file hints compare explicit relative mentions only when all changed paths were listed', () => {
  const result = '改了 `./src/main.js` 和 `资料/简介.md`，参照 `资料/简介.md`。\n' +
    '`../outside.js` `/root/sample.txt` `https://example.org` `npm test` \n```\n`code.txt`\n```'
  const evidence = { changes: ['src/main.js'], change_count: 1 }
  assert.deepEqual(unlistedFiles({ result, evidence }), ['资料/简介.md'])
  assert.deepEqual(unlistedFiles({ result, evidence: { ...evidence, change_count: 205 } }), [])
  assert.deepEqual(unlistedFiles({ result }), [])
})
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

test('independent work stays separate from registered projects in task and session search', () => {
  const projects = new Map([['named', { name: '不关联项目' }]])
  const items = [{ id: 'a', project_id: null }, { id: 'b' }, { id: 'c', project_id: 'named' }]
  const matches = grouping(items, projects, '不关联项目')
  assert.deepEqual(matches.map(g => g.items.map(t => t.id)), [['a', 'b'], ['c']])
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
test('a goal appears once in the decision list, without inflating automated claims', () => {
  const statuses = ['Running', 'Ready', 'Accepted', 'NeedsReview', 'Paused', 'Blocked', 'WaitingInput', 'WaitingQuota', 'Canceled']
  const groups = attentionGroups(statuses.map(status => ({ ...mission, id: status, status })))
  assert.deepEqual(groups.map(group => group.items.map(m => m.id)),
    [['WaitingInput'], ['Ready', 'NeedsReview'], ['Blocked', 'WaitingQuota']])
  assert.equal(attentionNote({ status: 'WaitingInput', result: '保留哪一个？' }), '保留哪一个？')
  assert.equal(attentionNote({ status: 'WaitingInput', result: '已经排好版。\n沿用海松绿吗？\n等你决定。' }), '沿用海松绿吗？')
  assert.equal(attentionNote({ status: 'WaitingInput', result: '已准备两张。\n请选一张。' }), '请选一张。')
  const evidence = { checks: [{ op: 'switch', passed: true, count: 20 }], change_count: 1 }
  assert.match(attentionNote({ status: 'Ready', repairs: 1, evidence }), /切换 20 次通过 · 返修 1 次 · 1 个文件/)
  assert.equal(attentionNote({ status: 'Ready', evidence: { checks: [] } }), '没有指定自动检查')
  assert.doesNotMatch(attentionNote({ status: 'NeedsReview', evidence }), /通过/)
  assert.equal(attentionNote({ status: 'Blocked', note: '没有收到回复', evidence }), '没有收到回复')
})

test('supervised assignments keep their actual job after an author handoff and repeated review', () => {
  const target = { ...mission, mode: 'supervised', strategy: 'supervised', review_role: 'review_cursor',
    journal: [{ run_id: 'r1', channel: 'codex', revision: 1, job: '恢复按钮' },
      { run_id: 'r2', channel: 'gemini', revision: 1, job: '核对导航' },
      { channel: 'gemini', revision: 1, job: '按反例复测' }] }
  const tasks = [{ id: 'a1', mission_id: 'a', role: 'author_codex' },
    { id: 'a2', mission_id: 'a', role: 'review_gemini' }, { id: 'a3', mission_id: 'a', role: 'inspect_codex' }]
  const index = indexDesk({ ...data, missions: [target], tasks })
  assert.equal(index.tasks.get('a1').title, '前一位作者')
  assert.equal(index.tasks.get('a2').title, '独立复核')
  assert.equal(index.tasks.get('a3').title, '只读排查')
  assert.equal(assignmentText(index.tasks.get('a1'), { role: 'writer', id: 'r1', revision: 1 }), '恢复按钮')
  assert.equal(assignmentText(index.tasks.get('a2'), { id: 'r2', revision: 1 }), '核对导航')
  assert.equal(assignmentText(index.tasks.get('a2'), { id: 'r3', status: 'Running', runtime: 'gemini', revision: 1 }), '按反例复测')
})
