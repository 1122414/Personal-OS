import React, { useEffect, useState } from 'react'
import Desk from './desk/Desk'
import { destination, fromHash } from './desk/routes'
import useWorkspaceData from './useWorkspaceData.js'
import { Button, Field, Modal } from './ui.jsx'
import TodoReminder from './TodoReminder.jsx'
import ModelField from './ModelField.jsx'
import { modelChoice, modelDefault } from './modelChoice'
import { filePayload } from './workspace'
import { applyDocumentTheme, resolveTheme } from './theme'

function TaskAgent({ item, agents, settings }) {
  const [runtime, setRuntime] = useState(item.runtime || agents.find(agent => agent.available)?.id || 'codex')
  const [model, setModel] = useState(() => item.id ? modelChoice(item) : modelDefault(settings, runtime))
  const [picked, setPicked] = useState(false)
  return <>
    <Field label="执行通道"><select name="runtime" value={runtime} onChange={event => { setPicked(true); setRuntime(event.target.value); setModel(modelDefault(settings, event.target.value)) }} required disabled={['Running', 'Review'].includes(item.status)}>{agents.map(agent => <option key={agent.id} value={agent.id}>{agent.label}{agent.available ? '' : '（本机未找到）'}</option>)}</select></Field>
    <ModelField autoLoad={picked} name="model" agent={agents.find(a => a.id === runtime)} runtime={runtime} value={model} onChange={setModel} />
  </>
}

function ProjectFields({ item, editing }) {
  const [name, setName] = useState(item.name || '')
  const [path, setPath] = useState(item.workspace_path || '')
  const [error, setError] = useState('')
  const picker = window.webkit?.messageHandlers?.chooseProjectDirectory
  async function choose() {
    setError('')
    try {
      const folder = await picker.postMessage({})
      if (!folder) return
      setPath(folder)
      setName(previous => previous.trim() ? previous : folder.split('/').filter(Boolean).at(-1) || '')
    } catch {
      setError('暂时无法打开访达，请手动填写路径。')
    }
  }
  const details = <>
    <Field label="项目说明"><textarea name="description" rows={3} defaultValue={item.description || ''}/></Field>
    <Field label="当前阶段"><input name="stage" defaultValue={item.stage || '规划中'}/></Field>
    {editing && <Field label="状态"><select name="status" defaultValue={item.status}><option value="Active">进行中</option><option value="Paused">已暂停</option><option value="Completed">已完成</option></select></Field>}
  </>
  return <>
    <Field label="项目名称"><input name="name" value={name} onChange={e => setName(e.target.value)} maxLength={120} required autoFocus/></Field>
    <div className="project-directory">
      <Field label="本地工作目录（可选）"><input name="workspace_path" value={path} onChange={e => setPath(e.target.value)} placeholder="/path/to/repository"/></Field>
      {picker && <Button type="button" onClick={choose}>选择文件夹…</Button>}
    </div>
    <p className="project-help">{error || (path.trim() ? '工作台会复制 Git 仓库或空目录。需要带上未提交修改时，在分派任务时选择接管。' :
      editing && !item.empty_start ? '未设置目录的旧项目需要补充工作目录才能派发。' : '留空也能派发。任务归入此项目，每次从独立的空目录开始。')}</p>
    {editing ? details : <details className="project-details"><summary>项目说明与阶段</summary>{details}</details>}
  </>
}

function FormModal({ modal, data, run, close }) {
  const item = modal.value || {}
  const kind = modal.kind
  const editing = kind.endsWith('-edit')
  const names = {
    task: '新建 Agent 任务', 'task-edit': '编辑 Agent 任务', 'todo-edit': '编辑待办', project: '新建项目', 'project-edit': '编辑项目',
    decision: '记录决策', 'decision-edit': '编辑决策', pulse: '编辑项目脉搏',
    'log-edit': '修改日报', channel: '新建频道', 'channel-edit': '编辑频道', intelligence: '添加情报',
    rule: '新建规则', 'rule-edit': '编辑规则', knowledge: '提出知识沉淀',
    'knowledge-edit': '修改并导出 Markdown',
  }

  const agentProjects = data.projects.filter(project => project.workspace_path && project.status !== 'Completed')

  async function submit(event) {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget).entries())
    const dispatch = event.nativeEvent.submitter?.value === 'dispatch'
    let operation
    let payload = values
    if (kind === 'task' || kind === 'task-edit') {
      operation = editing ? 'update_task' : 'create_task'
      payload = editing ? { ...values, id: item.id } : { ...values, intelligence_id: item.intelligence_id || null, record_id: item.record_id || null }
    } else if (kind === 'todo-edit') {
      operation = 'update_todo'; payload = { id: item.id, title: values.title, note: values.note, project_id: values.project_id || null, priority: values.priority }
    } else if (kind === 'project' || kind === 'project-edit') {
      operation = editing ? 'update_project' : 'create_project'
      if (!editing && !values.workspace_path.trim()) payload.empty_start = true
      if (editing) payload.id = item.id
    } else if (kind === 'decision' || kind === 'decision-edit') {
      operation = editing ? 'update_decision' : 'create_decision'
      if (editing) payload.id = item.id
      if (!payload.project_id) delete payload.project_id
    } else if (kind === 'pulse') {
      operation = 'update_project'; payload = { id: item.id, pulse: values.pulse }
    } else if (kind === 'log-edit') {
      operation = 'update_log'; payload.id = item.id; payload.source_event_ids = item.latest_source_event_ids || []; payload.acknowledge_events = values.acknowledge_events === 'on'
    } else if (kind === 'channel' || kind === 'channel-edit') {
      operation = editing ? 'update_channel' : 'create_channel'; if (editing) payload.id = item.id
    } else if (kind === 'intelligence') {
      operation = 'create_intelligence'; payload.project_id ||= null
    } else if (kind === 'rule' || kind === 'rule-edit') {
      operation = editing ? 'update_rule' : 'create_rule'; if (editing) payload.id = item.id
    } else if (kind === 'knowledge') {
      operation = 'propose_knowledge'; payload.task_id = item.id
    } else if (kind === 'knowledge-edit') {
      operation = 'approve_knowledge'; payload = { ...values, id: item.id, choice: 'write' }
    }
    const result = await run(operation, payload)
    if (result && dispatch) await run('start_agent', { task_id: result.id, runtime: result.runtime })
    if (result) { modal.onSaved?.(result); close() }
  }

  return <Modal title={names[kind] || kind} onClose={close}><form onSubmit={submit} className="form-grid">
    {(kind === 'task' || kind === 'task-edit') && <>
      <Field label="任务标题"><input name="title" defaultValue={item.title || ''} required autoFocus maxLength={200} /></Field>
      <Field label="要求与完成标准（Agent 会照着这里做和自检）"><textarea name="description" defaultValue={item.description || ''} rows={5} /></Field>
      {agentProjects.length ? <div className="form-columns"><Field label="在哪个项目目录里做"><select name="project_id" defaultValue={agentProjects.some(project => project.id === item.project_id) ? item.project_id : agentProjects[0].id} required disabled={['Running', 'Review'].includes(item.status)}>{agentProjects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field><TaskAgent item={item} settings={data.settings} agents={data.runtime?.agents || []} /></div>
        : <p className="form-hint">还没有设置本地目录的项目。Agent 任务必须在某个项目目录里执行，请先到「项目」里给项目填写本地工作目录。</p>}
      {!editing && <input type="hidden" name="source" value={item.source || 'Manual'} />}
    </>}
    {kind === 'todo-edit' && <>
      <Field label="待办"><input name="title" defaultValue={item.title} required autoFocus maxLength={200} /></Field>
      <Field label="备注"><textarea name="note" defaultValue={item.note || ''} rows={4} maxLength={2000} /></Field>
      <Field label="优先级"><select name="priority" defaultValue={item.priority || 'medium'}><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></Field>
      <Field label="关联项目（可选）"><select name="project_id" defaultValue={item.project_id || ''}><option value="">无</option>{data.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field>
      {item.long_item_id && <p className="muted">来自阶段事项：{data.long_items?.find(entry => entry.id === item.long_item_id)?.title || '已删除的事项'}</p>}
      <Button type="button" variant="danger" onClick={async () => { if (window.confirm(`删除待办「${item.title}」？删除后无法恢复。`)) { const result = await run('delete_todo', { id: item.id }); if (result) close() } }}>删除待办</Button>
    </>}
    {(kind === 'project' || kind === 'project-edit') && <ProjectFields item={item} editing={editing}/>}
    {(kind === 'decision' || kind === 'decision-edit') && <><Field label="决策标题"><input name="title" defaultValue={item.title || ''} required autoFocus /></Field><Field label="决定内容"><textarea name="content" rows={4} defaultValue={item.content || ''} required /></Field><Field label="原因"><textarea name="reason" rows={2} defaultValue={item.reason || ''} /></Field>{!editing && <Field label="所属项目"><select name="project_id" defaultValue={item.project_id || ''}><option value="">无项目</option>{data.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field>}{editing && <Field label="状态"><select name="status" defaultValue={item.status}><option value="Active">有效</option><option value="Superseded">已替代</option><option value="Archived">已归档</option></select></Field>}</>}
    {kind === 'pulse' && <Field label="项目脉搏"><textarea name="pulse" rows={6} defaultValue={item.pulse || ''} required autoFocus /></Field>}
    {kind === 'log-edit' && <><Field label="今日工作记录"><textarea name="summary" rows={12} defaultValue={item.summary} required autoFocus /></Field>{item.stale && <label><input type="checkbox" name="acknowledge_events" required />我已对照当日时间线核对新增事件</label>}</>}
    {(kind === 'channel' || kind === 'channel-edit') && <><Field label="频道名称"><input name="name" defaultValue={item.name || ''} required autoFocus /></Field><Field label="关注边界（关键词）"><textarea name="boundary" rows={3} defaultValue={item.boundary || ''} placeholder="例如：Coding Agent、模型发布、重要论文" /></Field><Field label="RSS/Atom 来源（每行一个网址）"><textarea name="sources" rows={3} defaultValue={item.sources || ''} placeholder="https://example.com/feed.xml" /></Field><Field label="排除关键词"><textarea name="filter_rule" rows={2} defaultValue={item.filter_rule || ''} placeholder="例如：营销文章、广告" /></Field><Field label="每日最多条数"><input name="daily_limit" type="number" min="1" max="50" defaultValue={item.daily_limit || 8} /></Field></>}
    {kind === 'intelligence' && <><Field label="标题"><input name="title" required autoFocus /></Field><div className="form-columns"><Field label="频道"><select name="channel_id" required defaultValue={item.channel_id || ''}><option value="">选择频道</option>{data.intelligence_channels.filter(c => c.connector !== 'workbuddy').map(channel => <option key={channel.id} value={channel.id}>{channel.name}</option>)}</select></Field><Field label="来源"><input name="source" required /></Field></div><Field label="来源链接"><input name="url" type="url" placeholder="https://" /></Field><Field label="摘要"><textarea name="summary" rows={3} /></Field><Field label="为什么与你有关"><textarea name="why_recommended" rows={3} required /></Field><Field label="关联项目"><select name="project_id"><option value="">无项目</option>{data.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field></>}
    {(kind === 'rule' || kind === 'rule-edit') && <><Field label="规则内容"><textarea name="text" rows={3} defaultValue={item.text || ''} required autoFocus /></Field>{!editing && <Field label="类别"><select name="category"><option value="Daily Log">Daily Log</option><option value="Agent">Agent</option><option value="Intelligence">Intelligence</option><option value="General">General</option></select></Field>}{editing && <Button type="button" variant="danger" onClick={async () => { if (window.confirm('删除这条规则？')) { const result = await run('delete_rule', { id: item.id }); if (result) close() } }}>删除规则</Button>}</>}
    {kind === 'knowledge' && <><Field label="知识标题"><input name="title" defaultValue={item.title || ''} required autoFocus /></Field><Field label="拟保存内容"><textarea name="content" rows={8} defaultValue={item.result || item.description || ''} required /></Field></>}
    {kind === 'knowledge-edit' && <><Field label="知识标题"><input name="title" defaultValue={item.title} required autoFocus /></Field><Field label="写入内容"><textarea name="content" rows={10} defaultValue={item.content} required /></Field></>}
    {kind === 'task' ? <div className="modal-actions"><Button type="button" onClick={close}>取消</Button><Button type="submit" value="create" disabled={!agentProjects.length}>创建</Button><Button type="submit" value="dispatch" variant="primary" disabled={!agentProjects.length}>创建并派出</Button></div>
      : <div className="modal-actions"><Button type="button" onClick={close}>取消</Button><Button type="submit" variant="primary">{kind === 'knowledge-edit' ? '确认写入' : editing ? '保存修改' : '确认'}</Button></div>}
  </form></Modal>
}

export default function App() {
  const [request, setRequest] = useState(() => window.location.hash && window.location.hash !== '#desk' ? fromHash(window.location.hash) : null)
  const [modal, setModal] = useState(null)
  const [notice, setNotice] = useState(null)
  const [, tick] = useState(0)
  const { data, pending, loading, refresh, mutate } = useWorkspaceData(setNotice)

  useEffect(() => {
    const clock = setInterval(() => tick(n => n + 1), 60_000)
    const receive = () => {
      setRequest(fromHash(location.hash))
      if (location.hash !== '#desk') history.replaceState(null, '', '#desk')
    }
    if (location.hash && location.hash !== '#desk') history.replaceState(null, '', '#desk')
    window.addEventListener('hashchange', receive)
    return () => { clearInterval(clock); window.removeEventListener('hashchange', receive) }
  }, [])
  useEffect(() => {
    if (!notice?.message) return
    const timer = setTimeout(() => setNotice(null), 3200)
    return () => clearTimeout(timer)
  }, [notice])
  function navigate(page, id) { setRequest(destination(page, id)) }
  function open(kind, value, onSaved) {
    setModal({ kind, value, onSaved: onSaved || (kind === 'task' ? item => navigate('tasks', item.id) : null) })
  }
  async function run(name, payload, { quiet = false } = {}) {
    try {
      if (payload?.attachments?.length) {
        payload = { ...payload, attachments: await Promise.all(payload.attachments.map(filePayload)) }
      }
      const response = await mutate(name, payload)
      const errors = response.result?.errors
      const warnings = []
      if (errors?.length) warnings.push(`新增 ${response.result.added || 0} 条；${errors.length} 个来源失败：${errors.map(item => item.error).join('；')}`)
      if (response.refreshError) warnings.push('操作已完成，但界面刷新失败；请稍后刷新，无需重复提交。')
      if (warnings.length) {
        setNotice({ error: warnings.join('；') })
      } else if (!quiet) {
        const message = response.result?.message || (name === 'refresh_channel' && (response.result.reason || `已新增 ${response.result.added} 条`))
        setNotice(message ? { message } : null)
      }
      return response.result
    } catch (error) {
      if (quiet) throw error
      setNotice({ error: error.message })
      return null
    }
  }


  const preferences = data?.settings
  const autoTheme = preferences?.theme_mode !== 'manual'
  const theme = resolveTheme(preferences)
  const tint = 100 - (preferences?.theme_transparency ?? 8)
  useEffect(() => { applyDocumentTheme(theme, autoTheme) }, [theme, autoTheme])
  return <div className="studio-shell" data-theme={theme} data-auto-theme={autoTheme ? '1' : '0'} style={{ '--rail-tint': tint + '%' }}>
    {loading ? <div className="s-empty">正在读取工作台…</div> : data ?
      <Desk {...{ data, run, open, navigate, refresh, request }} /> :
      <div className="s-empty"><p>暂时无法连接本机服务</p><Button onClick={() => refresh().catch(e => setNotice({ error: e.message }))}>重新连接</Button></div>}
    {modal && data && <FormModal modal={modal} data={data} run={run} close={() => setModal(null)} />}
    {notice && <div className={'toast s-notice' + (notice.error ? ' error' : '')} role="status">{notice.error || notice.message}<button onClick={() => setNotice(null)} aria-label="关闭通知">×</button></div>}
    {pending && ['generate_brief','generate_project_pulse','summarize_log','generate_cards','sync_workbuddy','refresh_channel'].includes(pending) &&
      <div className="pending-indicator" role="status">正在更新内容…</div>}
    {data && !modal && <TodoReminder data={data} run={run} navigate={navigate}/>}
  </div>
}
