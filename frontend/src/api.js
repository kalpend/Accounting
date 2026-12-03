// Small fetch wrapper: adds the session token and turns API errors into readable messages.
const TOKEN_KEY = 'ledger.token'

export const getToken = () => sessionStorage.getItem(TOKEN_KEY)
export const setToken = (t) => (t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY))

export class ApiError extends Error {
  constructor(status, message, errors = []) {
    super(message)
    this.status = status
    this.errors = errors
  }
}

export async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(`/api${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined })
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) {
    if (res.status === 401 && token) window.dispatchEvent(new Event('ledger:signed-out'))
    const d = data?.detail
    if (d && typeof d === 'object' && !Array.isArray(d)) throw new ApiError(res.status, d.message, d.errors || [])
    if (Array.isArray(d)) throw new ApiError(res.status, d.map((x) => `${x.loc?.slice(-1)[0]}: ${x.msg}`).join('; '))
    throw new ApiError(res.status, d || `Request failed (${res.status})`)
  }
  return data
}

export const fmt = (v) =>
  Number(v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export const fmtDate = (v) => (v ? new Date(v).toLocaleString() : '')
