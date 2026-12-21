import React, { useEffect, useRef, useState } from 'react'
import { acceptFiles, attachmentHint, fileProblem, fileUrl, transferFiles } from './fileInputs'
import './attachments.css'

function Thumbnail({ file, index, remove }) {
  const dialog = useRef(null)
  const [localUrl, setLocalUrl] = useState('')
  const image = file.id ? file.mime?.startsWith('image/') : /\.(png|jpe?g|gif|webp)$/i.test(file.name) || file.type.startsWith('image/')
  useEffect(() => {
    if (file.id) return
    const url = URL.createObjectURL(file)
    setLocalUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  const src = file.id ? fileUrl(file) : localUrl
  const label = file.name
  const size = file.size < 1048576 ? Math.ceil(file.size / 1024) + ' KB' : (file.size / 1048576).toFixed(1) + ' MB'
  return <div className="s-upload" title={label + ' · ' + size}>
    {image ? <>
      <button className="s-thumb" type="button" aria-label={'预览 ' + label} onClick={() => dialog.current.showModal()}>
        {src && <img alt={label} src={src}/>}
      </button>
      <dialog className="s-photo" ref={dialog} aria-label={'图片预览 ' + label}
        onClick={e => { if (e.target === dialog.current) dialog.current.close() }}>
        <div><b>{label}</b><button type="button" aria-label="关闭图片预览" onClick={() => dialog.current.close()}>×</button></div>
        {src && <img loading="lazy" alt={label} src={src}/>}
      </dialog>
    </> : <a className="s-upload-doc" href={src || undefined} download={label}>
      <span>{label.split('.').at(-1).slice(0, 4).toUpperCase()}</span>
      <div><b>{label}</b><small>{size}{/\.pdf$/i.test(label) && ' · 仅文字'}</small></div>
    </a>}
    {remove && <button type="button" className="s-upload-x" aria-label={'移除 ' + label} onClick={() => remove(index)}>×</button>}
  </div>
}

export function FileList({ files, remove }) {
  return files?.length ? <div className="s-uploads">{files.map((file, i) =>
    <Thumbnail key={file.id || [i, file.name, file.size, file.lastModified].join(':')} file={file} index={i} remove={remove}/>)}</div> : null
}

export function useFileInput(files, change, disabled = false, supported = true) {
  const input = useRef(null)
  const [error, setError] = useState('')
  const [over, setOver] = useState(false)
  useEffect(() => { setError('') }, [supported])
  const reason = '当前通道暂不支持附件，请改选 Codex、Kimi 或兼容的 Claude Code 通道。'
  function add(incoming) {
    if (disabled || !incoming.length) return
    const next = files.concat(incoming)
    const warning = supported ? fileProblem(next) : reason
    setError(warning)
    if (!warning) change(next)
  }
  const events = {
    'data-drop': over || undefined,
    onPaste(e) {
      const pasted = transferFiles(e.clipboardData)
      if (!pasted.length) return
      e.preventDefault()
      add(pasted)
    },
    onDragOver(e) {
      if (!Array.from(e.dataTransfer.types).includes('Files')) return
      e.preventDefault()
      e.dataTransfer.dropEffect = disabled ? 'none' : 'copy'
      setOver(!disabled)
    },
    onDragLeave(e) { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false) },
    onDrop(e) {
      const dropped = transferFiles(e.dataTransfer)
      setOver(false)
      if (!dropped.length) return
      e.preventDefault()
      add(dropped)
    },
  }
  const picker = <>
    <input className="s-file-input" type="file" multiple ref={input} accept={acceptFiles} aria-label="选择图片或文件"
      disabled={disabled} onChange={e => { add(Array.from(e.target.files)); e.target.value = '' }}/>
    <button type="button" className="s-clip" aria-label="添加附件" title={supported ? attachmentHint : reason}
      disabled={disabled} onClick={() => supported ? input.current.click() : setError(reason)}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M20 11 11.3 19.7a5.5 5.5 0 0 1-7.8-7.8l9.7-9.1a3.8 3.8 0 0 1 5.4 5.4l-9.3 9.1a2 2 0 0 1-2.8-2.8L15 6.2"/>
      </svg><span>附件</span>
    </button>
  </>
  const warning = files.length && !supported ? reason : error
  const tray = <>
    <FileList files={files} remove={disabled ? null : i => { change(files.filter((_, j) => i !== j)); setError('') }}/>
    {!!warning && <div role="alert" className="s-file-error">{warning}
      {(supported || !files.length) && <button type="button" aria-label="关闭附件提示" onClick={() => setError('')}>×</button>}</div>}
  </>
  return { events, picker, tray, blocked: !!files.length && !supported }
}
