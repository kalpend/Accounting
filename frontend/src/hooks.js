import { useEffect, useState } from 'react'
import { api } from './api'

// Load an API path; pass null to skip. Returns [data, error, reload, setData].
export function useLoad(path, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const reload = () => (path ? api(path).then((d) => { setData(d); setError(null); return d }).catch(setError) : Promise.resolve())
  useEffect(() => { reload() }, [path, ...deps]) // eslint-disable-line
  return [data, error, reload, setData]
}

export function downloadCsv(name, rows) {
  const csv = rows.map((r) => r.map((c) => `"${String(c ?? '').replace(/"/g, '""')}"`).join(',')).join('\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
  a.download = name
  a.click()
}

export const today = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10) }
