import React, { useState } from 'react'
import { version } from '../../package.json'
import Markdown from '../Markdown'
import ModelField from '../ModelField'
import { choiceLabel, modelDefault } from '../modelChoice'
import { nextPriority, PRIORITIES, todoOrder } from '../todos'
import { useTodoDrag } from './useTodoDrag'
import { HomeItems, RepoOnboarding } from '../HomePanels'
import PersonalState, { RecallCard } from '../PersonalState'
import { TodayCards } from '../learning/Cards.jsx'
import { DataSettings, Preferences } from './Preferences'
import { Shelf, shelfNames } from './Shelf'
import LocalCommands from './LocalCommands'
import { PartnerPreset } from './PartnerModel'
import { WorkReview } from './WorkReview'
import { I, Portrait, Sheet, Status, StudioArt, Tool, images, useDesk } from './parts'
import { labels, people, routeLabel, short, time } from './layout'

function Page({ title, icon, add, index, crumbs, right, children }) {
  const { setDrawer } = useDesk()
  return <div className={'s-columns' + (index ? '' : ' simple')}>
    {index && <div className="s-column-list">
      <div className="s-row s-list-title"><b>{title}</b>{add}</div>
      <div className="s-scroll">{index}</div>
    </div>}
    <div className="s-column-main">
      <header className="s-toolbar">
        <Tool name="hide" label="显示导航" onClick={() => setDrawer(true)}/>
        <div className="s-crumb"><I name={icon}/><span>{title}</span>{crumbs && <><I name="right" size={12}/><b>{crumbs}</b></>}</div>
        <div className="s-actions">{right}</div>
      </header>
      <div className="s-scroll"><div className="s-page">{children}</div></div>
    </div>
  </div>
}

function Row({ label, icon, detail, count, active, onClick }) {
  return <button className={'s-nav-row' + (active ? ' selected' : '')} onClick={onClick}>
    {icon && <I name={icon}/>}<span>{label}{detail && <small>{detail}</small>}</span>{count != null && <small>{count}</small>}</button>
}

function Search({ value, change, label }) {
  return <label className="s-filter"><I name="search"/><input value={value} onChange={e => change(e.target.value)} placeholder={label} aria-label={label}/></label>
}

const reveal = node => { if (node) node.scrollIntoView({ block: 'nearest' }) }

export function Todos({ focus }) {
  const { data, open, run, navigate, lead, start, index, openMission } = useDesk()
  const drag = useTodoDrag(run)
  const [arrange, setArrange] = useState(false)
  const [filter, setFilter] = useState(() => {
    const item = focus && data.todos.find(t => t.id === focus && !t.archived_at)
    if (focus && data.todos.find(t => t.id === focus && t.archived_at)) return 'archived'
    if (!item) return 'today'
    return item.done_at ? 'done' : data.today_todos.some(t => t.id === focus) ? 'today' : 'later'
  })
  const [selected, setSelected] = useState(focus)
  const [title, setTitle] = useState('')
  const [pending, setPending] = useState(false)
  const todos = data.todos.filter(t => !t.archived_at).sort(todoOrder)
  const today = new Set(data.today_todos.map(t => t.id))
  const groups = { today: todos.filter(t => today.has(t.id) && !t.done_at), later: todos.filter(t => !today.has(t.id) && !t.done_at),
    archived: data.todos.filter(t => t.archived_at), done: todos.filter(t => t.done_at).sort((a, b) => b.done_at.localeCompare(a.done_at)) }
  const names = { today: '今天', later: '待办池', done: '已完成', archived: '已归档', longer: '阶段事项', state: '个人状态' }
  const sortable = ['today', 'later'].includes(filter)
  const isList = !['longer','state'].includes(filter)
  const current = names[filter] || index.projects.get(filter)?.name || '未归类'
  const list = groups[filter] || todos.filter(t => !t.done_at && (t.project_id || 'none') === filter)
  const done = filter === 'today' ? groups.done.filter(t => t.done_at.startsWith(data.today)) : []
  async function add(e) {
    e.preventDefault()
    if (!title.trim() || pending) return
    setPending(true)
    try {
      const item = await run('create_todo', { title, today: filter === 'today', project_id: index.projects.get(filter)?.id })
      if (item) setTitle(old => old === title ? '' : old)
    } finally { setPending(false) }
  }
  function row(t) {
    const linked = data.missions.find(m => m.todo_id === t.id && m.status !== 'Canceled')
    const restore = !!t.archived_at
    const { className = '', ...handlers } = sortable ? drag.row(t, filter, list) : {}
    const pos = list.findIndex(item => item.id === t.id)
    const move = before => run('move_todo', { id: t.id, before_id: before?.id || null, today: filter === 'today' })
    const carried = data.today_todos.find(item => item.id === t.id)?.carried_days
    return <div {...handlers} className={'s-todo ' + className} key={t.id} ref={t.id === focus ? reveal : undefined}>
      <div className="s-line">
        {!restore && <button className={'s-ring' + (t.done_at ? ' done' : '')} aria-label={(t.done_at ? '取消完成 ' : '完成 ') + t.title} onClick={() => run('toggle_todo', { id: t.id })}>{t.done_at && <I name="check" size={15}/>}</button>}
        <button onClick={() => setSelected(selected === t.id ? null : t.id)} className={'s-todo-title' + (t.done_at ? ' done' : '')}>
          <b>{t.title}</b>{t.project_id && <small>{index.projects.get(t.project_id)?.name}</small>}
          {!!carried && <small>{carried === 1 ? '昨天未完成' : carried + ' 天前'}</small>}
          {t.note && <p>{t.note}</p>}
        </button>
        {restore || arrange ? <>
          {!restore && !t.done_at && <button className="s-link" onClick={() => run('plan_todo', { id: t.id, today: !today.has(t.id) })}>{today.has(t.id) ? '移回待办池' : '加入今天'}</button>}
          {sortable && !t.done_at && <>
            <Tool name="up" label={'上移 ' + t.title} disabled={pos <= 0} onClick={() => move(list[pos-1])}/>
            <Tool name="down" label={'下移 ' + t.title} disabled={pos >= list.length - 1} onClick={() => move(list[pos+2])}/>
          </>}
          <button className="s-link" onClick={() => run('archive_todo', { id: t.id, restore })}>{restore ? '取消归档' : '归档'}</button>
        </> : t.done_at ? <time>{time(t.done_at)}</time> : linked ?
          <button className="s-link" onClick={() => openMission(linked, true)}>{labels[linked.status]}<I name="right" size={12}/></button> :
          <button className="s-link" onClick={() => setSelected(selected === t.id ? null : t.id)}>交给{people[lead].name}准备</button>}
        <Tool name="more" label={'编辑 ' + t.title} onClick={() => open('todo-edit', t)}/>
      </div>
      {selected === t.id && !restore && !t.done_at && !arrange && <div className="s-tip">
        <b>让{people[lead].name}准备</b><p>准备好材料后交给你，待办仍由你亲自完成。</p>
        <div className="s-row"><button className="s-link" onClick={() => run('plan_todo', { id: t.id, today: !today.has(t.id) })}>
          {today.has(t.id) ? '移回待办池' : '加入今天'}</button>
          <button className="s-link" onClick={() => run('update_todo', { id: t.id, priority: nextPriority(t.priority) })}>优先级 · {PRIORITIES[t.priority] || '中'}</button>
          <button className="s-link" onClick={() => run('archive_todo', { id: t.id })}>归档</button>
          {linked ? <button className="s-link" onClick={() => openMission(linked, true)}>查看准备进度</button> :
          <button className="s-btn primary" onClick={() => start({ todo: t, project: t.project_id, goal: '为「' + t.title + '」准备材料。' + (t.note || ''),
            constraints: '仅准备草稿，不发送、不替我确认完成。' })}>分派准备工作</button>}</div>
      </div>}
    </div>
  }
  return <Page title="待办" icon="todo" crumbs={current}
    right={isList && filter !== 'archived' && <button className="s-link" aria-pressed={arrange} onClick={() => setArrange(!arrange)}>{arrange ? '完成整理' : '排序与归档'}<I name="gear"/></button>}
    add={<Tool label="新增待办" name="plus" onClick={() => { setFilter('today'); requestAnimationFrame(() => document.getElementById('s-new-todo')?.focus()) }}/>}
    index={<>{['today','later','done','archived'].map((id, i) => <Row key={id} label={names[id]} icon={['sun','folder','todo','library'][i]} count={groups[id].length} active={id === filter} onClick={() => setFilter(id)}/>)}
      {['longer','state'].map(id => <Row key={id} label={names[id]} icon={id === 'longer' ? 'clock' : 'home'} active={id === filter} onClick={() => setFilter(id)}/>)}
      <div className="s-subtitle">按项目</div>
      {[...data.projects, { id: 'none', name: '未归类' }].map(p => <Row key={p.id} label={p.name} icon="folder" count={todos.filter(t => !t.done_at && (t.project_id || 'none') === p.id).length} active={p.id === filter} onClick={() => setFilter(p.id)}/>)}</>}>
    <div className="s-heading"><h1>{current}</h1><span>{new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' })}</span></div>
    {filter === 'longer' && <div className="s-tools"><HomeItems data={data} run={run} navigate={navigate}/></div>}
    {filter === 'state' && <div className="s-tools"><PersonalState data={data} run={run}/></div>}
    {filter === 'today' && <div className="s-row s-planning">
      {groups.later.length > 0 && <select aria-label="从待办池里挑" value="" onChange={e => e.target.value && run('plan_todo', { id: e.target.value, today: true })}>
        <option value="">从待办池里挑…</option>{groups.later.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}</select>}
      {data.runtime.codex_available && todos.length > 1 && <button className="s-link" onClick={() => run('generate_brief', {})}>建议先做什么</button>}
      {(data.brief || []).map(t => <button key={t.todo_id} className="s-link" title={t.reason} onClick={() => run('plan_todo', { id: t.todo_id, today: true })}>{t.title}</button>)}
    </div>}
    {isList && !['done', 'archived'].includes(filter) && <form onSubmit={add} className="s-add"><Tool name="plus" label="保存待办" type="submit" disabled={pending || !title.trim()}/>
      <input id="s-new-todo" placeholder={filter === 'today' ? '添加今天要做的事' : '记一件要做的事'} aria-label="添加待办" value={title} maxLength={200} onChange={e => setTitle(e.target.value)} /></form>}
    {drag.error && <p role="alert">{drag.error}</p>}
    {isList && <div {...(sortable ? drag.column(filter) : {})}>{list.map(row)}</div>}
    {filter === 'archived' && !list.length && <p className="s-muted">还没有归档的待办。</p>}
    {filter === 'done' && !list.length && <p className="s-muted">这里会保留你亲自完成的待办。</p>}
    {done.length > 0 && <><h3 className="s-chapter">今天已完成</h3>{done.map(row)}</>}
    {filter === 'today' && data.learning_topics.length > 0 &&
      <div className="s-tools s-today-study"><TodayCards data={data} run={run} navigate={navigate}/></div>}
  </Page>
}

export function Projects() {
  const { data, index, project, setProjectId, open, start, openMission, selectTask, run } = useDesk()
  const [filter, setFilter] = useState('')
  const [scan, setScan] = useState(false)
  const [query, setQuery] = useState('')
  const projects = data.projects.filter(p => (!filter || p.status === filter) && p.name.toLowerCase().includes(query.toLowerCase()))
  const current = projects.find(p => p.id === project?.id) || projects[0]
  const addProject = () => open('project', null, p => { setFilter(''); setQuery(''); setProjectId(p.id) })
  const tasks = data.missions.filter(m => m.project_id === current?.id)
  const activity = data.events.filter(e => e.project_id === current?.id)
  const artifacts = data.artifacts.filter(a => data.tasks.some(t => t.project_id === current?.id && t.id === a.task_id))
  const sessions = [...index.tasks.values()].filter(t => !t.mission && t.project_id === current?.id)
  const records = data.decisions.filter(d => d.project_id === current?.id && d.status === 'Active')
  return <Page title="项目" icon="folder" crumbs={current?.name}
    right={current && <button className="s-link" onClick={() => open('project-edit', current)}>项目设置<I name="gear"/></button>}
    add={<Tool name="plus" label="新建项目" onClick={addProject}/>}
    index={<><Search label="查找项目" value={query} change={setQuery}/>
      <select aria-label="项目状态" className="s-project-filter" value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="">全部项目</option><option value="Active">进行中</option><option value="Paused">已暂停</option><option value="Completed">已完成</option>
      </select>
      <Row label="批量登记" icon="folder" onClick={() => setScan(true)}/>
      {projects.map(p => <Row key={p.id} active={p.id === current?.id} icon="folder" label={p.name} detail={p.description || p.stage} onClick={() => setProjectId(p.id)}/>)}
    </>}>
    {current ? <>
      <div className="s-row s-heading"><h1>{current.name}</h1><button className="s-btn primary" onClick={() => start({ project: current.id })} disabled={current.status !== 'Active'}><I name="plus"/>新任务</button></div>
      <StudioArt house className="s-project-art"/>
      {current.description && <p className="s-text">{current.description}</p>}
      {current.dispatch_profile && <div className="s-line"><I name="split"/><span>常用分工 · {routeLabel(current.dispatch_profile, data.runtime.agents)}</span>
        <button className="s-link" onClick={() => run('clear_dispatch_profile', { id: current.id, version: current.dispatch_profile.version })}>取消直接派发</button></div>}
      <div className="s-row s-chapter"><h3>下次派发时沿用</h3><Tool name="plus" label="新增项目约定" onClick={() => open('decision', { project_id: current.id })}/></div>
      {records.map(r => <button className="s-line" key={r.id} onClick={() => open('decision-edit', r)}><I name="doc"/><b>{r.title}</b><span>{r.content}</span><I name="edit" size={15}/></button>)}
      {!records.length && <p className="s-muted">可以在这里留下项目约定。伙伴的私聊和个人偏好不会随项目发送。</p>}
      <h3 className="s-chapter">最近的工作</h3>
      {tasks.map(m => <button key={m.id} className="s-line" onClick={() => openMission(m, true)}><Status value={m.status}/><span>{short(m.goal, 65)}</span><small>{labels[m.status]}</small><I name="right"/></button>)}
      {sessions.map(t => <button key={t.id} className="s-line" onClick={() => selectTask(t.id)}><I name="doc"/><span>{t.title}</span><small>{t.agent_id}</small><I name="right"/></button>)}
      <details className="s-disclosure" key={current.id}>
        <summary>项目资料</summary>
        <p>{current.stage} · {current.workspace_path || '每次派发使用独立目录'}</p>
        <div className="s-row s-chapter"><h3>项目进展</h3><button className="s-link" onClick={() => open('pulse', current)}>编辑</button>
          {data.runtime.codex_available && <button className="s-link" onClick={() => run('generate_project_pulse', { id: current.id })}>生成进展摘要</button>}</div>
        {current.pulse && <Markdown text={current.pulse}/>}
        {current.pulse_stale && <p className="s-muted">摘要之后又有了新进展。</p>}
        {current.workspace_path && <button className="s-link" onClick={() => open('task', { project_id: current.id })}>手动指定工作目录派单</button>}
        {data.decisions.filter(d => d.project_id === current.id && d.status !== 'Active').map(d =>
          <button className="s-line" key={d.id} onClick={() => open('decision-edit', d)}><span>{d.title}</span><small>历史决策</small></button>)}
        <h3 className="s-chapter">产物与活动</h3>
        {artifacts.map(a => <div className="s-line" key={a.id}><I name="doc"/><span>{a.name}</span><small>{a.change_type || a.kind}</small></div>)}
        {activity.slice(0,20).map(e => <div key={e.id} className="s-line"><small>{e.created_at?.slice(0,10)}</small><span>{e.summary || e.type || e.event_type}</span></div>)}
        {!activity.length && !artifacts.length && <p className="s-muted">还没有产物或活动。</p>}
      </details>
    </> : <div className="s-empty"><h1>项目</h1><p>{query ? '没有找到匹配的项目。' : '登记工作目录，再把要做的事交给伙伴。'}</p><button className="s-btn primary" onClick={addProject}><I name="plus"/>添加项目</button></div>}
    {scan && <Sheet title="批量登记项目" close={() => setScan(false)}><div className="s-tools"><RepoOnboarding run={run}/></div></Sheet>}
  </Page>
}

export function Library() {
  const { data, navigate, run, go, tool } = useDesk()
  const panel = shelfNames[tool?.page] ? tool.page : null
  const [recall, setRecall] = useState(false)
  const review = data.weekly_review?.items || []
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const [writing, setWriting] = useState(false)
  const [content, setContent] = useState('')
  const entries = [
    ...data.records.filter(r => r.origin !== 'topic').map(r => ({ ...r, section: '记录', route: 'records' })),
    ...data.learning_topics.map(t => ({ ...t, section: '学习', content: t.brief || t.goal, route: 'learning' })),
    ...data.daily_logs.map(d => ({ ...d, title: d.date + ' 工作日报', section: '工作日报', content: d.summary, route: 'history' })),
  ].filter(r => [r.title,r.content].join(' ').toLowerCase().includes(query.toLowerCase())).sort((a,b) => b.updated_at.localeCompare(a.updated_at))
  const current = entries.find(e => e.id === selected) || entries[0]
  const body = (current?.content || '').trim()
  const article = body.split('\n')[0].trim() === current?.title ? body.slice(body.indexOf('\n') < 0 ? body.length : body.indexOf('\n') + 1) : body
  return <Page title="资料库" icon="library" crumbs={shelfNames[panel] || current?.section}
    add={<Tool name="edit" label="新建记录" onClick={() => setWriting(true)}/>}
    right={panel ? <button className="s-link" onClick={() => go('library')}>最近更新</button> :
      current && <button className="s-link" onClick={() => navigate(current.route, current.id)}>查看原文<I name="right"/></button>}
    index={<><Search label="搜索笔记、学习和日报" value={query} change={setQuery}/>
      {[['记录','records','doc'],['学习','learning','library'],['情报与资料','sources','doc'],['AI 日报','intelligence','doc'],['工作日报','history','clock'],['工作足迹','traces','folder'],['助手记录','assistant','doc']].map(([name,key,icon]) =>
        <Row key={key} icon={icon} label={name} active={panel === key} onClick={() => navigate(key)}/>)}
      {review.length > 0 && <Row label="本周回顾" count={review.length} icon="clock" onClick={() => setRecall(true)}/>}
      <div className="s-subtitle">最近更新</div>
      {entries.slice(0, 50).map(item => <Row key={item.id} label={item.title} detail={item.section + ' · ' + item.updated_at.slice(0, 10)} active={!panel && current?.id === item.id} onClick={() => { setSelected(item.id); go('library') }}/>)}
    </>}>
    {recall && <Sheet title="本周回顾" close={() => setRecall(false)}><div className="s-tools">
      {review.map(item => <RecallCard key={item.record_id} item={item} record={item.record} topicTitle={item.topic_title} run={run}/>)}
    </div></Sheet>}
    {panel ? <Shelf key={panel} page={panel} focus={tool.focus} anchor={tool.anchor}/> : current ? <><h1>{current.title}</h1><p className="s-muted">{current.section} · {current.updated_at.slice(0,10)}</p>
      {article && <div className="s-article"><Markdown text={article}/></div>}</> :
      <div className="s-empty"><h1>资料库</h1><p>{query ? '没有找到相关内容' : '从一条记录开始。'}</p><button className="s-btn primary" onClick={() => setWriting(true)}>新建记录</button></div>}
    {writing && <Sheet title="新建记录" close={() => setWriting(false)}>
      <textarea rows={9} autoFocus aria-label="记录内容" value={content} onChange={e => setContent(e.target.value)}/>
      <div className="s-end"><button className="s-btn primary" disabled={!content.trim()} onClick={async () => {
        const record = await run('create_record', { content })
        if (record) { go('library'); setSelected(record.id); setWriting(false); setContent(''); setQuery('') }
      }}>保存记录</button></div></Sheet>}
  </Page>
}
function ChannelDefault({ agent }) {
  const { data, run } = useDesk()
  const [choice, setChoice] = useState(() => modelDefault(data.settings, agent.id))
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  async function save() {
    setSaving(true)
    try {
      const result = await run('save_settings', { model_default: { runtime: agent.id, ...choice } })
      setSaved(!!result)
    } finally { setSaving(false) }
  }
  return <div className="s-channel-default">
    <ModelField agent={agent} label={agent.label + '默认'} runtime={agent.id} value={choice} disabled={saving}
      onChange={next => { setChoice(next); setSaved(false) }}/>
    <div className="s-row">
      <small role="status">{saved ? '已保存 · ' + choiceLabel(choice, '沿用客户端配置') : '用于新分工，不改已有会话和项目分工。'}</small>
      <button className="s-btn" type="button" disabled={saving} onClick={save}>保存为默认</button>
    </div>
  </div>
}

function TeamScope({ agents, project, saved }) {
  const { data, run } = useDesk()
  const [members, setMembers] = useState(saved?.members || ['codex'])
  const [adaptive, setAdaptive] = useState(saved?.adaptive ?? true)
  const [busy, setBusy] = useState(false)
  const available = members.length >= 2 && members.every(id => agents.some(a => a.id === id && a.available))
  async function apply(next) {
    if (busy) return
    setBusy(true)
    try {
      await run('set_partner_team', { members: next, adaptive, version: saved?.version, confirmed: true,
        project_id: project?.id, project_version: project?.updated_at })
    } finally { setBusy(false) }
  }
  return <>
    <p className="s-muted">由当前伙伴的模型选择执行者。选中的客户端可能收到本次任务、附件{project && '和项目副本'}。
      最多六条通道，同时运行两个会话。可随时限定人选。</p>
    <label className="s-remember"><input type="checkbox" checked={adaptive} disabled={busy}
      onChange={e => setAdaptive(e.target.checked)}/><span>允许持续统筹
      <small>默认全权托管 D。每次返回后可增派、改派或停止。主笔轮流写入同一副本，最多 8 次调用，含统筹决策。取消勾选可沿用一次分工。</small></span></label>
    <div className="s-team-list">
      {agents.map(a => <label key={a.id}>
        <input type="checkbox" checked={members.includes(a.id)} disabled={busy ||
          (!members.includes(a.id) && (!a.available || members.length >= 6))}
          onChange={e => setMembers(e.target.checked ? [...members, a.id] : members.filter(id => id !== a.id))}/>
        <span><b>{a.label}</b><small>{!a.available ? '未找到命令' : a.login_needed ? '最近登录失效' :
          (a.last_response_at ? '有成功回执' : '登录未验证')}</small></span>
        <small className="s-team-model">{choiceLabel(data.settings.model_defaults?.[a.id], '通道默认')}</small></label>)}
    </div>
    <div className="s-row">
      <button className="s-btn" disabled={!available || busy} onClick={() => apply(members)}>{saved ? '重新确认范围' : '启用自动分工'}</button>
      {saved ? <button className="s-link" disabled={busy} onClick={() => apply([])}>关闭自动分工</button> :
        <small>当前未启用</small>}
    </div>
    {saved && <p className="s-muted">已确认 · {saved.adaptive ? '持续统筹' : '一次分工'} · {saved.members.map(id => agents.find(a => a.id === id)?.label || id).join('、')}。更改范围会停止原分工的后续派发。</p>}
  </>
}

function TeamSettings({ agents }) {
  const { data } = useDesk()
  const [id, change] = useState('')
  const projects = data.projects.filter(p => p.status === 'Active')
  const project = projects.find(p => p.id === id)
  const saved = data.settings.partner_teams?.[id || 'standalone']
  return <details className="s-team-settings">
    <summary>允许伙伴自行选择执行者</summary>
    <div className="s-row"><label htmlFor="teamScope">适用范围</label>
      <select id="teamScope" value={id} onChange={e => change(e.target.value)}>
        <option value="">不关联项目</option>
        {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></div>
    {(!id || project) && <TeamScope key={id + (saved?.version || '')} {...{ agents, project, saved }}/>}
  </details>
}

export function Settings({ panel, setPanel }) {
  const { data, lead, run, go, themed, setThemed } = useDesk()
  const [values, setValues] = useState({})
  const agents = data.runtime.agents.filter(a => !a.remote && a.id !== 'claude')
  const [info, setInfo] = useState('')
  const chosen = ['channels','review','local','preferences','data','reports'].includes(panel) ? panel : 'partners'
  function heading(label) {
    return <div className="s-heading"><h1>{label}</h1></div>
  }
  return <Page title="设置" icon="gear" crumbs={`本机工作台 · ${version}`}
    index={<>
      {[['partners','私人伙伴','home'], ['channels','执行通道','split'], ['review','工作方式','switch'], ['local','本机指令','lock'], ['preferences','个人偏好','gear'], ['reports','日报与来源','doc'], ['data','数据与备份','library']].map(([key,label,icon]) =>
        <Row key={key} active={key === chosen} label={label} icon={icon}
          count={key === 'review' && data.work_review?.due && (data.work_review.last || data.work_review.total > 0) ? '待回顾' : null}
          onClick={() => setPanel(key)}/>)}
    </>}>
    {chosen === 'partners' && <>{heading('私人伙伴')}
      <p className="s-muted">主要伙伴负责接下新目标。已有的工作保持原负责人。</p>
      {Object.entries(people).map(([id, person]) => <section key={id}><div className="s-line">
        <Portrait who={id}/><b>{person.name} · {person.alias}</b><span/>
        <button className="s-link" onClick={() => go('dialog', { who: id })}>私聊与约定</button>
        {lead === id ? <small>主要伙伴</small> : <button className="s-btn" onClick={() => run('set_partner', { partner: id })}>设为主要伙伴</button>}</div><PartnerPreset who={id}/></section>)}
      {images['Qing-Yan'] && <label className="s-line"><I name="home"/><span>晴砚居 · 本地插画主题</span>
        <input type="checkbox" checked={themed} onChange={e => setThemed(e.target.checked)}/></label>}
      <p className="s-muted">伙伴分别选择通道、模型和强度。临时选择不会覆盖默认设置。委派的内容、附件和任务结果会另存在工作台，清空对话不会删除任务。</p>
      <button className="s-link" onClick={() => setPanel('channels')}>管理执行通道<I name="right"/></button>
    </>}
    {chosen === 'channels' && <>{heading('执行通道')}
      <p className="s-muted">找到命令仅代表本机可以定位它。登录状态、订阅额度和费用以对应通道为准。Personal OS 不代填密钥，也不切换计费方式。</p>
      <TeamSettings agents={agents}/>
      {agents.map(agent => <div key={agent.id} className="s-channel-item">
        <button className="s-line" onClick={() => setInfo(info === agent.id ? '' : agent.id)}>
          <Status value={agent.login_needed ? 'Blocked' : agent.last_response_at ? 'Finished' : 'Inbox'}/><b>{agent.label}</b>
          <span>{agent.login_needed ? '最近登录失效 · 请重新登录' : choiceLabel(data.settings.model_defaults?.[agent.id]) ||
            (agent.last_response_at ? '最近返回 ' + agent.last_response_at.slice(0,10) : agent.available ? '已找到命令 · 未验证' : '未配置')}</span><I name="down"/>
        </button>
        {info === agent.id && <div className="s-tip">
          {agent.model_select && <ChannelDefault agent={agent}/>}
          <p>{agent.id === 'glm' ? '只接受独立的 GLM Coding Plan 启动器，需兼容 Claude Code 的输出格式。不要填写密钥或默认 Claude 路径。' :
            agent.id === 'gemini' ? <>有 agy 时可以自动派发。仅有桌面应用时，到
              <button className="s-link" onClick={() => setPanel('local')}>本机指令</button>授权在线的 Antigravity 会话主动领取。</> :
            agent.id === 'cursor' ? '使用 Cursor 订阅。要让晴或砚点名 Claude，请读取模型并选定实际提供的 Opus 版本。无法读取清单时请在原客户端核对登录。' :
            agent.resumable ? '支持按执行回执续接。请填写本机命令名或绝对路径。' : '请填写本机命令名或绝对路径。'}</p>
          <div className="s-row"><input value={values[agent.setting] ?? data.settings[agent.setting] ?? ''} placeholder={agent.binary} aria-label={agent.label + '命令路径'}
            onChange={e => setValues(prev => ({ ...prev, [agent.setting]: e.target.value }))}/>
            <button className="s-btn primary" onClick={async () => {
              if (await run('save_settings', { [agent.setting]: values[agent.setting] ?? data.settings[agent.setting] ?? '' })) setInfo('')
            }}>保存</button></div></div>}
      </div>)}
      <p className="s-muted">Multica 保留在手动通道中，默认不参与目标调度。分栏在本机完成，无需启动 Orca。</p>
    </>}
    {chosen === 'review' && <WorkReview/>}
    {chosen === 'local' && <LocalCommands/>}
    {chosen === 'preferences' && <Preferences/>}
    {chosen === 'reports' && <Preferences sources/>}
    {chosen === 'data' && <DataSettings/>}
  </Page>
}

export function HomeBase() {
  const { go, themed, lead } = useDesk()
  const [room, setRoom] = useState('house')
  const hour = new Date().getHours()
  const evening = hour < 6 || hour >= 18
  const rooms = {
    house: ['门前', evening ? 'House-Night' : 'House', evening ? '门廊的灯还亮着。' : '沿着海边的小径，走到画架旁。'],
    lounge: ['客厅', 'Lounge', '窗边还空着，来一起看会儿海？'],
    studio: ['工作室', evening ? 'Studio-Evening' : 'Studio-Day', '两张椅子，一张大桌子。'],
    qing: ['晴的房间', 'Qing-Room', '晴把今天的海，夹在了明信片中间。'],
    yan: ['砚的书房', 'Yan-Room', '一页书读完，潮水又高了一寸。'],
  }
  const [label, art, caption] = rooms[room]
  const url = themed && (images[art] || (room === 'house' && images.House))
  const hosts = people[room] ? [room] : [lead, lead === 'qing' ? 'yan' : 'qing']
  return <Page title="晴砚居" icon="home" crumbs="私人空间">
    <div className="s-house">
      <nav aria-label="在晴砚居散步">{Object.entries(rooms).map(([key, [name]]) =>
        <button key={key} aria-pressed={key === room} onClick={() => setRoom(key)}>{name}</button>)}</nav>
      {url && <img key={art} className="s-scene" src={url} alt={'晴砚居 · ' + label}/>}
      <h1>{caption}</h1>
      <div className="s-actions">{hosts.map(key =>
        <button className="s-link" key={key} onClick={() => go('dialog', { who: key })}><Portrait who={key} small/>和{people[key].name}聊天</button>)}
        {room === 'studio' && <button className="s-link" onClick={() => go('work')}>回到工作台<I name="right"/></button>}</div>
    </div>
  </Page>
}
