import { useEffect, useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { api, fmtDate, setToken } from '../api'
import { useAuth } from '../auth'
import { ErrorBox, MENU, Notice } from '../ui'

function AuthCard({ title, children }) {
  return (
    <div className="auth-wrap">
      <div className="auth-card">
        <div className="brand big">Ledger<span>Gator Supply Co.</span></div>
        <h1>{title}</h1>
        {children}
      </div>
    </div>
  )
}

function useDevMailbox() {
  const [on, setOn] = useState(false)
  useEffect(() => { api('/auth/config').then((c) => setOn(c.dev_mailbox)).catch(() => {}) }, [])
  return on
}

export function Login() {
  const { user, login } = useAuth()
  const [form, setForm] = useState({ username: '', password: '' })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const devMailbox = useDevMailbox()
  if (user) return <Navigate to="/" replace />

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try { await login(form.username, form.password) } catch (err) { setError(err) }
    setBusy(false)
  }
  return (
    <AuthCard title="Sign in">
      <form onSubmit={submit} className="stack">
        <label>Username<input autoFocus value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required /></label>
        <label>Password<input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required /></label>
        <ErrorBox error={error} />
        <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        <Link to="/forgot-password">Forgot password?</Link>
      </form>
      {devMailbox && (
        <div className="hint">
          <strong>Training logins</strong> (password <code>Train2026!</code>): admin, jlee (accountant), mgarcia (clerk),
          tnguyen (auditor), spatel (clerk + reports). Password-reset emails appear in the <Link to="/dev-mailbox">training mailbox</Link>.
        </div>
      )}
    </AuthCard>
  )
}

export function ForgotPassword() {
  const [value, setValue] = useState('')
  const [msg, setMsg] = useState('')
  const [error, setError] = useState(null)
  const devMailbox = useDevMailbox()
  const submit = async (e) => {
    e.preventDefault(); setError(null)
    try { setMsg((await api('/auth/forgot', { method: 'POST', body: { username_or_email: value } })).message) } catch (err) { setError(err) }
  }
  return (
    <AuthCard title="Forgot password">
      <form onSubmit={submit} className="stack">
        <p className="muted">Enter your username or email. We'll send a link to choose a new password; it works for 30 minutes.</p>
        <label>Username or email<input autoFocus value={value} onChange={(e) => setValue(e.target.value)} required /></label>
        <ErrorBox error={error} />
        <Notice>{msg}{msg && devMailbox && <> Open the <Link to="/dev-mailbox">training mailbox</Link> to see it.</>}</Notice>
        <button className="primary">Send reset link</button>
        <Link to="/login">Back to sign in</Link>
      </form>
    </AuthCard>
  )
}

export function ResetPassword() {
  const [params] = useSearchParams()
  const nav = useNavigate()
  const [pw, setPw] = useState({ a: '', b: '' })
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState('')
  const submit = async (e) => {
    e.preventDefault(); setError(null)
    if (pw.a !== pw.b) { setError({ message: "The passwords don't match." }); return }
    try {
      setMsg((await api('/auth/reset', { method: 'POST', body: { token: params.get('token') || '', new_password: pw.a } })).message)
      setTimeout(() => nav('/login'), 1500)
    } catch (err) { setError(err) }
  }
  return (
    <AuthCard title="Choose a new password">
      <form onSubmit={submit} className="stack">
        <p className="muted">At least 8 characters, with a letter and a number. Changing it signs you out everywhere.</p>
        <label>New password<input type="password" autoFocus value={pw.a} onChange={(e) => setPw({ ...pw, a: e.target.value })} required /></label>
        <label>Repeat it<input type="password" value={pw.b} onChange={(e) => setPw({ ...pw, b: e.target.value })} required /></label>
        <ErrorBox error={error} />
        <Notice>{msg}</Notice>
        <button className="primary">Save password</button>
        <Link to="/login">Back to sign in</Link>
      </form>
    </AuthCard>
  )
}

export function DevMailbox() {
  const [mail, setMail] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => { api('/auth/dev-mailbox').then(setMail).catch(setError) }, [])
  const linkify = (body) => body.split(/(https?:\/\/\S+)/).map((part, i) => {
    if (!/^https?:/.test(part)) return part
    const u = new URL(part)
    return <Link key={i} to={u.pathname + u.search}>{part}</Link>
  })
  return (
    <AuthCard title="Training mailbox">
      <p className="muted">Emails the app would have sent. Turn this off in production (DEV_MAILBOX=false) and set SMTP settings.</p>
      <ErrorBox error={error} />
      {mail?.length === 0 && <p>No emails yet.</p>}
      {mail?.map((m) => (
        <div key={m.id} className="mail">
          <div><strong>{m.subject}</strong> → {m.to} <small className="muted">{fmtDate(m.created_at)}</small></div>
          <pre>{linkify(m.body)}</pre>
        </div>
      ))}
      <Link to="/login">Back to sign in</Link>
    </AuthCard>
  )
}

export function Home() {
  const { user, can } = useAuth()
  const items = MENU.flatMap((m) => m.items).filter((i) => i.screen && can(i.screen))
  return (
    <div className="page">
      <h1>Welcome, {user.full_name.split(' ')[0]}</h1>
      <p className="muted">Signed in as <strong>{user.username}</strong> · groups: {user.groups.join(', ')}</p>
      <div className="tiles">
        {items.map((i) => <Link key={i.to} to={i.to} className="tile">{i.label}</Link>)}
      </div>
      <details className="card">
        <summary>Your rights ({user.rights.length})</summary>
        <p className="muted">Rights come from your groups and add up; nothing is ever denied, only granted.</p>
        <code className="rights">{user.rights.join('  ·  ')}</code>
      </details>
    </div>
  )
}

export function Profile() {
  const { user } = useAuth()
  const [pw, setPw] = useState({ current: '', a: '' })
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState('')
  const submit = async (e) => {
    e.preventDefault(); setError(null); setMsg('')
    try {
      const r = await api('/auth/change-password', { method: 'POST', body: { current_password: pw.current, new_password: pw.a } })
      setToken(r.token); setMsg(r.message); setPw({ current: '', a: '' })
    } catch (err) { setError(err) }
  }
  return (
    <div className="page narrow">
      <h1>My profile</h1>
      <p>{user.full_name} · {user.email}</p>
      <form onSubmit={submit} className="stack card">
        <h2>Change password</h2>
        <label>Current password<input type="password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} required /></label>
        <label>New password<input type="password" value={pw.a} onChange={(e) => setPw({ ...pw, a: e.target.value })} required /></label>
        <ErrorBox error={error} /><Notice>{msg}</Notice>
        <button className="primary">Change password</button>
      </form>
    </div>
  )
}
