import React, { useState } from 'react'
import { I, useDesk } from './parts'
import NativeAccess from './NativeAccess'
import { people } from './layout'
import ModelField from '../ModelField'
import { choiceLabel, modelDefault, routeChoices } from '../modelChoice'

export default function LocalCommands() {
  const { data, run, openMission, index, lead } = useDesk()
  const bridge = data.command_bridge
  const [project, setProject] = useState('')
  const [main, setMain] = useState('')
  const [peer, setPeer] = useState('')
  const [writerChoice, setWriterChoice] = useState(null)
  const [peerChoice, setPeerChoice] = useState(null)
  const [pending, setPending] = useState(false)
  const agents = data.runtime.agents.filter(a => a.available && !a.remote)
  const projects = data.projects.filter(p => p.status === 'Active' && p.workspace_path)
  const current = projects.find(p => p.id === project)
  const mission = index.missions.get(bridge?.mission_id)
  async function configure(enabled) {
    if (pending) return
    setPending(true)
    try { await run('configure_commands', enabled ? { enabled, project_id: project, runtime: main, peer_runtime: peer,
      ...routeChoices(peer ? 'pair' : 'single', writerChoice, peerChoice) } : { enabled }) }
    finally { setPending(false) }
  }
  return <div className="s-local">
    <div className="s-heading"><h1>本机指令</h1></div>
    <NativeAccess/>
    <details className="s-team-settings" open={!!bridge?.enabled}><summary>命令行 · 单次委派</summary>
    <p className="s-muted">只连接这台 Mac 上的程序。手机和 dot 尚未连接。</p>
    {!bridge ? <p className="s-tip">需要在 Mac 桌面应用中启用。</p> : bridge.enabled ? <>
      <div className="s-line"><I name="folder"/><b>{bridge.project_name}</b><span>{people[bridge.lead].name}接收</span></div>
      <div className="s-line"><I name="split"/><b>{[bridge.runtime, choiceLabel(bridge), bridge.peer_runtime,
        choiceLabel({ model: bridge.peer_model, effort: bridge.peer_effort })].filter(Boolean).join(' · ')}</b>
        <span>{bridge.mission_id ? '已接收 · 还可追加 ' + bridge.steers_left + ' 次' : '等候一个目标'}</span></div>
      {mission && <button className="s-line" onClick={() => openMission(mission, true)}><span>{mission.goal}</span><I name="right"/></button>}
      <p className="s-tip">在 Mac 的项目目录运行 <code>python3 -m server.mission_cli doctor</code> 核对本次权限。</p>
      <p className="s-muted">关闭后不再接收本机指令，已经开始的工作可在工作台单独停止。</p>
      <button className="s-btn" disabled={pending} onClick={() => configure(false)}>关闭本次授权</button>
    </> : <>
      <p className="s-tip">启用期间，本机同一账户下的程序可在选定项目提交一个目标、追加两次要求、查询或停止该目标。可能消耗所选通道的额度。退出应用后自动关闭。</p>
      <label className="s-line">允许的项目<select aria-label="允许的项目" value={project} onChange={e => setProject(e.target.value)}>
        <option value="">请选择项目</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      {current && <p className="s-muted s-source">{current.workspace_path}</p>}
      {[[main, setMain, '主通道', writerChoice, setWriterChoice], [peer, setPeer, '协作通道', peerChoice, setPeerChoice]].map(([id, onChange, name, choice, choose]) =>
        <div key={name} className="s-grant">
          <label className="s-line">{name}<select aria-label={name} value={id} onChange={e => {
            onChange(e.target.value); choose(modelDefault(data.settings, e.target.value))
          }}>
            <option value="">{name === '主通道' ? '请选择通道' : '不使用'}</option>
            {agents.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select></label>
          {id && <ModelField autoLoad runtime={id} agent={agents.find(a => a.id === id)} value={choice} onChange={choose} label={name}/>}
        </div>)}
      {[main, peer].includes('codex') && <small>自动分工沿用首个 Codex 通道的模型和强度。</small>}
      <p className="s-muted">仅供可信的本机程序使用。新目标由{people[lead].name}接收，最终验收留在工作台。</p>
      <button disabled={pending || !current || !main} className="s-btn primary" onClick={() => configure(true)}>仅允许本次接收</button>
    </>}
    </details>
  </div>
}
