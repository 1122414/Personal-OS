import React, { useEffect, useState } from 'react'
import { Button, Field, dateLabel } from '../ui.jsx'
import DailyReports from './DailyReports.jsx'

export default function Intelligence(props) {
  return <div className="page intelligence-shell"><DailyReports {...props} /></div>
}

export function Sources({ data, run, open, navigate, focus }) {
  const [scope, setScope] = useState('notes')
  const [channel, setChannel] = useState('')
  const [page, setPage] = useState(0)
  const [revision, refresh] = useState(0)
  const [selection, select] = useState(focus || null)
  const [result, setResult] = useState(null)
  const imported = scope === 'workbuddy'
  const channels = data.intelligence_channels.filter(c => (c.connector === 'workbuddy') === imported)
  const current = channels.find(c => c.id === channel)
  const query = new URLSearchParams({ scope, channel, page }).toString()
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/sources?' + query, { signal: controller.signal })
      .then(res => { if (!res.ok) throw new Error(); return res.json() })
      .then(response => {
        if (controller.signal.aborted) return
        if (!response.items.length && page) setPage(page - 1)
        else setResult({ ...response, query })
      }).catch(() => {
        if (!controller.signal.aborted) setResult({ error: true, query })
      })
    return () => controller.abort()
  }, [query, page, revision])
  const items = result?.query === query ? result.items || [] : []
  const item = items.find(i => i.id === selection) || items[0]
  const mission = item && data.missions.find(m => m.intelligence_id === item.id)
  const project = item && data.projects.find(p => p.id === item.project_id)
  const reload = () => refresh(n => n + 1)
  function filter(next, id = '') {
    setScope(next); setChannel(id); setPage(0); select(null)
  }
  async function update(action, args) {
    if (await run(action, args)) reload()
  }
  function research() {
    open('task', {
      title: '深入研究 · ' + item.title, project_id: item.project_id, intelligence_id: item.id,
      description: [item.source, item.url, item.why_recommended, item.summary].filter(Boolean).join('\n\n'),
    })
  }
  return <div className="page">
    <div className="s-switches">{[['notes','资料'],['workbuddy','WorkBuddy 会话']].map(([key,label]) =>
      <button key={key} aria-pressed={scope === key} onClick={() => filter(key)}>{label}</button>)}</div>
    <div className="s-actions">
      <select aria-label="资料频道" value={channel} onChange={e => filter(scope, e.target.value)}>
        <option value="">全部频道</option>
        {channels.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
      {imported ? <button className="s-link" onClick={() => navigate('settings', 'reports')}>会话同步设置</button> :
        <>
          <button className="s-link" onClick={() => open('channel', null, c => filter(scope, c.id))}>新建频道</button>
          {current && <button className="s-link" onClick={() => open('channel-edit', current, reload)}>编辑频道</button>}
          {!!channels.length && <button className="s-link" onClick={() =>
            open('intelligence', { channel_id: channel }, saved => { filter(scope, saved.channel_id); reload() })}>添加资料</button>}
        </>}
      {current && <button className="s-link" onClick={() =>
        update(imported ? 'sync_workbuddy' : 'refresh_channel', { id: channel })}>刷新来源</button>}
    </div>
    {current?.last_refresh?.errors?.map((e, i) => <p key={i} role="alert">{e.source} · {e.error}</p>)}
    {result?.query !== query ? <p role="status">正在读取…</p> : result.error ?
      <p role="alert">资料读取失败。<Button onClick={reload}>重试</Button></p> : !item ?
      <p className="s-muted">{imported ? '还没有导入会话。' : channels.length ? '这个范围暂无资料。' : '先建一个频道，再添加资料。'}</p> :
      <div className="workspace-split">
        <div className="workspace-list">
          {items.map(row => <button key={row.id} className={'record-option' + (row.id === item.id ? ' selected' : '')} onClick={() => {
            select(row.id)
            if (row.feedback === 'unread') update('feedback_intelligence', { id: row.id, feedback: 'read' })
          }}><small>{row.source} · {dateLabel(row.source_updated_at || row.published_at || row.created_at)}</small>
            <strong>{row.title}</strong></button>)}
          {(page > 0 || result.more) && <div className="s-actions">
            <Button disabled={!page} onClick={() => setPage(page - 1)}>上一页</Button>
            <Button disabled={!result.more} onClick={() => setPage(page + 1)}>下一页</Button>
          </div>}
        </div>
        <article className="s-inspect">
          <h2>{item.title}</h2>
          <small>{[item.source, project?.name, dateLabel(item.fetched_at || item.created_at)].filter(Boolean).join(' · ')}</small>
          <p className="s-text">{item.summary || '暂无摘要'}</p>
          {item.why_recommended && <p className="s-muted">{item.why_recommended}</p>}
          {item.url && <Field label="来源地址"><input readOnly value={item.url}/></Field>}
          {imported && <details className="s-disclosure"><summary>查看会话文本</summary>
            <p>{item.source_status} · {dateLabel(item.source_updated_at)}</p>
            <Field label="原始会话文件"><input readOnly value={item.source_path || ''}/></Field>
            {item.content_incomplete && <p className="notice">部分内容未能读取。</p>}
            <pre>{item.content}</pre></details>}
          <div className="s-actions">
            <Button onClick={() => update('feedback_intelligence', { id: item.id, feedback: 'ignore' })}>忽略</Button>
            <Button disabled={item.feedback === 'save'} onClick={() => update('feedback_intelligence', { id: item.id, feedback: 'save' })}>
              {item.feedback === 'save' ? '已收藏' : '收藏'}</Button>
            {mission && <Button onClick={() => navigate('tasks', mission.id)}>查看研究任务</Button>}
            <Button onClick={research}>交给 Agent 深入研究</Button>
            <Button onClick={() => run('propose_intelligence_knowledge', { id: item.id })}>提出知识沉淀</Button>
            <Button variant="primary" onClick={() => run('create_todo', { title: ('研究 · ' + item.title).slice(0, 200),
              note: [item.source, item.source_path || item.url, item.summary].filter(Boolean).join('\n\n').slice(0, 2000) })}>加入待办</Button>
          </div>
        </article>
      </div>}
  </div>
}
