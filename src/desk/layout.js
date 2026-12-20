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
export const decisions = ['Ready', 'NeedsReview', 'WaitingInput', 'Blocked', 'WaitingQuota']
export const styles = { single: '独立完成', auto: '由负责人安排', pair: '并行协作', review: '独立复核' }
export const short = (text, count = 22) => (text || '').split('\n')[0].slice(0, count)
export const time = value => value?.slice(11, 16) || ''
export const requestId = () => crypto.randomUUID()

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
    const peerTitle = mission?.strategy === 'review' ? '独立复核' : mission?.peer_assignment || '独立建议'
    const title = mission ? short(task.role === 'writer' ? mission.goal : peerTitle, 26) : task.title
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
    const project = projects.get(item.project_id)?.name || '未归类'
    const text = [project, item.title, item.goal, item.mission?.goal, item.agent_id].filter(Boolean).join(' ')
    if (!text.toLowerCase().includes(search.trim().toLowerCase())) continue
    if (!groups.has(item.project_id)) groups.set(item.project_id, { project, items: [] })
    groups.get(item.project_id).items.push(item)
  }
  return [...groups.values()]
}
export function assignmentText(task, run) {
  const goal = task.mission
  if (!goal) return run.message || task.description || task.title
  const message = goal.messages?.find(item => item.revision === run.revision)
  if (run.role === 'writer') return message?.text || goal.goal
  if (message?.target === 'peer') return message.text
  if (run.step === '独立复核') return '根据原目标和验收条件，独立检查这一版交付。'
  return goal.peer_assignment || '从另一个角度检查目标，指出容易遗漏的约束。'
}
export function routeLabel(profile, agents) {
  if (!profile?.selection) return ''
  const { runtime, peer_runtime, mode, model, peer_model } = profile.selection
  const label = (id, name) => [agents.find(a => a.id === id)?.label || id, name].filter(Boolean).join(' ')
  return [styles[mode], label(runtime, model), peer_runtime && label(peer_runtime, peer_model)].filter(Boolean).join(' · ')
}
