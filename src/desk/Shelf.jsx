import React from 'react'
import { LastWork } from '../HomePanels'
import Assistant from '../pages/Assistant'
import Records from '../pages/Records'
import Learning from '../pages/Learning'
import History from '../pages/History'
import Intelligence, { Sources } from '../pages/Intelligence'
import PersonalState from '../PersonalState'
import { useDesk } from './parts'

export const shelfNames = { records: '记录', learning: '学习', intelligence: 'AI 日报', history: '工作日报', sources: '情报与资料',
  traces: '工作足迹', assistant: '助手记录', state: '个人状态' }
const readers = { records: Records, learning: Learning, history: History, intelligence: Intelligence, sources: Sources,
  traces: LastWork, assistant: Assistant, state: PersonalState }

export function Shelf({ page, focus, anchor }) {
  const { direct, run, refresh, navigate, open, start } = useDesk()
  function openItem(kind, item, saved) {
    if (kind !== 'task') return open(kind, item, saved)
    const text = item.description?.trim()
    const goal = [item.title, text !== item.title && text].filter(Boolean).join('\n\n')
    const args = { project: item.project_id, recordId: item.record_id, intelligenceId: item.intelligence_id }
    if (goal.length <= 6000) return start({ ...args, goal })
    start({ ...args, goal: item.title, files: [new File([text], '资料原文.txt', { type: 'text/plain' })] })
  }
  const Reader = readers[page]
  if (!Reader) return null
  return <div className={'s-tools s-reader s-' + page}>
    <div className="s-heading"><h1>{shelfNames[page]}</h1></div>
    <Reader data={direct} open={openItem} {...{run, refresh, navigate, focus, anchor}}/>
  </div>
}
