import React, { useEffect, useRef, useState } from 'react'
import { Button, Modal } from './ui.jsx'
import { PRIORITIES } from './todos.js'

export const REMINDER_HOUR = 20

/** Once a day from 20:00 until midnight, while today's to-dos are unfinished. */
export default function TodoReminder({ data, run, navigate }) {
  const pending = (data.today_todos || []).filter(todo => !todo.done_at)
  const due = new Date().getHours() >= REMINDER_HOUR && data.settings?.todo_reminder_date !== data.today && pending.length > 0
  const notified = useRef(null)
  const [completing, setCompleting] = useState(null)
  useEffect(() => {
    if (!due || notified.current === data.today) return
    notified.current = data.today
    const titles = pending.slice(0, 3).map(todo => todo.title).join('、')
    window.webkit?.messageHandlers?.notify?.postMessage({ title: `今天还有 ${pending.length} 件待办没完成`, body: pending.length > 3 ? `${titles} 等` : titles, taskId: '' })
  }, [due, data.today])
  if (!due) return null
  const dismiss = () => run('dismiss_todo_reminder', {})
  return <Modal title={`晚上 8 点了，今天还有 ${pending.length} 件没完成`} onClose={dismiss}>
    <div className="reminder-list">{pending.map(todo => <button className="reminder-row todo-check" key={todo.id}
      type="button" aria-label={`完成：${todo.title}`} disabled={!!completing} onClick={async () => {
        setCompleting(todo.id)
        try { await run('toggle_todo', { id: todo.id }) } finally { setCompleting(null) }
      }}>
      <span className="task-ring" aria-hidden="true"/>
      <span className={`todo-priority priority-${todo.priority || 'medium'}`}>{PRIORITIES[todo.priority || 'medium']}</span>
      <span className="reminder-title">{todo.title}</span>
    </button>)}</div>
    <p className="muted">点击一项标为完成，未完成的明天会继续留在「今天」。</p>
    <div className="modal-actions"><Button onClick={() => { dismiss(); navigate('todos') }}>去待办页</Button><Button variant="primary" onClick={dismiss}>知道了，今晚不再提醒</Button></div>
  </Modal>
}
