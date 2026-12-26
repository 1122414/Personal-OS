export const nativeLabel = state => ({
  unseen: '尚未联系', seen: '最近已联系', polling: '最近在等待分工', offered: '待领取',
  claimed: '已接手', reminded: '已留进度提醒', stale: '30 秒内无联系',
})[state] || '未授权'

export const receiptTime = value => value?.slice(0, 16).replace('T', ' ')

export function channelLabel(agent, desktop = false) {
  if (agent.native_status?.can_claim) return '桌面端 · ' + nativeLabel(agent.native_status.state)
  return cliLabel(agent, desktop)
}

export function cliLabel(agent, desktop = false) {
  if (!agent) return '请选择通道'
  if (desktop && !agent.available && agent.id === 'gemini') return '未找到 agy · 可设置桌面接单'
  if (!agent.available) return '未找到命令'
  if (agent.catalog_denied) return '模型清单认证失败'
  if (agent.last_failure === 'storage') return '本机文件访问受限'
  if (agent.login_needed) return '登录失效，请重新登录'
  if (agent.last_failure && agent.last_failure !== 'login') return '最近一次未成功'
  if (agent.catalog_check?.count && !agent.last_response_at && !agent.last_chat_at) return '已读取模型 · 未验证执行'
  if (agent.login_check?.state === 'reported' && (!agent.last_response_at || agent.last_failure === 'login')) return '已报告登录 · 待验证执行'
  if (agent.last_response_at) return '任务已返回 · ' + receiptTime(agent.last_response_at)
  if (agent.last_chat_at) return '对话已返回 · 未验证执行'
  return '命令可用 · 未验证登录'
}

export const clientNames = { antigravity: 'Antigravity', cursor: 'Cursor', codex: 'Codex' }
export const clientRuntime = id => id === 'antigravity' ? 'gemini' : id

export function channelFacts(agent, access, projectId) {
  const facts = []
  if (agent.available) {
    if (agent.running_count) facts.push(agent.running_count + ' 个任务正在执行')
    if (agent.catalog_check?.count && !agent.login_needed) facts.push('已读取 ' + agent.catalog_check.count + ' 个模型')
    if (agent.last_response_at && agent.last_model) facts.push('上次返回 · ' + agent.last_model)
  }
  const scoped = access?.enabled && (access.project_id || '') === (projectId || '')
  const client = scoped && access.native?.find(c => clientRuntime(c) === agent.id)
  const presence = client && access.presence?.[client]
  const native = client ? ['桌面已授权', nativeLabel(presence?.state || 'unseen'),
    presence?.last_return_at && '上次交回 ' + receiptTime(presence.last_return_at)].filter(Boolean).join(' · ') : ''
  return { primary: client && agent.id === 'gemini' && !agent.available ? '未找到 agy 命令' : cliLabel(agent, !!access), facts, native }
}

export function desktopSummary(access, projectId, lead) {
  if (!access?.enabled || !access.native?.length || (access.project_id || '') !== (projectId || '')) return null
  const priority = ['reminded', 'offered', 'claimed', 'polling', 'seen', 'stale', 'unseen']
  const clients = access.native.map(id => ({ name: clientNames[id], state: access.presence?.[id]?.state || 'unseen' }))
  const first = clients.sort((a,b) => priority.indexOf(a.state) - priority.indexOf(b.state))[0]
  const eligible = !lead || access.leads.includes(lead)
  const active = ['offered', 'claimed', 'reminded'].includes(first.state)
  const status = active ? nativeLabel(first.state) : access.mission_id ? '已有任务' :
    eligible ? nativeLabel(first.state) : '负责人未授权'
  return { label: first.name + ' · ' + status, usable: !access.mission_id && eligible,
    title: clients.map(c => c.name + ' · ' + nativeLabel(c.state)).join('，') +
      (access.mission_id ? '。本次授权已绑定任务。' : '。仅点名桌面成员时使用。') }
}

// A desktop grant can authorize a mix of editor pickups and CLI workers.
export function requiredChannels(draft, pool, grant) {
  const { mode, authority, planner, runtime, peer, members, reviewer, initial, fixBy } = draft
  const desktop = mode === 'native'
  const supervised = desktop || mode === 'supervised'
  const fixed = supervised ? [
    authority === 'D' ? pool.length === 1 && pool[0].id : draft.first || pool[0]?.id,
    authority !== 'A' && reviewer,
    authority === 'C' && initial === 'review' && fixBy,
  ] : [runtime, ['pair','review','auto'].includes(mode) && peer, ...(mode === 'team' ? members.map(m => m.runtime) : [])]
  const native = desktop ? (grant?.native || []).map(clientRuntime) : []
  const required = fixed.filter(id => id && !native.includes(id))
  if (!desktop && (mode === 'auto' || supervised)) required.push(planner.runtime)
  return [...new Set(required)]
}

export function teamSummary(data, projectId) {
  const key = projectId || 'standalone'
  const team = data.settings.partner_teams?.[key]
  if (!team) return { label: '设置团队', ready: false }
  const status = data.runtime.teams?.[key]
  const names = team.members.map(id => id === 'codex' && team.codex_chatgpt ? 'Codex (ChatGPT)' :
    data.runtime.agents.find(a => a.id === id)?.label || id).join('、')
  if (!status?.valid) return { label: '团队待确认', reason: status?.reason, names, ready: false }
  const blocked = data.runtime.agents.some(a => team.members.includes(a.id) && a.login_needed && !(a.id === 'codex' && team.codex_chatgpt))
  return { label: (team.adaptive ? '统筹 D' : '一次分工') + ' · ' + (blocked ? '检查登录' : names),
    names, ready: true, blocked }
}

export function watchLabel(run) {
  if (run.status !== 'Running') return ''
  if (run.transport !== 'mcp') {
    if (run.reminder_at) return '暂时没有新输出，仍在等待进程回执，未重复派发。'
    return run.last_output_at ? '最近输出 · ' + receiptTime(run.last_output_at) : ''
  }
  if (!run.process_started_at) return run.reminder_at ? '尚未接手。请在客户端调用 claim_work，十分钟未领取会撤回。' : ''
  if (run.reminder_at) return '已留进度提醒，等待客户端读取。十五分钟无进度回执会收回本轮回交权限。'
  const stage = { inspecting: '排查中', working: '执行中', checking: '核验中' }[run.progress]
  return stage ? stage + ' · ' + receiptTime(run.progress_at) : ''
}

export function currentProgress(mission, runs) {
  if (mission.status !== 'Running' || mission.pending_update) return ''
  return runs.filter(r => r.mission_id === mission.id && r.revision === mission.revision)
    .flatMap(r => {
      const note = watchLabel(r)
      return note ? [r.agent_id + ' · ' + note] : []
    }).join('　')
}
