import { useEffect, useState } from 'react'

// Only mounted report views may ask the OS to open the configured directories.
export default function useReportIndex(data, revision = 0) {
  const base = data.daily_reports
  const source = JSON.stringify([data.settings.reports_root, base.modules])
  const [current, setCurrent] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer
    async function read() {
      try {
        const response = await fetch('/api/report_index', { signal })
        const index = await response.json()
        if (!response.ok) throw new Error(index.error)
        if (!signal.aborted) setCurrent({ source, index })
      } catch (error) {
        if (!signal.aborted) setCurrent({ source, error: error.message || '日报目录读取失败' })
      } finally {
        if (!signal.aborted) timer = setTimeout(read, 30000)
      }
    }
    timer = setTimeout(read, 0)
    return () => { clearTimeout(timer); controller.abort() }
  }, [source, revision])
  if (current?.source !== source) return { ...base, pending: true }
  return current.index || { ...base, errors: [current.error] }
}
