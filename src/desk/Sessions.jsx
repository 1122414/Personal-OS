import { currentProgress, watchLabel } from './channelStatus'
import Journal from './Journal'
import { SaveWorkflow } from './Workflows'
import React, { useEffect, useRef, useState } from 'react'
import Markdown from '../Markdown'
import ModelField from '../ModelField'
import { choiceLabel, modelChoice } from '../modelChoice'
import { TrialNote } from './WorkReview'
import { assignmentText, attentionNote, goalTitle, labels, live, other, people, short, styles, time, unlistedFiles } from './layout'
import { Editor, I, Portrait, Sheet, Status, Tool, useDesk, useDraft } from './parts'
import { FileList } from './Attachments'
import { canAttach, fileFields } from './fileInputs'

function link(mission, name, proof = false) {
  return '/api/mission_preview?' + new URLSearchParams({ id: mission.id, name, proof: proof ? '1' : '0' })
}

const changeLabel = { added: '新增', modified: '修改', removed: '删除' }

export function DeliveryPreview({ mission }) {
  const { data } = useDesk()
  const screenshot = mission.evidence?.checks.find(c => c.screenshot && c.passed)
  const history = mission.journal?.filter(row => row.revision === mission.revision && row.run_id && row.channel)
  return <>
    {screenshot && <img className="s-inbox-shot" loading="lazy" alt="交付截图"
      src={link(mission, screenshot.screenshot, true)}/>}
    {history?.length > 0 && <small>{history.slice(-3).map(row => {
      const agent = data.runtime.agents.find(a => a.id === row.channel)
      const name = row.channel === 'gemini' && mission.pool?.gemini?.transport === 'mcp' ? 'Antigravity' : agent?.label || row.channel
      const task = ({ review: '复核', write: '执行', inspect: '排查' })[row.action] || ''
      return name + task
    }).join(' → ')}</small>}
  </>
}

function FileNote({ mission }) {
  const names = unlistedFiles(mission)
  if (!names.length) return null
  return <p className="s-file-note" role="note">回复提到的以下路径未出现在本轮文件改动中，请核对是否需要修改。
    <code>{names.join('、')}</code></p>
}

function FileReview({ value, name }) {
  const [view, setView] = useState(value.diff ? 'diff' : 'text')
  const removed = value.kind === 'removed'
  const markdown = !value.truncated && value.text && /\.(md|markdown)$/i.test(name)
  return <>
    <div className="s-switches s-file-views">
      {value.diff && <button aria-pressed={view === 'diff'} onClick={() => setView('diff')}>逐行对照</button>}
      <button aria-pressed={view === 'text'} onClick={() => setView('text')}>{removed ? '初始文件' : '交付文件'}</button>
      {markdown && <button aria-pressed={view === 'read'} onClick={() => setView('read')}>阅读模式</button>}
      <small>{[changeLabel[value.kind], value.mode].filter(Boolean).join(' · ')}</small>
    </div>
    {removed && <p className="s-error">交付副本中已删除这个文件。</p>}
    {value.note && <p className="s-muted">{value.note}</p>}
    {value.truncated && <p className="s-muted">预览仅含前 75,000 个字符，请在本地查看完整文件。</p>}
    {view === 'diff' ? <>
      <p className="s-muted">与派发时的文件核对过。减号表示移除，加号表示新增。</p>
      <pre className="s-pre s-diff" tabIndex={0}>{value.diff.map((line, i) =>
        <span key={i} data-op={line[0]}>{line}{'\n'}</span>)}</pre>
    </> : view === 'read' ? <div className="s-reading"><Markdown text={value.text}/></div> :
      value.text ? <pre className="s-pre" tabIndex={0}>{value.text}</pre> :
        !value.note && <p className="s-muted">空文件</p>}
  </>
}

function Artifact({ mission, name, close }) {
  const [value, setValue] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    let url
    async function load() {
      try {
        const response = await fetch(link(mission, name) + '&review=' + encodeURIComponent(mission.evidence.digest),
          { signal: controller.signal })
        if (!response.ok) throw new Error()
        const blob = await response.blob()
        const picture = blob.type.startsWith('image/')
        const content = picture ? null : blob.type.startsWith('application/json') ?
          JSON.parse(await blob.text()) : { text: await blob.text() }
        if (controller.signal.aborted) return
        if (picture) url = URL.createObjectURL(blob)
        setValue({ url, ...content })
      } catch {
        if (!controller.signal.aborted) setValue({ error: true })
      }
    }
    load()
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url) }
  }, [mission.id, name, mission.evidence?.digest])
  return <Sheet title={name} close={close} wide>
    {!value ? '正在读取…' : value.error ? <p>文件已移除、发生变化或无法直接预览。请在副本中核对。</p> :
      value.url ? <img className="s-preview" src={value.url} alt={name}/> : <FileReview value={value} name={name}/>}
  </Sheet>
}

function Comparison({ mission, before, after, close }) {
  const [split, setSplit] = useState(50)
  const [failed, setFailed] = useState(false)
  function slide(event) {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    const { left, width } = event.currentTarget.getBoundingClientRect()
    setSplit(Math.max(0, Math.min(100, Math.round((event.clientX - left) * 100 / width))))
  }
  return <Sheet wide title="对照初始页面和交付页面" close={close}>
    <p className="s-muted">{after.path} · {after.environment} · 第 {after.sample_at} 步</p>
    {failed ? <p className="s-error">无法读取同一轮的两张截图，请重新核验。</p> : <>
      <div className="s-compare" style={{ '--split': split + '%' }} onPointerMove={slide}
        onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); slide(event) }}>
        <img alt="交付页面" src={link(mission, after.screenshot, true)} onError={() => setFailed(true)}/>
        <img alt="初始页面" src={link(mission, before.screenshot, true)} onError={() => setFailed(true)}/>
      </div>
      <div className="s-row s-compare-controls">
        <span>初始</span><input type="range" min="0" max="100" aria-label="初始页面可见比例" aria-valuetext={split + '%'}
          value={split} onChange={e => setSplit(e.target.valueAsNumber)}/><span>交付</span>
      </div>
    </>}
  </Sheet>
}

export function Proof({ mission, compact = false }) {
  const [preview, setPreview] = useState(null)
  const [zoom, setZoom] = useState(null)
  const evidence = mission.evidence
  if (!evidence) return null
  const after = evidence.checks.find(row => row.screenshot)
  const before = mission.before?.find(row => row.screenshot && (!after || row.path === after.path))
  const comparable = !compact && before && after && after.environment && after.environment === before.environment &&
    after.sample_at && after.sample_at === before.sample_at
  const image = evidence.changes.find((name, i) => evidence.change_kinds?.[i] !== 'removed' && /\.(png|jpe?g)$/i.test(name))
  const shots = [!compact && before && ['初始页面', before], after && ['交付页面', after]].filter(Boolean)
  return <div className="s-proof">
    {shots.length ? <div className="s-shots">{shots.map(([label, sample]) =>
      <button key={label} onClick={() => setZoom(sample)}>
        <img alt={label} src={link(mission, sample.screenshot, true)}/>
        <small>{label}{sample.sample_at && ' · 第 ' + sample.sample_at + ' 步'} · {sample.count}/20 次通过<I name="expand" size={14}/></small>
      </button>)}</div> : image && <button className="s-result-picture" onClick={() => setPreview(image)}>
        <img alt={image} src={link(mission, image)}/><small><I name="expand" size={14}/>放大预览</small>
      </button>}
    {comparable && <button className="s-link" onClick={() => setZoom('compare')}>滑动对照同一步骤<I name="expand" size={14}/></button>}
    {!compact && <>
      {evidence.checks.map((c, n) => <div className="s-line" key={n}><Status value={c.passed ? 'Finished' : 'Failed'}/>
        <span>{c.path} · {({ changed: '文件有改动', exists: '文件存在', contains: '包含文字', absent: '不含文字', switch: '页面切换' })[c.op]} {c.value}</span>
        <small>{c.passed ? '通过' : c.reason}</small></div>)}
      {evidence.review && <div className="s-line"><b>复核意见</b><span>{evidence.review.reason}</span>
        <small>{({ pass: '认可', fail: '发现反例', unknown: '未确定' })[evidence.review.verdict]}</small></div>}
    </>}
    {evidence.change_count > 0 && <details className="s-artifacts" open={!compact && evidence.change_count <= 3}><summary>查看修改 · {evidence.change_count} 个文件</summary>
      {evidence.changes.map((name, i) => <button key={name} onClick={() => setPreview(name)} aria-label={name}>
        <I name="doc" size={14}/>{changeLabel[evidence.change_kinds?.[i]] && <small>{changeLabel[evidence.change_kinds[i]]}</small>}
        <span>{name}</span><I name="right" size={13}/></button>)}
      {evidence.change_count > evidence.changes.length && <p>仅列出前 200 项，其余请在副本中查看。</p>}
    </details>}
    {preview && <Artifact key={mission.id + evidence.digest + preview} mission={mission} name={preview} close={() => setPreview(null)}/>}
    {zoom === 'compare' && comparable && <Comparison mission={mission} before={before} after={after} close={() => setZoom(null)}/>}
    {zoom?.screenshot && <Sheet wide title={zoom.environment} close={() => setZoom(null)}><img alt="切换检查截图" className="s-preview" src={link(mission, zoom.screenshot, true)}/></Sheet>}
  </div>
}

function Run({ run, task, latest }) {
  const step = task.mission?.journal?.find(row => row.run_id === run.id)
  const speaker = people[step?.lead || run.lead]?.name || '我'
  const assignment = assignmentText(task, run)
  const waiting = run.status === 'Running'
  const texts = (run.transcript || []).filter(t => t.type === 'text').map(t => t.text).join('\n\n')
  const tools = (run.transcript || []).filter(t => t.type === 'tool')
  return <article className="s-turn">
    <div className="s-speaker"><b>{speaker}</b><small>{run.step || '交给'} · {run.agent_id}</small><time>{time(run.started_at)}</time></div>
    <FileList files={run.attachments}/>
    <p className="s-text">{assignment}</p>
    {task.mission && run.message && run.message !== assignment && (!latest || step) &&
      <details className="s-tools"><summary>查看分工原文</summary><p className="s-text">{run.message}</p></details>}
    <div className="s-speaker"><b>{run.agent_id}</b><small>{[choiceLabel(run), run.reported_model && '回报 ' + run.reported_model,
      waiting && !run.process_started_at ? (run.transport === 'mcp' ? '等待原生会话领取' : '等待进程回执') : labels[run.status]].filter(Boolean).join(' · ')}</small>
      <time>{time(run.finished_at)}</time></div>
    {tools.length > 0 && <details className="s-tools"><summary>{tools.length} 项操作 · {short(tools.at(-1).text, 40)}</summary>
      {tools.map((item, i) => <p key={i}>{item.text}</p>)}</details>}
    {step?.action === 'review' && step.summary ? <>
      <p className="s-text">{step.summary}</p>
      <details className="s-tools"><summary>复核原文</summary><p className="s-text">{run.result}</p></details>
    </> : run.result || texts ? <Markdown text={run.result || texts} /> : waiting && <p className="s-muted">{run.transport === 'mcp' ?
      (run.process_started_at ? '原生会话已接手，等待交回…' : '请在对应客户端让 Personal OS 领取本次分工。') :
      run.process_started_at ? '进程已启动，等待回复…' : '正在连接执行通道…'}</p>}
    {watchLabel(run) && <p className={run.reminder_at ? 's-error' : 's-muted'}>{watchLabel(run)}</p>}
    {run.error && <p className="s-error">{run.error}</p>}
    {latest && task.mission && run.role === 'writer' && <Proof mission={task.mission} compact/>}
  </article>
}

export function Control({ mission, compact = false, signoff = false }) {
  const { data, run, openMission } = useDesk()
  const [pending, setPending] = useState(null)
  const confirm = pending?.id === mission.id && pending.version === mission.version &&
    pending.digest === mission.evidence?.digest && pending.action
  const setConfirm = action => setPending(action && { action, id: mission.id, version: mission.version, digest: mission.evidence?.digest })
  const active = live.includes(mission.status)
  const fields = { id: mission.id, version: mission.version }
  const control = action => run('control_mission', { ...fields, action })
  const claimed = mission.status === 'Running' && !mission.pending_update && data.agent_runs.find(r =>
    r.mission_id === mission.id && r.revision === mission.revision && r.status === 'Running' &&
    r.transport === 'mcp' && r.process_started_at && !r.reminder_at)
  const ready = ['Ready', 'NeedsReview'].includes(mission.status)
  if (compact && !mission.trial && ['WaitingInput', 'WaitingQuota', 'Blocked'].includes(mission.status)) {
    return <button className="s-link" onClick={() => openMission(mission, true)}>
      {mission.status === 'WaitingInput' ? '回复任务' : '查看原因'}<I name="right" size={14}/>
    </button>
  }
  if (compact && ready) return <button className="s-link" onClick={() => openMission(mission, true)}>查看成果<I name="right" size={14}/></button>
  return <div className="s-actions">
    {claimed && !compact && <button className="s-link" title="下次读取分工时提示客户端报告进度"
      onClick={() => run('control_mission', { ...fields, action: 'nudge', run_id: claimed.id })}>催办</button>}
    {(active || mission.paused) && <button className="s-link" onClick={() => control(mission.paused ? 'resume' : 'pause')}>{mission.paused ? '继续' : '暂停'}</button>}
    {!['Accepted', 'Canceled'].includes(mission.status) && !compact && <button className="s-link danger" onClick={() => setConfirm('cancel')}>取消任务</button>}
    {ready && <button className="s-btn primary" onClick={() => setConfirm('accept')}>{signoff ? '收下这一版' : '验收成果'}</button>}
    {confirm && <Sheet title={confirm === 'cancel' ? '停止这项目标？' : '确认接受这一版？'} close={() => setConfirm(null)}>
      <p className="s-muted">{mission.project_name} · {people[mission.lead].name} · 第 {mission.revision} 版
        {mission.evidence && ' · 副本 ' + mission.evidence.digest.slice(0, 12)}</p>
      <div className="s-confirm-goal" tabIndex={0}>
        <p className="s-text">{mission.goal}</p>
        {mission.constraints && <p className="s-text">约定 · {mission.constraints}</p>}
        {mission.messages?.length > 0 && <p className="s-text">最近补充 · {mission.messages.at(-1).text}</p>}
      </div>
      {confirm !== 'cancel' && <FileNote mission={mission}/>}
      <p>{confirm === 'cancel' ? '停止关联的运行，保留副本和已有记录。' :
        mission.status === 'NeedsReview' ? '自动检查不足以证明目标达成。请亲自核对文件和会话后决定。' : '确认后保留独立副本，不会自动合并或发布。'}</p>
      <div className="s-end"><button className="s-btn" onClick={() => setConfirm(null)}>返回</button>
        <button className="s-btn primary" onClick={async () => {
          const result = confirm === 'cancel' ? await control('cancel') :
            await run('accept_mission', { ...fields, digest: mission.evidence?.digest, manual_review: mission.status === 'NeedsReview' })
          if (result) setConfirm(null)
        }}>{confirm === 'cancel' ? '确认停止' : '我已核对，接受成果'}</button>
      </div>
    </Sheet>}
  </div>
}

function follow(run, mission, target, text, requestId, draft) {
  return run('continue_mission', { id: mission.id, version: mission.version, text, target, request_id: requestId,
    ...draft.choice, ...fileFields(draft.files) })
}

function NextModel({ route, draft, label }) {
  const { data, refresh } = useDesk()
  if (route?.transport === 'mcp') return null
  const agent = data.runtime.agents.find(a => a.id === route?.runtime)
  if (!agent?.model_select) return null
  const choice = draft.choice || modelChoice(route)
  const fresh = choice.model !== (route.model || '') || (route.effort && !choice.effort)
  return <div className="s-next-model">
    <ModelField compact label={label} runtime={agent.id} agent={agent} value={choice} onChange={draft.choose} onCatalog={refresh}/>
    {fresh && <small>将带上最近对话，新开原生会话。</small>}
  </div>
}

function Pane({ task, single }) {
  const { layout, sendLayout, run, go, data, setFollowing, navigate, openMission } = useDesk()
  const active = layout.active === task.id
  const mission = task.mission
  const [info, setInfo] = useState(false)
  const draft = useDraft('session:' + task.id)
  const scroll = useRef(null)
  const end = useRef(true)
  const [latest, ...earlier] = task.runs
  const writerId = mission?.sessions.writer
  const writerDraft = useDraft('session:' + writerId)
  const canForward = mission?.mode !== 'supervised' && task.role !== 'writer' && task.role !== mission?.review_role && writerId && latest?.status === 'Finished' && latest.result &&
    ['Ready','NeedsReview','Blocked'].includes(mission?.status) && mission.strategy !== 'review'
  const quote = [writerDraft.text.trim(), '请参考协作会话的这条回复，然后按原目标处理。\n' + (latest?.result || '')].filter(Boolean).join('\n\n')
  function forward() {
    if (!canForward || quote.length > 4000) return
    writerDraft.edit(quote)
    setFollowing(null)
    sendLayout({ type: 'pair', ids: layout.ids.includes(writerId) ? layout.ids : [writerId, task.id], active: writerId })
    requestAnimationFrame(() => document.querySelector('.s-pane.active textarea')?.focus())
  }
  const label = task.agent_id || '会话'
  const canReply = task.role && task.role !== 'writer' ? ['Ready','NeedsReview'] : ['Ready','NeedsReview','WaitingInput','WaitingQuota','Blocked']
  const supervised = mission?.mode === 'supervised'
  const blocked = mission ? supervised || !!mission.trial || !canReply.includes(mission.status)
    : !['Review','Blocked'].includes(task.status)
  const start = () => {
    if (!active) sendLayout({ type: 'select', id: task.id })
  }
  useEffect(() => {
    const node = scroll.current
    if (end.current && node) node.scrollTop = node.scrollHeight
  }, [latest?.updated_at, mission?.evidence?.digest, active, layout.zoom])
  useEffect(() => {
    const node = scroll.current
    if (!node) return
    const align = () => { if (end.current) node.scrollTop = node.scrollHeight }
    node.addEventListener('load', align, true)
    return () => node.removeEventListener('load', align, true)
  }, [])
  const compact = single || layout.zoom
  function close() {
    setFollowing(null)
    sendLayout({ type: 'close', id: task.id })
    if (single) go('welcome')
  }
  return <section aria-label={label + '会话'} className={'s-pane' + (active ? ' active' : '') + (compact ? ' focused' : '')}
    onPointerDown={start} onFocus={start}>
    <div className="s-pane-head"><b>{label}</b><span title={task.title}>{task.title}</span>
      {!single && <Tool name="expand" label={layout.zoom ? '恢复双栏' : '专注本栏'} onClick={() => sendLayout({ type: 'zoom', id: task.id })}/>}
      <Tool name="more" label="会话信息" onClick={() => setInfo(true)}/>
    </div>
    <div className="s-pane-log" ref={scroll} onScroll={e => { const n = e.currentTarget; end.current = n.scrollHeight - n.scrollTop - n.clientHeight < 80 }}>
      <div>
        {earlier.length > 0 && <details className="s-earlier" key={latest.id}>
          <summary>前 {earlier.length} 轮会话</summary>
          {earlier.reverse().map(r => <Run key={r.id} run={r} task={task}/>)}
        </details>}
        {latest ? <Run run={latest} task={task} latest/> :
          <div className="s-turn"><h3>{task.title}</h3><p>{task.description}</p><small>尚未派发</small></div>}
        {canForward && (quote.length <= 4000 ?
          <button className="s-link s-quote" onClick={forward}><I name="split" size={15}/>引用到主会话草稿</button> :
          <small className="s-quote">超出草稿长度，可手动选取部分文字。</small>)}
      </div>
    </div>
    <footer className="s-pane-footer">
      <div className="s-row s-muted"><span><I name="lock" size={14}/>{mission ? (task.role === 'writer' ? (mission.standalone ? '独立任务目录' : '项目副本') : '独立分析副本') : '原工作目录'} · {labels[mission?.status || task.status]}</span>
        {mission ? <Control compact mission={mission}/> : <button className="s-link" onClick={() => navigate('tasks', task.id)}>任务详情<I name="right" size={13}/></button>}
      </div>
      {blocked && !!(draft.text.trim() || draft.files.length) && (live.includes(mission?.status) || task.status === 'Running' || mission?.paused) &&
        <small role="status" className="s-draft-note">草稿还没发出。等本轮结束，再按回车发送。</small>}
      {!blocked && <NextModel route={mission?.routes[task.role] || task} label={task.role && task.role !== 'writer' ? '协作会话' : '主会话'} draft={draft}/>}
      {supervised && <button className="s-link" onClick={() => openMission(mission, true)}>
        向{people[mission.lead].name}追加要求<I name="right"/></button>}
      {!supervised && (!blocked || live.includes(mission?.status) || task.status === 'Running' || mission?.paused) &&
        <Editor draft={draft} placeholder={'只发给 ' + label} disabled={blocked} supportsFiles={canAttach(task.runtime)}
          onSend={async (text, key) => {
            const sent = await (mission ? follow(run, mission, task.role, text, key, draft)
              : run('send_agent_message', { task_id: task.id, text, ...draft.choice, ...fileFields(draft.files) }))
            if (sent) end.current = true
            return !!sent
          }}/>}
    </footer>
    {info && <Sheet title="会话信息" close={() => setInfo(false)}>
      <h3>{label} · {task.title}</h3>
      <p>{choiceLabel(task, '通道默认模型')} · {task.runs.length} 轮</p>
      <p className="s-muted">本地会话 {task.id}</p>
      {latest?.external_id && <p className="s-muted">原生会话 {latest.external_id}</p>}
      <p className="s-muted s-source">{latest?.workspace_path || data.projects.find(p => p.id === task.project_id)?.workspace_path}</p>
      {latest?.message && <details><summary>本轮分工原文</summary><p className="s-text">{latest.message}</p></details>}
      {!!latest?.log_tail?.length && <details><summary>最近执行日志</summary><pre className="s-pre">{latest.log_tail.join('\n')}</pre></details>}
      <div className="s-end"><button className="s-btn" onClick={close}>关闭此栏，保留执行</button></div>
    </Sheet>}
  </section>
}

function Divider() {
  const { layout, sendLayout, setFollowing } = useDesk()
  return <div className="s-divider" role="separator" tabIndex={0} aria-label="调整左右栏宽" aria-orientation="vertical"
    aria-valuenow={Math.round(layout.ratio)} aria-valuemin="32" aria-valuemax="68"
    onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); setFollowing(null) }}
    onPointerMove={e => {
      if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
      const { left, width } = e.currentTarget.parentElement.getBoundingClientRect()
      sendLayout({ type: 'resize', ratio: (e.clientX - left) * 100 / width })
    }}
    onDoubleClick={() => sendLayout({ type: 'resize', ratio: 50 })}
    onKeyDown={e => {
      if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
        e.preventDefault()
        sendLayout({ type: 'resize', ratio: layout.ratio + (e.key === 'ArrowLeft' ? -3 : 3) })
      }
    }}/>
}

export function Sessions() {
  const { index, layout, selectTask, start } = useDesk()
  const visible = layout.ids.map(id => index.tasks.get(id)).filter(Boolean)
  if (!visible.length) return <div className="s-empty"><p>选择一个会话，或交给伙伴一件事。</p><button className="s-btn primary" onClick={() => start()}>分派新任务</button></div>
  return <>
    {visible.length === 2 && <div className="s-compact-tabs">{visible.map(t =>
      <button key={t.id} aria-pressed={t.id === layout.active} onClick={() => selectTask(t.id)}>{t.agent_id} · {t.title}</button>)}</div>}
    <div className={'s-panes' + (visible.length === 1 || layout.zoom ? ' solo' : '')} style={{ '--left': layout.ratio + '%' }}>
      {visible.map(task => <Pane key={task.id} task={task} single={visible.length === 1}/>)}
      {visible.length === 2 && !layout.zoom && <Divider/>}
    </div>
  </>
}
function Location({ mission }) {
  const [copied, setCopied] = useState('')
  const finder = window.webkit?.messageHandlers?.revealMission
  if (!mission.base_sha) return null
  async function reveal() {
    if (finder) { finder.postMessage(mission.id); return }
    try { await navigator.clipboard.writeText(mission.work_path); setCopied('已复制') }
    catch { setCopied('请选中路径复制') }
  }
  return <div className="s-line"><I name="folder"/><div><details open={copied === '请选中路径复制'}><summary>副本位置</summary><p className="s-path">{mission.work_path}</p></details></div>
    <button className="s-link" onClick={reveal}>{finder ? '在访达显示' : copied || '复制路径'}<I name={finder ? 'external' : 'copy'}/></button></div>
}

function MissionHandle() {
  const { sideWidth, setSideWidth, setSideFold, setFollowing } = useDesk()
  const dragging = useRef(false)
  function widthFrom(event) {
    const rect = event.currentTarget.parentElement.getBoundingClientRect()
    return rect.right - event.clientX
  }
  return <div className="s-mission-handle" role="separator" tabIndex={0} aria-label="调整验收栏宽度" aria-orientation="vertical"
    aria-valuenow={sideWidth} aria-valuemin="280" aria-valuemax="540"
    onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); dragging.current = true; setFollowing(null); e.currentTarget.classList.add('dragging') }}
    onPointerMove={e => {
      if (!dragging.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return
      const raw = widthFrom(e)
      if (raw < 200) { setSideFold(true); return }
      setSideFold(false)
      setSideWidth(Math.max(280, Math.min(540, Math.round(raw))))
    }}
    onPointerUp={e => { dragging.current = false; e.currentTarget.classList.remove('dragging') }}
    onDoubleClick={() => { setSideWidth(356); setSideFold(false) }}
    onKeyDown={e => {
      if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
        e.preventDefault()
        setSideWidth(Math.max(280, Math.min(540, sideWidth + (e.key === 'ArrowLeft' ? 12 : -12))))
      }
    }} />
}

export function Overview() {
  const { data, mission: m, index, openMission, selectTask, run, go, navigate, navigation, sideWidth, sideFold, setSideFold } = useDesk()
  const draft = useDraft('mission:' + m.id)
  const note = useRef(null)
  const tasks = Object.values(m.sessions).map(id => index.tasks.get(id)).filter(Boolean)
  const lead = people[m.lead].name
  const trial = m.status === 'Accepted' && !m.trial && Array.from(index.missions.values()).find(item => item.trial?.parent === m.id)
  const queuing = live.includes(m.status) || m.paused
  const editable = !m.trial && (queuing || (['Blocked','WaitingInput','WaitingQuota','Ready','NeedsReview'].includes(m.status) && m.base_sha))
  const ready = ['Ready', 'NeedsReview'].includes(m.status)
  const checks = m.evidence?.checks || []
  const proof = useRef(null)
  const title = goalTitle(m.goal, 56)
  const delivered = ready || m.status === 'Accepted'
  const reason = ready
    ? (m.status === 'NeedsReview' ? '还需要你亲自核对，这一版能收下吗？' : '检查已通过，收下这一版吗？')
    : (queuing && m.journal?.at(-1)?.reason) || attentionNote(m) || labels[m.status]
  const passed = checks.filter(c => c.passed).length
  const hasProof = !!(checks.length || m.evidence?.review || m.evidence?.change_count)
  function revealEvidence() {
    const files = proof.current?.querySelector('.s-artifacts')
    if (files) files.open = true
    const target = files?.querySelector('summary') || proof.current
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'start' })
  }
  const editor = editable && <>
    {m.strategy !== 'single' && <p className="s-muted s-audience">补充给整个任务，参与者都可以看到。</p>}
    {!queuing && !m.journal && <div className="s-chat-picker"><span>主会话</span><NextModel label="主会话" route={m.routes.writer} draft={draft}/></div>}
    <Editor draft={draft} supportsFiles={Object.values(m.pool || m.routes).every(route => canAttach(route.runtime))}
      placeholder={queuing ? '补充要求，当前步骤结束后处理…' : '和' + lead + '说说这件事，继续处理'} onSend={async (text, key) => {
        const stillHere = navigation.capture()
        const next = queuing ? await run('continue_mission', { id: m.id, version: m.version, queue: true, target: 'goal',
          text, request_id: key, ...fileFields(draft.files) }) : await follow(run, m, 'goal', text, key, draft)
        if (next && !queuing && stillHere()) openMission(next)
        return !!next
      }}/>
  </>
  return <div className={'s-mission' + (sideFold ? ' side-fold' : '')} style={{ '--side-w': sideWidth + 'px' }}>
    <div className="s-overview s-mission-main s-scroll">
      <div className="s-page">
        <div className="s-row s-crumb-bar">
          <p className="s-muted" role="status"><Status value={m.status}/>{labels[m.status]} · 第 {m.revision} 版 · {m.project_name}
            {m.workflow_name && ' · ' + m.workflow_name}</p>
          <SaveWorkflow mission={m}/>
          {sideFold && <button className="s-side-reopen" onClick={() => setSideFold(false)}>
            <Portrait who={m.lead} small/><span>展开验收栏</span><I name="panel" size={14}/>
          </button>}
        </div>
        <div className="s-title"><h1 title={m.goal}>{title}</h1>
          {m.goal !== title && <details className="s-goal"><summary>完整目标</summary><p className="s-text">{m.goal}</p></details>}
          {!delivered && <p role="status">{currentProgress(m, data.agent_runs) || m.note}</p>}
        </div>
        {m.trial && <TrialNote key={m.id} mission={m}/>}
        {trial && <button className="s-link" onClick={() => openMission(trial, true)}>对照单会话试验<I name="right" size={14}/></button>}
        {m.pending_update && <div className="s-tip"><b>待处理的补充</b><p className="s-text">{m.pending_update.text}</p>
          <FileList files={m.pending_update.attachments}/></div>}
        {m.result && <div className="s-outcome">{m.result.length > 600 && m.evidence?.change_count
          ? <details><summary>展开完整回复 · {m.result.length} 字</summary><Markdown text={m.result}/></details>
          : <Markdown text={m.result}/>}</div>}
        {m.evidence && <section ref={proof} tabIndex={-1} aria-label="验收证据">
          {hasProof ? <h3 className="s-chapter">验收证据</h3> :
            <p className="s-muted">本轮没有文件改动、自动检查或复核意见，请直接核对回复。</p>}
          <FileNote mission={m}/>
          <Proof key={m.evidence.digest} mission={m}/>
          <p className="s-muted s-source">{m.evidence.at.replace('T', ' ').slice(0, 19)} · 副本 {m.evidence.digest.slice(0, 16)}</p>
        </section>}
        <Location mission={m}/>
        <div className="s-speaker"><Portrait who={m.lead} small/><b>{lead}</b>
          <small>{styles[m.strategy]} · 本轮 {m.calls} 次调用{m.repairs ? ' · 返修 ' + m.repairs + ' 次' : ''}</small>
          <button className="s-link" onClick={() => go('dialog', { who: m.lead, discuss: m.id })}>和{lead}讨论</button></div>
        <Journal item={m} compact={delivered}/>
        {m.reason && !m.journal && <p className="s-muted">{m.reason}</p>}
        {m.planner_choice && <p className="s-muted">统筹 · {m.planner_choice.runtime || 'codex'} · {choiceLabel(m.planner_choice, '默认模型')}</p>}
        <div className="s-row s-chapter"><h3>参与会话</h3>
          {!!tasks.length && <button className="s-link" onClick={() => openMission(m)}>{tasks.length > 1 ? '回到双栏' : '查看会话'}<I name="right" size={13}/></button>}</div>
        {tasks.map(t => <button key={t.id} className="s-line" onClick={() => selectTask(t.id)}>
          <Status value={t.runs[0]?.status || t.status}/><b>{t.agent_id}</b>
          <span>{[...new Set([t.role === 'writer' ? '主会话' : t.role?.startsWith('author_') ? '前一位作者' :
            t.role?.startsWith('review_') || m.review_role === t.role || m.strategy === 'review' ? '独立复核' : '协作会话',
            choiceLabel(t), t.runs[0]?.step].filter(Boolean))].join(' · ')}</span>
          <small>{t.runs.length} 轮</small><I name="right" size={14}/></button>)}
        {!tasks.length && <p className="s-muted">暂未启动执行会话</p>}
        <details className="s-prior"><summary>目标、约定与执行记录</summary><p className="s-text">{m.goal}</p>
          <FileList files={m.attachments}/>
          {m.constraints && <p className="s-text">{m.constraints}</p>}
          {Object.entries(m.assignments || {}).map(([id, job]) => <p key={id} className="s-text">{m.routes[id].runtime} · {job}</p>)}
          {!m.assignments && m.peer_assignment && <p className="s-text">协作分工 · {m.peer_assignment}</p>}
          {m.decisions.map((d, i) => <p key={i}>{d.title} · {d.content}</p>)}
          {m.references?.map(r => <p key={r.id}>引用 · {r.title}</p>)}
          {m.messages?.map(msg => <div key={msg.revision}><p>第 {msg.revision} 版 · {({ goal: '整个任务', writer: '只发给主会话', peer: '只发给协作会话' })[msg.target] || '只发给 ' + m.routes[msg.target]?.runtime} · {msg.text}</p>
            <FileList files={msg.attachments}/></div>)}
          {m.handoffs.map(h => <p key={h.at}>{time(h.at)} · {people[h.from].name}交给{people[h.to].name} · {h.note}</p>)}
          {m.failed_checks?.map((e, i) => <p key={i}>第 {e.revision} 版返修 · {e.checks.filter(c => !c.passed).map(c => c.path + ' ' + c.reason).join('、') || e.review?.reason}</p>)}
          <p className="s-muted s-source">{m.project_name} · {m.source ? m.source + ' · ' + (m.base_sha?.slice(0, 12) || '未建立基线') : '空白任务'}</p>
          {m.todo_id && <button className="s-link" onClick={() => go('todos')}>查看原待办</button>}
          {m.bridge_id && <p className="s-muted s-source">本机 MCP · 由 {({desk:'工作台', cursor:'Cursor', codex:'Codex', antigravity:'Antigravity'})[m.bridge_origin]} 发起</p>}
          {m.takeover && <p className="s-muted s-source">已选工作区快照 · 另含 {m.untracked.length} 个新文件{m.base_digest && ' · ' + m.base_digest.slice(0, 12)} · 原项目未写回</p>}
          {m.project_id && !m.base_sha && m.status === 'Blocked' && <button className="s-btn" onClick={() => navigate('projects', m.project_id)}>检查项目设置</button>}
        </details>
      </div>
      {sideFold && editable && <footer className="s-fixed"><div>{editor}</div></footer>}
    </div>
    {!sideFold && <MissionHandle />}
    {!sideFold && <aside className="s-mission-side">
      <div className="s-mission-side-body">
        <div className="s-side-partner">
          <div className="s-side-partner-id"><Portrait who={m.lead} small/><div><b>{lead}</b><small>{ready ? '等你决定' : queuing ? '正在跟进' : labels[m.status]}</small></div></div>
          <Tool name="panel" label="收起验收栏" onClick={() => setSideFold(true)} />
        </div>
        <div className="s-side-note"><p className="quote">{reason}</p></div>
        {m.evidence && <div className="s-side-checks">
          <div className="s-side-check-row"><span>自动检查</span><span>{checks.length ? passed + ' / ' + checks.length + ' 通过' : '未设置，需手动核对'}</span></div>
          <div className="s-side-check-row"><span>独立复核</span><span>{({ pass: '认可', fail: '发现反例', unknown: '未确定' })[m.evidence.review?.verdict] || '未提供结论'}</span></div>
          {hasProof && <button className="s-link" onClick={revealEvidence}>
            {m.evidence.change_count ? '查看 ' + m.evidence.change_count + ' 个文件的改动' : '查看核验依据'}<I name="right" size={14}/>
          </button>}
        </div>}
        <div className="s-side-decision">
          <div className="s-side-actions-row">
            <Control mission={m} signoff={ready}/>
            {editable && <button className="s-btn" onClick={() => note.current?.querySelector('textarea')?.focus()}>{m.status === 'WaitingInput' ? '回复问题' : '继续调整'}</button>}
          </div>
          <div className="s-side-sub-act">
            {!m.trial && !['Accepted','Canceled'].includes(m.status) &&
              <button className="s-link" onClick={() => go('handoff')}>转交给{people[other(m.lead)].name}<I name="switch"/></button>}
          </div>
          {editable && <div className="s-note-box" ref={note}>{editor}</div>}
        </div>
      </div>
    </aside>}
  </div>
}

export function Handoff() {
  const { mission: m, openMission, run, index, navigation } = useDesk()
  const next = other(m.lead)
  const [version] = useState(m.version)
  const tasks = Object.values(m.sessions).map(id => index.tasks.get(id)).filter(Boolean)
  const [busy, setBusy] = useState(false)
  async function transfer() {
    const stillHere = navigation.capture()
    setBusy(true)
    try {
      const result = await run('handoff_mission', { id: m.id, version, lead: next })
      if (result && stillHere()) openMission(result)
    } finally { setBusy(false) }
  }
  return <div className="s-overview s-scroll"><div className="s-page">
    <div className="s-title"><h1>把这件事交给{people[next].name}</h1>
      <p>只更换这件事的负责人。现有会话与副本都会保留。</p></div>
    <div className="s-transfer"><Portrait who={m.lead}/><b>{people[m.lead].name}</b>
      <I name="arrow" size={23}/><Portrait who={next}/><b>{people[next].name}</b>
      <span className="s-spacer"/><I name="folder"/><span>{m.project_name}</span></div>
    <h3 className="s-chapter">{people[next].name}能接到的内容</h3>
    <div className="s-line"><I name="doc"/><b>目标与约定</b><span>{m.goal}{m.constraints && ' · ' + m.constraints}</span></div>
    <div className="s-line"><I name="desk"/><b>当前进展</b><span>{m.note}</span></div>
    <div className="s-line"><I name="clock"/><b>参与会话</b><span>{tasks.map(t => t.agent_id + ' · ' + t.runs.length + ' 轮').join('，') || '暂无会话'}</span></div>
    <div className="s-line"><I name="lock"/><b>保留边界</b><span>不转交你和{people[m.lead].name}的私聊，不增加任何通道权限。</span></div>
  </div>
    <footer className="s-fixed"><div className="s-end">
      <button className="s-btn" onClick={() => openMission(m, true)}>先不转交</button>
      <button className="s-btn primary" disabled={busy || version !== m.version} onClick={transfer}>交给{people[next].name}跟进</button>
    </div></footer>
  </div>
}
