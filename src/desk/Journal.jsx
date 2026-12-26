import React from 'react'
import { people, time } from './layout'
import { useDesk } from './parts'

const actions = { write: '执行', inspect: '排查', review: '复核', deliver: '提交', ask: '请示', stop: '暂停' }
const verdicts = { pass: '通过', fail: '发现反例', unknown: '待核对', failed: '执行失败', question: '待答复' }
const policies = { A: '限定执行者', B: '指定主力', C: '指定起点', D: '全权托管' }

export default function Journal({ item, compact = false }) {
  const { data } = useDesk()
  if (!item.journal) return null
  const title = id => data.runtime.agents.find(a => a.id === id)?.label || id
  const last = item.journal.at(-1)
  return <details className="s-journal" open={!compact}>
    <summary>{people[item.lead].name}的统筹记录 · {policies[item.authority]}
      {compact && last && <span> · {actions[last.action]} {title(last.channel)}</span>}</summary>
    <ol>{item.journal.map((row, index) =>
      <li key={index} data-verdict={row.verdict}>
        <div><b>{actions[row.action]} {title(row.channel)}
          {(row.action === 'review' || ['failed', 'fail', 'question'].includes(row.verdict)) && verdicts[row.verdict] &&
            <span className="s-journal-outcome">{verdicts[row.verdict]}</span>}</b><small>{people[row.lead].name} · 第 {row.revision} 版 · {time(row.at)}</small></div>
        <p>{row.reason}</p>
        {row.verdict === 'fail' && row.action === 'review' && row.summary && <p className="s-journal-finding">{row.summary}</p>}
        {row.channel && <details><summary>{row.run_id ? '查看分工和回执' : '查看分工'}</summary>
          <p>{row.job}</p>{row.summary && !(row.verdict === 'fail' && row.action === 'review') && <p>{row.summary}</p>}
          {row.digest && <small>副本 {row.digest.slice(0, 12)} · {verdicts[row.verdict] || '待核对'}</small>}
        </details>}
      </li>)}</ol>
    {!last && <p className="s-muted">负责人正在准备第一步。</p>}
  </details>
}
