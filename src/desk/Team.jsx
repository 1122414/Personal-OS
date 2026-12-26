import React, { useState } from 'react'
import { choiceLabel } from '../modelChoice'
import { cliLabel, desktopSummary, teamSummary } from './channelStatus'
import { Sheet, useDesk } from './parts'
import NativeAccess from './NativeAccess'

function TeamScope({ agents, project, saved, done }) {
  const { data, run } = useDesk()
  const summary = teamSummary(data, project?.id)
  const [members, setMembers] = useState(saved?.members || [])
  const [adaptive, setAdaptive] = useState(saved?.adaptive ?? true)
  const [chatgpt, setChatgpt] = useState(saved?.codex_chatgpt ?? false)
  const canUseChatGPT = !project && adaptive && members.includes('codex')
  const [busy, setBusy] = useState(false)
  const available = members.length >= (adaptive ? 1 : 2) && members.every(id => agents.some(a => a.id === id && a.available))
  async function apply(next) {
    if (busy) return
    setBusy(true)
    try {
      const result = await run('set_partner_team', { members: next, adaptive, version: saved?.version, confirmed: true,
        codex_chatgpt: canUseChatGPT && chatgpt && next.length > 0,
        project_id: project?.id, project_version: project?.updated_at })
      if (result) done?.()
    } finally { setBusy(false) }
  }
  return <>
    <p className="s-muted">晴和砚共用这份名单，重启后保留。选中的客户端可以收到委派的目标、附件{project && '和项目副本'}，可能消耗订阅额度。原生会话需单独授权。</p>
    {summary.reason && <p className="s-error">{summary.reason}</p>}
    <label className="s-remember"><input type="checkbox" checked={adaptive} disabled={busy}
      onChange={e => setAdaptive(e.target.checked)}/><span>允许持续统筹
      <small>默认 D，按每次回执决定继续、返修或换人。每轮最多 8 次调用，含统筹决策。可用 A 限定一人、B 指定主力、C 指定首步。</small></span></label>
    <div className="s-team-list">
      {agents.map(a => <label key={a.id}>
        <input type="checkbox" checked={members.includes(a.id)} disabled={busy ||
          (!members.includes(a.id) && (!a.available || members.length >= 6))}
          onChange={e => setMembers(e.target.checked ? [...members, a.id] : members.filter(id => id !== a.id))}/>
        <span><b>{a.label}</b><small>{a.id === 'codex' && canUseChatGPT && chatgpt ? '执行前核对 ChatGPT 登录' :
          cliLabel(a, !!data.partner_bridge)}</small></span>
        <small className="s-team-model">{choiceLabel(data.settings.model_defaults?.[a.id], '通道默认')}</small></label>)}
    </div>
    {canUseChatGPT && <label className="s-remember"><input type="checkbox" checked={chatgpt} disabled={busy}
      onChange={e => setChatgpt(e.target.checked)}/><span>Codex 仅使用 ChatGPT 登录
      <small>独立团队的统筹和执行会跳过 Codex 用户配置。无法确认登录时停止。普通私聊和项目设置不受影响。</small></span></label>}
    {members.length < 2 && <p className="s-muted">{adaptive ? '只选一个通道时，无法换人或跨通道复核。' : '一次分工至少需要两个通道。'}</p>}
    <div className="s-row s-team-actions">
      <button className="s-btn primary" disabled={!available || busy} onClick={() => apply(members)}>{saved ? '重新确认范围' : '启用自动分工'}</button>
      {saved ? <button className="s-link" disabled={busy} onClick={() => apply([])}>关闭自动分工</button> :
        <small>当前未启用</small>}
    </div>
    {saved && <p className="s-muted">{summary.ready ? '已确认' : '待确认'} · {summary.names}。更改范围会停止原分工的后续派发。</p>}
  </>
}

export function TeamSheet({ projectId, initialDesktop = false, close }) {
  const { data } = useDesk()
  const [desktop, setDesktop] = useState(() => initialDesktop && !!data.partner_bridge || !!desktopSummary(data.partner_bridge, projectId))
  const project = data.projects.find(p => p.id === projectId && p.status === 'Active')
  const saved = data.settings.partner_teams?.[projectId || 'standalone']
  const agents = data.runtime.agents.filter(a => !a.remote && a.id !== 'claude')
  return <Sheet title={'团队 · ' + (projectId ? project?.name || '项目已变化' : '不关联项目')} close={close}>
    {data.partner_bridge && <div className="s-switches">
      <button aria-pressed={!desktop} onClick={() => setDesktop(false)}>自动启动</button>
      <button aria-pressed={desktop} onClick={() => setDesktop(true)}>桌面接单{data.partner_bridge.enabled &&
        ((data.partner_bridge.project_id || '') === (projectId || '') ? ' · 已授权' : ' · 其他范围')}</button>
    </div>}
    {projectId && !project ? <p className="s-error">请重新选择项目。</p> : <>
      <div hidden={desktop}><TeamScope key={projectId + (saved?.version || '')} {...{ agents, project, saved }} done={close}/></div>
      {data.partner_bridge && <div hidden={!desktop}><NativeAccess key={projectId} initialProject={projectId}/></div>}
    </>}
  </Sheet>
}

export function TeamSettings({ agents }) {
  const { data } = useDesk()
  const [id, change] = useState('')
  const projects = data.projects.filter(p => p.status === 'Active')
  const project = projects.find(p => p.id === id)
  const saved = data.settings.partner_teams?.[id || 'standalone']
  return <details className="s-team-settings">
    <summary>晴和砚的团队 · {Object.values(data.runtime.teams || {}).filter(t => t.valid).length} 个范围已启用</summary>
    <div className="s-row"><label htmlFor="teamScope">适用范围</label>
      <select id="teamScope" value={id} onChange={e => change(e.target.value)}>
        <option value="">不关联项目</option>
        {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></div>
    {(!id || project) && <TeamScope key={id + (saved?.version || '')} {...{ agents, project, saved }}/>}
  </details>
}
