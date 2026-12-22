import React, { useEffect, useState } from 'react'
import { Button, Field, Panel } from '../ui'
import useReportIndex from '../useReportIndex'
import { useDesk } from './parts'
import { migrateTheme } from '../theme'

function ReportModules({ data, run }) {
  const index = useReportIndex(data)
  const [modules, setModules] = useState(index.modules || [])
  const [root, setRoot] = useState(data.settings.reports_root || '')
  const key = JSON.stringify(index.modules || [])
  useEffect(() => setModules(index.modules || []), [key])
  useEffect(() => setRoot(data.settings.reports_root || ''), [data.settings.reports_root])
  const change = (i, field, value) => setModules(list => list.map((item, j) => j === i ? { ...item, [field]: value } : item))
  return <Panel title="日报来源"><p className="muted">直接阅读 WorkBuddy 等工具写好的报告正文（Markdown），每个模块一个目录。打开日报或本页时每 30 秒检查更新，也可手动刷新。只读，不修改原文件。</p>
    <Field label="日报根目录"><input value={root} onChange={event => setRoot(event.target.value)} placeholder="/path/to/reports" /></Field>
    {modules.map((item, i) => <div className="report-module-row" key={i}><input aria-label="模块名称" value={item.name} onChange={event => change(i, 'name', event.target.value)} placeholder="名称，如 金融" /><input aria-label="目录（相对于日报根目录）" value={item.folder} onChange={event => change(i, 'folder', event.target.value)} placeholder="目录，如 每日金融" /><button className="icon-button" aria-label={`移除${item.name}`} disabled={modules.length === 1} onClick={() => setModules(list => list.filter((_, j) => j !== i))}>×</button></div>)}
    <p className="muted">目录格式为 目录 / YYYY-MM-DD / 报告.md。{index.pending ? '正在读取日报目录…' :
      <>当前发现 {index.reports.length} 篇，最新一期 {index.latest_date || '暂无'}。</>}</p>
    {index.errors.map((error, i) => <p className="notice" key={i}>{error}</p>)}
    <div className="detail-actions wrap"><Button onClick={() => setModules(list => [...list, { name: '', folder: '' }])}>＋ 添加模块</Button><Button variant="primary" onClick={() => run('save_settings', { reports_root: root, report_modules: modules })}>保存日报设置</Button></div>
  </Panel>
}

export function Preferences({ sources = false }) {
  const { data, run, open } = useDesk()
  const [changes, setChanges] = useState({})
  const [saved, setSaved] = useState('')
  const form = { ...data.settings, ...changes }
  const update = (key, value) => { setSaved(''); setChanges(previous => ({ ...previous, [key]: value })) }
  async function save(keys) {
    const patch = Object.fromEntries(keys.filter(k => Object.hasOwn(changes, k)).map(k => [k, changes[k]]))
    if (Object.keys(patch).length && await run('save_settings', patch)) {
      setChanges(latest => Object.fromEntries(Object.entries(latest).filter(([k, v]) => !Object.hasOwn(patch, k) || patch[k] !== v)))
      setSaved('已保存')
    }
  }
  return <div className="s-tools">
    <div className="s-heading"><h1>{sources ? '日报与来源' : '个人偏好'}</h1><small role="status">{saved}</small></div>
    {sources ? <>
      <ReportModules data={data} run={run}/>
      <Panel title="WorkBuddy 会话（可选）"><details><summary>会话同步设置</summary><p className="muted">只读同步本机用户消息和最终回复，进入情报与资料。保留来源，不自动完成任务，不读取推理/工具日志。已导入副本不跟随源删除。</p><Field label="WorkBuddy 数据目录"><input value={form.workbuddy_root || ''} onChange={event => update('workbuddy_root', event.target.value)} placeholder="~/.workbuddy" /></Field><Field label="导入此日期后更新的会话"><input type="date" max={data.today} value={form.workbuddy_since || ''} onChange={event => update('workbuddy_since', event.target.value)} /></Field><label><input type="checkbox" checked={!!form.workbuddy_enabled} onChange={event => update('workbuddy_enabled', event.target.checked)} />应用运行时每 5 分钟同步</label><div className="detail-actions wrap"><Button onClick={() => save(['workbuddy_root','workbuddy_since','workbuddy_enabled'])}>保存连接设置</Button><Button disabled={!data.settings.workbuddy_root} onClick={() => run('sync_workbuddy', {})}>立即同步 WorkBuddy</Button></div>{data.settings.workbuddy_last_sync && <><p>上次同步于 {new Date(data.settings.workbuddy_last_sync.at).toLocaleString()} · 新增 {data.settings.workbuddy_last_sync.added || 0} · 更新 {data.settings.workbuddy_last_sync.updated || 0} · 未变化 {data.settings.workbuddy_last_sync.unchanged || 0} · 错误 {data.settings.workbuddy_last_sync.error_count || 0}</p>{data.settings.workbuddy_last_sync.errors?.map((item, index) => <p className="notice" role="alert" key={index}>{item.error}</p>)}</>}<p className="muted">本地格式适配已针对 WorkBuddy 5.6 核验，版本变化会报告错误。默认最近 7 天，可调整日期，单次最多检查 1000 个会话。AI 日报从日报目录独立读取，无需开启会话同步。</p></details></Panel>
    </> : <>
      <Panel title="工作台">
        <Field label="我的称呼"><input value={form.nickname || ''} onChange={e => update('nickname',e.target.value)} maxLength={50}/></Field>
        <Field label="外观"><select aria-label="外观" value={form.theme_mode === 'auto' ? 'auto' : migrateTheme(form.manual_theme)}
          onChange={e => {
            update('theme_mode', e.target.value === 'auto' ? 'auto' : 'manual')
            if (e.target.value !== 'auto') update('manual_theme', e.target.value)
          }}>
          <option value="auto">随时间自动切换</option>
          <option value="cove">晴海青瓷</option>
          <option value="amber">日落映画</option>
          <option value="lantern">月潮漆夜</option>
        </select></Field>
        <Field label="侧栏底色强度"><input type="range" min="0" max="100" value={100 - (form.theme_transparency ?? 8)}
          onChange={e => update('theme_transparency',100 - Number(e.target.value))}/></Field>
        <Field label="批量登记时扫描的目录"><input value={form.repo_scan_root ?? '~/My-Item'} onChange={e => update('repo_scan_root', e.target.value)}/></Field>
        {data.settings.multica_command && <details><summary>已配置的 Multica</summary>
          <Field label="本机命令"><input value={form.multica_command} onChange={e => update('multica_command', e.target.value)}/></Field>
          <Field label="配置档"><input value={form.multica_profile || ''} onChange={e => update('multica_profile', e.target.value)}/></Field>
          <Field label="Agent 名称"><input value={form.multica_agent || ''} onChange={e => update('multica_agent', e.target.value)}/></Field>
        </details>}
        <button className="s-btn primary" disabled={!Object.keys(changes).length} onClick={() => save(Object.keys(changes))}>保存偏好</button>
      </Panel>
      <Panel title="个人规则" action={<button className="s-link" onClick={() => open('rule')}>新建规则</button>}>
        {!data.personal_rules.length && <p className="s-muted">在这里记录希望日报和建议遵循的规则。</p>}
        {data.personal_rules.map(rule => <div className="s-line" key={rule.id}>
          <span>{rule.text}</span><small>{rule.category}</small>
          <button className="s-link" onClick={() => open('rule-edit',rule)}>编辑</button>
          <input aria-label={'启用 ' + rule.text} type="checkbox" checked={rule.enabled}
            onChange={e => run('update_rule', { id: rule.id, enabled: e.target.checked })}/>
        </div>)}
      </Panel>
    </>}
  </div>
}

export function DataSettings() {
  const { data, run } = useDesk()
  const [backupId, choose] = useState('')
  const [accepted, accept] = useState(false)
  const [path, setPath] = useState('')
  const [busy, pending] = useState(false)
  async function apply(name) {
    if (busy || (name === 'restore_backup' && (!backupId || !accepted))) return
    pending(true)
    try {
      const result = await run(name, name === 'restore_backup' ? { id: backupId } : {})
      if (result) {
        setPath(result.path || '')
        if (name === 'restore_backup') { accept(false); choose('') }
      }
    } finally { pending(false) }
  }
  return <div className="s-tools">
    <div className="s-heading"><h1>数据与备份</h1></div>
    <Panel title="保存到本机">
      <p className="s-muted">数据库备份包含私聊和约定。项目目录、外部日报和任务副本需单独保管。</p>
      <div className="s-actions">
        <button className="s-btn primary" disabled={busy} onClick={() => apply('create_backup')}>创建备份</button>
        <button className="s-btn" disabled={busy} onClick={() => apply('export_data')}>导出 JSON</button>
      </div>
      {path && <Field label="已保存路径"><input readOnly value={path} onFocus={e => e.target.select()}/></Field>}
    </Panel>
    <Panel title="恢复工作台">
      <p className="s-muted">恢复会替换当前数据库。替换前会自动备份当前数据，无法据此撤回外部文件改动。</p>
      <Field label="选择备份"><select disabled={busy} value={backupId} onChange={e => { choose(e.target.value); accept(false) }}>
        <option value="">选择本机备份…</option>
        {data.backups?.map(b => <option key={b.id} value={b.id}>{b.id}</option>)}
      </select></Field>
      <label className="s-row"><input type="checkbox" disabled={busy || !backupId} checked={accepted}
        onChange={e => accept(e.target.checked)}/>用所选备份替换当前工作台数据</label>
      <button className="s-btn" disabled={busy || !backupId || !accepted} onClick={() => apply('restore_backup')}>恢复所选备份</button>
    </Panel>
  </div>
}
