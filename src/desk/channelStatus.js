export const nativeLabel = state => ({
  unseen: '尚未联系', seen: '最近已联系', polling: '最近在等待分工', offered: '待领取',
  claimed: '已接手', reminded: '已留进度提醒', stale: '30 秒内无联系',
})[state] || '未授权'

export const receiptTime = value => value?.slice(0, 16).replace('T', ' ')

export function channelLabel(agent, desktop = false) {
  if (agent.native_status?.can_claim) return '桌面端 · ' + nativeLabel(agent.native_status.state)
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
