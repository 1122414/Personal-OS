import React, { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { attentionGroups, attentionNote, decisions, deliveryBrief, goalTitle, grouping, indexDesk, labels, live, panes, people, restoreLayout, short, time } from './layout'
import { DeskContext, I, Portrait, Sheet, Status, Tool, images, useDesk } from './parts'
import Companion from './Companion'
import { closeDispatch, dispatchSource, navigationIntent, scopeKey } from './dispatchDraft'
import { DeliveryPreview, Handoff, Overview, Sessions } from './Sessions'
import { Library, Projects, Settings, Todos } from './Sections'
import Queue from './Queue'
import { ungrouped } from './routes'
import { THEMES, migrateTheme, resolveTheme, themeByHour } from '../theme'

const sections = { work: '工作台', todos: '待办', projects: '项目', library: '资料库', settings: '设置' }
const primary = [['work', 'desk'], ['todos', 'todo'], ['projects', 'folder'], ['library', 'library']]
const storageKey = 'personal-os.layout.v1'
const Dispatch = React.lazy(() => import('./Dispatch'))

function storedLayout() {
  try { return JSON.parse(localStorage.getItem(storageKey)) }
  catch { return null }
}

function Sky({ theme }) {
  const sky = useRef(null)
  useEffect(() => {
    const node = sky.current
    if (!node || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    function move(event) {
      const x = (event.clientX / window.innerWidth - 0.5) * 10
      const y = (event.clientY / window.innerHeight - 0.5) * 8
      node.style.setProperty('--px', x + 'px')
      node.style.setProperty('--py', y + 'px')
    }
    window.addEventListener('pointermove', move)
    return () => window.removeEventListener('pointermove', move)
  }, [])
  return <>
    <div id="sky" ref={sky} aria-hidden="true">
      {Object.entries(THEMES).map(([id, item]) => <div key={id} className={'layer' + (theme === id ? ' on' : '')} data-w={id}
        style={images[item.art] ? { backgroundImage: 'url(' + images[item.art] + ')' } : undefined} />)}
    </div>
    <div id="grain" aria-hidden="true" />
  </>
}

function ThemeMenu({ folded }) {
  const { data, run } = useDesk()
  const [open, setOpen] = useState(false)
  const auto = data.settings.theme_mode !== 'manual'
  const theme = resolveTheme(data.settings)
  const now = new Date()
  const hourTheme = themeByHour(now.getHours())
  useEffect(() => {
    if (!open) return
    const close = event => { if (event.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [open])
  async function save(patch) {
    await run('save_settings', patch)
  }
  return <div className="s-theme-wrap">
    <button className="s-theme-btn" title="切换主题" aria-label="切换主题" aria-expanded={open} aria-haspopup="dialog"
      onClick={() => setOpen(!open)}>
      <i className="s-swatch" />
      <span>{auto ? '自动 · ' : ''}{THEMES[theme].name}</span>
    </button>
    {open && <>
      <button className="s-dismiss" aria-label="关闭主题菜单" onClick={() => setOpen(false)} />
      <div className="s-theme-pop" role="dialog" aria-label="主题">
        <div className="s-switch-row">
          <span>随时间自动切换</span>
          <button type="button" className="s-toggle" role="switch" aria-checked={auto} aria-label="随时间自动切换"
            onClick={() => save(auto ? { theme_mode: 'manual', manual_theme: theme } : { theme_mode: 'auto' })} />
        </div>
        <p className="s-theme-now">{String(now.getHours()).padStart(2, '0')}:{String(now.getMinutes()).padStart(2, '0')} · {THEMES[hourTheme].range}</p>
        {Object.entries(THEMES).map(([id, item]) => <button key={id} type="button" className="s-theme-preview"
          aria-pressed={!auto && migrateTheme(data.settings.manual_theme) === id}
          onClick={() => save({ theme_mode: 'manual', manual_theme: id })}>
          {images[item.art] ? <img className="s-theme-thumb" src={images[item.art]} alt="" /> : <i className="s-theme-thumb" />}
          <span><b>{item.name}</b><small>{item.range}</small></span>
        </button>)}
      </div>
    </>}
  </div>
}

function Rail({ folded, setFolded, tab, setTab, drawer, search, setSearch }) {
  const { data, index, go, section, view, who, lead, mission, layout, selectTask, openMission, start, open } = useDesk()
  const isWork = section === 'work'
  const tasks = tab === 'tasks'
  const items = useMemo(() => grouping(tasks ? data.missions : [...index.tasks.values()], index.projects, search),
    [tasks, data.missions, index, search])
  const today = data.today_todos.filter(item => !item.done_at)
  const waiting = data.missions.filter(m => decisions.includes(m.status)).length
  return <aside className={'s-rail' + (folded ? ' folded' : '') + (drawer ? ' shown' : '')}>
    <div className="s-row s-brand"><span><button title="回到主输入框" onClick={() => go('welcome')}>Personal OS</button></span><Tool name="hide" label={folded ? '展开侧栏' : '收起侧栏'} onClick={() => setFolded(!folded)} /></div>
    <div className="s-people">{Object.entries(people).map(([key, person]) =>
      <button key={key} title={'和' + person.name + '私聊'} aria-label={'和' + person.name + '私聊'} className={(who === key && view === 'dialog') ? 'talking' : ''}
        onClick={() => go('dialog', { who: key })}><Portrait who={key} />
        <span><b>{person.name}{lead === key && <i aria-label="主要伙伴" />}</b><small>{person.alias}</small></span>
      </button>)}</div>
    <nav aria-label="工作区主导航">{primary.map(([id, icon]) =>
      <button key={id} className={section === id ? 'selected' : ''} title={sections[id]} aria-label={sections[id]} onClick={() => go(id === 'work' && waiting ? 'attention' : id)}>
        <I name={icon} size={18}/><span>{sections[id]}</span>
        {id === 'todos' && today.length > 0 && <em>{today.length}</em>}
        {id === 'work' && waiting > 0 && <em className="attention">{waiting}</em>}
      </button>)}</nav>
    {isWork ? <div className="s-index">
      <div className="s-tabs">{[['tasks', '任务'], ['sessions', '会话']].map(([id, label]) =>
        <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>)}</div>
      <div className="s-filter"><I name="search" size={15}/><input id="global-command" placeholder={tasks ? '查找任务' : '查找会话'} aria-label="查找任务与会话"
        value={search} onKeyDown={e => { if (e.key === 'Escape') setSearch('') }} onChange={e => setSearch(e.target.value)} />
        <Tool name={search ? 'close' : 'plus'} label={search ? '清空搜索' : '分派新任务'} onClick={() => search ? setSearch('') : start()} /></div>
      <div className="s-scroll">{items.map(group => <div key={group.items[0].project_id ?? ':none'} className="s-group">
        <div className="s-subtitle">{group.project}</div>
        {group.items.map(item => {
          const slot = layout.ids.indexOf(item.id)
          const selected = tasks ? view !== 'attention' && item.id === mission?.id : slot >= 0
          const value = tasks ? item.status : item.runs[0]?.status || item.status
          return <div key={item.id} className={'s-entry' + (selected ? ' selected' : '')}>
            <button onClick={() => tasks ? openMission(item, true) : selectTask(item.id)} title={item.goal || item.title}>
              <Status value={value}/><span><b>{(tasks ? item.trial : item.mission?.trial) && '试验 · '}{goalTitle(tasks ? item.goal : item.title, 18)}</b>
                <small>{tasks ? labels[item.status] + ' · ' + Object.keys(item.sessions).length + ' 个会话' :
                  item.agent_id + ' · ' + (labels[value] || '已登记')}</small></span>
              {!tasks && selected && layout.ids.length > 1 && <em>{slot ? '右栏' : '左栏'}</em>}
            </button>
            {!tasks && !selected && layout.active && <Tool label={'并排查看 ' + item.title} name="split" onClick={() => selectTask(item.id, true)} />}
          </div>
        })}
      </div>)}
        {!items.length && <div className="s-quiet">{search ? '未找到匹配项' : tasks ? '还没有目标' : '还没有会话'}</div>}
      </div>
      <button className="s-index-end" onClick={() => go('queue', { tool: 'tasks' })}>任务与审核<I name="right" size={13}/></button>
    </div> : section !== 'todos' && <div className="s-index">
      <div className="s-scroll"><div className="s-row s-subtitle">常用项目<Tool name="plus" label="新建项目" onClick={() => open('project')}/></div>
        {data.projects.filter(p => p.status === 'Active').slice(0, 5).map(p => <button className="s-pin" key={p.id} onClick={() => go('projects', { project: p.id })}><I name="folder" size={15}/><span>{p.name}</span></button>)}
        <div className="s-row s-subtitle">今天要做<Tool name="plus" label="打开待办" onClick={() => go('todos')}/></div>
        {today.slice(0, 4).map(t => <button key={t.id} className="s-pin" onClick={() => go('todos')}><Status value="Inbox"/><span>{t.title}</span></button>)}
      </div></div>}
    <footer className="s-foot">
      <ThemeMenu folded={folded} />
      <button title="设置" aria-label="设置" className={'s-tool' + (section === 'settings' ? ' selected' : '')} onClick={() => go('settings')}><I name="gear"/>{data.work_review?.due && (data.work_review.last || data.work_review.total > 0) && <em>回顾</em>}</button>
    </footer>
  </aside>
}

function pairedSessions(m) {
  const sessions = m.sessions
  return [...new Set([sessions.writer, sessions[m.review_role], sessions.peer, ...Object.values(sessions).reverse()].filter(Boolean))].slice(0, 2)
}

function Toolbar() {
  const { view, lead, go, who, mission, project, assignment, layout, index, openMission, start, sendLayout, setDrawer, selectTask, dispatches, setDispatches } = useDesk()
  const draft = assignment && dispatches[assignment.source]?.forms[scopeKey(assignment.scope)]
  const [discard, setDiscard] = useState(false)
  const [menu, setMenu] = useState(false)
  useEffect(() => {
    if (!menu) return
    const close = event => { if (event.key === 'Escape') setMenu(false) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [menu])
  const active = index.tasks.get(layout.active)
  const current = ['summary', 'handoff', 'sessions'].includes(view) && mission
  const titles = { queue: '任务与审核', attention: '等你处理', dialog: '与' + people[who].name + '对话', welcome: '与' + people[lead].name + '对话', dispatch: '新任务', handoff: '转交任务' }
  const title = view === 'summary' ? '任务详情' : titles[view] || goalTitle(current?.goal || active?.title || '工作台')
  const projectName = ['dispatch', 'attention'].includes(view) ? '工作台' : current?.project_name || project?.name || '工作台'
  const panesOpen = layout.ids.length > 0
  const rightOptions = [...index.tasks.values()].filter(item => !layout.ids.includes(item.id))
  return <header className="s-toolbar">
    <Tool name="hide" label="显示导航" onClick={() => setDrawer(true)}/>
    <div className="s-crumb"><I name="folder"/><span>{projectName}</span><I name="right" size={13}/><b>{title}</b>
      {current && <button disabled={!!current.trial || ['Accepted','Canceled'].includes(current.status)} onClick={() => go('handoff')}>{people[current.lead].name}在跟进</button>}
    </div>
    <div className="s-actions">
      {view === 'sessions' && current && <button className="s-link" onClick={() => openMission(current, true)}>任务详情<I name="right" size={13}/></button>}
      {view !== 'sessions' && panesOpen && <button className="s-link" onClick={() => go('sessions')}>{layout.ids.length > 1 ? '回到双栏' : '回到会话'}<I name="right" size={13}/></button>}
      {panesOpen && <div className="s-menu-wrap">
        <Tool name="split" label="布局与会话" onClick={() => setMenu(!menu)}><I name="down" size={12}/></Tool>
        {menu && <><button className="s-dismiss" aria-label="关闭菜单" onClick={() => setMenu(false)}/><div className="s-menu" onClick={() => setMenu(false)}>
          {layout.ids.length === 2 && <>
            <button onClick={() => { sendLayout({ type: 'zoom' }); go('sessions') }}>{layout.zoom ? '恢复双栏' : '专注当前栏'}</button>
            <button onClick={() => { sendLayout({ type: 'swap' }); go('sessions') }}>交换左右栏</button>
            <button onClick={() => sendLayout({ type: 'resize', ratio: 50 })}>恢复等宽</button>
          </>}
          {current && <button onClick={() => openMission(current)}>显示任务全部会话</button>}
          {rightOptions.map(t => <button key={t.id} onClick={() => selectTask(t.id, true)}>并排查看 · {t.title}</button>)}
          <button onClick={() => go('work')}>返回工作台</button>
        </div></>}
      </div>}
      {draft && !draft.pending && <button className="s-link s-faint" onClick={() => setDiscard(true)}>丢弃草稿</button>}
      {discard && draft && <Sheet title="丢弃当前范围的草稿？" close={() => setDiscard(false)}>
        <p>只清除本页未提交的内容，其他项目和原对话不受影响。</p>
        <div className="s-end"><button className="s-btn" onClick={() => setDiscard(false)}>继续编辑</button>
          <button className="s-btn danger" onClick={() => {
            setDispatches(book => closeDispatch(book, assignment.source, assignment.scope, null, true))
            go(assignment.origin, assignment.back)
          }}>确认丢弃</button></div>
      </Sheet>}
      {['dispatch', 'handoff'].includes(view) ? <button className="s-btn" onClick={() => current ? openMission(current, true) : go(assignment?.origin || 'work', assignment?.back)}>
        {draft && !draft.pending ? '暂存并返回' : draft ? '返回' : '取消'}</button> :
        <button className="s-btn primary" onClick={() => start()}><I name="plus" size={16}/>新任务</button>}
    </div>
  </header>
}

function Attention() {
  const { data, lead, openMission, go } = useDesk()
  const groups = attentionGroups(data.missions)
  const waiting = groups.reduce((total, group) => total + group.items.length, 0)
  const actions = { WaitingInput: '去回复', Ready: '看成果', NeedsReview: '亲自核对', Blocked: '查看原因', WaitingQuota: '查看通道' }
  const { overnight, summary } = deliveryBrief(data.missions)
  return <div className="s-scroll"><div className="s-page s-attention">
    <div className="s-row s-title">
      <div><h1>{overnight ? '昨晚八点以来，收到 ' + overnight + ' 份待验收成果。' :
        waiting ? '有 ' + waiting + ' 件事等你看看。' : '暂时没有需要你处理的事。'}</h1>
        <p>{people[lead].name} · {data.today}{summary && ' · ' + summary}</p></div>
      <Portrait who={lead}/>
    </div>
    {groups.map(group => <section key={group.title}>
      <h3>{group.title}<small>{group.items.length}</small></h3>
      {group.items.map(m => <button className="s-decision" key={m.id} onClick={() => openMission(m, true)}>
        <Portrait who={m.lead} small/>
        <span><small>{m.project_name} · {people[m.lead].name} · {m.updated_at.slice(5, 10)} {time(m.updated_at)}{m.trial && ' · 试验'}</small>
          <strong title={m.goal}>{goalTitle(m.goal, 45)}</strong>
          {['Ready','NeedsReview'].includes(m.status) && <DeliveryPreview mission={m}/>}
          {['Ready','NeedsReview'].includes(m.status) && m.result?.trim() && <span>{short(m.result.trim(), 155)}</span>}
          <span className={m.status === 'Ready' ? 's-muted' : 's-waiting'}>{short(attentionNote(m), 170)}</span>
        </span>
        <span className="s-link">{actions[m.status]}<I name="right" size={14}/></span>
      </button>)}
    </section>)}
    <button className="s-link" onClick={() => go('welcome')}>和{people[lead].name}说件事<I name="right"/></button>
  </div></div>
}

export default function Desk({ data, run, refresh, open, navigate, request }) {
  const index = useMemo(() => indexDesk(data), [data])
  const direct = useMemo(() => ungrouped(data), [data])
  const [tool, setTool] = useState(null)
  const lead = data.settings.partner_lead || 'qing'
  const saved = useMemo(() => storedLayout() || data.settings.desk_view, [])
  const initial = data.missions.find(m => decisions.includes(m.status) || live.includes(m.status)) || data.missions[0]
  const [layout, sendLayout] = useReducer(panes, saved, value => restoreLayout(value, index.tasks))
  const [panel, setPanel] = useState('partners')
  const [todoFocus, setTodoFocus] = useState(null)
  const [view, setView] = useState(() => layout.ids.length ? 'sessions' :
    data.missions.some(m => decisions.includes(m.status)) ? 'attention' : initial ? 'summary' : 'welcome')
  const [target, setTarget] = useState(initial?.id)
  const [who, setWho] = useState(lead)
  const [discussion, setDiscussion] = useState(null)
  const [projectId, setProjectId] = useState('')
  const [drafts, setDrafts] = useState({})
  const [assignment, setAssignment] = useState(null)
  const [dispatches, setDispatches] = useState({})
  const [navigation] = useState(navigationIntent)
  const [drawer, setDrawer] = useState(false)
  const [folded, setFolded] = useState(false)
  const [tab, setTab] = useState(view === 'attention' ? 'tasks' : 'sessions')
  const [search, setSearch] = useState('')
  const [following, setFollowing] = useState(null)
  const [themed, setThemed] = useState(() => Boolean(images['Qing-Yan']) && (saved?.themed ?? true))
  const [sideWidth, setSideWidth] = useState(() => {
    const n = saved?.side_width
    return Number.isInteger(n) ? Math.max(280, Math.min(540, n)) : 356
  })
  const [sideFold, setSideFold] = useState(() => saved?.side_fold === true)
  const section = Object.hasOwn(sections, view) ? view : 'work'
  const active = index.tasks.get(layout.active)
  const mission = view === 'sessions' ? active?.mission : index.missions.get(target)
  const activeProjectId = view === 'sessions' ? active?.project_id : view === 'summary' ? mission?.project_id :
    view === 'projects' ? projectId : null
  const project = index.projects.get(activeProjectId)

  function go(next, options = {}) {
    navigation.move()
    setDrawer(false)
    if (['library', 'queue', 'todos'].includes(next)) setTool({ page: options.tool, focus: options.focus, anchor: options.anchor, session: options.session })
    if (options.who) setWho(options.who)
    setDiscussion(next === 'dialog' ? options.discuss || null : null)
    if (options.project) setProjectId(options.project)
    if (next === 'work') {
      next = layout.ids.some(id => index.tasks.has(id)) ? 'sessions' : initial ? 'summary' : 'welcome'
      if (next === 'summary' && !index.missions.has(target)) setTarget(initial.id)
    }
    if (!options.keep) setAssignment(null)
    if (next === 'sessions') setTab('sessions')
    if (next === 'attention') { setTab('tasks'); setFollowing(null) }
    if (next === 'handoff' && mission) { setTarget(mission.id); setTab('tasks') }
    if (next === 'todos') setTodoFocus(options.todo || options.focus || null)
    if (next === 'settings') setPanel(options.panel || 'partners')
    if (next === 'queue') setTab('tasks')
    setView(next)
  }

  function start(options = {}) {
    if (view === 'dispatch') return
    const source = dispatchSource(options)
    const scope = options.todo?.project_id || (options.project ?? dispatches[source]?.project ?? '')
    const back = {
      tool: tool?.page, focus: options.recordId || options.intelligenceId || options.todo?.id || tool?.focus, discuss: discussion,
    }
    setAssignment({ ...options, source, scope, back, origin: view,
      lead: options.lead || (view === 'dialog' ? who : lead) })
    go('dispatch', { keep: true })
  }

  function openMission(m, detail = false) {
    setTarget(m.id)
    setProjectId(m.project_id)
    const ids = pairedSessions(m)
    setFollowing(detail ? null : m.id)
    if (!detail && ids.length) sendLayout({ type: 'pair', ids })
    setTab(detail ? 'tasks' : 'sessions')
    go(detail || !ids.length ? 'summary' : 'sessions')
  }

  function selectTask(id, alongside = false) {
    const task = index.tasks.get(id)
    if (!task) return
    setFollowing(null)
    setTarget(task.mission_id)
    setProjectId(task.project_id)
    sendLayout({ type: 'select', id, alongside })
    go('sessions')
  }

  useEffect(() => {
    if (!request) return
    const { view: targetView, tool: page, focus } = request
    if (targetView === 'projects') return go('projects', { project: focus })
    if (targetView === 'settings') return go('settings', { panel: focus || 'partners' })
    if (targetView === 'queue' && focus) {
      const mission = index.tasks.get(focus)?.mission || index.missions.get(focus)
      if (mission) return openMission(mission, true)
    }
    if (targetView !== 'work') return go(targetView, { tool: page, focus, anchor: request.anchor })
    if (index.missions.has(focus)) openMission(index.missions.get(focus), true)
    else if (index.tasks.has(focus)) selectTask(focus)
    else if (Object.hasOwn(people, focus)) go('dialog', { who: focus })
    else if (focus) go('queue', { tool: 'tasks', focus, session: true })
    else go('work')
  }, [request])

  useEffect(() => {
    const current = index.missions.get(following)
    if (!current || !['summary', 'sessions'].includes(view)) return
    const ids = pairedSessions(current)
    if (ids.length && (view === 'summary' || layout.ids.join() !== ids.join())) {
      sendLayout({ type: 'pair', ids, active: layout.active })
      setView('sessions')
    }
    if (!live.includes(current.status) || ids.length === 2) setFollowing(null)
  }, [following, index, view])

  const viewState = JSON.stringify({ ids: layout.ids, active: layout.active || null, ratio: Math.round(layout.ratio), themed, side_width: sideWidth, side_fold: sideFold })
  const stored = useRef(viewState)
  useEffect(() => {
    try { localStorage.setItem(storageKey, viewState) }
    catch { /* The desktop database also remembers the last open panes. */ }
    if (stored.current === viewState) return
    const timer = setTimeout(async () => {
      try {
        await run('save_desk_view', JSON.parse(viewState), { quiet: true })
        stored.current = viewState
      } catch { /* Do not interrupt an in-flight session if a pane was archived. */ }
    }, 220)
    return () => clearTimeout(timer)
  }, [viewState])

  useEffect(() => {
    function keys(e) {
      if (document.querySelector('dialog[open]')) return
      if (e.key === 'Escape') setDrawer(false)
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (section !== 'work') go('work')
        setDrawer(true); setFolded(false)
        requestAnimationFrame(() => document.getElementById('global-command')?.focus())
      }
    }
    window.addEventListener('keydown', keys)
    return () => window.removeEventListener('keydown', keys)
  }, [section, layout.ids.length])

  const context = { data, direct, tool, run, refresh, open, navigate, go, section, view, who, lead, project, setProjectId, index, mission, layout, discussion,
    sendLayout, openMission, selectTask, start, assignment, setAssignment, dispatches, setDispatches, navigation,
    drafts, setDrafts, setDrawer, themed, setThemed, setFollowing,
    sideWidth, setSideWidth, sideFold, setSideFold }
  return <DeskContext.Provider value={context}>
    <Sky theme={resolveTheme(data.settings)} />
    <div className="s-desk">
      {drawer && <button className="s-shade" onClick={() => setDrawer(false)} aria-label="收起导航"/>}
      <Rail {...{ folded, setFolded, tab, setTab, drawer, search, setSearch }} />
      <main className="s-stage">
        {section === 'work' && <><Toolbar key={view} />
          {['welcome','dialog'].includes(view) && <Companion key={view === 'welcome' ? lead : who} />}
          {view === 'attention' && <Attention/>}
          {view === 'dispatch' && <React.Suspense fallback={<p className="s-page" role="status">正在打开任务草稿…</p>}>
            <Dispatch key={assignment.scope}/>
          </React.Suspense>}
          {view === 'queue' && <Queue/>}
          {view === 'sessions' && <Sessions />}
          {view === 'summary' && (mission ? <Overview key={mission.id}/> : <Companion />)}
          {view === 'handoff' && mission && <Handoff key={mission.id}/>}
        </>}
        {section === 'todos' && <Todos key={tool?.page || todoFocus} focus={todoFocus}/>}
        {section === 'projects' && <Projects/>}
        {section === 'library' && <Library/>}
        {section === 'settings' && <Settings panel={panel} setPanel={setPanel}/>}
      </main>
    </div>
  </DeskContext.Provider>
}
