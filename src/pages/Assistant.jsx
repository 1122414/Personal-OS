import React, { useEffect, useRef, useState } from 'react'
import Markdown from '../Markdown.jsx'
import { Empty, Panel, STATUS, taskState, timeLabel } from '../ui.jsx'

const STEP = { running: '…', done: '✓', error: '✕' }

function Reply({ message }) {
  const tools = message.tools || []
  const live = ['queued', 'running'].includes(message.status)
  return <article className="chat-turn agent">
    <div className="chat-meta"><strong>助手</strong><span className="chat-time">{timeLabel(message.created_at)}</span></div>
    {tools.length > 0 && <details className="chat-steps" open={live}><summary>调用了 {tools.length} 个工具</summary><ul>{tools.map(tool => <li key={tool.id || tool.text} className={`step-${tool.status}`}>{STEP[tool.status]} {tool.text}</li>)}</ul></details>}
    {message.text && <Markdown text={message.text} />}
    {live && <p className="chat-live">{message.status === 'queued' ? '排队中…' : tools.at(-1)?.status === 'running' ? `正在查看：${tools.at(-1).text}` : '正在思考…'}</p>}
    {message.error && <p className="notice chat-error">{message.error}</p>}
  </article>
}

function Message({ message }) {
  if (message.role === 'assistant') return <Reply message={message} />
  if (message.role === 'note') return <p className="chat-note assistant-note">{message.text}</p>
  return <article className="chat-turn user"><div className="chat-meta"><strong>我</strong><span className="chat-time">{timeLabel(message.created_at)}</span></div><p className="pre-wrap">{message.text}</p></article>
}

export default function Assistant({ data, navigate, refresh }) {
  const [view, setView] = useState(data.assistant)
  const end = useRef(null)
  useEffect(() => setView(data.assistant), [data.assistant])
  useEffect(() => {
    if (!view?.busy) return
    const timer = setInterval(async () => {
      const response = await fetch('/api/assistant').catch(() => null)
      if (!response?.ok) return
      const next = await response.json()
      setView(next)
      if (!next.busy) refresh().catch(() => {})
    }, 1500)
    return () => clearInterval(timer)
  }, [view?.busy, refresh])
  const messages = view?.messages || []
  const last = messages.at(-1)
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [messages.length, last?.status, last?.tools?.length])
  const dispatched = data.tasks.filter(task => task.created_by === 'assistant' && !task.archived_at).slice(0, 12)
  const projects = Object.fromEntries(data.projects.map(project => [project.id, project.name]))
  return <div className="page split-layout assistant-archive">
    <Panel className="detail-panel assistant-chat">
      {messages.length === 0
        ? <Empty title="没有历史消息" detail="可从侧栏选择晴或砚开始对话。" />
        : <div className="chat">{messages.map(message => <Message key={message.id} message={message} />)}<div ref={end} className="chat-end" /></div>}
    </Panel>
    <Panel className="list-panel assistant-side" title="助手派出的任务">
      {dispatched.length === 0 ? <p className="muted assistant-empty">还没有派出任务。</p>
        : dispatched.map(task => <button key={task.id} className="assistant-task" onClick={() => navigate('tasks', task.id)}>
          <span className={`status status-${task.status}`}>{STATUS[taskState(task, data.agent_runs)] || task.status}</span>
          <strong>{task.title}</strong>
          <small>{projects[task.project_id] || '未知项目'} · {task.agent_id}</small>
          {task.assistant_reason && <small>派出理由：{task.assistant_reason}</small>}
        </button>)}
    </Panel>
  </div>
}
