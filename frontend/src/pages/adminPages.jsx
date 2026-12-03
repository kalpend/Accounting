import { useEffect, useState } from 'react'
import { api, fmtDate } from '../api'
import { useAuth } from '../auth'
import { ErrorBox, Modal, NoAccess, Notice } from '../ui'

const OPS = ['view', 'add', 'edit', 'delete', 'post', 'approve', 'print']

function useLoad(path) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const reload = () => api(path).then(setData).catch(setError)
  useEffect(() => { if (path) reload() }, [path]) // eslint-disable-line
  return [data, error, reload]
}

// ------------------------------------------------------------------ Users

export function Users() {
  const { can, user: me } = useAuth()
  const [users, error, reload] = useLoad('/admin/users')
  const [groups] = useLoad(can('ADMIN_GROUPS') ? '/admin/groups' : null)
  const [editing, setEditing] = useState(null)
  const [msg, setMsg] = useState('')
  const [err2, setErr2] = useState(null)
  if (!can('ADMIN_USERS')) return <NoAccess />
  const gname = (id) => groups?.find((g) => g.id === id)?.name || `#${id}`
  const unlock = async (u) => { try { await api(`/admin/users/${u.id}/unlock`, { method: 'POST' }); setMsg(`${u.username} unlocked.`); reload() } catch (e) { setErr2(e) } }
  const setPw = async (u) => {
    const password = prompt(`New password for ${u.username}`)
    if (!password) return
    try { setMsg((await api(`/admin/users/${u.id}/set-password`, { method: 'POST', body: { password } })).message) } catch (e) { setErr2(e) }
  }
  return (
    <div className="page">
      <div className="titlebar">
        <h1>Users</h1>
        {can('ADMIN_USERS', 'add') && <button className="primary" onClick={() => setEditing({ username: '', full_name: '', email: '', is_active: true, group_ids: [], password: '' })}>New user</button>}
      </div>
      <ErrorBox error={error || err2} /><Notice>{msg}</Notice>
      <table className="grid">
        <thead><tr><th>Username</th><th>Name</th><th>Email</th><th>Groups</th><th>Status</th><th>Last sign-in</th><th /></tr></thead>
        <tbody>{(users || []).map((u) => {
          const locked = u.locked_until && new Date(u.locked_until) > new Date()
          return (
            <tr key={u.id} className={u.is_active ? '' : 'dim'}>
              <td className="mono">{u.username}</td><td>{u.full_name}</td><td>{u.email}</td>
              <td>{u.group_ids.map(gname).join(', ')}</td>
              <td>{!u.is_active ? 'Inactive' : locked ? <span className="bad">Locked</span> : 'Active'}</td>
              <td>{fmtDate(u.last_login_at)}</td>
              <td className="right">{can('ADMIN_USERS', 'edit') && <>
                <button className="link" onClick={() => setEditing({ ...u })}>Edit</button>
                {locked && <button className="link" onClick={() => unlock(u)}>Unlock</button>}
                <button className="link" onClick={() => setPw(u)}>Set password</button></>}
              </td>
            </tr>)
        })}</tbody>
      </table>
      {editing && <UserForm user={editing} groups={groups || []} isMe={editing.id === me.id}
        onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
    </div>
  )
}

function UserForm({ user, groups, isMe, onClose, onSaved }) {
  const [u, setU] = useState(user)
  const [error, setError] = useState(null)
  const toggle = (id) => setU({ ...u, group_ids: u.group_ids.includes(id) ? u.group_ids.filter((x) => x !== id) : [...u.group_ids, id] })
  const save = async (e) => {
    e.preventDefault()
    try { await api(u.id ? `/admin/users/${u.id}` : '/admin/users', { method: u.id ? 'PUT' : 'POST', body: u }); onSaved() } catch (err) { setError(err) }
  }
  return (
    <Modal title={u.id ? `Edit ${u.username}` : 'New user'} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        {!u.id && <label>Username<input value={u.username} onChange={(e) => setU({ ...u, username: e.target.value })} required /></label>}
        <label>Full name<input value={u.full_name} onChange={(e) => setU({ ...u, full_name: e.target.value })} required /></label>
        <label>Email<input type="email" value={u.email} onChange={(e) => setU({ ...u, email: e.target.value })} required /></label>
        {!u.id && <label>Initial password<input type="password" value={u.password} onChange={(e) => setU({ ...u, password: e.target.value })} required /></label>}
        <label className="check"><input type="checkbox" checked={u.is_active} disabled={isMe} onChange={(e) => setU({ ...u, is_active: e.target.checked })} /> Active</label>
        <fieldset><legend>Groups (rights from every group add up)</legend>
          {groups.map((g) => <label key={g.id} className="check"><input type="checkbox" checked={u.group_ids.includes(g.id)} onChange={() => toggle(g.id)} /> {g.name} <span className="muted">— {g.description}</span></label>)}
        </fieldset>
        <ErrorBox error={error} />
        <button className="primary">Save</button>
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ Groups & rights

export function Groups() {
  const { can, refresh } = useAuth()
  const [groups, error, reload] = useLoad('/admin/groups')
  const [screens] = useLoad('/admin/screens')
  const [sel, setSel] = useState(null)
  const [draft, setDraft] = useState(null)
  const [msg, setMsg] = useState('')
  const [err2, setErr2] = useState(null)
  useEffect(() => { if (groups && !sel) pick(groups[0]) }, [groups]) // eslint-disable-line
  if (!can('ADMIN_GROUPS')) return <NoAccess />

  const pick = (g) => { setSel(g?.id ?? 'new'); setDraft(g ? { ...g, permission_ids: [...g.permission_ids] } : { name: '', description: '', permission_ids: [] }); setMsg(''); setErr2(null) }
  const editable = draft && !draft.protected && can('ADMIN_GROUPS', draft.id ? 'edit' : 'add')
  const has = (pid) => draft.permission_ids.includes(pid)
  const flip = (pid) => setDraft({ ...draft, permission_ids: has(pid) ? draft.permission_ids.filter((x) => x !== pid) : [...draft.permission_ids, pid] })
  const flipRow = (s) => {
    const ids = s.operations.map((o) => o.id); const all = ids.every(has)
    setDraft({ ...draft, permission_ids: all ? draft.permission_ids.filter((x) => !ids.includes(x)) : [...new Set([...draft.permission_ids, ...ids])] })
  }
  const save = async () => {
    setErr2(null)
    try {
      const g = await api(draft.id ? `/admin/groups/${draft.id}` : '/admin/groups', { method: draft.id ? 'PUT' : 'POST', body: draft })
      setMsg('Saved. Members get the new rights on their next request.'); await reload(); setSel(g.id); setDraft({ ...g }); refresh()
    } catch (e) { setErr2(e) }
  }
  const remove = async () => {
    if (!confirm(`Delete group ${draft.name}? Members lose the rights it grants.`)) return
    try { await api(`/admin/groups/${draft.id}`, { method: 'DELETE' }); setSel(null); setDraft(null); await reload() } catch (e) { setErr2(e) }
  }
  const modules = [...new Set((screens || []).map((s) => s.module))]
  return (
    <div className="page">
      <div className="titlebar"><h1>Groups & Rights</h1>
        {can('ADMIN_GROUPS', 'add') && <button className="primary" onClick={() => pick(null)}>New group</button>}</div>
      <p className="muted">Rights are grant-only: a user gets every right that any of their groups grants. Grant per screen and per operation within the screen.</p>
      <ErrorBox error={error} />
      <div className="split">
        <div className="list">{(groups || []).map((g) => (
          <button key={g.id} className={sel === g.id ? 'item on' : 'item'} onClick={() => pick(g)}>
            <strong>{g.name}</strong><small>{g.member_count} members · {g.permission_ids.length} rights</small></button>))}
          {sel === 'new' && <button className="item on"><strong>New group</strong></button>}
        </div>
        {draft && screens && <div className="card grow">
          <div className="row">
            <label className="grow">Name<input value={draft.name} disabled={!editable} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
            <label className="grow">Description<input value={draft.description} disabled={!editable} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
          </div>
          {draft.protected && <p className="muted">The Administrators group always has every right and can't be changed.</p>}
          <table className="grid compact matrix">
            <thead><tr><th>Screen</th>{OPS.map((o) => <th key={o}>{o}</th>)}</tr></thead>
            {modules.map((m) => (
              <tbody key={m}>
                <tr className="modrow"><td colSpan={OPS.length + 1}>{m}</td></tr>
                {screens.filter((s) => s.module === m).map((s) => (
                  <tr key={s.code}>
                    <td>{editable ? <button className="link" title="Toggle the whole row" onClick={() => flipRow(s)}>{s.name}</button> : s.name}</td>
                    {OPS.map((o) => {
                      const p = s.operations.find((x) => x.operation === o)
                      return <td key={o} className="center">{p ? <input type="checkbox" checked={has(p.id)} disabled={!editable} onChange={() => flip(p.id)} /> : <span className="muted">–</span>}</td>
                    })}
                  </tr>))}
              </tbody>))}
          </table>
          <ErrorBox error={err2} /><Notice>{msg}</Notice>
          {editable && <div className="actions">
            <button className="primary" onClick={save}>Save group</button>
            {draft.id && can('ADMIN_GROUPS', 'delete') && <button className="danger" onClick={remove}>Delete group</button>}
          </div>}
        </div>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ Audit log

export function Audit() {
  const { can } = useAuth()
  const [rows, error] = useLoad('/admin/audit?limit=500')
  const [q, setQ] = useState('')
  if (!can('ADMIN_AUDIT')) return <NoAccess />
  const shown = (rows || []).filter((r) => JSON.stringify(r).toLowerCase().includes(q.toLowerCase()))
  return (
    <div className="page">
      <h1>Audit Log</h1>
      <input className="search" placeholder="Filter by user, action, detail…" value={q} onChange={(e) => setQ(e.target.value)} />
      <ErrorBox error={error} />
      <table className="grid compact">
        <thead><tr><th>When</th><th>User</th><th>Action</th><th>Record</th><th>Detail</th></tr></thead>
        <tbody>{shown.map((r) => (
          <tr key={r.id}><td>{fmtDate(r.at)}</td><td>{r.username}</td><td className="mono">{r.action}</td>
            <td>{r.entity} {r.entity_id}</td><td>{r.detail}</td></tr>))}</tbody>
      </table>
    </div>
  )
}
