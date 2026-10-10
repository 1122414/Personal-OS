import React, { useEffect, useRef, useState } from 'react'
import Markdown from '../Markdown.jsx'
import { Button, Empty, Panel, STATUS, taskState, timeLabel } from '../ui.jsx'

const STEP = { running: '…', done: '✓', error: '✕' }

function KeyForm({ run, hasKey, model }) {
  const [key, setKey] = useState('')
  const [name, setName] = useState(model)
  async function save(event) {
    event.preventDefault()
    if (await run('save_assistant_settings', { model: name, ...(key.trim() ? { api_key: key.trim() } : {}) })) setKey('')
  }
  return <form className="assistant-key" onSubmit={save}>
    <label>DeepSeek API Key<input type="password" autoComplete="off" value={key} onChange={event => setKey(event.target.value)} placeholder={hasKey ? '已保存，填写新的可替换' : 'sk-…'} /></label>
    <label>模型<input value={name} onChange={event => setName(event.target.value)} placeholder="deepseek-v4-flash" /></label>
    <Button variant="primary" type="submit" disabled={!hasKey && !key.trim()}>保存</Button>
    <small className="muted">Key 存在本机钥匙串，不进数据库和备份；也可以用 DEEPSEEK_API_KEY 环境变量。</small>
  </form>
}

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

function Composer({ run, busy, disabled }) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  async function send() {
    const value = text.trim()
    if (!value || sending) return
    setSending(true)
    const result = await run('send_assistant_message', { text: value }, { quiet: true })
    setSending(false)
    if (result) setText('')
  }
  return <div className="agent-composer">
    <textarea aria-label="和助手说" rows={2} maxLength={4000} value={text} disabled={disabled || sending}
      placeholder={disabled ? '先在右侧填写 API Key' : '比如：继续 Personal OS 的日报改造，看看停在哪了。Enter 发送，Shift+Enter 换行'}
      onChange={event => setText(event.target.value)}
      onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send() } }} />
    <div className="chat-actions">
      {busy && <span className="muted">助手在回复，新消息会排在后面</span>}
      <Button onClick={() => run('new_assistant_session', {})} disabled={sending}>新对话</Button>
      <Button variant="primary" disabled={disabled || !text.trim() || sending} onClick={send}>{sending ? '发送中…' : '发送'}</Button>
    </div>
  </div>
}

export default function Assistant({ data, run, navigate, refresh }) {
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
  const ready = view?.installed && view?.has_key
  const dispatched = data.tasks.filter(task => task.created_by === 'assistant' && !task.archived_at).slice(0, 12)
  const projects = Object.fromEntries(data.projects.map(project => [project.id, project.name]))
  return <div className="page split-layout assistant-page">
    <Panel className="detail-panel assistant-chat">
      {!view?.installed && <p className="notice">未安装 DeepSeek Harness。在终端运行 <code>python3 -m pip install --pre deepseek-harness-sdk</code> 后重启客户端。</p>}
      {messages.length === 0
        ? <Empty title="从一件事开始" detail="告诉助手你想继续哪个项目、做什么。它会先查看项目停在哪，小活直接派给 Codex、Claude Code 等后台执行，需要深入讨论的会给你在原生客户端继续的命令。验收仍由你来做。" />
        : <div className="chat">{messages.map(message => <Message key={message.id} message={message} />)}<div ref={end} className="chat-end" /></div>}
      <Composer run={run} busy={view?.busy} disabled={!ready} />
    </Panel>
    <Panel className="list-panel assistant-side" title="助手派出的任务">
      {dispatched.length === 0 ? <p className="muted assistant-empty">还没有派出任务。</p>
        : dispatched.map(task => <button key={task.id} className="assistant-task" onClick={() => navigate('tasks', task.id)}>
          <span className={`status status-${task.status}`}>{STATUS[taskState(task, data.agent_runs)] || task.status}</span>
          <strong>{task.title}</strong>
          <small>{projects[task.project_id] || '未知项目'} · {task.agent_id}</small>
          {task.assistant_reason && <small>派出理由：{task.assistant_reason}</small>}
        </button>)}
      <details className="assistant-settings" open={view?.installed && !view?.has_key}><summary>助手设置</summary><KeyForm run={run} hasKey={view?.has_key} model={view?.model || ''} /></details>
    </Panel>
  </div>
}
