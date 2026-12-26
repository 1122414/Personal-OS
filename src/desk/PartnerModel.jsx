import React, { useState } from 'react'
import ModelField from '../ModelField'
import { choiceLabel, modelDefault } from '../modelChoice'
import { people } from './layout'
import { useDesk } from './parts'

export function partnerDefault(settings, who) {
  const saved = settings.partner_models?.[who]
  return saved ? { runtime: saved.runtime, model: saved.model, effort: saved.effort || '' } :
    { runtime: 'codex', ...modelDefault(settings, 'codex') }
}

export function PartnerModel({ value, change, label, disabled, compact = false }) {
  const { data, refresh } = useDesk()
  const [picked, setPicked] = useState(false)
  const agents = data.runtime.agents.filter(a => !a.remote && a.id !== 'claude')
  const agent = agents.find(a => a.id === value.runtime)
  return <>
    <select className="s-brain-channel" aria-label={label + '通道'} value={value.runtime} disabled={disabled}
      onChange={e => { setPicked(true); change({ runtime: e.target.value, ...modelDefault(data.settings, e.target.value) }) }}>
      {agents.map(a => <option key={a.id} value={a.id} disabled={!a.available}>
        {a.label}{a.available ? '' : ' · 未找到命令'}</option>)}
    </select>
    <ModelField key={value.runtime} compact={compact} autoLoad={picked} agent={agent} runtime={value.runtime} value={value} onCatalog={refresh}
      onChange={next => change({ ...next, runtime: value.runtime })} label={label} disabled={disabled}/>
  </>
}

export function PartnerPreset({ who }) {
  const { data, run } = useDesk()
  const saved = data.settings.partner_models?.[who]
  const [value, setValue] = useState(() => partnerDefault(data.settings, who))
  const [memory, setMemory] = useState(saved?.memory ?? true)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const name = people[who].name
  const available = data.runtime.agents.find(a => a.id === value.runtime)?.available
  async function save() {
    setBusy(true)
    try {
      if (await run('set_partner_model', { partner: who, ...value, memory, version: saved?.version }))
        setNote('已保存，新对话和新任务使用此设置')
    } finally { setBusy(false) }
  }
  return <div className="s-preset">
    <div className="s-chat-picker"><PartnerModel label={name} value={value} disabled={busy} compact
      change={next => {
        if (next.runtime !== value.runtime || next.model !== value.model) setMemory(false)
        setNote('')
        setValue(next)
      }}/>
    </div>
    <div className="s-row">
      <label><input type="checkbox" checked={memory} disabled={busy}
        onChange={e => { setMemory(e.target.checked); setNote('') }}/> 允许此通道在私聊时读取{name}的约定与近期同通道对话</label>
      <button className="s-btn" disabled={!available || busy} onClick={save}>保存{name}的设置</button>
    </div>
    <small role="status">{note || (available ? '当前 · ' + choiceLabel(partnerDefault(data.settings, who), '客户端默认模型') : '此通道未就绪，请先检查执行通道。')}</small>
  </div>
}
