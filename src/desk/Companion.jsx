import React, { useEffect, useRef, useState } from 'react'
import { TeamSheet } from './Team'
import { WorkflowPicker } from './Workflows'
import { desktopSummary, teamSummary } from './channelStatus'
import ConversationWork from './ConversationWork'
import Markdown from '../Markdown'
import { PartnerModel, partnerDefault } from './PartnerModel'
import { choiceLabel } from '../modelChoice'
import { FileList, useFileInput } from './Attachments'
import { fileFields, fileMessage } from './fileInputs'
import { goalTitle, labels, people, routeLabel, short, time } from './layout'
import { Editor, I, Portrait, ProjectPicker, Sheet, StudioArt, Tool, useDesk, useDraft } from './parts'

function useConversation(who) {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [epoch, setEpoch] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function read() {
      try {
        const response = await fetch('/api/partners/' + who, { signal: controller.signal, cache: 'no-store' })
        if (!response.ok) throw new Error()
        const current = await response.json()
        if (controller.signal.aborted || current.partner !== who) return
        setState(current); setError('')
        if (current.busy) timer = setTimeout(read, 850)
      } catch {
        if (!controller.signal.aborted) setError('暂时无法读取私聊，请重试')
      }
    }
    read()
    return () => { clearTimeout(timer); controller.abort() }
  }, [who, epoch])
  return { state: state?.partner === who ? state : null, error, reload: () => setEpoch(n => n + 1) }
}

function Memory({ who, state, reload, close, initial }) {
  const { run, lead } = useDesk()
  const person = people[who]
  const [edit, setEdit] = useState(null)
  const [text, setText] = useState(initial)
  const [scope, setScope] = useState(who)
  const [confirm, setConfirm] = useState(null)
  function reset() { setEdit(null); setText(''); setScope(who); setConfirm(null); reload() }
  async function save(e) {
    e.preventDefault()
    const done = await run('remember_partner', { partner: who, scope, text, id: edit?.id, version: edit?.updated_at })
    if (done) reset()
  }
  return <Sheet title={person.name + '的约定'} close={close}>
    <div className="s-row s-person-info"><Portrait who={who}/><div><strong>{person.name} · {person.alias}</strong>
      <p>{lead === who ? '正在主要对接你' : '可以单独聊天，也可以接手工作'}</p></div>
      {lead !== who && <button className="s-btn" onClick={() => run('set_partner', { partner: who })}>设为主要伙伴</button>}</div>
    <form className="s-memory-form" onSubmit={save}>
      <textarea aria-label="约定内容" value={text} onChange={e => setText(e.target.value)} placeholder="写下一条希望下次还记得的事" rows={3} required maxLength={500}/>
      <div className="s-row"><select aria-label="谁可以记住" value={scope} disabled={!!edit} onChange={e => setScope(e.target.value)}>
        <option value={who}>只让{person.name}记住</option><option value="shared">晴和砚共同记住</option>
      </select>{edit && <button type="button" className="s-link" onClick={reset}>取消修改</button>}
        <button className="s-btn primary" disabled={!text.trim()}>{edit ? '保存修改' : '记住这条'}</button></div>
    </form>
    <p className="s-muted">约定只用于与相应伙伴的私聊。修改或撤回后，新一轮从新的上下文开始，历史记录仍可查看。</p>
    {state?.turns.some(t => t.mission_id) && <details className="s-prior">
      <summary>查看这位伙伴最近参与的任务讨论</summary>
      {state.turns.filter(t => t.mission_id).slice().reverse().map(t => <div className="s-exchange" key={t.id}>
        <p><b>{t.subject} · 第 {t.revision} 版</b></p>
        <p className="s-text">{t.question}</p>
        <Markdown text={t.answer || '未完成回复'}/>
      </div>)}
    </details>}
    {(state?.memories || []).map(m => <div className="s-line" key={m.id}>
      <div><small>{m.scope === 'shared' ? '共同记住' : '仅' + person.name} · {m.created_at.slice(0, 10)}</small><p>{m.text}</p></div>
      <Tool name="edit" label="编辑约定" onClick={() => { setEdit(m); setText(m.text); setScope(m.scope); setConfirm(null) }}/>
      <button className="s-link danger" onClick={async () => {
        if (confirm !== m.id) return setConfirm(m.id)
        if (await run('forget_partner', { partner: who, id: m.id, version: m.updated_at })) reset()
      }}>{confirm === m.id ? '确认撤回' : '撤回'}</button>
    </div>)}
    {!!state?.total && <div className="s-line">
      <span className="s-muted">{state.total} 轮私聊，保留已确认的约定</span>
      <button className="s-link danger" disabled={state.busy} onClick={async () => {
        if (confirm !== 'clear') return setConfirm('clear')
        if (await run('clear_partner', { partner: who, confirm: true })) { reset(); close() }
      }}>{confirm === 'clear' ? '确认清空全部私聊' : '清空私聊'}</button></div>}
  </Sheet>
}

export default function Companion() {
  const { data, lead, who: selected, go, view, start, run, themed, openMission, discussion, index, navigation } = useDesk()
  const who = view === 'welcome' ? lead : selected
  const { state, error, reload } = useConversation(who)
  const person = people[who]
  const subject = index.missions.get(discussion)
  const invalid = !!discussion && subject?.lead !== who
  const draft = useDraft('private:' + who + (discussion ? ':' + discussion : ''))
  const project = index.projects.get(draft.projectId)
  const profile = !draft.files.length && project?.status === 'Active' && project.dispatch_profile
  const [editingTeam, setEditingTeam] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const team = teamSummary(data, draft.projectId)
  const desktop = desktopSummary(data.partner_bridge, draft.projectId, who)
  const route = !team.names && routeLabel(profile, data.runtime.agents)
  const [remember, setRemember] = useState(null)
  const [sending, setSending] = useState(false)
  const upload = useFileInput(draft.files, draft.attach, sending)
  const message = fileMessage(draft.text, draft.files)
  const scroll = useRef(null)
  const follow = useRef(true)
  const sendingRef = useRef(false)
  const turns = (state?.turns || []).filter(t => (t.mission_id || null) === discussion)
  const lastReceipt = new Map(turns.filter(t => t.work_id).map(t => [t.work_id, t.id]))
  const target = index.missions.get(draft.target?.id)
  const stale = !!draft.target && (target?.lead !== who || target.version !== draft.target.version)
  const previous = turns.at(-1)
  const fallbackChoice = partnerDefault(data.settings, who)
  const choice = draft.choice || fallbackChoice
  const hasOverride = !!draft.choice && (
    choice.runtime !== fallbackChoice.runtime ||
    (choice.model || '') !== (fallbackChoice.model || '') ||
    (choice.effort || '') !== (fallbackChoice.effort || '')
  )
  const council = draft.mode === 'council'
  const routes = data.runtime.agents
  const colleague = partnerDefault(data.settings, who === 'qing' ? 'yan' : 'qing')
  const answering = state?.turns.find(t => t.status === 'Running')
  const busy = sending || state?.busy
  const thread = view === 'dialog'
  const opening = who === 'qing' ? '窗边还给你留着位置。今天想聊什么？' : '茶刚泡好。慢慢说，我在听。'
  const current = data.missions.find(item => item.lead === who && !['Accepted', 'Canceled'].includes(item.status))
  const hour = new Date().getHours()
  const greeting = hour < 5 ? '夜深了' : hour < 12 ? '早' : hour < 18 ? '下午好' : '晚上好'
  const nickname = data.settings.nickname?.trim()
  useEffect(() => {
    const node = scroll.current
    if (!thread || !node) return
    follow.current = true
    if (window.matchMedia('(pointer:fine)').matches) {
      node.parentElement.querySelector('.s-chat-foot textarea')?.focus({ preventScroll: true })
    }
    function align() {
      if (follow.current) node.scrollTop = node.scrollHeight
    }
    align()
    const observer = new ResizeObserver(align)
    observer.observe(node)
    observer.observe(node.querySelector('.s-talk'))
    return () => observer.disconnect()
  }, [who, discussion, thread])
  const canDispatch = !council && !discussion && !draft.target && draft.mode !== 'talk'
  const selectedFlow = canDispatch ? draft.workflow : undefined
  const prepare = () => start({ lead: who, chatKey: draft.request || who, project: canDispatch ? draft.projectId : '',
    goal: draft.text.slice(selectedFlow?.prefix.length || 0).trim(), files: draft.files, workflowId: selectedFlow?.id,
    planner: choice, onDispatched: draft.sent })
  const picker = <div className="s-chat-picker">
    <select className="s-chat-mode" aria-label="对话方式" value={draft.mode} disabled={sending || !!draft.target}
      onChange={e => draft.setMode(e.target.value)}>
      <option value="auto">{person.name}来判断</option><option value="talk">只聊天</option>
      {!discussion && !draft.target && <option value="council">晴砚共议</option>}
      <option value="delegate">{discussion || draft.target ? '追加要求' : '直接派发'}</option>
    </select>
    <PartnerModel compact label="私聊" value={choice} change={draft.choose} disabled={sending}/>
    {hasOverride && <button className="s-link" onClick={() => draft.choose(null)}>恢复默认</button>}
  </div>
  const projectPicker = canDispatch &&
    <ProjectPicker label="当前项目" value={draft.projectId} onChange={draft.assignProject} disabled={sending}/>
  const flowPicker = canDispatch && <WorkflowPicker projectId={draft.projectId} who={who} current={selectedFlow?.id}
    disabled={sending} select={flow => {
      draft.applyWorkflow(flow)
      requestAnimationFrame(() => {
        const area = document.querySelector('.s-chat-foot textarea, .s-welcome textarea')
        area?.focus()
        area?.setSelectionRange(area.value.length, area.value.length)
      })
    }}/>
  const teamLabel = desktop?.label || (team.names ? team.label : '团队与通道')
  const teamPicker = canDispatch &&
    <button type="button" className={'s-link s-team-trigger' + (!desktop && (team.reason || team.blocked) ? ' danger' : '')}
      onClick={() => setEditingTeam(true)} title={[desktop?.title, team.reason || teamLabel, '查看通道状态和授权'].filter(Boolean).join(' ')}
      aria-label={'选择团队 · ' + teamLabel}>{teamLabel}</button>
  const hint = council ? '两人独立回答后汇总 · 3 次调用 · 只共享本条与附件 · 另一通道 ' + (routes.find(a => a.id === colleague.runtime)?.label || colleague.runtime) : draft.mode === 'talk' ? '只与' + person.name + '对话，不派发任务' : draft.mode === 'delegate' ?
    '将本条消息和附件交给执行者' : '明确委派时共享本条消息和附件，私聊记录不会转发'
  function bind(item) {
    draft.bind({ id: item.id, version: item.version, title: goalTitle(item.goal, 30) })
    requestAnimationFrame(() => document.querySelector('.s-chat-foot textarea')?.focus())
  }
  async function send(text, request) {
    if (sendingRef.current || !text || state?.busy || invalid || stale) return false
    sendingRef.current = true; setSending(true)
    const stillHere = navigation.capture()
    try {
      const result = await run('chat_partner', { partner: who, question: text, request_id: request, partner_runtime: choice.runtime, model: choice.model, effort: choice.effort, ...fileFields(draft.files),
        dialog_mode: draft.mode, workflow_id: selectedFlow?.id,
        ...(subject ? { mission_id: subject.id, observed_at: subject.updated_at } :
          target ? { work_id: target.id, work_version: draft.target.version } :
            draft.projectId && !council && draft.mode !== 'talk' ? { project_id: draft.projectId, project_version: project?.updated_at } : {}) })
      if (!result) return false
      const active = stillHere()
      if (active) {
        follow.current = true
        if (view === 'welcome') go('dialog', { who })
        reload()
      }
      if (result.starter) {
        draft.suggest(result.starter)
        const focusHere = navigation.capture()
        if (active) requestAnimationFrame(() => {
          if (!focusHere()) return
          const field = document.querySelector('.s-chat-foot textarea')
          if (field?.value === result.starter) {
            field.focus({ preventScroll: true })
            field.setSelectionRange(field.value.length, field.value.length)
          }
        })
        return false
      }
      if (result.keep_draft) draft.retry()
      return !result.keep_draft
    } finally { sendingRef.current = false; setSending(false) }
  }
  const memory = <button className="s-link" onClick={() => setRemember('')}><I name="library" size={15}/>约定{state?.memories.length ? ' ' + state.memories.length : ''}</button>
  const offer = draft.starter && <button type="button" className="s-link s-faint" onClick={() => draft.edit(draft.text.slice(draft.starter.length))}>
    取消指定执行者<I name="close" size={14}/></button>
  const modeLabel = { auto: person.name + '来判断', talk: '只聊天', council: '晴砚共议', delegate: '直接派发' }[draft.mode]
  const modelLabel = [routes.find(a => a.id === choice.runtime)?.label || choice.runtime, choiceLabel(choice)].filter(Boolean).join(' · ')
  return <div className={'s-chat' + (thread ? ' thread' : '')}>
    {error && <button className="s-error" onClick={reload}>{error} · 重新读取</button>}
    {thread ? <>
      <div className="s-chat-scroll" ref={scroll} onScroll={e => { const node = e.currentTarget; follow.current = node.scrollHeight - node.scrollTop - node.clientHeight < 64 }}>
        {!discussion && !turns.length && <StudioArt room={who} className="s-dialog-art"/>}
        <div className="s-talk">
          {state?.total > 60 && <div className="s-muted">从最近 60 轮中显示当前话题</div>}
          {state && !discussion && !turns.length && <div className="s-exchange">
            <div className="s-speaker"><Portrait small who={who}/><b>{person.name}</b></div>
            <p className="s-text">{opening}</p>
          </div>}
          {discussion && !turns.length && subject && <div className="s-talk-context">
            <h2>{short(subject.goal, 50)}</h2>
            <p className="s-muted">{subject.project_name} · 第 {subject.revision} 版 · {labels[subject.status]}</p>
            <p>{subject.note}</p>
          </div>}
          {answering && (answering.mission_id || null) !== discussion && <p className="s-muted">{person.name}正在回复另一个话题。</p>}
          {turns.map(turn => <div key={turn.id} className="s-exchange">
            <div className="s-speaker"><b>我</b><time title={turn.created_at}>{time(turn.created_at)}</time></div>
            {turn.subject && <small><I name="folder" size={14}/>{short(turn.subject, 38)} · 第 {turn.revision} 版</small>}
            <FileList files={turn.attachments}/>
            <p className="s-text">{turn.question}</p>
            <div className="s-speaker"><Portrait small who={who}/><b>{person.name}</b><small>{turn.action ? (turn.rejected ? '未执行' : '工作台回执') : [routes.find(a => a.id === turn.runtime)?.label, choiceLabel(turn)].filter(Boolean).join(' · ')}</small>
              <time>{time(turn.finished_at)}</time></div>
            {turn.opinions?.map(op => <details key={op.partner} className="s-team-steps">
              <summary>{people[op.partner].name}的独立意见 · {op.runtime} {op.model}</summary>
              <Markdown text={op.answer}/></details>)}
            {turn.council && turn.answer && <b>共同建议与分歧</b>}
            {turn.answer && !(turn.action === 'dispatch' && turn.work_id && lastReceipt.get(turn.work_id) === turn.id && index.missions.has(turn.work_id)) && <Markdown text={turn.answer}/>}
            {turn.status === 'Running' && !turn.answer && <p role="status">正在想…</p>}
            {turn.work_id && lastReceipt.get(turn.work_id) === turn.id && index.missions.has(turn.work_id) &&
              <ConversationWork item={index.missions.get(turn.work_id)} who={who} bind={discussion ? null : bind}/>}
            {turn.todo_ids?.map(id => data.todos.find(t => t.id === id && !t.archived_at)).filter(Boolean).map(todo =>
              <button key={todo.id} className="s-work-choice" onClick={() => go('todos', { todo: todo.id })}>
                <I name={todo.done_at ? 'check' : 'todo'}/>{short(todo.title, 64)}
                <small>{todo.done_at ? '已完成' : todo.planned_date ? '今天' : '待办池'}</small><I name="right"/>
              </button>)}
            {turn.todo_ids?.length === 8 && <button className="s-link" onClick={() => go('todos')}>查看全部待办</button>}
            {turn.memory_id && state.memories.some(m => m.id === turn.memory_id) &&
              <button className="s-link" onClick={() => setRemember('')}>查看约定<I name="right"/></button>}
            {turn.audit && <button className="s-link" onClick={() => go('settings', { panel: 'review' })}>查看工作方式<I name="right"/></button>}
            {turn.candidates?.map(id => index.missions.get(id)).filter(Boolean).map(item =>
              <button key={item.id} className="s-work-choice" onClick={() => openMission(item, true)}>
                {short(item.goal, 45)}<small>{item.project_name} · {labels[item.status]}</small><I name="right"/></button>)}
            {turn.status === 'Finished' && (!turn.action || turn.suggestion || turn.rejected) && <div className="s-turn-actions">
              {!turn.action && <button className="s-link s-faint" onClick={() => setRemember(turn.question.slice(0, 500))}>留作约定</button>}
              {!discussion && !turn.attachments?.length && !turn.action && turn.question.length <= 6000 && <button className="s-link s-faint"
                onClick={() => start({ lead: who, chatKey: turn.id, goal: turn.question, fromChat: true })}>用我的话新建任务</button>}
              {turn.suggestion && !discussion && turn === previous && draft.text.trim() === turn.question &&
                <button className="s-link" onClick={prepare}>核对目标与分工<I name="right"/></button>}
              {(turn.suggestion || turn.rejected) && !turn.attachments?.length && !message &&
                <button className="s-link" onClick={() => draft.edit(turn.question)}>放回输入框</button>}
            </div>}
            {['Failed','Canceled','Interrupted'].includes(turn.status) && <div className="s-row s-muted">
              <span>{turn.error || (turn.status === 'Canceled' ? '已停止回复' : '上次回复中断')}</span>
              <button className="s-link" onClick={() => draft.edit(turn.question)}>放回输入框</button>
            </div>}
          </div>)}
        </div>
      </div>
      <footer className="s-chat-foot">
        {discussion && <div className="s-subject">
          <div className="s-row"><b>{invalid ? '任务已转交或移除' : short(subject.goal, 36) + ' · ' + labels[subject.status]}</b>
            <Tool name="close" label="结束任务讨论" onClick={() => go('dialog', { who })}/></div>
          {!invalid && <small>聊天时提供任务摘要和最近结果。可直接说暂停、叫停、继续或补充要求。</small>}
        </div>}
        {draft.target && <div className="s-subject"><div className="s-row">
          <b>{stale ? '任务已有变动，请重新选择' : '追加给 · ' + draft.target.title}</b>
          <Tool name="close" label="取消追加" onClick={() => draft.bind(null)}/></div></div>}
        <div className="s-row s-muted">{picker}{offer}
          {subject ? <button className="s-link" onClick={() => openMission(subject, true)}>回到任务</button> : message && !draft.target ?
            <button className="s-link" onClick={prepare}>自己指定分工</button> : current &&
              <button className="s-link" onClick={() => openMission(current, true)}>{person.name}在跟进工作</button>}{memory}</div>
        <div className="s-chat-scope">{projectPicker}{teamPicker}{flowPicker}<small>{hint}</small></div>
        <Editor draft={draft} maxLength={draft.target || discussion ? 4000 : 6000}
          placeholder={draft.mode === 'talk' ? '只发给' + person.name : draft.target ? '写下要补充的要求…' :
            draft.mode === 'delegate' ? '告诉' + person.name + '要做什么…' : '直接说目标，或问' + person.name + '进展如何…'}
          onSend={send} disabled={busy || invalid || stale}
          stop={answering && (answering.mission_id || null) === discussion ? async () => { await run('stop_partner', { partner: who, id: answering.id }); reload() } : null} />
      </footer></> : <div className={'s-welcome' + (!themed ? ' plain' : '')}>
      <StudioArt className="s-dialog-art"/>
      <h1>{greeting}{nickname ? '，' + nickname : ''}。</h1>
      <p>{opening}</p>
      <div className="s-start" {...upload.events}>
        {upload.tray}
        <textarea rows={3} placeholder={draft.files.length ? '想问些什么？留空时将简要概括附件。' :
          '和' + person.name + '聊聊，或交给' + person.name + '一件事…'} value={draft.text} maxLength={6000}
          onChange={e => draft.edit(e.target.value)} onKeyDown={async e => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.nativeEvent.isComposing) {
              e.preventDefault()
              if (!upload.blocked && await send(message, draft.request)) draft.sent()
            }
          }} aria-label="想聊什么，或交给伙伴的目标"/>
        {expanded && picker}
        {offer}
        <div className="s-row s-compose-tools">
          {upload.picker}
          {canDispatch && <div className="s-compose-project">{projectPicker}</div>}
          <button type="button" className="s-link s-lead-settings" aria-label="对话方式、模型与思考强度"
            aria-expanded={expanded} title={modelLabel} onClick={() => setExpanded(value => !value)}>
            <span>{expanded ? '收起设置' : modeLabel + (hasOverride ? ' · ' + modelLabel : '')}</span>
            <I name={expanded ? 'up' : 'down'} size={13}/>
          </button>
          {teamPicker}{flowPicker}
          <span className="s-spacer"/>
          <button className="s-btn primary" disabled={upload.blocked || sending || (busy && !turns.length)} onClick={async () => {
            if (!message || busy) return go('dialog', { who })
            if (await send(message, draft.request)) draft.sent()
          }}><I name="arrow" size={16}/>{!message ? (turns.length ? '继续对话' : '进入对话') :
            council ? '邀请两人讨论' : draft.mode === 'delegate' ? '交给' + person.name : '发给' + person.name}</button>
        </div>
      </div>
      <div className="s-row s-hint"><span><I name="lock" size={14}/>{!council && draft.mode !== 'talk' && route ? route + ' · ' : ''}{hint}</span>
        {memory}<button className="s-link" onClick={prepare}>自己指定会话<I name="right" size={13}/></button>
      </div>
    </div>}
    {editingTeam && <TeamSheet projectId={draft.projectId} close={() => setEditingTeam(false)}/>}
    {remember !== null && <Memory {...{ who, state, reload }} initial={remember} close={() => setRemember(null)}/>}
  </div>
}
