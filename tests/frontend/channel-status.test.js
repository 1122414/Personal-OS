import assert from 'node:assert/strict'
import test from 'node:test'
import { channelFacts, channelLabel, cliLabel, currentProgress, desktopSummary, nativeLabel, requiredChannels, teamSummary, watchLabel } from '../../src/desk/channelStatus.js'

test('channel details separate current activity, historical CLI receipts and scoped pickup status', () => {
  const agent = { id: 'cursor', available: true, running_count: 2, last_response_at: '2026-11-01T07:30',
    last_model: 'sample', catalog_check: { count: 3 } }
  const grant = { enabled: true, project_id: 'a', native: ['cursor'], presence: { cursor: { state: 'offered' } } }
  assert.deepEqual(channelFacts(agent, grant, 'b').facts, ['2 个任务正在执行', '已读取 3 个模型', '上次返回 · sample'])
  assert.equal(channelFacts(agent, grant, 'b').native, '')
  const denied = channelFacts({ ...agent, login_needed: true, catalog_denied: true }, grant, 'a')
  assert.match(denied.primary, /认证失败/)
  assert.doesNotMatch(denied.facts.join(''), /已读取/)
  assert.match(denied.native, /桌面已授权 · 待领取/)
})

test('desktop grants show actual pickup status only in their own scope; CLI errors stay visible', () => {
  const access = { enabled: true, project_id: 'one', native: ['cursor', 'antigravity'], leads: ['yan'],
    presence: { cursor: { state: 'unseen' }, antigravity: { state: 'offered' } } }
  assert.equal(desktopSummary(access, ''), null)
  assert.equal(desktopSummary(access, 'two'), null)
  assert.equal(desktopSummary(access, 'one', 'yan').label, 'Antigravity · 待领取')
  assert.equal(desktopSummary(access, 'one', 'qing').usable, false)
  access.mission_id = 'running'
  assert.equal(desktopSummary(access, 'one', 'yan').usable, false)
  const cursor = { available: true, catalog_denied: true, last_response_at:'2026-10-01', native_status: { can_claim:true, state:'claimed' } }
  assert.match(channelLabel(cursor), /已接手/)
  assert.match(cliLabel(cursor), /认证失败/)
})

test('only required CLI roles prevent submission, including a fixed repairer and excluding native routes', () => {
  const draft = { mode:'native', authority:'C', initial:'review', first:'gemini', fixBy:'cursor', planner:{runtime:'codex'} }
  const pool = [{id:'gemini'}, {id:'cursor'}]
  assert.deepEqual(requiredChannels(draft, pool, { native:['antigravity'] }), ['cursor'])
  assert.deepEqual(requiredChannels(draft, pool, { native:['antigravity','cursor'] }), [])
  assert.deepEqual(requiredChannels({ ...draft, mode:'supervised', authority:'D' }, pool), ['codex'])
  assert.deepEqual(requiredChannels({ ...draft, mode:'supervised', authority:'D' }, [{id:'cursor'}]), ['cursor','codex'])
  assert.deepEqual(requiredChannels({mode:'review',runtime:'codex', peer:'cursor'}), ['codex','cursor'])
})

test('command, authentication, chat and actual delivery remain distinct', () => {
  const agent = { available: true }
  assert.match(channelLabel(agent), /未验证登录/)
  assert.match(channelLabel({ ...agent, login_check: { state: 'reported' } }), /待验证执行/)
  assert.match(channelLabel({ ...agent, last_chat_at: 'today' }), /对话已返回/)
  agent.last_response_at = '2026-12-20T08:23'
  assert.match(channelLabel(agent), /任务已返回 · 2026-12-20 08:23/)
  assert.match(channelLabel({ ...agent, login_needed: true }), /登录失效/)
  assert.match(channelLabel({ ...agent, last_failure: 'model' }), /未成功/)
  assert.notEqual(nativeLabel('seen'), nativeLabel('polling'))
  assert.notEqual(nativeLabel('polling'), nativeLabel('claimed'))
  assert.match(nativeLabel('stale'), /无联系/)
})

test('a reported login cannot hide rejected Cursor model access or an active native route', () => {
  const refused = { id:'cursor', available:true, login_needed:true, catalog_denied:true, login_check:{ state:'reported' } }
  assert.match(channelLabel(refused), /模型清单认证失败/)
  assert.match(channelLabel({ id:'gemini', available:false, native_status:{ can_claim:true, state:'polling' } }), /等待分工/)
  assert.match(channelLabel({ ...refused, native_status:{ can_claim:true, state:'claimed' } }), /已接手/)
  assert.match(channelLabel({ id:'gemini', available:false }), /命令/)
  assert.match(channelLabel({ id:'gemini', available:false }, true), /桌面接单/)
  assert.match(channelLabel({ available:true, catalog_check:{count:1}, login_check:{state:'reported'} }), /已读取模型/)
  assert.match(channelLabel({ id:'kimi', available:true, last_failure:'storage' }), /文件访问受限/)
})

test('team status is scoped and stale confirmations cannot look enabled', () => {
  const data = {
    settings: { partner_teams: { standalone: { members: ['kimi'], adaptive: true } } },
    runtime: { agents: [{ id: 'kimi', label: 'Kimi' }], teams: { standalone: { valid: true } } },
  }
  assert.equal(teamSummary(data, '').label, '统筹 D · Kimi')
  assert.equal(teamSummary(data, 'project').ready, false)
  data.runtime.agents[0].login_needed = true
  assert.match(teamSummary(data).label, /检查登录/)
  data.runtime.teams.standalone = { valid: false, reason: 'changed' }
  assert.equal(teamSummary(data).ready, false)
  assert.equal(teamSummary(data).reason, 'changed')
})

test('standalone ChatGPT selection is visible and separate from normal channel login', () => {
  const data = {
    settings: { partner_teams: { standalone: { members: ['codex'], adaptive: true, codex_chatgpt: true } } },
    runtime: { agents: [{ id: 'codex', label: 'Codex', login_needed: true }], teams: { standalone: { valid: true } } },
  }
  assert.equal(teamSummary(data).label, '统筹 D · Codex (ChatGPT)')
  assert.equal(teamSummary(data, 'separate').ready, false)
})

test('a reminder is never displayed as a completed delivery or an extra launch', () => {
  const run = { status: 'Running', reminder_at: 'now' }
  assert.match(watchLabel(run), /未重复派发/)
  run.transport = 'mcp'
  assert.match(watchLabel(run), /尚未接手/)
  run.process_started_at = 'now'
  assert.match(watchLabel(run), /等待客户端读取/)
  assert.match(watchLabel({ ...run, reminder_at: null, progress: 'checking', progress_at: 'now' }), /核验中/)
  assert.equal(watchLabel({ ...run, status: 'Finished' }), '')
  Object.assign(run, { mission_id: 'm', revision: 2, agent_id: 'Cursor' })
  const mission = { id: 'm', status: 'Running', revision: 2 }
  const source = [run, { ...run, revision: 1 }, { ...run, mission_id: 'n' }]
  assert.equal(currentProgress(mission, source), 'Cursor · ' + watchLabel(run))
  assert.equal(currentProgress({ ...mission, pending_update: {} }, source), '')
  assert.equal(currentProgress({ ...mission, status: 'Paused' }, source), '')
})
