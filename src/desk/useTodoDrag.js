import { useState } from 'react'
import { dropBefore } from '../todos'

/** Drag to reorder within a column or move between the pool and today. */
export function useTodoDrag(run) {
  const [dragging, setDragging] = useState(null)
  const [target, setTarget] = useState(null)
  const [error, setError] = useState('')
  function reset() { setDragging(null); setTarget(null) }
  function drop(event) {
    event.preventDefault(); event.stopPropagation()
    if (dragging && target && target.before !== dragging) {
      setError('')
      run('move_todo', { id: dragging, today: target.column === 'today', before_id: target.before }, { quiet: true }).catch(failure => setError(failure.message))
    }
    reset()
  }
  const row = (todo, column, list) => todo.done_at || todo.archived_at ? {} : {
    draggable: true,
    onDragStart: event => { event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', todo.id); setDragging(todo.id) },
    onDragEnd: reset,
    onDragOver: event => {
      if (!dragging) return
      event.preventDefault(); event.stopPropagation()
      const rect = event.currentTarget.getBoundingClientRect()
      const before = dropBefore(list, todo.id, event.clientY > rect.top + rect.height / 2)
      if (target?.column !== column || target?.before !== before) setTarget({ column, before })
    },
    onDrop: drop,
    className: `${dragging === todo.id ? 'dragging' : ''} ${target?.column === column && target.before === todo.id && dragging !== todo.id ? 'drop-before' : ''}`,
  }
  const column = name => ({
    onDragOver: event => { if (!dragging) return; event.preventDefault(); if (target?.column !== name) setTarget({ column: name, before: null }) },
    onDrop: drop,
    className: target?.column === name && target.before === null ? 'drop-end' : '',
  })
  return { row, column, error }
}
