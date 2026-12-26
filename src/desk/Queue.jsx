import React, { useEffect, useState } from 'react'
import { Button, STATUS, runDuration, taskState } from '../ui'
import ModelField from '../ModelField'
import { modelChoice, modelDefault } from '../modelChoice'
import { Changes } from './Changes'
import { taskLink } from './routes'
import Markdown from '../Markdown'
import { I, Status, useDesk } from './parts'
import { decisions, labels, short } from './layout'

const tabs = [['all', '全部'], ['Inbox', '待派出'], ['Running', '运行中'], ['Reply', '等你回复'], ['Review', '待验收'], ['Done', '已完成'], ['Blocked', '失败或取消'], ['archived', '已归档']]
const COLUMNS = [['Inbox', '待派出'], ['Running', '运行中'], ['Reply', '等你回复'], ['Review', '待验收'], ['Done', '已完成'], ['Blocked', '失败或取消']]
const DONE_LIMIT = 12
function Dispatch({ task, agents, latest, run, settings }) {
  const available = agents.filter(agent => agent.available)
  const [choice, setChoice] = useState('')
  const [model, setModel] = useState(null)
  const [picked, setPicked] = useState(false)
  if (!available.length) return <span className="muted">本机未找到可用 Agent，请在设置中填写命令路径</span>
  const value = choice || (available.some(agent => agent.id === task.runtime) ? task.runtime : '')
  const agent = available.find(item => item.id === value)
  const chosen = model ?? (value === task.runtime ? modelChoice(task) : modelDefault(settings, value))
  return <span className="dispatch"><select aria-label="执行通道" value={value} onChange={event => { setPicked(true); setChoice(event.target.value); setModel(modelDefault(settings, event.target.value)) }}><option value="" disabled>选择执行通道</option>{available.map(agent => <option key={agent.id} value={agent.id}>{agent.label}</option>)}</select>{agent && <ModelField compact autoLoad={picked} agent={agent} runtime={value} value={chosen} onChange={setModel}/>}<Button disabled={!agent} variant="primary" onClick={() => run('start_agent', { task_id: task.id, runtime: value, ...chosen })}>{latest && latest.status !== 'Finished' ? '重试' : '派出'}</Button></span>
}

function Board({ tasks, projects, allRuns, latestRun, selectedId, select }) {
  return <div className="task-board">{COLUMNS.map(([status, label]) => {
    const cards = tasks.filter(task => taskState(task, allRuns) === status)
    const shown = status === 'Done' ? cards.slice(0, DONE_LIMIT) : cards
    return <section className={`board-column board-${status}`} key={status}>
      <header><span>{label}</span><small>{cards.length}</small></header>
      {shown.map(task => {
        const last = latestRun(task.id)
        const project = projects.find(item => item.id === task.project_id)?.name
        return <button key={task.id} className={`board-card ${selectedId === task.id ? 'selected' : ''}`} onClick={() => select(task.id)}>
          <strong>{task.title}</strong>
          <small>{[task.agent_id || 'Agent', last && runDuration(last), project].filter(Boolean).join(' · ')}</small>
          {last?.log_tail?.length > 0 && <span className="board-log">{last.log_tail.at(-1)}</span>}
        </button>
      })}
      {cards.length > shown.length && <small className="board-more">另有 {cards.length - shown.length} 项，切到列表查看</small>}
    </section>
  })}</div>
}


function Knowledge({ note }) {
  const { direct, run, open } = useDesk()
  const source = direct.tasks.find(t => t.id === note.task_id)
  const approve = choice => run('approve_knowledge', { id: note.id, choice })
  return <div className="s-inspect">
    <h2>{note.title}</h2><p className="s-muted">{source?.title || note.source_title || '知识写入'}</p>
    <pre className="s-text">{note.content}</pre>
    <p className="s-muted">确认导出后才会在本机 exports/knowledge 目录创建 Markdown 文件。</p>
    <div className="s-actions">
      <button className="s-btn primary" onClick={() => approve('write')}>导出 Markdown</button>
      <button className="s-btn" onClick={() => open('knowledge-edit', note)}>修改后导出</button>
      <button className="s-link" onClick={() => approve('keep')}>仅保留来源</button>
      <button className="s-link" onClick={() => approve('discard')}>不保存</button>
    </div>
  </div>
}

function Task({ task }) {
  const { direct, index, run, open, selectTask } = useDesk()
  const runs = direct.agent_runs.filter(r => r.task_id === task.id)
  const artifacts = direct.artifacts.filter(a => a.task_id === task.id)
  const last = runs[0]
  const status = taskState(task, runs)
  const events = direct.events.filter(e => e.subject_kind === 'task' && e.subject_id === task.id)
  const [busy, setBusy] = useState(false)
  async function review(choice) {
    if (busy) return
    if (choice === 'approve' && !window.confirm('结束并验收这段任务的累计改动？')) return
    setBusy(true)
    try { await run('review_agent', { task_id: task.id, choice }) }
    finally { setBusy(false) }
  }
  return <div className="s-inspect">
    <div className="s-row"><Status value={status}/><b>{STATUS[status]}</b>
      <span className="s-muted">{index.projects.get(task.project_id)?.name} · {last?.agent_id || task.agent_id || task.runtime} · {runs.length} 轮</span>
    </div>
    <h2>{task.title}</h2>
    {task.description && <p className="s-text">{task.description}</p>}
    {(last?.result || task.result) && <div className="s-article"><Markdown text={last?.result || task.result}/></div>}
    {last?.error && <p className="s-error">{last.error}</p>}
    {last?.outside_writes?.length > 0 && <p className="s-error">曾尝试写入工作目录外，请核对 {last.outside_writes.join('、')}</p>}
    <Changes artifacts={artifacts}/>
    {!!runs.length && !artifacts.length && <p className="s-muted">未记录文件变更。请核对回复中的成果。</p>}
    {!task.archived_at && <div className="s-actions">
      {status === 'Inbox' || status === 'Blocked' && !last ?
        <Dispatch settings={direct.settings} task={task} agents={direct.runtime.agents} latest={last} run={run}/> :
        <button className="s-btn" onClick={() => selectTask(task.id)}>打开会话<I name="right" size={14}/></button>}
      {task.status === 'Running' && last && <button className="s-link" onClick={() => run('cancel_agent', { id: last.id })}>取消执行</button>}
      {task.status === 'Review' && <>
        <button className="s-btn primary" disabled={busy} onClick={() => review('approve')}>结束并验收</button>
        <button className="s-link" disabled={busy} onClick={() => review('rerun')}>重新执行</button>
      </>}
      {task.status === 'Done' && <>
        <button className="s-link" onClick={() => run('reopen_task', { id: task.id })}>重新打开</button>
        <button className="s-link" onClick={() => open('knowledge',task)}>沉淀为知识</button>
      </>}
    </div>}
    <div className="s-actions">
      {!task.archived_at && task.status !== 'Running' && <button className="s-link" onClick={() => open('task-edit',task)}>编辑任务</button>}
      {!['Running','Review'].includes(task.status) && <button className="s-link" onClick={() => run('archive_task',
        { id: task.id, restore: !!task.archived_at })}>{task.archived_at ? '取消归档' : '归档'}</button>}
    </div>
    {runs.length > 0 && <details className="s-disclosure"><summary>执行记录 · {runs.length} 轮</summary>
      {runs.map(r => <details key={r.id}><summary>{r.created_at} · {labels[r.status] || r.status} · {runDuration(r)}</summary>
        {r.message && <p className="s-text">{r.message}</p>}
        {r.result && <Markdown text={r.result}/>}
        {r.log_tail?.length > 0 && <pre>{r.log_tail.join('\n')}</pre>}
      </details>)}</details>}
    {!!events.length && <details className="s-disclosure"><summary>活动</summary>{events.map(e =>
      <p key={e.id}>{e.created_at} · {e.event_type}</p>)}</details>}
  </div>
}

export default function Queue() {
  const { direct: data, index, refresh, tool, openMission, selectTask, go } = useDesk()
  const waiting = data.missions.filter(m => decisions.includes(m.status))
  const tasks = data.tasks
  const checks = tasks.filter(t => t.status === 'Review' && !t.archived_at)
  const notes = data.knowledge_proposals.filter(k => k.status === 'Review')
  const [mode, setMode] = useState(tool?.page === 'review' ? 'review' : 'list')
  const [filter, setFilter] = useState(tasks.find(t => t.id === tool?.focus)?.archived_at ? 'archived' : 'all')
  const [focus, select] = useState(tool?.focus)
  const [query, search] = useState('')
  const [checking, setChecking] = useState(false)
  useEffect(() => {
    setMode(tool?.page === 'review' ? 'review' : 'list')
    setFilter(tasks.find(t => t.id === tool?.focus)?.archived_at ? 'archived' : 'all')
    select(tool?.focus)
    search('')
    const id = tool?.focus
    if (!id || id === '!' || index.tasks.has(id) || index.missions.has(id) ||
        tasks.some(t => t.id === id) || notes.some(n => n.id === id)) {
      setChecking(false)
      return
    }
    let active = true
    setChecking(true)
    refresh().catch(() => {}).finally(() => { if (active) setChecking(false) })
    return () => { active = false }
  }, [tool])

  useEffect(() => {
    const target = taskLink(tool, focus, index)
    if (target?.mission) openMission(target.mission, true)
    if (target?.session) selectTask(target.session)
  }, [tool, focus, index])
  const reviewing = mode === 'review'
  const list = reviewing ? [...checks, ...notes] : tasks.filter(t =>
    (mode === 'board' ? !t.archived_at : filter === 'archived' ? t.archived_at : !t.archived_at && (filter === 'all' || taskState(t,data.agent_runs) === filter))
    && t.title.toLowerCase().includes(query.trim().toLowerCase()))
  const current = focus ? list.find(t => t.id === focus) : list[0]
  const isNote = item => reviewing && notes.includes(item)
  return <div className="s-scroll"><div className="s-page s-tools s-queue">
    <div className="s-heading"><h1>任务与审核</h1></div>
    <div className="s-switches">
      {[['list','手动任务'],['board','看板'],['review','待审核 · ' + (waiting.length + checks.length + notes.length)]].map(([key, name]) =>
        <button aria-pressed={mode === key} key={key} onClick={() => { select(null); setMode(key) }}>{name}</button>)}
    </div>
    {reviewing && waiting.map(m => <button className="s-line" key={m.id} onClick={() => openMission(m,true)}>
      <Status value={m.status}/><span>{short(m.goal,70)}</span><small>{labels[m.status]}</small><I name="right"/></button>)}
    {!reviewing && <div className="s-row s-planning">
      <input aria-label="筛选手动任务" placeholder="查找手动任务" value={query} onChange={e => { select(null); search(e.target.value) }}/>
      {mode === 'list' && <select aria-label="任务状态" value={filter} onChange={e => { select(null); setFilter(e.target.value) }}>
        {tabs.map(([key,label]) => <option value={key} key={key}>{label}</option>)}
      </select>}
    </div>}
    {mode === 'board' ? <Board tasks={list} projects={data.projects} allRuns={data.agent_runs}
      latestRun={id => data.agent_runs.find(r => r.task_id === id)} selectedId={current?.id} select={select}/> :
      <div className="s-queue-list">{list.map(t => <button className="s-line" key={t.id} aria-pressed={t.id === current?.id} onClick={() => select(t.id)}>
        <Status value={t.status}/><span>{t.title}</span><small>{isNote(t) ? '知识写入' : STATUS[taskState(t,data.agent_runs)]}</small>
      </button>)}</div>}
    {current ? isNote(current) ? <Knowledge note={current}/> : <Task key={current.id} task={current}/> :
      <div className="s-quiet">{checking && focus === tool?.focus ? '正在核对任务…' : focus ? '此任务已不可用或已移出当前列表，请重新选择。' : reviewing ? waiting.length ? '选中上方任务查看成果' : '没有待审核事项' : query || filter !== 'all' ? '没有匹配的任务' :
        <>还没有手动任务。<button className="s-link" onClick={() => go('welcome')}>直接说目标</button></>}</div>}
  </div></div>
}
