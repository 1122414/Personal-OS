import React, { createContext, useContext, useEffect, useRef, useState } from 'react'
import { people, requestId } from './layout'
import { bindChatTarget, chatScope, selectChatProject } from './dispatchDraft'
import { workflowPrefix } from './workflowRoutes'
import { resolveTheme } from '../theme'
import { useFileInput } from './Attachments'
import { fileMessage } from './fileInputs'

const art = import.meta.glob('../private-theme/{Lounge,House,House-Night,Qing-Room,Qing-Yan,Studio-Day,Studio-Evening,Yan-Room}.png', { eager: true, query: '?url', import: 'default' })
export const images = Object.fromEntries(Object.entries(art).map(([path, url]) => [path.split('/').at(-1).slice(0, -4), url]))
export const DeskContext = createContext(null)
export const useDesk = () => useContext(DeskContext)

const icons = {
  desk: 'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2ZM9 4v16m0-9h12',
  todo: 'M6 3h12a3 3 0 013 3v12a3 3 0 01-3 3H6a3 3 0 01-3-3V6a3 3 0 013-3Zm1 9 3 3 7-7',
  folder: 'M3 6a2 2 0 012-2h5l3 3h6a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2Z',
  library: 'M3 4v16M7 4v16m4-16v16m3-15 5-1 3 15-5 1Z',
  gear: 'M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09a1.65 1.65 0 00-1-1.51 1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09a1.65 1.65 0 001.51-1 1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z',
  home: 'M3 11 12 3l9 8m-16-1v10h14V10m-9 10v-6h4v6',
  split: 'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2ZM12 4v16',
  hide: 'M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2ZM9 4v16',
  plus: 'M4 12h16M12 4v16', close: 'm5 5 14 14M19 5 5 19', right: 'm9 5 7 7-7 7',
  left: 'm15 5-7 7 7 7', up: 'm5 15 7-7 7 7', down: 'm5 9 7 7 7-7', arrow: 'M3 12h17m-7-7 7 7-7 7',
  send: 'M12 20V4m-7 7 7-7 7 7', external: 'M6 18 18 6M8 6h10v10', check: 'm5 12 4 4L19 6',
  lock: 'M6 10h12a1 1 0 011 1v8a1 1 0 01-1 1H6a1 1 0 01-1-1v-8a1 1 0 011-1ZM8 10V7a4 4 0 018 0v3m-4 4v2',
  search: 'M17 10a7 7 0 11-14 0 7 7 0 1114 0Zm-2 5 6 6',
  expand: 'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  switch: 'M4 7h16l-4-4m4 14H4l4 4',
  doc: 'M6 3h9l4 4v14H5V3Zm8 0v5h5M8 12h8m-8 4h6',
  clock: 'M21 12a9 9 0 11-18 0 9 9 0 1118 0ZM12 7v5l3 2',
  sun: 'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1m0-14-1 1M6 18l-1 1m12-7a5 5 0 11-10 0 5 5 0 1110 0Z',
  edit: 'm14 6 4 4M4 20l5-1L21 7l-4-4L5 15ZM12 20h9',
  stop: 'M6 6h12v12H6Z', copy: 'M8 8h12v13H8ZM4 16H3V3h12v1',
  more: 'M5 12h.2M12 12h.2M19 12h.2',
  panel: 'M3 4h18v16H3V4Zm12 0v16',
}

export function I({ name, size = 17 }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" stroke="currentColor" strokeWidth={name === 'more' ? 3 : 1.6} fill="none" aria-hidden="true" strokeLinecap="round" strokeLinejoin="round"><path d={icons[name]} /></svg>
}

export function Tool({ name, label, onClick, children, ...props }) {
  return <button className="s-tool" title={label} aria-label={label} type="button" onClick={onClick} {...props}><I name={name} />{children}</button>
}

export function ProjectPicker({ label, value, onChange, locked = false, disabled = false }) {
  const { data, open } = useDesk()
  const projects = data.projects.filter(p => p.status === 'Active')
  const missing = value && !projects.some(p => p.id === value)
  function add() { open('project', null, p => onChange(p.id)) }
  return <>
    <label className="s-inline-select"><I name="folder"/>
      <select aria-label={label} value={value} disabled={disabled || locked}
        onChange={e => e.target.value === ':add' ? add() : onChange(e.target.value)}>
        {!locked && <option value="">不关联项目</option>}
        {!locked && <option value=":add">＋ 添加项目…</option>}
        {missing && <option disabled value={value}>原项目不可用</option>}
        {projects.length > 0 && <optgroup label="进行中的项目">
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </optgroup>}
      </select>
    </label>
    {!locked && <Tool name="plus" label="添加项目" onClick={add} disabled={disabled}/>}
  </>
}

export function Portrait({ who, small = false }) {
  const { themed } = useDesk()
  const url = themed && images['Qing-Yan']
  return <span className={'s-face ' + who + (small ? ' small' : '')} style={url ? { backgroundImage: 'url(' + url + ')' } : {}} aria-hidden="true">{!url && people[who].name}</span>
}

export function StudioArt({ room, className = '', house = false }) {
  const { data, themed } = useDesk()
  if (!themed) return null
  const theme = resolveTheme(data.settings)
  const scene = room ? (room === 'yan' ? 'Yan-Room' : 'Qing-Room') :
    house ? (theme === 'lantern' ? 'House-Night' : 'House') :
      ({ cove: 'Studio-Day', amber: 'Lounge', lantern: 'Studio-Evening' })[theme]
  const url = images[scene]
  const alt = room ? people[room].name + '的房间' : house ? '晴砚居' : '晴和砚在海边的家'
  return url ? <img className={'s-scene ' + className} src={url} alt={alt} /> : null
}

export function Status({ value }) {
  const approved = ['Accepted', 'Done', 'Finished'].includes(value)
  const waiting = ['WaitingQuota', 'NeedsReview', 'WaitingInput', 'Ready', 'Review'].includes(value)
  const failed = ['Blocked', 'Failed', 'Interrupted'].includes(value)
  return <i className={'s-status ' + (approved ? 'complete' : failed ? 'fail' : waiting ? 'wait' : ['Running', 'Planning', 'Verifying', 'Preparing'].includes(value) ? 'live' : '')}>
    {approved ? <I name="check" size={12} /> : failed || waiting ? '!' : ''}
  </i>
}

export function Sheet({ title, close, children, wide = false }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-label={title} className={'s-sheet' + (wide ? ' wide' : '')} onCancel={close}
    onClick={event => { if (event.target === ref.current) close() }}>
    <div className="s-sheet-body"><div className="s-row"><h2>{title}</h2><Tool label="关闭" name="close" onClick={close} /></div>{children}</div>
  </dialog>
}

// Each conversation owns its draft, including a stable request key for uncertain network replies.
export function useDraft(owner) {
  const { drafts, setDrafts } = useDesk()
  const id = chatScope(drafts, owner)
  const item = drafts[id]
  function edit(text) {
    const key = requestId()
    setDrafts(items => {
      const starter = items[id]?.starter
      const flow = items[id]?.workflow
      return { ...items, [id]: { ...items[id], text, id: key, starter: starter && text.startsWith(starter) ? starter : undefined,
        workflow: flow && text.startsWith(flow.prefix) ? flow : undefined } }
    })
  }
  function applyWorkflow(row) {
    const key = requestId()
    setDrafts(items => {
      const old = items[id] || {}
      const prefix = row ? workflowPrefix(row) : ''
      const text = (old.text || '').slice(old.workflow?.prefix.length || 0)
      return { ...items, [id]: { ...old, text: prefix + text, id: key, starter: undefined,
        workflow: row ? { id: row.id, prefix } : undefined } }
    })
  }
  function suggest(starter) {
    const key = requestId()
    setDrafts(items => items[id] !== item ? items :
      { ...items, [id]: { ...item, id: key, text: starter, starter, workflow: undefined } })
  }
  // A rejected turn is recorded. Retrying it after a new authorization needs a fresh key.
  // Transport failures keep their key so that an uncertain reply cannot duplicate real work.
  function retry() {
    const key = requestId()
    setDrafts(items => items[id] === item ? { ...items, [id]: { ...item, id: key } } : items)
  }
  function bind(target) {
    const key = requestId()
    setDrafts(items => bindChatTarget(items, owner, target, key))
  }
  function setMode(mode) {
    const key = requestId()
    setDrafts(items => ({ ...items, [id]: { ...items[id], mode, id: key } }))
  }
  function choose(choice) {
    const key = requestId()
    setDrafts(items => ({ ...items, [id]: { ...items[id], choice, id: key } }))
  }
  function assignProject(projectId) {
    const key = requestId()
    setDrafts(items => selectChatProject(items, owner, projectId, key))
  }
  function attach(files) {
    const key = requestId()
    setDrafts(items => ({ ...items, [id]: { ...items[id], files, id: key } }))
  }
  function sent() {
    setDrafts(items => {
      if (items[id] !== item) return items
      const next = { ...items }
      if (id !== owner && chatScope(items, owner) === id) {
        if (item?.target) delete next['target:' + owner]
        else next['selection:' + owner] = ''
      }
      if (item?.mode === 'talk') next[id] = { mode: 'talk', projectId: item.projectId }
      else delete next[id]
      return next
    })
  }
  return { text: item?.text || '', starter: item?.starter, suggest, request: item?.id, mode: item?.mode || 'auto', setMode, target: item?.target, bind, choice: item?.choice, choose, edit, sent,
    projectId: item?.projectId || '', assignProject, workflow: item?.workflow, applyWorkflow, retry, files: item?.files || [], attach }
}

export function Editor({ draft, placeholder, onSend, disabled, stop, extra, supportsFiles = true, maxLength = 4000 }) {
  const field = useRef(null)
  const inFlight = useRef(false)
  const [sending, setSending] = useState(false)
  const upload = useFileInput(draft.files, draft.attach, sending, supportsFiles)
  const message = fileMessage(draft.text, draft.files)
  useEffect(() => {
    const area = field.current
    area.style.height = 'auto'
    area.style.height = Math.min(area.scrollHeight, 132) + 'px'
  }, [draft.text])
  async function submit() {
    if (inFlight.current || disabled || !message || upload.blocked) return
    inFlight.current = true
    setSending(true)
    try { if (await onSend(message, draft.request)) draft.sent() }
    finally { inFlight.current = false; setSending(false) }
  }
  return <div className="s-editor" {...upload.events}>
    {extra}
    {upload.tray}
    {upload.picker}
    <textarea ref={field} rows={1} maxLength={maxLength} placeholder={draft.files.length ? '添加说明，留空将简要概括附件。' : placeholder}
      aria-label={placeholder} value={draft.text}
      onChange={e => draft.edit(e.target.value)} onKeyDown={e => {
        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) { e.preventDefault(); submit() }
      }} />
    {stop ? <Tool name="stop" label="停止" onClick={stop}/> :
      <Tool name="send" label="发送" onClick={submit} disabled={!message || upload.blocked || disabled || sending} />}
  </div>
}
