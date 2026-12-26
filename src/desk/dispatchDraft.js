// Sources have independent drafts even when they use the same project. Files live in memory only.
export function dispatchSource(options) {
  if (options.todo) return 'todo:' + options.todo.id
  if (options.recordId) return 'record:' + options.recordId
  if (options.intelligenceId) return 'report:' + options.intelligenceId
  if (options.chatKey) return 'chat:' + options.chatKey
  return 'manual'
}

export function scopeKey(project) {
  return project ? 'project:' + project : 'standalone'
}

export function chatScope(items, owner) {
  if (items['target:' + owner]) return owner + ':mission:' + items['target:' + owner]
  const project = items['selection:' + owner]
  return project ? owner + ':project:' + project : owner
}

export function bindChatTarget(items, owner, target, request) {
  const next = { ...items, ['target:' + owner]: target?.id }
  if (target) {
    const key = chatScope(next, owner)
    next[key] = { ...next[key], target, mode: 'delegate', id: request }
  }
  return next
}

export function selectChatProject(items, owner, projectId, request) {
  const selection = 'selection:' + owner
  if ((items[selection] || '') === projectId) return items
  const next = { ...items, [selection]: projectId }
  const key = chatScope(next, owner)
  if (!next[key]) {
    // The first project selection assigns a fresh, unscoped message. Subsequent switches restore only that project's draft.
    const first = !Object.hasOwn(items, selection) && !items[owner]?.workflow
    next[key] = { ...(first ? items[owner] : {}), projectId, id: request }
    if (first) delete next[owner]
  }
  return next
}

export function updateDispatch(book, source, project, initial, patch) {
  const entry = book[source]
  const key = scopeKey(project)
  const old = entry?.forms[key] || initial
  if (old.pending) return book
  const form = { ...old, request: null, ...patch }
  return { ...book, [source]: { project, forms: { ...entry?.forms, [key]: form } } }
}

export function closeDispatch(book, source, project, request, success) {
  const entry = book[source]
  const key = scopeKey(project)
  const old = entry?.forms[key]
  if (!old || old.pending !== request) return book
  const forms = { ...entry.forms }
  if (success) delete forms[key]
  else forms[key] = { ...old, pending: null }
  const next = { ...book }
  if (!Object.keys(forms).length) delete next[source]
  else next[source] = { ...entry, forms }
  return next
}

// Capture the user's location at submit time. Even a trip away and back supersedes a redirect.
export function navigationIntent() {
  let revision = 0
  return {
    move() { revision++ },
    capture() {
      const from = revision
      return () => revision === from
    },
  }
}
