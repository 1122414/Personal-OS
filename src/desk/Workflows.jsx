import React, { useState } from 'react'
import { people } from './layout'
import { I, Sheet, useDesk } from './parts'
import { inScope, workflowHint, workflowIssue, workflowRows } from './workflowRoutes'

export function SaveWorkflow({ mission }) {
  const { run } = useDesk()
  const [name, setName] = useState('')
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  if (mission.status !== 'Accepted' || mission.trial) return null
  async function save(e) {
    e.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    try {
      const result = await run('save_workflow', { id: mission.id, version: mission.version, name }, { quiet: true })
      if (result) { setSaved(result.message); setOpen(false); setName(''); setError('') }
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <>
    <button className="s-link" onClick={() => setOpen(true)}><I name="plus" size={15}/>保存为协作流程</button>
    {saved && <small role="status">{saved}</small>}
    {open && <Sheet title="保存这次分工" close={() => setOpen(false)}>
      <form className="s-flow-save" onSubmit={save}>
        <p>{mission.project_name} · {people[mission.lead].name}跟进</p>
        <input autoFocus required aria-label="流程名称" placeholder="流程名称，例如 开发与交叉审核" maxLength={32}
          value={name} onChange={e => { setName(e.target.value); setError('') }}/>
        <p className="s-muted">保留角色、通道、模型、强度和返修规则。下次需要重新指定目标、附件和验收条件。不会复用会话、桌面授权或未提交修改。</p>
        {name.trim() && <p>下次说“按「{name.trim()}」流程，处理新的目标”。</p>}
        {error && <p role="alert" className="s-error">{error}</p>}
        <div className="s-end"><button type="submit" disabled={busy || !name.trim()} className="s-btn primary">保存流程</button></div>
      </form>
    </Sheet>}
  </>
}

export function WorkflowDetails({ flow }) {
  const { data } = useDesk()
  return <div className="s-flow-details">
    <small>{workflowHint(flow)}</small>
    {workflowRows(flow, data.runtime.agents).map(([label, value], i) =>
      <div key={i}><b>{label}</b><span>{value}</span></div>)}
  </div>
}

export function WorkflowPicker({ projectId, who, current, select, disabled }) {
  const { data, run } = useDesk()
  const [open, setOpen] = useState(false)
  const [removing, setRemoving] = useState('')
  const [busy, setBusy] = useState(false)
  const rows = inScope(data.settings, projectId, who)
  const chosen = rows.find(row => row.id === current)
  if (!rows.length && !current) return null
  const close = () => { setOpen(false); setRemoving('') }
  async function remove(row) {
    if (busy) return
    setBusy(true)
    try {
      const result = await run('remove_workflow', { id: row.id, project_id: projectId || null })
      if (result) {
        if (current === row.id) select(null)
        setRemoving('')
        if (rows.length === 1) close()
      }
    } finally { setBusy(false) }
  }
  return <>
    <button type="button" className="s-link s-flow-trigger" aria-label="选择协作流程" disabled={disabled}
      title={chosen?.name || '复用已验收的分工'} onClick={() => setOpen(true)}>
      <span>{current ? chosen?.name || '流程已移除' : '流程'}</span><I name="down" size={13}/>
    </button>
    {open && <Sheet title="协作流程" close={close}>
      <p className="s-muted">{data.projects.find(p => p.id === projectId)?.name || '不关联项目'} · {who ? people[who].name + '跟进' : '按保存时的负责人跟进'}。选择后仍需你发送。</p>
      {rows.map(row => {
        const issue = workflowIssue(row, data)
        return <section key={row.id} className="s-flow-option">
          <h3>{row.name}</h3>
          <WorkflowDetails flow={row}/>
          {issue && <p className="s-error">{issue}</p>}
          <div className="s-end">
            {removing === row.id ? <>
              <button type="button" className="s-link" onClick={() => setRemoving('')}>保留</button>
              <button type="button" className="s-btn danger" disabled={busy} onClick={() => remove(row)}>确认移除流程</button>
            </> : <>
              <button type="button" className="s-link danger" onClick={() => setRemoving(row.id)}>移除</button>
              <button type="button" className="s-btn" aria-label={'使用流程 ' + row.name} disabled={busy}
                onClick={() => { select(row); close() }}>使用这个流程</button>
            </>}
          </div>
        </section>
      })}
      {current && <button type="button" className="s-link" onClick={() => { select(null); close() }}>取消套用，保留目标</button>}
    </Sheet>}
  </>
}
