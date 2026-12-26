export const emptyChoice = { model: '', effort: '' }

export function modelChoice(source) {
  return { model: source?.model || '', effort: source?.effort || '' }
}

export function modelDefault(settings, runtime) {
  return modelChoice(settings?.model_defaults?.[runtime])
}

export function effortLabel(level) {
  if (!level) return ''
  return ({ xhigh: 'XHigh', persistent: 'Persistent' })[level] || level[0].toUpperCase() + level.slice(1)
}

export function choiceLabel(source, fallback = '') {
  return [source?.model || fallback, effortLabel(source?.effort)].filter(Boolean).join(' · ')
}

export function choicesFor(runtime, value, catalog, agent) {
  const models = [...new Map((catalog?.models || []).map(m => [m.id, m])).values()]
  const current = models.find(m => m.id === (value.model || catalog?.default))
  const embedded = runtime === 'cursor' && (!value.model || /[[,](reasoning_)?effort=/.test(value.model))
  const efforts = embedded ? [] : current?.efforts || catalog?.efforts || agent?.efforts || []
  return { models, current, efforts }
}

export function selectEffort(runtime, value, catalog, level) {
  const pin = level && ['codex', 'kimi'].includes(runtime)
  return { model: value.model || (pin && catalog?.default) || '', effort: level }
}

export function routeChoices(mode, main, peer, planner) {
  return {
    ...modelChoice(main),
    ...(mode === 'single' ? {} : { peer_model: peer.model, peer_effort: peer.effort }),
    ...(mode === 'auto' ? { planner_model: planner.model, planner_effort: planner.effort } : {}),
  }
}
