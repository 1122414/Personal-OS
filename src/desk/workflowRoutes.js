import { choiceLabel } from '../modelChoice.js'
import { clientRuntime } from './channelStatus.js'
import { people, styles } from './layout.js'

export function inScope(settings, projectId, who) {
  return (settings.workflows || []).filter(flow => (flow.project_id || '') === (projectId || '') && (!who || flow.lead === who))
}

export const workflowPrefix = flow => '按「' + flow.name + '」流程，'

export function workflowRows(flow, agents) {
  const rules = flow.rules || {}
  function member(id, role) {
    if (role.transport === 'mcp') return '桌面 · ' + (id === 'gemini' ? 'Antigravity' : agents.find(a => a.id === id)?.label || id)
    const label = agents.find(a => a.id === id)?.label || id
    return [label, role.chatgpt ? '仅 ChatGPT' : '', choiceLabel(role)].filter(Boolean).join(' · ')
  }
  const rows = []
  if (flow.planner) rows.push([people[flow.lead].name + '统筹', member(flow.planner.runtime, flow.planner)])
  for (const [key, route] of Object.entries(flow.roles)) {
    const task = key === rules.first ? ({ inspect:'先排查', review:rules.fix_by ? '初审与复核' : '先审核', write:'先执行' })[rules.initial] :
      key === rules.fix_by ? '有问题再修' : key === rules.then_write ? '接手修订' :
      key === rules.require_review || key === flow.review_role || (flow.mode === 'review' && key === 'peer') ? '独立复核' :
      key === 'writer' ? '主会话' : ['supervised','smart'].includes(flow.mode) ? '可选成员' : '协作会话'
    rows.push([task, member(route.runtime, route)])
  }
  return rows
}

export function workflowHint(flow) {
  return [people[flow.lead].name, styles[flow.mode], flow.rules?.authority, flow.access === 'desktop' && '桌面接单'].filter(Boolean).join(' · ')
}

export function workflowIssue(flow, data, files = []) {
  const roles = Object.values(flow.roles)
  if (flow.access === 'desktop') {
    const grant = data.partner_bridge
    const identical = grant?.enabled && !grant.mission_id && !grant.takeover && grant.leads.includes(flow.lead) &&
      (grant.project_id || '') === (flow.project_id || '') && grant.members.length === roles.length &&
      roles.every(r => grant.members.includes(r.runtime) && grant.native.map(clientRuntime).includes(r.runtime) === (r.transport === 'mcp'))
    if (!identical) return '需要同一范围的新桌面授权，成员和接单方式须与流程一致。'
    if (files.length) return '桌面接单不转发附件，请移除附件或另选分工。'
  }
  if (flow.access === 'team' && !data.runtime.teams?.[flow.project_id || 'standalone']?.valid) return '请先重新确认当前团队。'
  for (const role of [...roles, flow.planner].filter(Boolean)) {
    if (role.transport === 'mcp') continue
    const agent = data.runtime.agents.find(a => a.id === role.runtime)
    if (!agent?.available) return (agent?.label || role.runtime) + ' 命令不可用，请核对通道。'
    if (agent.catalog_denied && (!flow.rules || role === flow.planner || roles.length === 1 ||
      [flow.rules.first, flow.rules.fix_by, flow.rules.then_write, flow.rules.require_review].includes(role.runtime))) {
      return agent.label + ' 命令行认证失败，请重新读取模型。'
    }
  }
  return ''
}
