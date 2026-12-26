import React, { useEffect, useState } from 'react'
import { choicesFor, effortLabel, emptyChoice, selectEffort } from './modelChoice'
import './model-field.css'

// These calls may contact the CLI's service. Reading a conversation must never start one.
const onDemand = new Set(['cursor', 'workbuddy', 'gemini'])
const catalogCache = new Map()
const CUSTOM = ':custom'
const LOAD = ':load'

function loginHint(runtime) {
  if (runtime === 'cursor') return 'Cursor CLI 认证失败，请在终端运行 cursor-agent login（或 agent login）后重新读取，未切换模型。'
  if (runtime === 'workbuddy') return 'WorkBuddy CLI 认证失败，请在终端执行 /login 后重新读取，未切换模型。'
  if (runtime === 'gemini') return 'Antigravity CLI 认证失败，请在终端重新登录后重新读取，未切换模型。'
  return '客户端认证失败。请在原客户端刷新登录后重新读取，未切换模型。'
}

export default function ModelField({ runtime, ...props }) {
  if (runtime === 'multica') return <span className="muted">由 Multica 智能体决定</span>
  if (!runtime) return null
  return <Picker key={runtime + (props.agent?.stamp || '')} runtime={runtime} {...props}/>
}

function Picker({ runtime, agent, value = emptyChoice, onChange, onLogin, onCatalog, label = '', name, disabled, compact = false, autoLoad = false }) {
  const cacheKey = runtime + ':' + (agent?.stamp || '')
  const [catalog, setCatalog] = useState(() => catalogCache.get(cacheKey) || null)
  const [manual, setManual] = useState(false)
  const [revision, setRevision] = useState(0)
  const [loading, setLoading] = useState(false)
  const [signingIn, setSigningIn] = useState(false)
  const remote = onDemand.has(runtime)
  const canList = runtime !== 'glm' && agent?.available !== false
  function showCatalog(next, force) {
    if (next.models?.length) catalogCache.set(cacheKey, next)
    else if (force || next.issue === 'login') catalogCache.delete(cacheKey)
    setCatalog(next)
  }
  async function signIn() {
    if (loading || signingIn) return
    setSigningIn(true)
    try {
      const result = await onLogin()
      if (result) { showCatalog(result, true); setManual(false) }
    } finally { setSigningIn(false) }
  }
  useEffect(() => {
    const cached = catalogCache.get(cacheKey)
    if (!canList) return
    if (remote && !revision && (!autoLoad || cached)) return
    const controller = new AbortController()
    const force = revision > 0
    setLoading(true)
    fetch('/api/agent_models?runtime=' + encodeURIComponent(runtime) + (force ? '&refresh=1' : ''),
      { signal: controller.signal, cache: 'no-store' })
      .then(response => response.ok ? response.json() : null)
      .then(result => {
        if (controller.signal.aborted) return
        showCatalog(result || {}, force)
        if (remote && result) onCatalog?.().catch(() => {})
      })
      .catch(() => { if (!controller.signal.aborted) setCatalog({}) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [runtime, cacheKey, remote, canList, autoLoad, revision, onCatalog])

  const { model = '', effort = '' } = value
  const { current, models, efforts } = choicesFor(runtime, value, catalog, agent)
  const refresh = () => setRevision(n => n + 1)
  const fallback = models.find(m => m.id === catalog?.default)
  const modelDefault = fallback?.label || catalog?.default
  const unknown = !!effort && !efforts.includes(effort)
  const shouldRead = remote && !catalog
  const noLevels = runtime === 'cursor' && !model ? '先选模型' : '由模型决定'
  function pick(id) {
    if (id === LOAD) return refresh()
    if (id === CUSTOM) { setManual(true); return }
    onChange({ model: id, effort: '' })
  }
  return <span className={'model-fields' + (compact ? ' compact' : '')}>
    <span className="model-cell">
      {!compact && <span className="model-caption">模型</span>}
      <span className="model-select">
        {manual ? <input autoFocus aria-label={label + '模型 ID'} maxLength={100} disabled={disabled}
          value={model} placeholder="模型 ID，留空用默认" onChange={e => onChange({ model: e.target.value, effort: '' })}/> :
          <select aria-label={label + '模型'} disabled={disabled} value={model} title={model || modelDefault || '使用客户端默认模型'}
            onChange={e => pick(e.target.value)}>
            <option value="">{loading && !models.length ? '正在读取模型…' : modelDefault ? '默认 · ' + modelDefault : '默认模型'}</option>
            {model && !current && <option value={model}>{model}</option>}
            {models.map(m => <option key={m.id} value={m.id}>{m.label || m.id}</option>)}
            {remote && canList && <option disabled={loading || signingIn} value={LOAD}>{loading ? '正在读取…' : '从客户端读取模型…'}</option>}
            <option value={CUSTOM}>输入模型 ID…</option>
          </select>}
        {manual ? <button className="model-read" type="button" onClick={() => setManual(false)} aria-label={label + '返回模型列表'}>列表</button> :
          canList && (remote || !compact || !models.length) && <button className="model-read" type="button" disabled={disabled || loading || signingIn}
            aria-label={label + (shouldRead ? '读取模型' : '刷新模型')}
            title={remote ? '向客户端重新读取可选模型（强制刷新）' : '重新读取本机模型配置'} onClick={refresh}>
            {loading ? '…' : shouldRead || !models.length ? '读取模型' : <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M20.5 11A8.5 8.5 0 1 0 19 17M20.5 4.5V11H14"/></svg>}
          </button>}
      </span>
    </span>
    <span className="model-cell">
      {!compact && <span className="model-caption">思考强度</span>}
      <select disabled={disabled || (!efforts.length && !effort)} value={effort} aria-label={label + '思考强度'}
        title={!efforts.length ? noLevels : '思考强度 · 默认沿用客户端配置'} onChange={e => onChange(selectEffort(runtime, value, catalog, e.target.value))}>
        <option value="">{loading && !efforts.length ? '读取中…' : efforts.length || effort ? '默认强度' : noLevels}</option>
        {unknown && <option value={effort} disabled>{effortLabel(effort)}{loading ? '' : ' · 待核对'}</option>}
        {efforts.map(level => <option key={level} value={level}>{effortLabel(level)}</option>)}
      </select>
    </span>
    {name && <><input type="hidden" name={name} value={model}/><input type="hidden" name="effort" value={effort}/></>}
    {onLogin && <small>
      <button className="s-btn" type="button" disabled={disabled || loading || signingIn} onClick={signIn}>
        {signingIn ? '等待浏览器确认…' : '重新登录 Cursor 并读取模型'}
      </button>{' '}仅登录命令行并复查清单，不派发任务。
    </small>}
    {catalog && !loading && !signingIn && !models.length && <small role="status">{catalog.issue === 'login'
      ? loginHint(runtime) : runtime === 'cursor' ? '未读到模型，暂时无法确认命令行认证。请重试或使用桌面接单。' : '未读到模型，可输入模型 ID 或使用默认。'}</small>}
    {unknown && !loading && <small role="status">此档位需要重新确认，请刷新模型或选择默认强度。</small>}
  </span>
}
