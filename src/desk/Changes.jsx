import React from 'react'

const CHANGE = { Created: '新建', Modified: '修改', Deleted: '删除' }

export function mergeChanges(artifacts) {
  const merged = new Map()
  for (const item of [...artifacts].sort((a, b) => (a.created_at || '').localeCompare(b.created_at || ''))) {
    const earlier = merged.get(item.name)
    const change = earlier === undefined ? item.change
      : earlier === 'Created' ? (item.change === 'Deleted' ? null : 'Created')
      : earlier === null ? (item.change === 'Deleted' ? null : 'Created')
      : earlier === 'Deleted' ? (item.change === 'Created' ? 'Modified' : 'Deleted')
      : item.change === 'Deleted' ? 'Deleted' : 'Modified'
    merged.set(item.name, change)
  }
  return [...merged].filter(([, change]) => change).map(([name, change]) => ({ name, change }))
}

export function Changes({ artifacts }) {
  const changes = mergeChanges(artifacts)
  if (!changes.length) return null
  return <details className="detail-section chat-changes"><summary>累计改动 · {changes.length} 个文件</summary>{changes.map(item => <div className="artifact-row" key={item.name}>{item.name} · {CHANGE[item.change] || '变更'}</div>)}</details>
}
