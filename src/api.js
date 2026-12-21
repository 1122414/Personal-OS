const snapshotHeaders = { 'X-Personal-OS-Reports': 'defer' }

export async function loadState() {
  const response = await fetch('/api/state', { headers: snapshotHeaders })
  if (!response.ok) throw new Error('无法读取本地数据')
  return response.json()
}

export async function loadRunningRuns() {
  const response = await fetch('/api/agent_runs/running')
  if (!response.ok) throw new Error('无法读取运行中的 Agent')
  return (await response.json()).agent_runs
}

export async function action(name, payload = {}) {
  const response = await fetch(`/api/action/${name}`, {
    method: 'POST',
    headers: { ...snapshotHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || '操作失败')
  return data
}

export async function loadLearning(id) {
  const response = await fetch(`/api/learning/${encodeURIComponent(id)}`)
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || '无法读取学习主题')
  return data
}
