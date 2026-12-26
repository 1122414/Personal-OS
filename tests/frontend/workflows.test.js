import test from 'node:test'
import assert from 'node:assert/strict'
import { inScope, workflowIssue, workflowPrefix, workflowRows } from '../../src/desk/workflowRoutes.js'

const agents = [{ id:'codex', label:'Codex', available:true }, { id:'cursor', label:'Cursor', available:true, catalog_denied:true }]
const flow = { name:'开发与交叉审核', lead:'qing', access:'desktop', project_id:null, mode:'supervised',
  rules:{ authority:'C', first:'gemini', initial:'review', fix_by:'cursor' }, planner:{runtime:'codex', effort:'high'},
  roles:{ gemini:{ runtime:'gemini', transport:'mcp' }, cursor:{ runtime:'cursor', transport:'mcp' } } }
const grant = { enabled:true, members:['gemini','cursor'], native:['antigravity','cursor'], leads:['qing'] }

test('workflow scope and displayed roles follow the saved owner, review loop and planner preference', () => {
  const settings = { workflows:[flow, {...flow, lead:'yan'}, {...flow, project_id:'other'}] }
  assert.deepEqual(inScope(settings, '', 'qing'), [flow])
  assert.equal(inScope(settings, 'A', 'yan').length, 0)
  assert.equal(workflowPrefix(flow), '按「开发与交叉审核」流程，')
  assert.deepEqual(workflowRows(flow, agents), [
    ['晴统筹', 'Codex · High'], ['初审与复核', '桌面 · Antigravity'], ['有问题再修', '桌面 · Cursor'],
  ])
})

test('one-use grants do not authorize other scopes, routes, takeovers or attachments', () => {
  const data = { runtime:{ agents }, partner_bridge:grant }
  assert.equal(workflowIssue(flow, data), '')
  assert.match(workflowIssue(flow, data, ['f']), /附件/)
  for (const changed of [{ leads:['yan'] }, { mission_id:'used' }, { takeover:true }, { project_id:'other' },
    { native:['antigravity'] }, { members:['gemini','cursor','codex'] }, { enabled:false }]) {
    assert.match(workflowIssue(flow, { ...data, partner_bridge:{ ...grant, ...changed } }), /桌面授权/)
  }
  const manual = { ...flow, access:'named', mode:'review', roles:{ writer:{ runtime:'cursor' } }, rules:null }
  assert.match(workflowIssue(manual, data), /认证失败/)
})
