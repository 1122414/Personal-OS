import React, { useState } from 'react'
import { labels, short } from './layout'
import { choiceLabel } from '../modelChoice'
import { I, Sheet, Status, useDesk } from './parts'

export function WorkReview() {
  const { data, index, openMission, run } = useDesk()
  const report = data.work_review
  const [choice, setChoice] = useState(null)
  const [pending, setPending] = useState(false)
  const [model, setModel] = useState('')
  if (!report) return <p>当前本机服务尚未支持工作方式回顾。</p>
  const metrics = report.metrics
  const paired = metrics?.trials
  const supervised = metrics?.supervision
  const change = (m, alternative = '') => { setModel(alternative); setChoice(m) }
  const trials = report.trials.map(id => index.missions.get(id)).filter(Boolean)
  const ack = () => run('acknowledge_work_review', { signature: report.signature })
  async function compare() {
    setPending(true)
    try {
      const result = await run(model ? 'try_alternate_model' : 'try_simple_route', { id: choice.id, version: choice.version, confirmed: true, model })
      if (result) openMission(result, true)
    } finally { setPending(false) }
  }
  return <div className="s-review">
    <div className="s-row s-title"><h1>工作方式</h1>
      {report.due && <button className="s-btn" onClick={ack}>{report.last ? '本次已看过' : '记下当前通道'}</button>}</div>
    <p className="s-muted">{report.last ? '上次回顾 ' + report.last : '还没有回顾记录'} · 每隔 7 天或检测到通道变化时提醒</p>
    <div className="s-advice"><p>{report.recommendation}</p>
      <button className="s-link" onClick={() => run('review_locally', { refresh: true })}>立即离线回顾</button></div>
    {report.changes.map(change => <div className="s-line" key={change.runtime}>
      <I name="switch"/><b>{change.runtime}</b><span>{change.reason} {change.added.join('、')}</span></div>)}
    <p className="s-summary">{report.total ?
      '共 ' + report.total + ' 项日常委派，你已接受 ' + report.accepted + ' 项。' +
      (report.repaired ? report.repaired + ' 项曾未通过检查。' : '') +
      (report.uncertain ? report.uncertain + ' 项仍需人工核实。' : '') +
      (report.blocked ? report.blocked + ' 项遇到阻塞或额度限制。' : '') :
      '完成第一项委派后，这里会根据实际运行记录给出建议。'}</p>
    {metrics && <details className="s-audit">
      <summary>{metrics.verified} 项有独立检查 · {metrics.interventions} 次补充 · {metrics.handoffs} 次交接</summary>
      {metrics.channels.map((c, i) => <div key={i} className="s-line"><b>{c.runtime}</b>
        <span>{choiceLabel(c, '默认模型')}<small>启动 {c.started} 次 · 已回复 {c.replied} · 失败 {c.failed} · 未确定 {c.unknown}</small></span>
        <small>{c.median_seconds == null ? '耗时未知' : '中位 ' + c.median_seconds.toFixed(1) + ' 秒'}</small></div>)}
      <small>从进程启动到收到回复。补充次数包含你主动改变方向，费用与节省时间未知。</small>
    </details>}
    {!!supervised?.goals && <details className="s-audit">
      <summary>持续统筹 · {supervised.goals} 项任务，{supervised.completed_steps} 份执行回执</summary>
      <p>独立复核 {supervised.reviews} 次，提出反例 {supervised.findings} 次，证据不足 {supervised.unknown} 次。
        其中 {supervised.corrected} 次在文件发生变化后，由原复核者确认通过。</p>
      {supervised.review_cases.map(id => {
        const mission = index.missions.get(id)
        return mission && <button key={id} className="s-line" onClick={() => openMission(mission, true)}>
          <span>{short(mission.goal, 52)}</span><small>查看复核与返修</small><I name="right" size={14}/></button>
      })}
    </details>}
    <h3 className="s-chapter">哪些步骤值得省掉</h3>
    <p className="s-muted">每次试验需你确认。近七天还可试 {report.trial_remaining} 次，每次最多一次调用。</p>
    {report.suggestions.map(row => {
      const m = index.missions.get(row.id)
      return m && <div className="s-line" key={m.id}><I name="desk"/><span>{short(m.goal, 48)}
        <small>{row.reason} · 原任务 {m.calls} 次调用</small></span>
        <button className="s-link" disabled={!report.trial_remaining} onClick={() => change(m)}>查看试验<I name="right" size={13}/></button></div>
    })}
    {!report.suggestions.length && <p className="s-muted">暂无适合精简的已验收任务。会保留独立复核、曾返修、缺少检查和有指定协作分工的任务。</p>}
    {report.variants?.map(v => {
      const m = index.missions.get(v.id)
      return m && <div className="s-line" key={m.id}><I name="switch"/><span>{short(m.goal, 42)}
        <small>保留分工和检查 · 原模型 {m.routes.writer.model}</small></span>
        <button className="s-btn" disabled={!report.trial_remaining} onClick={() => change(m, v.models[0])}>换模型对照</button></div>
    })}
    {!!paired?.total && <div className="s-tip"><b>对照记录</b>
      <p>{paired.total} 次试验，双方均已验收 {paired.accepted} 次，未通过或停止 {paired.rejected} 次，待判断 {paired.unknown} 次，条件不符 {paired.mismatch} 次。</p>
      {paired.accepted > 0 && <p>可比较样本共调用 {paired.calls_before} → {paired.calls_after} 次。
        {paired.duration_pairs > 0 && '从提交到检查的中位耗时 ' + paired.median_before.toFixed(1) + ' → ' + paired.median_after.toFixed(1) + ' 秒。'}
        仅描述本机样本。</p>}
    </div>}
    {trials.length > 0 && <><h3 className="s-chapter">最近的对照试验</h3>
      {trials.map(m => <button className="s-line" key={m.id} onClick={() => openMission(m, true)}>
        <Status value={m.status}/><span>{short(m.goal, 42)}<small>原任务 {m.trial.calls} 次 · 试验 {m.calls} 次</small></span>
        <small>{labels[m.status]}</small><I name="right" size={14}/></button>)}</>}
    {!!report.scans?.length && <details className="s-audit">
      <summary>离线回顾记录 · {report.scans.length}</summary>{report.scans.map((scan,i) => <p key={i}>
        <small>{scan.date} · 已验收 {scan.accepted}/{scan.total} {scan.changes.join('、')}</small><br/>{scan.recommendation}</p>)}
    </details>}
    <h3 className="s-chapter">检查模型变化</h3>
    <p className="s-muted">服务运行期间读取本机命令版本标记和 Codex、Kimi 的本地模型清单，遇到变化或每周重新回顾。手动查询会使用所选通道的模型列表功能，可能联系该服务。能列出名字不能说明效果更好。</p>
    {data.runtime.agents.filter(a => a.available && a.model_select && !a.remote && a.id !== 'glm').map(a =>
      <Catalog key={a.id} agent={a}/>)}
    {choice && <Sheet title="在新副本里试一次" close={() => setChoice(null)}>
      <p><b>{short(choice.goal, 70)}</b></p>
      <p>保持原始输入、主通道和 {choice.checks.length} 项验收检查，只调用一次 {choice.routes.writer.runtime}（{choiceLabel(choice.routes.writer, '沿用通道默认模型')}）。失败后不返修。</p>
      {model && <label className="s-line">替换为
        <select aria-label="对照模型" value={model} onChange={e => setModel(e.target.value)}>
          {report.variants.find(v => v.id === choice.id)?.models.map(x => <option value={x} key={x}>{x}</option>)}
        </select></label>}
      <p className="s-muted">需要使用该通道的额度。不会修改原交付或自动替换分工。默认模型的实际版本可能变化，单次比较只说明这一例。</p>
      <div className="s-end"><button className="s-btn" onClick={() => setChoice(null)}>取消</button>
        <button className="s-btn primary" disabled={pending} onClick={compare}>运行一次试验</button></div></Sheet>}
  </div>
}

function Catalog({ agent }) {
  const { data, run } = useDesk()
  const current = data.settings.review_catalogs?.[agent.id]
  const [busy, setBusy] = useState(false)
  return <div className="s-line">
    <b>{agent.label}</b><span>{current?.stamp === agent.stamp ? <details><summary>{current.models.length} 个模型名 · {current.at.slice(0, 10)}</summary>
      <small>{current.models.join('、')}</small></details> : <small>未检查</small>}</span>
    <button className="s-link" disabled={busy} onClick={async () => {
      setBusy(true)
      try { await run('inspect_model_list', { runtime: agent.id }) } finally { setBusy(false) }
    }}>{busy ? '正在查询' : '查询清单'}</button>
  </div>
}

export function TrialNote({ mission }) {
  const { index, openMission, run } = useDesk()
  const parent = index.missions.get(mission.trial.parent)
  const project = index.projects.get(mission.project_id)
  const [confirm, setConfirm] = useState(false)
  const [recover, setRecover] = useState(true)
  const profile = project?.dispatch_profile
  const applied = profile?.trial_id === mission.id
  const canUse = project && mission.status === 'Accepted' && !profile?.trial_id && !['review', 'team'].includes(profile?.selection.mode)
    && (profile?.version ?? null) === mission.trial.profile
  return <div className="s-tip s-trial"><b>单会话试验 · {mission.trial.reason}</b>
    <p>原任务 {mission.trial.calls} 次调用，本次 {mission.calls} 次，仍需核对交付质量。此结果只适用于这一例。</p>
    <div className="s-row">
      {parent && <button className="s-link" onClick={() => openMission(parent, true)}>对照原交付<I name="right" size={14}/></button>}
      {canUse && <button className="s-link" onClick={() => setConfirm(true)}>设为项目常用分工</button>}
      {applied && <button className="s-link" onClick={() => run('undo_trial', { id: project.id, version: profile.version })}>恢复上次分工</button>}
    </div>
    {confirm && <Sheet title="更新常用分工" close={() => setConfirm(false)}>
      <p>在「{project.name}」使用常用分工时采用 {mission.routes.writer.runtime} 的单会话模式。不会改变已授权的持续统筹或正在进行的工作。你可以在此恢复。</p>
      <label className="s-line"><input type="checkbox" checked={recover} onChange={e => setRecover(e.target.checked)}/>
        后续使用本分工时，指定检查失败就恢复上次分工</label>
      <div className="s-end"><button className="s-btn" onClick={() => setConfirm(false)}>取消</button>
        <button className="s-btn primary" onClick={async () => {
          if (await run('adopt_trial', { id: mission.id, version: mission.version, confirmed: true, revert_on_failure: recover })) setConfirm(false)
        }}>确认使用单会话</button></div></Sheet>}
  </div>
}
