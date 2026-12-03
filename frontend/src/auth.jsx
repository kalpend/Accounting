import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, getToken, setToken } from './api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)

  const refresh = useCallback(async () => {
    if (!getToken()) { setUser(null); setReady(true); return }
    try { setUser(await api('/auth/me')) } catch { setToken(null); setUser(null) }
    setReady(true)
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    const out = () => { setToken(null); setUser(null) }
    window.addEventListener('ledger:signed-out', out)
    return () => window.removeEventListener('ledger:signed-out', out)
  }, [])

  const login = async (username, password) => {
    const r = await api('/auth/login', { method: 'POST', body: { username, password } })
    setToken(r.token)
    setUser(r.user)
  }
  const logout = () => { setToken(null); setUser(null) }
  // Grant-only rights: the user can do something if any of their groups grants it.
  const can = (screen, op = 'view') => !!user?.rights.includes(`${screen}:${op}`)

  return <AuthContext.Provider value={{ user, ready, login, logout, can, refresh }}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)
