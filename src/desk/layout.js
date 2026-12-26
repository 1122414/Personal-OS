import { effortLabel } from '../modelChoice.js'

export const people = { qing: { name: '晴', alias: '海风' }, yan: { name: '砚', alias: '观潮' } }
export const other = key => key === 'yan' ? 'qing' : 'yan'
export const labels = {
  Preparing: '准备副本', Planning: '正在分工', Running: '进行中', Verifying: '核对成果',
  Paused: '已暂停', Canceled: '已取消', Ready: '等你验收', NeedsReview: '需你判断',
  Blocked: '需要处理', WaitingInput: '等你回复', WaitingQuota: '等待额度', Accepted: '已验收',
  Review: '待验收', Done: '已完成', Inbox: '未派出', Planned: '待开始', Finished: '已返回',
  Interrupted: '已中断', Failed: '未完成',
}
export const live = ['Preparing', 'Planning', 'Running', 'Verifying']
const pendingSections = [
  { title: '需要你回复', states: ['WaitingInput'] },
  { title: '等你验收', states: ['Ready', 'NeedsReview'] },
  { title: '暂时停下了', states: ['Blocked', 'WaitingQuota'] },
]
export const decisions = pendingSections.flatMap(group => group.states)

export function attentionGroups(missions) {
  return pendingSections.map(({ title, states }) => ({
    title, items: missions.filter(item => states.includes(item.status)),
  })).filter(group => group.items.length)
}

export function deliveryBrief(missions, now = new Date()) {
  const pending = missions.filter(m => decisions.includes(m.status))
  const since = new Date(now)
  since.setDate(since.getDate() - 1)
  since.setHours(20, 0, 0, 0)
  const morning = now.getHours() >= 5 && now.getHours() < 12
  const overnight = morning ? pending.filter(item => {
    if (item.trial || !['Ready', 'NeedsReview'].includes(item.status)) return false
    const at = Date.parse(item.evidence?.at)
    return at >= since.getTime() && at <= now.getTime()
  }).length : 0
  const categories = [
    [['WaitingInput'], '项待回复'], [['Ready'], '项检查通过'], [['NeedsReview'], '项需亲自核对'],
    [['WaitingQuota', 'Blocked'], '项受阻'], [live, '项推进中'],
  ]
  const summary = categories.map(([states, label]) => {
    const count = missions.filter(m => states.includes(m.status)).length
    return count ? count + ' ' + label : ''
  }).filter(Boolean).join(' · ')
  return { overnight, summary }
}

// Only compare explicitly formatted relative filenames. Text is never a path to open.
export function unlistedFiles(mission) {
  const { result, evidence } = mission
  if (!result || !evidence?.changes || evidence.changes.length < evidence.change_count) return []
  const listed = new Set(evidence.changes)
  const absent = new Set()
  const inline = /\x60([^\x60\n]{1,256})\x60/g
  const file = /^(?:[\p{L}\p{N}_-][\p{L}\p{N}_. -]*\/)*[\p{L}\p{N}_-][\p{L}\p{N}_. -]*\.[a-z][a-z0-9]{0,11}$/iu
  for (const [, raw] of result.replace(/\x60\x60\x60[\s\S]*?(?:\x60\x60\x60|$)/g, '').matchAll(inline)) {
    const path = raw.replace(/^\.\//, '')
    if (file.test(path) && !listed.has(path)) absent.add(path)
    if (absent.size === 5) break
  }
  return [...absent]
}

export function attentionNote(mission) {
  if (mission.status === 'WaitingInput') {
    const lines = (mission.result || '').split('\n').map(line => line.trim()).filter(Boolean)
    return lines.reverse().find(line => /[?？]/.test(line)) || lines[0] || mission.note
  }
  if (mission.status !== 'Ready' && mission.status !== 'NeedsReview') return mission.note
  const evidence = mission.evidence
  if (!evidence || mission.status === 'NeedsReview') {
    return evidence?.review?.reason || (evidence?.checks?.length ? '还缺独立复核结论，请亲自核对。' : '没有指定自动检查，请亲自核对成果。')
  }
  const switched = evidence.checks.find(c => c.op === 'switch' && c.passed)
  const parts = [switched ? '连续切换 ' + switched.count + ' 次通过' :
    evidence.checks.length ? evidence.checks.length + ' 项检查通过' : '没有指定自动检查']
  if (evidence.review?.verdict === 'pass') parts.push('独立复核通过')
  if (mission.repairs) parts.push('返修 ' + mission.repairs + ' 次')
  if (evidence.change_count) parts.push(evidence.change_count + ' 个文件有改动')
  return parts.join(' · ')
}
export const styles = { supervised: '持续统筹', smart: '自动分工', team: '多人分工', single: '独立完成', auto: '由负责人安排', pair: '并行协作', review: '独立复核' }
export const short = (text, count = 22) => (text || '').split('\n')[0].slice(0, count)
export const time = value => value?.slice(11, 16) || ''
export const requestId = () => crypto.randomUUID()

// The last line often distinguishes two assignments with the same introduction.
export function goalTitle(text, limit = 44) {
  const goal = (text || '').trim().replace(/\s+/gu, ' ')
  const chars = Array.from(goal)
  if (chars.length <= limit) return goal
  const tail = Math.floor(limit / 2)
  const first = chars.slice(0, limit - tail - 1).join('').trimEnd()
  const last = chars.slice(-tail).join('').trimStart()
  const clause = last.split(/[。！？]/u).at(-1).trim()
  return first + '…' + (clause.length >= 6 ? clause : last)
}

export function indexDesk(data) {
  const projects = new Map(data.projects.map(item => [item.id, item]))
  const missions = new Map(data.missions.map(item => [item.id, item]))
  const runs = new Map()
  for (const entry of data.agent_runs) {
    if (!runs.has(entry.task_id)) runs.set(entry.task_id, [])
    runs.get(entry.task_id).push(entry)
  }
  const tasks = new Map()
  for (const task of data.tasks) {
    if (task.archived_at) continue
    const mission = missions.get(task.mission_id)
    const review = mission?.strategy === 'review' || (task.role && mission?.review_role === task.role) || task.role?.startsWith('review_')
    const peerTitle = review ? '独立复核' : task.role?.startsWith('author_') ? '前一位作者' :
      task.role?.startsWith('inspect_') ? '只读排查' : mission?.assignments?.[task.role] || mission?.peer_assignment || '独立建议'
    const title = mission ? goalTitle(task.role === 'writer' ? mission.goal : peerTitle, 26) : task.title
    tasks.set(task.id, { ...task, title, mission, runs: runs.get(task.id) || [] })
  }
  return { projects, missions, tasks }
}

export function restoreLayout(saved, tasks) {
  const ids = Array.isArray(saved?.ids) ? [...new Set(saved.ids.filter(id => tasks.has(id)))].slice(0, 2) : []
  const ratio = Number.isFinite(saved?.ratio) ? Math.max(32, Math.min(68, saved.ratio)) : 50
  return { ids, active: ids.includes(saved?.active) ? saved.active : ids[0], ratio, zoom: false }
}

export function panes(state, action) {
  const { ids, active } = state
  if (action.type === 'pair') {
    const next = [...new Set(action.ids.filter(Boolean))].slice(0, 2)
    return { ...state, ids: next, active: next.includes(action.active) ? action.active : next[0], zoom: false }
  }
  if (action.type === 'close') {
    const next = ids.filter(id => id !== action.id)
    return { ...state, ids: next, active: next[0], zoom: false }
  }
  if (action.type === 'resize') return { ...state, ratio: Math.min(68, Math.max(32, action.ratio)) }
  if (action.type === 'swap') return { ...state, ids: [...ids].reverse(), ratio: 100 - state.ratio }
  if (action.type === 'zoom') return { ...state, zoom: !state.zoom, active: action.id || active }
  if (action.type === 'select') {
    const next = [...ids]
    if (!next.includes(action.id)) {
      if (action.alongside && active) return { ...state, ids: [active, action.id], active: action.id, zoom: false }
      next[Math.max(0, ids.indexOf(active))] = action.id
    }
    return { ...state, ids: next, active: action.id }
  }
  return state
}

export function grouping(items, projects, search) {
  const groups = new Map()
  for (const item of items) {
    const project = item.project_id == null ? '不关联项目' : projects.get(item.project_id)?.name || '未归类'
    const text = [project, item.title, item.goal, item.mission?.goal, item.agent_id].filter(Boolean).join(' ')
    if (!text.toLowerCase().includes(search.trim().toLowerCase())) continue
    const key = item.project_id ?? null
    if (!groups.has(key)) groups.set(key, { project, items: [] })
    groups.get(key).items.push(item)
  }
  return [...groups.values()]
}
export function assignmentText(task, run) {
  const goal = task.mission
  if (!goal) return run.message || task.description || task.title
  if (goal.mode === 'supervised') {
    const row = goal.journal?.find(item => item.run_id === run.id && item.revision === run.revision)
    if (row?.job) return row.job
    const pending = goal.journal?.at(-1)
    if (run.status === 'Running' && !pending?.run_id && pending?.channel === run.runtime &&
      pending?.revision === run.revision && pending?.job) return pending.job
  }
  const message = goal.messages?.find(item => item.revision === run.revision)
  if (run.role === 'writer') return message?.text || goal.goal
  if (message && message.target === run.role) return message.text
  if (run.step === '独立复核') return '根据原目标和验收条件，独立检查这一版交付。'
  return goal.assignments?.[run.role] || goal.peer_assignment || '从另一个角度检查目标，指出容易遗漏的约束。'
}
export function routeLabel(profile, agents) {
  if (!profile?.selection) return ''
  const { runtime, peer_runtime, mode, model, peer_model, planner_model, effort, peer_effort, planner_effort } = profile.selection
  const label = (id, name, level) => [agents.find(a => a.id === id)?.label || id, name, effortLabel(level)].filter(Boolean).join(' ')
  return [styles[mode], label(runtime, model, effort), peer_runtime && label(peer_runtime, peer_model, peer_effort),
    ...(profile.selection.members || []).map(m => label(m.runtime, m.model, m.effort)),
    planner_model && label('负责人', planner_model, planner_effort)].filter(Boolean).join(' · ')
}
