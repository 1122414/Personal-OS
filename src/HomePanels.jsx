import React, { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { action } from './api.js'
import { Button, CollapseTitle, Empty, Modal, Panel, dateLabel, timeLabel, useCollapsed } from './ui.jsx'

const HOME_STATUS = { active: '进行中', paused: '已暂停', done: '已完成' }

function fileName(path) {
  return (path || '').split('/').pop()
}

function SessionRow({ item, onReveal }) {
  return <li className="trace-row" title={item.ref}>
    <span className="trace-kind">{item.label}</span>
    <div><strong>{item.title}</strong>{item.last_text && <p>停在：{item.last_text}</p>}<small>{timeLabel(item.at)}{item.source !== 'workbuddy' && <> · <button className="trace-source" title="在访达中显示" onClick={() => onReveal(item)}>{fileName(item.ref)}</button></>}</small></div>
  </li>
}

function CommitDetail({ commit, onClose }) {
  return createPortal(<Modal title={commit.subject} onClose={onClose}>
    <p className="muted">{commit.project} · {commit.author} · {dateLabel(commit.at)} {timeLabel(commit.at)} · {commit.hash.slice(0, 7)}</p>
    {commit.body && <p className="commit-body">{commit.body}</p>}
    <pre className="commit-stat">{commit.stat || '没有文件改动'}</pre>
  </Modal>, document.querySelector('.app-shell') || document.body)
}

export function LastWork({ data, run }) {
  const work = data.last_work
  const sync = data.trace_sync || {}
  const [commit, setCommit] = useState(null)
  const [sourceError, setSourceError] = useState('')
  const open = async (name, item) => {
    setSourceError('')
    try {
      const { result } = await action(name, { id: item.id })
      if (name === 'show_commit') setCommit(result)
    } catch (error) {
      setSourceError(error.message)
    }
  }
  const reveal = item => open('reveal_trace_source', item)
  const tools = <span className="panel-tools">{work && <span className="overline">{dateLabel(work.date)}</span>}<button className="text-link" onClick={() => run('sync_traces', {})}>刷新</button></span>
  if (!work) return <Panel title="上次工作" action={tools} className="last-work">
    <Empty title={data.projects.length ? '还没有读到工作痕迹' : '登记项目后，这里会出现上次做了什么'} detail="来自已登记项目的 git 提交，以及 Cursor、Codex、WorkBuddy 的会话。" />
  </Panel>
  return <Panel title="上次工作" action={tools} className="last-work"><div className="trace-list">
    {work.groups.map((group, index) => <details key={group.project_id || 'none'} open={index < 2} className="trace-group">
      <summary><strong>{group.name}</strong><small>{[group.commits.length && `${group.commits.length} 次提交`, group.sessions.length && `${group.sessions.length} 段会话`, group.tasks.length && `完成 ${group.tasks.length} 项`].filter(Boolean).join(' · ')}</small></summary>
      <ul>
        {group.tasks.map(item => <li className="trace-row" key={item.id}><span className="trace-kind">{item.kind === 'TodoCompleted' ? '待办' : '任务'}</span><div><strong>{item.title}</strong><small>{timeLabel(item.at)}</small></div></li>)}
        {group.sessions.map(item => <SessionRow key={item.id} item={item} onReveal={reveal} />)}
        {group.commits.map(item => <li className="trace-row" key={item.id} title={item.ref}><span className="trace-kind">提交</span><div><strong>{item.title}</strong><small>{timeLabel(item.at)} · <button className="trace-source" title="查看提交内容" onClick={() => open('show_commit', item)}>{item.ref?.slice(0, 7)}</button></small></div></li>)}
      </ul>
    </details>)}
    {work.unassigned_sessions.length > 0 && <details className="trace-group"><summary><strong>其他会话</strong><small>{work.unassigned_sessions.length} 段 · 未归到已登记项目</small></summary><ul>{work.unassigned_sessions.map(item => <SessionRow key={item.id} item={item} onReveal={reveal} />)}</ul></details>}
    {sync.error_count > 0 && <p className="muted">最近一次同步有 {sync.error_count} 个来源未读完：{sync.errors?.[0]?.error}</p>}
    {sourceError && <p className="muted" role="alert">{sourceError}</p>}
    {commit && <CommitDetail commit={commit} onClose={() => setCommit(null)} />}
  </div></Panel>
}

export function RepoOnboarding({ run }) {
  const [state, setState] = useState({ loading: true, candidates: [], root: '' })
  const [picked, setPicked] = useState([])
  useEffect(() => {
    action('list_repo_candidates', {}).then(({ result }) => {
      setState({ loading: false, candidates: result.candidates, root: result.root, message: result.message })
      setPicked(result.candidates.map(item => item.path))
    }).catch(error => setState({ loading: false, candidates: [], root: '', message: error.message }))
  }, [])
  const toggle = path => setPicked(current => current.includes(path) ? current.filter(item => item !== path) : [...current, path])
  return <Panel title="先登记正在做的项目" className="repo-onboarding" action={<small>{state.root}</small>}>
    <p className="muted">下面是最近 30 天有提交的仓库。登记后，首页会从这些项目读取提交和会话；未登记的仓库不会被读取。</p>
    {state.loading ? <p className="muted">正在查找仓库…</p> : state.candidates.length ? <div className="repo-list panel-body">{state.candidates.map(item => <label key={item.path} className="repo-option"><input type="checkbox" checked={picked.includes(item.path)} onChange={() => toggle(item.path)} /><span><strong>{item.name}</strong><small>{item.commits} 次提交 · 最近 {dateLabel(item.last_commit_at)}</small></span></label>)}</div> : <p className="muted">{state.message || '没有找到最近有提交的仓库，可以在设置中修改扫描目录，或在项目页手动创建。'}</p>}
    <div className="brief-actions"><Button variant="primary" disabled={!picked.length} onClick={() => run('register_projects', { paths: picked })}>登记所选项目</Button></div>
  </Panel>
}

function HomeField({ item, field, label, run }) {
  const [value, setValue] = useState(item[field] || '')
  useEffect(() => setValue(item[field] || ''), [item[field]])
  async function save() {
    if (value.trim() === (item[field] || '')) return
    if (!await run('update_long_item', { id: item.id, [field]: value })) setValue(item[field] || '')
  }
  return <label className="home-field"><span>{label}</span><input value={value} maxLength={500} placeholder="点击填写" onChange={event => setValue(event.target.value)} onBlur={save} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur(); if (event.key === 'Escape') { setValue(item[field] || ''); event.currentTarget.blur() } }} /></label>
}

function NextTodo({ item, run, navigate }) {
  const linked = item.next_todo
  if (!item.next) return null
  if (linked?.done) return <p className="home-next-action done">下一步已完成，填新的下一步</p>
  if (linked) return <p className="home-next-action"><button className="text-link" onClick={() => navigate('todos', linked.id)}>{linked.planned_date ? '已在今天的待办' : '已在待办池'} →</button></p>
  return <p className="home-next-action"><button className="text-link" onClick={() => run('create_todo', { title: item.next.slice(0, 200), today: true, long_item_id: item.id, next_snapshot: item.next })}>→ 今天做</button></p>
}

export function HomeItems({ data, run, navigate }) {
  const items = data.long_items || []
  const [collapsed, toggle] = useCollapsed('personal-os.home-items-collapsed')
  const [showDone, setShowDone] = useState(false)
  const [draft, setDraft] = useState('')
  const title = <CollapseTitle collapsed={collapsed} onToggle={toggle}>阶段事项</CollapseTitle>
  const current = items.filter(item => item.status !== 'done')
  const finished = items.filter(item => item.status === 'done')
  if (collapsed) return <Panel title={title} action={<small>{current.length} 项进行中</small>} className="home-items collapsed" />
  async function add(event) {
    event.preventDefault()
    if (draft.trim() && await run('create_long_item', { title: draft })) setDraft('')
  }
  const remove = item => { if (window.confirm(`删除阶段事项「${item.title}」？删除后无法恢复，由它转成的待办会保留。`)) run('delete_long_item', { id: item.id }) }
  const shown = showDone ? [...current, ...finished] : current
  const toggleDone = finished.length > 0 && <button className="text-link" onClick={() => setShowDone(value => !value)}>{showDone ? '收起已完成' : `已完成 ${finished.length} 项`}</button>
  return <Panel title={title} action={toggleDone} className="home-items">
    <div className="panel-body">
      {shown.length ? shown.map(item => <article className="home-item" key={item.id}>
        <div className="home-item-heading"><strong>{item.title}</strong><span className="home-item-tools"><select aria-label={`${item.title}状态`} value={item.status} onChange={event => run('update_long_item', { id: item.id, status: event.target.value })}>{Object.entries(HOME_STATUS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><button className="icon-button" aria-label={`删除${item.title}`} onClick={() => remove(item)}>×</button></span></div>
        <HomeField item={item} field="progress" label="当前进度" run={run} /><HomeField item={item} field="next" label="下一步" run={run} /><NextTodo item={item} run={run} navigate={navigate} />
      </article>) : <p className="muted">{items.length ? '所有事项都已完成。' : '还没有阶段事项。持续几周的目标（比如秋招准备）放在这里，记进度和下一步。'}</p>}
      <form className="home-item-add" onSubmit={add}><input aria-label="新的阶段事项" value={draft} maxLength={120} placeholder="＋ 新的阶段事项，回车添加" onChange={event => setDraft(event.target.value)} /></form>
    </div>
  </Panel>
}
