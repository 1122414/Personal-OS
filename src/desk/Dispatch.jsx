import React, { useRef, useState } from 'react'
import { closeDispatch, scopeKey, updateDispatch } from './dispatchDraft'
import { TeamSheet } from './Team'
import { WorkflowDetails, WorkflowPicker } from './Workflows'
import { inScope, workflowIssue } from './workflowRoutes'
import { channelLabel, cliLabel, requiredChannels, teamSummary } from './channelStatus'
import ModelField from '../ModelField'
import { PartnerModel, partnerDefault } from './PartnerModel'
import { modelDefault, routeChoices } from '../modelChoice'
import { people, requestId } from './layout'
import { useFileInput } from './Attachments'
import { canAttach, fileFields, fileMessage } from './fileInputs'
import { I, ProjectPicker, StudioArt, Tool, useDesk } from './parts'

const options = [
  ['supervised', '持续统筹', '每次收到回执后重新判断。允许更换作者、独立审核、派回原会话，最多 8 次调用。'],
  ['native', '原生会话协作', '使用本机指令里选定的原生会话和执行通道，由负责人持续统筹。'],
  ['single', '独立完成', '只派一个会话，完成后核对文件条件。'],
  ['auto', '由负责人安排', '由伙伴判断是否需要第二个会话，最多使用下面两条通道。'],
  ['pair', '并行协作', '两个会话各用一份副本，主会话整合另一个会话的建议。'],
  ['team', '多人分工', '最多六个会话。取材者分批独立工作，主会话汇总，最后可安排一人复核。'],
  ['review', '独立复核', '主会话交付后，另一会话独立复核。发现反例则交回返修。'],
]
const initialSteps = () => [{ click: '', target: '', text: '' }, { click: '', target: '', text: '' }]

function Channel({ label, value, agents, update, model, changeModel, settings }) {
  const { refresh, run } = useDesk()
  const [picked, setPicked] = useState(false)
  const selected = agents.find(a => a.id === value)
  return <div className="s-channel">
    <div className="s-role"><b>{label}</b><small className={selected?.login_needed ? 's-error' : ''}>
      {cliLabel(selected)}</small></div>
    <label className="model-cell"><span className="model-caption">执行通道</span>
      <select aria-label={label} disabled={!update} value={value} onChange={e => {
        setPicked(true); update(e.target.value); changeModel(modelDefault(settings, e.target.value))
      }} required>
        <option value="" disabled>选择执行通道</option>{agents.map(a => <option key={a.id} value={a.id} disabled={!a.available}>{a.label}{!a.available && ' · 未配置'}</option>)}
      </select>
    </label>
    {selected?.model_select && <ModelField autoLoad={picked} agent={selected} label={label} runtime={value} value={model}
      onCatalog={refresh} onChange={changeModel}
      onLogin={value === 'cursor' && selected.can_login && selected.login_needed
        ? () => run('login_cursor', { stamp: selected.stamp, confirmed: true }) : undefined}/>}
  </div>
}

function CheckRow({ check, set, remove }) {
  const update = (key, value) => set({ ...check, [key]: value })
  return <div className="s-check">
    <div className="s-row">
      <select aria-label="验收方式" value={check.op} onChange={e => set({ ...check, op: e.target.value, steps: initialSteps() })}>
        <option value="exists">存在文件</option><option value="changed">文件有改动</option>
        <option value="contains">包含文字</option><option value="absent">不含文字</option>
        <option value="switch">页面切换 20 次</option>
      </select>
      <input required aria-label="副本内的相对路径" placeholder={check.op === 'switch' ? 'index.html' : '副本内的相对路径'} value={check.path} onChange={e => update('path', e.target.value)}/>
      {['contains','absent'].includes(check.op) && <input required placeholder="检查文字" aria-label="检查文字" value={check.value} onChange={e => update('value', e.target.value)}/>}
      <Tool name="close" label="移除验收条件" onClick={remove}/>
    </div>
    {check.op === 'switch' && <>
      <p className="s-muted">在独立 WebKit 中运行自包含的 HTML，内联脚本可执行。循环点击 20 次。请填写每页独有的可见文字，切换前已显示会被判为无法验证。</p>
      {check.steps.map((step, i) => <div className="s-row" key={i}>
        {i + 1}{[['click','按钮选择器'],['target','内容选择器'],['text','预期文字']].map(([name, placeholder]) =>
          <input key={name} required maxLength={180} placeholder={placeholder} aria-label={placeholder + (i + 1)} value={step[name]}
            onChange={e => update('steps', check.steps.map((s, j) => i === j ? { ...s, [name]: e.target.value } : s))}/>)}
      </div>)}
    </>}
  </div>
}

function initialDraft(args, data, agents, id, current, team) {
  const who = args.lead
  const seed = (args.project || '') === id
  const runtime = agents.find(a => a.available)?.id || ''
  const peer = agents.find(a => a.available && a.id !== runtime)?.id || runtime
  const peerModel = modelDefault(data.settings, peer)
  return {
    who, workflowId: seed ? args.workflowId : '', goal: seed ? args.goal || '' : args.carryGoal || '', files: seed ? args.files || [] : [],
    constraints: seed || args.todo ? args.constraints || '' : '', checks: [], refs: [],
    mode: team?.adaptive ? 'supervised' : 'single', authority: 'D', first: '', initial: 'write',
    reviewer: '', fixBy: '', grantId: '', teamVersion: team?.version, workspace: current?.workspace_path,
    takeover: false, newFiles: '', remember: false, pending: null,
    runtime, model: modelDefault(data.settings, runtime), peer, peerModel, peerAssignment: '',
    planner: (seed && args.planner) || partnerDefault(data.settings, who),
    members: [{ id: requestId(), kind: 'advise', runtime: peer, assignment: '', ...peerModel }],
  }
}

export default function Dispatch() {
  const { data, assignment: args, setAssignment, dispatches, setDispatches, navigation, open, run, openMission, go } = useDesk()
  const agents = data.runtime.agents.filter(a => !a.remote && a.id !== 'claude')
  const { source, scope: id } = args
  const current = data.projects.find(p => p.id === id && p.status === 'Active')
  const standalone = id === ''
  const summary = teamSummary(data, id)
  const team = data.settings.partner_teams?.[id || 'standalone']
  const [initialForm] = useState(() => initialDraft(args, data, agents, id, current, team))
  const saved = dispatches[source]?.forms[scopeKey(id)]
  const draft = saved || initialForm
  const { who, goal, files, constraints, checks, refs, mode, authority, first, initial, reviewer, fixBy, grantId,
    takeover, newFiles, remember, runtime, model, peer, peerModel, peerAssignment, planner, members } = draft
  function edit(fields) {
    setDispatches(book => updateDispatch(book, source, id, initialForm, fields))
  }
  const [editingTeam, setEditingTeam] = useState(false)
  const reusing = !!draft.workflowId
  const flow = reusing && inScope(data.settings, id, who).find(row => row.id === draft.workflowId)
  const issue = flow ? workflowIssue(flow, data, files) : reusing ? '流程已移除，请重新选择。' : ''
  const native = mode === 'native'
  const grant = data.partner_bridge
  const canJoin = grant?.enabled && !grant.mission_id && (grant.project_id || '') === id
  const bound = native && canJoin && grant.id === grantId
  const supervised = native || mode === 'supervised'
  const workspaceChanged = current && saved && draft.workspace !== current.workspace_path
  const teamChanged = mode === 'supervised' && team && saved && draft.teamVersion !== team.version
  const allowed = native ? bound : team?.adaptive && summary.ready && !teamChanged
  const pool = agents.filter(a => (native ? grant?.members : team?.members)?.includes(a.id))
  const firstId = first || pool[0]?.id
  const refused = !reusing && requiredChannels(draft, pool, grant)
    .map(key => agents.find(a => a.id === key)).find(a => a?.catalog_denied)
  function changeMember(id, fields) {
    edit({ members: members.map(m => m.id === id ? { ...m, ...fields } : m) })
  }
  function addMember() {
    const used = new Set([runtime, ...members.map(m => m.runtime)])
    const picked = agents.find(a => a.available && !used.has(a.id))?.id || peer
    const next = { id: requestId(), kind: 'advise', runtime: picked, assignment: '', ...modelDefault(data.settings, picked) }
    edit({ members: [...members, next] })
  }
  const dual = ['pair', 'review', 'auto'].includes(mode)
  const persistent = [model, dual && peerModel, (mode === 'auto' || supervised) && planner, ...(mode === 'team' ? members : [])]
    .some(v => v?.effort === 'persistent')
  const busy = !!draft.pending
  const inFlight = useRef(false)
  const upload = useFileInput(files, files => edit({ files }), busy,
    flow ? flow.access !== 'desktop' && [...Object.values(flow.roles), flow.planner].every(r => !r || canAttach(r.runtime)) :
    native ? false : supervised ? canAttach(planner.runtime) && pool.every(a => canAttach(a.id)) : canAttach(runtime) && (!dual || canAttach(peer)) && (mode !== 'team' || members.every(m => canAttach(m.runtime))))
  const message = fileMessage(goal, files)
  function selectProject(scope) {
    if (busy || scope === id) return
    // Only an unassigned, manually entered goal can seed a new project. Never carry files or permissions.
    const carryGoal = !reusing && standalone && source === 'manual' && !Object.keys(dispatches[source]?.forms || {}).some(k => k !== 'standalone') ? goal : ''
    const project = data.projects.find(p => p.id === scope)
    const next = initialDraft({ ...args, carryGoal }, data, agents, scope, project, data.settings.partner_teams?.[scope || 'standalone'])
    setAssignment(previous => previous === args ? { ...args, scope } : previous)
    setDispatches(book => book[source]?.forms[scopeKey(scope)]
      ? { ...book, [source]: { ...book[source], project: scope } }
      : updateDispatch(book, source, scope, next, {}))
  }
  const prior = data.tasks.filter(t => current && t.project_id === current.id && t.result && !t.archived_at && ['Done','Review'].includes(t.status))
  const configured = !refused && (!native || (bound && !files.length && grant.leads.includes(who))) &&
    (!supervised || (allowed && firstId && (!reviewer || (pool.length > 1 && (authority === 'D' || reviewer !== firstId))))) &&
    (supervised || runtime) && (!dual || peer) && (mode !== 'team' || members.every(m => m.runtime))
  const ready = !workspaceChanged && (standalone || current?.empty_start || current?.workspace_path) &&
    message && !upload.blocked && (reusing ? !issue : configured)
  async function submit(e) {
    e.preventDefault()
    if (!ready || busy || inFlight.current) return
    const input = { lead: who, goal: message, checks, constraints, ...fileFields(files),
      ...(standalone ? { standalone: true } : { project_id: current.id, expected_workspace: current.workspace_path }),
      todo_id: args?.todo?.id, record_id: args?.recordId, intelligence_id: args?.intelligenceId }
    const payload = flow ? { ...input, workflow_id: flow.id } : { ...input, mode, runtime, remember_routes: !supervised && remember && !takeover,
      ...(bound && grant.takeover ? { takeover: true, untracked: grant.untracked } : !native && takeover ? { takeover: true, untracked: newFiles.split('\n').map(name => name.trim()).filter(Boolean) } : {}),
      ...(supervised ? { mode: 'supervised', ...(native ? { bridge_id: grantId } :
        { team_version: team.version, planner_runtime: planner.runtime, planner_model: planner.model, planner_effort: planner.effort }),
        authority, initial: ['A', 'C'].includes(authority) ? initial : 'write', first: authority === 'D' ? '' : firstId,
        fix_by: authority === 'C' && initial === 'review' ? fixBy : '', require_review: authority === 'A' ? '' : reviewer } : {}),
      ...(mode === 'auto' ? { planner_runtime: planner.runtime } : {}),
      ...routeChoices(dual ? mode : 'single', model, peerModel, planner),
      ...(mode === 'team' ? { members: members.map(({ kind, runtime, model, effort, assignment }) =>
        ({ kind, runtime, model, effort, assignment: assignment.trim() })) } : {}),
      reference_ids: native ? [] : refs, peer_assignment: mode === 'pair' ? peerAssignment.trim() : '', ...(dual ? { peer_runtime: peer } : {}) }
    const body = JSON.stringify(payload)
    const request = draft.request?.body === body ? draft.request : { id: requestId(), body }
    const stillHere = navigation.capture()
    inFlight.current = true
    edit({ request, pending: request.id })
    let result
    try {
      result = await run('create_mission', { ...payload, request_id: request.id })
      if (result) {
        if ((args.project || '') === id) args.onDispatched?.()
        if (stillHere()) openMission(result, result.mode === 'supervised')
      }
    } finally {
      inFlight.current = false
      setDispatches(book => closeDispatch(book, source, id, request.id, !!result))
    }
  }
  return <><form className="s-dispatch s-scroll" onSubmit={submit}>
    <div className="s-page" inert={busy} aria-busy={busy}>
      <div className="s-row s-title"><div><h1>分派新任务</h1><p>{people[who].name}跟进这件事，你只需要看结果和必要的决定。</p></div>
        <StudioArt who={who}/></div>
      <div className="s-start" {...upload.events}>
        {upload.tray}
        <textarea aria-label="任务目标" value={goal} placeholder={files.length ? '想怎样处理这些附件？留空将简要概括内容。' : '这次想达成什么？'} onChange={e => edit({ goal: e.target.value })} autoFocus rows={3} maxLength={6000} required={!files.length}/>
        <div className="s-row">
          {upload.picker}
          <ProjectPicker label="所属项目" value={id} onChange={selectProject} locked={!!args?.todo?.project_id} disabled={busy}/>
          <WorkflowPicker current={draft.workflowId} projectId={id} disabled={busy}
            select={row => edit(row ? { workflowId: row.id, who: row.lead, planner: partnerDefault(data.settings, row.lead) } : { workflowId: '' })}/>
          <span className="s-spacer"/>
          <select value={who} disabled={reusing} aria-label="本次负责人" onChange={e => edit({ who: e.target.value, planner: partnerDefault(data.settings, e.target.value) })}>{Object.entries(people).map(([key, person]) => <option key={key} value={key}>{person.name}跟进</option>)}</select>
        </div>
      </div>
      {standalone ? <p className="s-muted s-source">为这次任务单独建一个空目录。不会创建项目，也不带入项目文件或约定。</p> :
        !current ? <p className="s-tip">原项目已不可用。请重新选择项目或返回新建任务。</p> :
        current.empty_start ? <p className="s-muted s-source">交付归入「{current.name}」。每次任务从空目录开始，沿用项目约定。</p> :
        !current.workspace_path ? <p className="s-tip"><button type="button" className="s-link" onClick={() => open('project-edit', current)}>
          填写项目工作目录</button>，选择 Git 仓库根目录或空目录。</p> :
        <p className="s-muted s-source">从 {current.workspace_path} 复制已跟踪文件，原目录不作为执行目录。</p>}
      {workspaceChanged && <p className="s-tip">项目工作目录已变更。请核对上面的路径。
        <button type="button" className="s-link" onClick={() => edit({ workspace: current.workspace_path, takeover: false, newFiles: '', refs: [], grantId: '' })}>确认新目录并清除旧引用</button></p>}
      {!reusing && teamChanged && <p className="s-tip">团队已变更。请核对成员，再确认分工。
        <button type="button" className="s-link" onClick={() => edit({ teamVersion: team.version, authority: 'D', initial: 'write', first: '', reviewer: '', fixBy: '' })}>使用当前团队 · {summary.names}</button></p>}
      {!reusing && bound && <p className="s-muted">沿用本次原生授权 · {grant.project_name}{grant.takeover ? ' · 含未提交修改及 ' + grant.untracked.length + ' 个指定新文件' : ''} · 使用伙伴默认模型</p>}
      {!reusing && !native && current?.workspace_path && !current.empty_start && <div className="s-takeover">
        <label><input type="checkbox" checked={takeover} onChange={e => edit({ takeover: e.target.checked, newFiles: '', remember: false })}/> 接管当前修改</label>
        {takeover && <><p className="s-muted">以磁盘上最新的已跟踪文件为准，含增删和未提交修改。新文件逐项指定，未保存的编辑器内容不会带入。结果留在独立副本。</p>
          <textarea aria-label="额外的新文件" rows={2} placeholder="还要带上的新文件，每行一个项目相对路径（可选）"
            value={newFiles} onChange={e => edit({ newFiles: e.target.value })}/></>}
      </div>}
      {!!files.length && <p className="s-tip">{files.length} 个附件将发给{flow ? '流程中的实际参与者' : mode === 'auto' || supervised ? '负责分工的伙伴和实际参与的会话' :
        mode === 'single' ? '主会话' : mode === 'review' ? '主会话和独立复核会话' : '主会话和协作会话'}。PDF 只发送提取的文字。</p>}
      {args?.fromChat && <p className="s-tip">只带入你选的那句话。可在派发前修改，不会附上私聊记录。</p>}
      {args?.todo && <p className="s-tip">准备「{args.todo.title}」 · 验收后仍由你勾选待办。</p>}
      {reusing ? <section className="s-flow-current">
        <div className="s-row s-chapter"><h3>{flow?.name || '协作流程'}</h3>
          <button type="button" className="s-link" onClick={() => edit({ workflowId: '' })}>取消套用，保留目标</button></div>
        {flow && <WorkflowDetails flow={flow}/>}
        {issue && <p role="alert" className="s-error">{issue}
          {flow && <button type="button" className="s-link" onClick={() => flow.access === 'named'
            ? go('settings', { panel: 'channels' }) : setEditingTeam(true)}>核对通道和授权</button>}</p>}
        <p className="s-muted">沿用分工，使用本次目标和验收条件。不会引用旧会话或接管未提交的修改。</p>
      </section> : <>
      <div className="s-row s-chapter"><h3>会话分工</h3>
        <select aria-label="协作方式" value={mode} onChange={e => {
          edit({ mode: e.target.value, first: '', reviewer: '', fixBy: '', initial: 'write', authority: 'D',
            teamVersion: team?.version, grantId: e.target.value === 'native' ? grant?.id : '' })
        }}>{options.filter(([key]) => key !== 'native' || canJoin || native).map(([key, label]) =>
          <option key={key} value={key}>{label}</option>)}</select></div>
      <p className="s-muted">{options.find(row => row[0] === mode)[2]}</p>
      {native && (!bound || !grant.leads.includes(who)) && <p className="s-tip">原授权或负责人不可用，请在本机指令里核对后重新选择。</p>}
      {bound && <div className="s-tip">{pool.map(a => <p key={a.id}>{a.label} · {channelLabel(a)}</p>)}<button className="s-link" type="button" onClick={() => setEditingTeam(true)}>查看授权和接单指令</button></div>}
      {supervised && (allowed ? <div className="s-supervised">
        <label>负责人权限<select aria-label="负责人权限" value={authority} onChange={e => edit({ authority: e.target.value, reviewer: '', fixBy: '', initial: 'write' })}>
          <option value="D">D · 全权托管</option><option value="C">C · 指定起点</option>
          <option value="B">B · 指定主力</option><option value="A">A · 只用指定执行者</option>
        </select></label>
        {authority !== 'D' && <label>指定执行者<select value={firstId} onChange={e => edit({ first: e.target.value, reviewer: '', fixBy: '' })}>
          {pool.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}</select></label>}
        {['A', 'C'].includes(authority) && <label>第一步<select value={initial} onChange={e => edit({ initial: e.target.value, reviewer: '', fixBy: '' })}>
          <option value="write">执行或修改</option><option value="inspect">只读排查</option><option value="review">审核现有成果</option>
        </select></label>}
        {authority === 'C' && initial === 'review' && pool.length > 1 && <label>发现问题时<select value={fixBy} onChange={e => edit({ fixBy: e.target.value })}>
          <option value="">由负责人安排</option>{pool.filter(a => a.id !== firstId).map(a =>
            <option key={a.id} value={a.id}>交给 {a.label} 修订</option>)}
        </select></label>}
        {authority !== 'A' && initial !== 'review' && pool.length > 1 && <label>最终复核<select value={reviewer} onChange={e => edit({ reviewer: e.target.value })}>
          <option value="">由负责人判断</option>{pool.filter(a => authority === 'D' || a.id !== firstId).map(a =>
            <option key={a.id} value={a.id}>{a.label}</option>)}</select></label>}
        <small>{authority === 'A' ? (initial === 'write' ? '限定一位执行者' : '只读检查，遇到问题停下等你决定') :
          initial === 'review' && fixBy ? '只有发现反例才修订，改完交回原审核方。' : '已授权 · ' + pool.map(a => a.label).join('、')}</small>
      </div> : !native && <button type="button" className="s-link" onClick={() => setEditingTeam(true)}>
        {summary.reason ? '重新确认团队' : '选择团队并允许持续统筹'}<I name="right"/></button>)}
      {!supervised && <Channel agents={agents} settings={data.settings} label="主会话" value={runtime} update={runtime => edit({ runtime })} model={model} changeModel={model => edit({ model })}/>}
      {dual && <Channel agents={agents} settings={data.settings} label={mode === 'review' ? '复核会话' : '协作会话'}
        value={peer} update={peer => edit({ peer })} model={peerModel} changeModel={peerModel => edit({ peerModel })}/>}
      {mode === 'team' && <div className="s-team">
        {members.map((member, i) => {
          const name = '成员 ' + (i + 2)
          return <div className="s-member" key={member.id}>
            <Channel agents={agents} settings={data.settings} label={name} value={member.runtime}
              update={runtime => changeMember(member.id, { runtime })} model={member}
              changeModel={value => changeMember(member.id, { model: value.model, effort: value.effort })}/>
            <div className="s-row">
              <select aria-label={name + '职责'} value={member.kind} onChange={e => changeMember(member.id, { kind: e.target.value })}>
                <option value="advise">独立取材</option>
                <option value="review" disabled={members.some(m => m.id !== member.id && m.kind === 'review')}>最终复核</option>
              </select>
              <input aria-label={name + '分工'} placeholder={member.kind === 'review' ? '需要重点检查的地方' : '这一位负责什么？'}
                value={member.assignment} maxLength={1000} onChange={e => changeMember(member.id, { assignment: e.target.value })}/>
              {members.length > 1 && <Tool label={'移除' + name} name="close" onClick={() => edit({ members: members.filter(m => m.id !== member.id) })}/>}
            </div>
          </div>
        })}
        <button className="s-link" type="button" onClick={addMember} disabled={members.length >= 5}><I name="plus"/>添加会话</button>
      </div>}
      {!native && (mode === 'auto' || supervised) && <div className="s-chat-picker"><b>负责人</b><PartnerModel compact label="负责人" value={planner} change={planner => edit({ planner })}/></div>}
      {persistent && <p className="s-muted">Persistent 会启用客户端的持续模式。每轮委派仍限 45 分钟、最多 8 次调用，可随时停止。</p>}
      {!runtime && !supervised && <button type="button" className="s-link" onClick={() => go('settings')}>设置本地订阅通道</button>}
      {mode === 'pair' && <label className="s-job">交给协作会话的事
        <textarea rows={2} maxLength={1200} aria-label="协作分工" value={peerAssignment} onChange={e => edit({ peerAssignment: e.target.value })}
          placeholder="可以指定一项独立任务，例如只读检查，列出遗漏的使用场景。留空则由它独立给出建议。"/>
      </label>}
      </>}
      <div className="s-row s-chapter"><h3>要求与验收</h3>
        <button className="s-link" type="button" disabled={checks.length >= 8} onClick={() => edit({ checks: [...checks, { op: 'exists', path: '', value: '' }] })}>
          <I name="plus" size={15}/>添加检查</button></div>
      <textarea rows={2} maxLength={3000} aria-label="补充要求" value={constraints} onChange={e => edit({ constraints: e.target.value })} placeholder="哪些要保留？什么情况需要先问你？"/>
      {checks.map((c, i) => <CheckRow key={i} check={c} set={check => edit({ checks: checks.map((old, j) => i === j ? check : old) })}
        remove={() => edit({ checks: checks.filter((_, j) => i !== j) })}/>)}
      {!checks.length && <p className="s-muted">未指定可执行检查，交付后由你判断。不会自动标为通过。</p>}
      {!reusing && !native && prior.length > 0 && <details className="s-prior"><summary>从已有会话引用结果{refs.length > 0 && ' · 已选 ' + refs.length}</summary>
        <p className="s-muted">只发送选中会话的最近结果，每份最多 4000 字、最多 3 份。不会接管原会话。</p>
        {prior.map(t => <label key={t.id}><input type="checkbox" checked={refs.includes(t.id)} disabled={!refs.includes(t.id) && refs.length >= 3}
          onChange={e => edit({ refs: e.target.checked ? [...refs, t.id] : refs.filter(id => id !== t.id) })}/>
          <span>{t.agent_id} · {t.title}<small>{t.result.slice(0, 140)}</small></span></label>)}</details>}
      {!reusing && current && !supervised && !takeover && <label className="s-remember"><input type="checkbox" checked={remember} onChange={e => edit({ remember: e.target.checked })}/>
        <span>记住「{current.name}」的分工，下次可直接交给伙伴
          <small>记住通道、模型、思考强度和协作方式。目标、要求、验收和引用不会沿用。</small></span></label>}
      <p className="s-muted">选定通道将收到{standalone ? '本次目标和要求' : reusing ? '本次目标和项目约定' : '目标、项目约定和引用结果'}，并可读取任务副本。{(flow ? flow.planner : mode === 'auto' || supervised) && '自动分工会将目标与条件交给所选负责人通道。'}按各通道当前登录配置运行，额度未知。</p>
    </div>
    <footer className="s-fixed"><div className="s-row">{refused ? <span className="s-error" role="alert">
      {refused.label} 命令行认证失败。请重新读取模型，或
      <button type="button" className="s-link" onClick={() => go('settings', { panel: 'channels' })}>检查执行通道</button>
    </span> : <span className="s-muted"><I name="lock" size={15}/> 只在副本中交付，不自动发布</span>}
      <button type="submit" className="s-btn primary" disabled={!ready || busy}><I name="arrow"/>{busy ? '正在接收' : flow ? '按流程派发' : mode === 'auto' || supervised ? '交给' + people[who].name + '安排' : mode === 'single' ? '派给主会话' : mode === 'team' ? '派给 ' + (members.length + 1) + ' 个会话' : '派给两个会话'}</button></div></footer>
  </form>
    {editingTeam && <TeamSheet projectId={id} initialDesktop={flow?.access === 'desktop'} close={() => setEditingTeam(false)}/>}
  </>
}
