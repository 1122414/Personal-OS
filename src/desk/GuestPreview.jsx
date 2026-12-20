import React, { useEffect, useRef, useState } from 'react'
import { guestPage, publicScenes } from '../guest/page'
import template from '../guest/house.html?raw'
import { I, images, useDesk } from './parts'

async function inlineScene(name, signal) {
  const response = await fetch(images[name], { signal, redirect: 'error', mode: 'same-origin' })
  if (!response.ok) throw new Error('无法打开插画')
  const blob = await response.blob()
  if (blob.size > 6 * 1024 * 1024 || blob.type !== 'image/png') throw new Error('访客插画格式无效')
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve([name, reader.result])
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}

export function GuestPreview({ close }) {
  const { themed } = useDesk()
  const [content, setContent] = useState('')
  const [error, setError] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    const controller = new AbortController()
    dialog.showModal()
    const names = themed && publicScenes.every(name => images[name]) ? publicScenes : []
    Promise.all(names.map(name => inlineScene(name, controller.signal))).then(rows => {
      if (!controller.signal.aborted) setContent(guestPage(template, Object.fromEntries(rows)))
    }).catch(() => {
      if (!controller.signal.aborted) { setError(true); setContent(guestPage(template)) }
    })
    return () => { controller.abort(); dialog.close() }
  }, [themed])
  return <dialog className="s-guest" aria-label="访客预览" ref={ref} onCancel={close}>
    <header className="s-row">
      <span>{error ? '插画未载入 · 纯文字预览' : '访客预览 · 尚未发布'}</span>
      <button className="s-link" onClick={close}>回到私人空间<I name="close"/></button>
    </header>
    {content ? <iframe title="三天世界的访客页面" sandbox="allow-scripts" referrerPolicy="no-referrer" srcDoc={content}/> :
      <p role="status">正在打开访客页…</p>}
  </dialog>
}
