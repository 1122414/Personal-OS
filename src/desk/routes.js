// Historical bookmarks are input only. All destinations live inside the same workbench.
const library = new Set(['records', 'learning', 'intelligence', 'history', 'traces', 'assistant', 'state', 'sources'])
const work = new Set(['tasks', 'review'])

export function destination(page, id) {
  const focus = typeof id === 'string' && /^[\w.-]{1,160}$/.test(id) ? id : ''
  if (library.has(page)) return { view: 'library', tool: page, focus }
  if (work.has(page)) return { view: 'queue', tool: page, focus: id && !focus ? '!' : focus }
  if (page === 'today') return { view: 'todos', tool: 'day', focus: '' }
  if (page === 'projects' || page === 'todos' || page === 'settings') return { view: page, focus }
  return { view: 'work', focus: page === 'desk' ? focus : '' }
}

export function fromHash(hash) {
  const [page, id, anchor] = hash.slice(1).split('/')
  const result = destination(page, id)
  if (page === 'learning' && result.focus && anchor && /^[\w.-]{1,160}$/.test(anchor)) {
    result.anchor = anchor
  }
  return result
}

export function ungrouped(data) {
  // Mission-owned runs have their own safeguards. Never expose a member in the direct dispatch controls.
  const managed = new Set(data.tasks.filter(t => t.mission_id).map(t => t.id))
  return {
    ...data,
    tasks: data.tasks.filter(t => !t.mission_id),
    agent_runs: data.agent_runs.filter(r => !r.mission_id && !managed.has(r.task_id)),
    artifacts: data.artifacts.filter(a => !managed.has(a.task_id)),
  }
}


// A notification may arrive before the next state poll. Only the still-selected link may navigate.
export function taskLink(tool, selection, index) {
  if (!selection || selection === '!' || selection !== tool?.focus) return null
  const task = index.tasks.get(selection)
  if (task && tool.session) return { session: task.id }
  const mission = task?.mission || index.missions.get(selection)
  return mission ? { mission } : null
}
