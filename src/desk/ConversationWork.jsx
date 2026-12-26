import React from 'react'
import Journal from './Journal'
import Markdown from '../Markdown'
import { attentionNote, goalTitle, labels, live, other, people, short } from './layout'
import { I, Status, useDesk } from './parts'
import { Control, Proof } from './Sessions'
import { currentProgress } from './channelStatus'

// All status and deliverables come from the original mission. The reply is only a receipt.
export default function ConversationWork({ item, who, bind }) {
  const { data, run, openMission, go } = useDesk()
  const lead = people[item.lead].name
  const owner = who === item.lead
  const runs = data.agent_runs.filter(r => r.mission_id === item.id && r.revision === item.revision)
  const active = live.includes(item.status)
  const nativeWaiting = runs.some(r => r.transport === 'mcp' && r.status === 'Running' && !r.process_started_at)
  const waiting = item.status === 'Running' && !runs.some(r => r.process_started_at)
  const closed = ['Accepted', 'Canceled'].includes(item.status)
  const delivered = ['Ready', 'NeedsReview', 'Accepted'].includes(item.status)
  const result = delivered || item.status === 'WaitingInput' ? item.result : ''
  const routes = item.strategy === 'single' ? [item.routes.writer] : Object.values(item.routes)
  const names = [...new Set(routes.map(route =>
    data.runtime.agents.find(a => a.id === route.runtime)?.label || route.runtime))]
  const partner = other(item.lead)
  const discuss = () => go('dialog', { who: item.lead, discuss: item.id })
  return <section className="s-receipt" aria-label={'任务进展 · ' + goalTitle(item.goal, 30)}>
    <div className="s-receipt-title">
      <button className="s-link" onClick={() => openMission(item, true)} title={item.goal}>
        {goalTitle(item.goal, 30)}<I name="right" size={14}/></button>
      {nativeWaiting ? <small>等待原生会话领取</small> : waiting ? <small>等待启动回执</small> : <small><Status value={item.status}/>{labels[item.status]}</small>}
    </div>
    <small>{lead}跟进 · {item.project_name} · 第 {item.revision} 版{names.length ? ' · ' + names.join(' / ') : ''}</small>
    <p className="s-receipt-note" role="status">{currentProgress(item, runs) || (nativeWaiting ? item.note : waiting ? '已接收，等待客户端启动。' :
      item.status === 'WaitingInput' && result ? '有一件事需要你决定' : attentionNote(item))}</p>
    {!item.evidence && item.checks.length > 0 && <small>独立检查 · {item.checks.map(c => c.value && c.op === 'contains' ?
      c.path + ' 包含「' + short(c.value, 24) + '」' : c.path).join('、')}</small>}
    {item.pending_update && <small>待处理 · {short(item.pending_update.text, 80)}</small>}
    <Journal item={item} compact/>
    {active && runs.length > 0 && <div className="s-receipt-runs">
      {runs.map(r => <small key={r.id}>{r.agent_id} · {r.status === 'Running' && !r.process_started_at ? (r.transport === 'mcp' ? '等待领取' : '等待启动') : labels[r.status]}</small>)}
    </div>}
    {(item.reason || item.assignments || runs.length > 1) && <details className="s-team-steps">
      <summary>查看分工和回执 · {runs.filter(r => r.process_started_at).length} 次已启动</summary>
      {item.reason && <p>{item.reason}</p>}
      {runs.slice().sort((a,b) => a.order - b.order).map(r => <div key={r.id}>
        <b>{r.agent_id}</b><span>{item.assignments?.[r.role] || r.step}</span>
        <small>{r.status === 'Running' && !r.process_started_at ? (r.transport === 'mcp' ? '等待领取' : '等待启动') : labels[r.status]}</small></div>)}
    </details>}
    {result && (result.length > 900 ? <details><summary>展开完整回复 · {result.length} 字</summary>
      <Markdown text={result}/></details> : <Markdown text={result}/>)}
    {(delivered || item.status === 'Blocked') && <Proof mission={item}/>}
    <div className="s-receipt-tools">
      {owner && !closed && <Control key={item.version} mission={item}/>}
      {owner && !closed && bind && <button className="s-link" onClick={() => bind(item)}>
        {item.status === 'WaitingInput' ? '回复这里的问题' : '补充要求'}</button>}
      {owner && !closed && <button className="s-link" onClick={() => run('handoff_mission',
        { id: item.id, version: item.version, lead: partner })}>交给{people[partner].name}</button>}
      {!owner && <button className="s-link" onClick={discuss}>和{lead}继续</button>}
      <button className="s-link" onClick={() => openMission(item, true)}>任务详情</button>
    </div>
  </section>
}
