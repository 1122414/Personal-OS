import React, { useState } from 'react'
import { choiceLabel, modelDefault } from '../modelChoice'
import { I, useDesk } from './parts'
import { nativeLabel, receiptTime } from './channelStatus'
import { people } from './layout'

const clients = { codex: 'Codex', cursor: 'Cursor', antigravity: 'Antigravity' }
const channel = id => id === 'antigravity' ? 'gemini' : id

const pickup = '请通过 personal_os 的 partner_status 核对授权。用 claim_work 领取一项分工，等待时沿用同一 claim_id。只通过 read_work 查看副本和汇报进度，按分工用 return_work 回交结果。不要直接编辑真实项目。未领到或授权失效时请说明。'

function PickupInstruction() {
  const [notice, setNotice] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(pickup)
      setNotice('已复制，请粘贴到对应的桌面会话。')
    } catch { setNotice(pickup) }
  }
  return <>
    <button type="button" className="s-btn" onClick={copy}>复制接单指令</button>
    {notice && <p role="status">{notice}</p>}
  </>
}

export default function NativeAccess({ initialProject = '' }) {
  const { data, run, index, openMission } = useDesk()
  const access = data.partner_bridge
  const [project, setProject] = useState(initialProject)
  const [takeover, setTakeover] = useState(false)
  const [newFiles, setNewFiles] = useState('')
  const [roles, setRoles] = useState({})
  const [members, setMembers] = useState([])
  const [busy, setBusy] = useState(false)
  const agents = data.runtime.agents.filter(a => !a.remote && a.id !== 'claude')
  const projects = data.projects.filter(p => p.status === 'Active' && p.workspace_path)
  const current = projects.find(p => p.id === project)
  const enabled = Object.keys(clients).filter(id => roles[id])
  const native = enabled.filter(id => roles[id] === 'work')
  const active = members.filter(id => !native.map(channel).includes(id))
  const mission = index.missions.get(access?.mission_id)
  const label = id => agents.find(a => a.id === id)?.label || id
  const ready = enabled.length && (active.length || native.length) && (!project || current)
  async function grant(on) {
    if (busy) return
    setBusy(true)
    try {
      const result = await run('configure_native', on ? { enabled: true, confirmed: true, clients: enabled, native,
        members: active, project_id: current?.id, project_version: current?.updated_at, takeover,
        untracked: takeover ? newFiles.split('\n').map(v => v.trim()).filter(Boolean) : [] } : { enabled: false })
      if (result) { setRoles({}); setMembers([]); setProject(initialProject); setTakeover(false); setNewFiles('') }
    } finally { setBusy(false) }
  }
  if (!access) return <p className="s-muted">在 Mac 桌面版里可以授权原生会话。</p>
  if (access.enabled) return <section className="s-native">
    <div className="s-row"><h3>原生会话 · 已授权</h3>
      <span className="s-spacer"/><small>{new Date(access.expires * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})} 到期</small></div>
    <p className="s-muted">{access.project_name}{access.takeover && ' · 含当前修改'} · {access.leads.map(id => people[id].name).join(' / ')}可接收</p>
    {access.clients.map(id => {
      const contact = access.presence?.[id]
      return <div className="s-line" key={id}><b>{clients[id]}</b>
        <span>{access.native.includes(id) ? '发起与领取' : '仅发起'} · {nativeLabel(contact?.state)}</span>
        <small>{contact?.last_return_at ? '最近交回 ' + receiptTime(contact.last_return_at) :
          contact?.last_contact_at ? '最近联系 ' + receiptTime(contact.last_contact_at) : '尚无回执'}</small>
      </div>
    })}
    <div className="s-line"><I name="switch"/><b>参与分工</b><span>{access.members.map(label).join('、')}</span></div>
    {access.native.length > 0 && <>
      <p className="s-muted">把接单指令发到 {access.native.map(id => clients[id]).join('、')} 的桌面会话。客户端需主动调用 claim_work。领取后十五分钟没有进度会收回回交权限。</p>
      <PickupInstruction/>
    </>}
    {mission ? <button className="s-line" onClick={() => openMission(mission, true)}><span>{mission.goal}</span><I name="right"/></button> :
      <p className="s-tip">可在已授权客户端说「用 Personal OS 请晴统筹这项任务，跟进到收到结果」。也可从工作台的分派新任务里选用本次授权。</p>}
    <button className="s-btn" disabled={busy} onClick={() => grant(false)}>结束本次授权</button>
    <p className="s-muted">结束后将拒绝新分工和迟到的原生回执。如需中止已启动的本机进程，请在任务中叫停。</p>
  </section>
  return <section className="s-native">
    <h3>原生会话</h3>
    <p className="s-muted">已配置 personal_os MCP 的 Cursor、Antigravity 等桌面会话可以主动接单，无需命令行登录。选「发起与领取分工」，授权后将接单指令发给该会话。仅打开应用不会自动接单。</p>
    <label className="s-line"><b>项目范围</b><select value={project} aria-label="原生会话项目" disabled={busy || !!initialProject}
      onChange={e => { setProject(e.target.value); setTakeover(false); setNewFiles('') }}>
      <option value="">不关联项目</option>{project && !current && <option value={project}>请先为项目绑定工作目录</option>}
      {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select></label>
    {current && <div className="s-takeover">
      <p className="s-muted s-source">{current.workspace_path}</p>
      <label><input type="checkbox" checked={takeover} onChange={e => setTakeover(e.target.checked)}/> 允许接管已跟踪文件的当前修改</label>
      {takeover && <textarea aria-label="原生协作带上的新文件" value={newFiles} rows={2} onChange={e => setNewFiles(e.target.value)}
        placeholder="还要带上的新文件，每行一个相对路径（可选）"/>}
    </div>}
    {Object.entries(clients).map(([id, title]) => <label key={id} className="s-line">
      <b>{title}</b><select aria-label={title + ' 原生权限'} value={roles[id] || ''} disabled={busy}
        onChange={e => { setRoles({...roles, [id]: e.target.value}); setMembers(members.filter(x => x !== channel(id))) }}>
        <option value="">关闭</option><option value="ask">发起委托</option><option value="work">发起与领取分工</option>
      </select></label>)}
    {native.length > 0 && <p className="s-muted">领取分工需要客户端主动等待，模型由该原生会话决定。通过工具只能回交文字和副本里的小型文本修改。</p>}
    <h3>允许自动启动的通道</h3>
    <div className="s-team-list">{agents.filter(a => a.available && !native.map(channel).includes(a.id)).map(a =>
      <label key={a.id}><input type="checkbox" disabled={busy} checked={active.includes(a.id)} onChange={e => setMembers(e.target.checked ?
        [...members, a.id] : members.filter(id => id !== a.id))}/><b>{a.label}</b>
        <small>{choiceLabel(modelDefault(data.settings, a.id)) || '客户端默认'}</small></label>)}</div>
    <p className="s-muted">仅限本机可信账户。一次授权可接收 1 个目标和 2 次补充，1 小时或退出后失效。伙伴使用各自默认模型。分工可能消耗订阅额度，选定通道可读取任务材料{current && '和项目副本'}。</p>
    <button className="s-btn primary" disabled={busy || !ready} onClick={() => grant(true)}>授权本次协作</button>
  </section>
}
