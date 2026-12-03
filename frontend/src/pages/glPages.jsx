import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fmt, fmtDate } from '../api'
import { useAuth } from '../auth'
import { Badge, ErrorBox, Modal, NoAccess, Notice } from '../ui'

const TYPES = ['Asset', 'Liability', 'Equity', 'Revenue', 'Expense']
const today = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10) }

function useLoad(path, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const reload = () => api(path).then((d) => { setData(d); setError(null) }).catch(setError)
  useEffect(() => { if (path) reload() }, [path, ...deps]) // eslint-disable-line
  return [data, error, reload, setData]
}

function downloadCsv(name, rows) {
  const csv = rows.map((r) => r.map((c) => `"${String(c ?? '').replace(/"/g, '""')}"`).join(',')).join('\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
  a.download = name
  a.click()
}

// ------------------------------------------------------------------ Chart of accounts

export function Accounts() {
  const { can } = useAuth()
  const [accounts, error, reload] = useLoad('/gl/accounts')
  const [depts] = useLoad('/gl/departments')
  const [editing, setEditing] = useState(null)
  const [q, setQ] = useState('')
  if (!can('GL_ACCOUNTS')) return <NoAccess />
  const shown = (accounts || []).filter((a) => `${a.full_number} ${a.description} ${a.account_type}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <div className="page">
      <div className="titlebar">
        <h1>Chart of Accounts</h1>
        {can('GL_ACCOUNTS', 'add') && <button className="primary" onClick={() => setEditing({ account_no: '', dept_code: '', description: '', account_type: 'Expense', normal_balance: 'D', is_active: true, allow_posting: true })}>New account</button>}
      </div>
      <p className="muted">Accounts use two segments: account number and department (e.g. 6000-200 is Salaries for Sales).</p>
      <input className="search" placeholder="Search accounts…" value={q} onChange={(e) => setQ(e.target.value)} />
      <ErrorBox error={error} />
      <table className="grid">
        <thead><tr><th>Account</th><th>Description</th><th>Type</th><th>Normal</th><th>Status</th><th /></tr></thead>
        <tbody>
          {shown.map((a) => (
            <tr key={a.id} className={a.is_active ? '' : 'dim'}>
              <td className="mono">{a.full_number}</td><td>{a.description}</td><td>{a.account_type}</td>
              <td>{a.normal_balance === 'D' ? 'Debit' : 'Credit'}</td>
              <td>{a.is_active ? (a.allow_posting ? 'Active' : 'No posting') : 'Inactive'}</td>
              <td className="right">
                {can('GL_TRANSACTIONS') && <Link to={`/gl/transactions?account=${a.id}`}>Transactions</Link>}
                {can('GL_ACCOUNTS', 'edit') && <button className="link" onClick={() => setEditing({ ...a, dept_code: a.dept_code || '' })}>Edit</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {editing && <AccountForm account={editing} depts={depts || []} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
    </div>
  )
}

function AccountForm({ account, depts, onClose, onSaved }) {
  const [a, setA] = useState(account)
  const [error, setError] = useState(null)
  const set = (k) => (e) => setA({ ...a, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const save = async (e) => {
    e.preventDefault()
    const body = { ...a, dept_code: a.dept_code || null }
    try {
      await api(a.id ? `/gl/accounts/${a.id}` : '/gl/accounts', { method: a.id ? 'PUT' : 'POST', body })
      onSaved()
    } catch (err) { setError(err) }
  }
  return (
    <Modal title={a.id ? `Edit account ${a.full_number}` : 'New account'} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <div className="row">
          <label>Account no.<input value={a.account_no} onChange={set('account_no')} required /></label>
          <label>Department<select value={a.dept_code} onChange={set('dept_code')}>
            <option value="">(none)</option>{depts.map((d) => <option key={d.code} value={d.code}>{d.code} {d.name}</option>)}
          </select></label>
        </div>
        <label>Description<input value={a.description} onChange={set('description')} required /></label>
        <div className="row">
          <label>Type<select value={a.account_type} onChange={(e) => setA({ ...a, account_type: e.target.value, normal_balance: ['Asset', 'Expense'].includes(e.target.value) ? 'D' : 'C' })}>
            {TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
          <label>Normal balance<select value={a.normal_balance} onChange={set('normal_balance')}><option value="D">Debit</option><option value="C">Credit</option></select></label>
        </div>
        <label className="check"><input type="checkbox" checked={a.is_active} onChange={set('is_active')} /> Active</label>
        <label className="check"><input type="checkbox" checked={a.allow_posting} onChange={set('allow_posting')} /> Allow posting</label>
        <ErrorBox error={error} />
        <button className="primary">Save</button>
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ Periods

export function Periods() {
  const { can } = useAuth()
  const [periods, error, reload] = useLoad('/gl/periods')
  const [err2, setErr2] = useState(null)
  if (!can('GL_PERIODS')) return <NoAccess />
  const toggle = async (p) => {
    try { await api(`/gl/periods/${p.id}/${p.is_locked ? 'unlock' : 'lock'}`, { method: 'POST' }); reload() } catch (e) { setErr2(e) }
  }
  return (
    <div className="page narrow">
      <h1>Fiscal Periods</h1>
      <p className="muted">Nothing can be posted into a locked period.</p>
      <ErrorBox error={error || err2} />
      <table className="grid">
        <thead><tr><th>Year</th><th>Period</th><th>From</th><th>To</th><th>Status</th><th /></tr></thead>
        <tbody>{(periods || []).map((p) => (
          <tr key={p.id}>
            <td>{p.fiscal_year}</td><td>{String(p.period_no).padStart(2, '0')}</td><td>{p.start_date}</td><td>{p.end_date}</td>
            <td><Badge status={p.is_locked ? 'Locked' : 'Open'} /></td>
            <td className="right">{can('GL_PERIODS', 'edit') && <button className="link" onClick={() => toggle(p)}>{p.is_locked ? 'Unlock' : 'Lock'}</button>}</td>
          </tr>))}
        </tbody>
      </table>
    </div>
  )
}

// ------------------------------------------------------------------ Batches

export function Batches() {
  const { can } = useAuth()
  const nav = useNavigate()
  const [status, setStatus] = useState('')
  const [batches, error] = useLoad(`/gl/batches${status ? `?status=${status}` : ''}`)
  const [err2, setErr2] = useState(null)
  if (!can('GL_BATCHES')) return <NoAccess />
  const create = async () => {
    const description = prompt('Batch description', 'Journal entries')
    if (!description) return
    try { nav(`/gl/batches/${(await api('/gl/batches', { method: 'POST', body: { description } })).id}`) } catch (e) { setErr2(e) }
  }
  return (
    <div className="page">
      <div className="titlebar">
        <h1>Journal Entry Batches</h1>
        {can('GL_BATCHES', 'add') && <button className="primary" onClick={create}>New batch</button>}
      </div>
      <p className="muted">Enter entries in an Open batch, mark it Ready, then someone with the post right posts it. Posted batches can't change; reverse them instead.</p>
      <div className="filters">{['', 'Open', 'Ready', 'Posted'].map((s) => (
        <button key={s} className={status === s ? 'chip on' : 'chip'} onClick={() => setStatus(s)}>{s || 'All'}</button>))}
      </div>
      <ErrorBox error={error || err2} />
      <table className="grid clickable">
        <thead><tr><th>Batch</th><th>Description</th><th>Status</th><th className="right">Entries</th><th className="right">Debits</th><th className="right">Credits</th><th>Created by</th><th>Posting seq.</th></tr></thead>
        <tbody>{(batches || []).map((b) => (
          <tr key={b.id} onClick={() => nav(`/gl/batches/${b.id}`)}>
            <td className="mono">{b.id}</td><td>{b.description}</td><td><Badge status={b.status} /></td>
            <td className="right">{b.entry_count}</td><td className="right mono">{fmt(b.total_debit)}</td>
            <td className={`right mono ${b.total_debit !== b.total_credit ? 'bad' : ''}`}>{fmt(b.total_credit)}</td>
            <td>{b.created_by}</td><td>{b.posting_seq ?? ''}</td>
          </tr>))}
        </tbody>
      </table>
    </div>
  )
}

export function BatchDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const [batch, error, , setBatch] = useLoad(`/gl/batches/${id}`)
  const [accounts] = useLoad('/gl/accounts')
  const [actionError, setActionError] = useState(null)
  const [msg, setMsg] = useState('')
  const [editing, setEditing] = useState(null)
  if (!can('GL_BATCHES')) return <NoAccess />
  if (error) return <div className="page"><ErrorBox error={error} /></div>
  if (!batch) return <div className="page">Loading…</div>

  const open = batch.status === 'Open'
  const act = async (path, method = 'POST', body, done) => {
    setActionError(null); setMsg('')
    try {
      const r = await api(`/gl/batches/${batch.id}${path}`, { method, body })
      if (done) done(r); else setBatch(r)
    } catch (e) { setActionError(e) }
  }
  const reverse = () => {
    const date = prompt('Reversal date (YYYY-MM-DD)', today())
    if (date) act('/reverse', 'POST', { reversal_date: date }, (r) => nav(`/gl/batches/${r.id}`))
  }
  return (
    <div className="page">
      <Link to="/gl/batches">← All batches</Link>
      <div className="titlebar">
        <h1>Batch {batch.id}: {batch.description} <Badge status={batch.status} /></h1>
        <div className="actions">
          {open && can('GL_BATCHES', 'add') && <button onClick={() => setEditing({ entry_date: today(), description: '', reference: '', lines: [blankLine(), blankLine()] })}>Add entry</button>}
          {open && can('GL_BATCHES', 'edit') && <button onClick={() => act('/ready')}>Mark ready</button>}
          {batch.status === 'Ready' && can('GL_BATCHES', 'edit') && <button onClick={() => act('/reopen')}>Reopen</button>}
          {['Open', 'Ready'].includes(batch.status) && can('GL_BATCHES', 'post') &&
            <button className="primary" onClick={() => confirm('Post this batch? Posted entries can never be edited.') && act('/post', 'POST', null, (r) => { setBatch(r); setMsg(`Posted as sequence ${r.posting_seq}.`) })}>Post</button>}
          {batch.status === 'Posted' && can('GL_BATCHES', 'add') && <button onClick={reverse}>Reverse…</button>}
          {['Open', 'Ready'].includes(batch.status) && can('GL_BATCHES', 'delete') &&
            <button className="danger" onClick={() => confirm('Delete this batch?') && act('', 'DELETE', null, () => nav('/gl/batches'))}>Delete</button>}
        </div>
      </div>
      <p className="muted">Created by {batch.created_by} {fmtDate(batch.created_at)}{batch.posted_by && <> · posted by {batch.posted_by} {fmtDate(batch.posted_at)} · sequence {batch.posting_seq}</>}</p>
      <ErrorBox error={actionError} /><Notice>{msg}</Notice>
      {batch.problems?.length > 0 && (
        <div className="alert warn"><strong>Must be fixed before posting:</strong><ul>{batch.problems.map((p) => <li key={p}>{p}</li>)}</ul></div>)}
      {batch.entries.length === 0 && <p>No entries yet.</p>}
      {batch.entries.map((e) => (
        <div key={e.id} className="card entry">
          <div className="entry-head">
            <div><strong>Entry {e.entry_no}</strong> · {e.entry_date} · {e.description} {e.reference && <span className="muted">ref {e.reference}</span>}</div>
            {open && can('GL_BATCHES', 'edit') && <div>
              <button className="link" onClick={() => setEditing({ ...e, lines: e.lines.map((l) => ({ ...l, debit: Number(l.debit) ? l.debit : '', credit: Number(l.credit) ? l.credit : '' })) })}>Edit</button>
              <button className="link" onClick={() => confirm('Delete this entry?') && act(`/entries/${e.id}`, 'DELETE')}>Delete</button>
            </div>}
          </div>
          <table className="grid compact">
            <thead><tr><th>Account</th><th>Description</th><th className="right">Debit</th><th className="right">Credit</th></tr></thead>
            <tbody>
              {e.lines.map((l) => (
                <tr key={l.id}><td className="mono">{l.account} <span className="muted">{l.account_description}</span></td><td>{l.description}</td>
                  <td className="right mono">{Number(l.debit) ? fmt(l.debit) : ''}</td><td className="right mono">{Number(l.credit) ? fmt(l.credit) : ''}</td></tr>))}
              <tr className="total"><td colSpan={2}>{e.balanced ? 'Balanced' : <span className="bad">Out of balance by {fmt(Math.abs(e.total_debit - e.total_credit))}</span>}</td>
                <td className="right mono">{fmt(e.total_debit)}</td><td className="right mono">{fmt(e.total_credit)}</td></tr>
            </tbody>
          </table>
        </div>
      ))}
      {editing && <EntryEditor entry={editing} accounts={accounts || []} onClose={() => setEditing(null)}
        onSave={(body) => act(editing.id ? `/entries/${editing.id}` : '/entries', editing.id ? 'PUT' : 'POST', body, (r) => { setBatch(r); setEditing(null) })}
        error={actionError} />}
    </div>
  )
}

const blankLine = () => ({ account_id: '', description: '', debit: '', credit: '' })

function EntryEditor({ entry, accounts, onClose, onSave, error }) {
  const [e, setE] = useState(entry)
  const postable = useMemo(() => accounts.filter((a) => a.is_active && a.allow_posting), [accounts])
  const setLine = (i, k, v) => setE({ ...e, lines: e.lines.map((l, j) => (j === i ? { ...l, [k]: v, ...(k === 'debit' && v ? { credit: '' } : {}), ...(k === 'credit' && v ? { debit: '' } : {}) } : l)) })
  const dr = e.lines.reduce((s, l) => s + (Number(l.debit) || 0), 0)
  const cr = e.lines.reduce((s, l) => s + (Number(l.credit) || 0), 0)
  const diff = Math.round((dr - cr) * 100) / 100
  const submit = (ev) => {
    ev.preventDefault()
    onSave({
      entry_date: e.entry_date, description: e.description, reference: e.reference || '',
      lines: e.lines.filter((l) => l.account_id).map((l) => ({ account_id: Number(l.account_id), description: l.description || '', debit: Number(l.debit) || 0, credit: Number(l.credit) || 0 })),
    })
  }
  return (
    <Modal title={e.id ? `Edit entry ${e.entry_no}` : 'New journal entry'} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <div className="row">
          <label>Date<input type="date" value={e.entry_date} onChange={(x) => setE({ ...e, entry_date: x.target.value })} required /></label>
          <label className="grow">Description<input value={e.description} onChange={(x) => setE({ ...e, description: x.target.value })} required /></label>
          <label>Reference<input value={e.reference} onChange={(x) => setE({ ...e, reference: x.target.value })} /></label>
        </div>
        <table className="grid compact lines">
          <thead><tr><th>Account</th><th>Line description</th><th>Debit</th><th>Credit</th><th /></tr></thead>
          <tbody>{e.lines.map((l, i) => (
            <tr key={i}>
              <td><select value={l.account_id} onChange={(x) => setLine(i, 'account_id', x.target.value)}>
                <option value="">Choose account…</option>
                {postable.map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}
              </select></td>
              <td><input value={l.description} onChange={(x) => setLine(i, 'description', x.target.value)} /></td>
              <td><input className="num" type="number" step="0.01" min="0" value={l.debit} onChange={(x) => setLine(i, 'debit', x.target.value)} /></td>
              <td><input className="num" type="number" step="0.01" min="0" value={l.credit} onChange={(x) => setLine(i, 'credit', x.target.value)} /></td>
              <td><button type="button" className="link" onClick={() => setE({ ...e, lines: e.lines.filter((_, j) => j !== i) })}>✕</button></td>
            </tr>))}
            <tr className="total"><td><button type="button" className="link" onClick={() => setE({ ...e, lines: [...e.lines, blankLine()] })}>+ Add line</button></td>
              <td className={diff ? 'bad' : 'ok'}>{diff ? `Out of balance by ${fmt(Math.abs(diff))}` : 'Balanced'}</td>
              <td className="right mono">{fmt(dr)}</td><td className="right mono">{fmt(cr)}</td><td /></tr>
          </tbody>
        </table>
        <p className="muted">You can save an unbalanced entry while you work; the batch can't be marked ready or posted until it balances.</p>
        <ErrorBox error={error} />
        <button className="primary">Save entry</button>
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ Trial balance

export function TrialBalance() {
  const { can } = useAuth()
  const [periods] = useLoad('/gl/periods')
  const [sel, setSel] = useState(null)
  useEffect(() => { if (periods && !sel) { const p = periods.filter((x) => !x.is_locked)[0] || periods[periods.length - 1]; setSel(`${p.fiscal_year}-${p.period_no}`) } }, [periods, sel])
  const [y, p] = (sel || '').split('-')
  const [tb, error] = useLoad(sel ? `/gl/trial-balance?fiscal_year=${y}&period_no=${p}` : null)
  if (!can('GL_TRIAL_BALANCE')) return <NoAccess />
  return (
    <div className="page">
      <div className="titlebar">
        <h1>Trial Balance</h1>
        <div className="actions">
          <select value={sel || ''} onChange={(e) => setSel(e.target.value)}>
            {(periods || []).map((x) => <option key={x.id} value={`${x.fiscal_year}-${x.period_no}`}>As of {x.fiscal_year} period {String(x.period_no).padStart(2, '0')} ({x.end_date})</option>)}
          </select>
          {tb && can('GL_TRIAL_BALANCE', 'print') && <>
            <button onClick={() => downloadCsv(`trial-balance-${sel}.csv`, [['Account', 'Description', 'Type', 'Debit', 'Credit', 'Period activity'], ...tb.rows.map((r) => [r.account, r.description, r.account_type, r.debit, r.credit, r.period_activity]), ['', 'Total', '', tb.total_debit, tb.total_credit, '']])}>Export CSV</button>
            <button onClick={() => window.print()}>Print</button></>}
        </div>
      </div>
      <ErrorBox error={error} />
      {tb && <table className="grid">
        <thead><tr><th>Account</th><th>Description</th><th>Type</th><th className="right">Debit</th><th className="right">Credit</th><th className="right">Net change this period</th></tr></thead>
        <tbody>
          {tb.rows.map((r) => (
            <tr key={r.account_id}><td className="mono">{can('GL_TRANSACTIONS') ? <Link to={`/gl/transactions?account=${r.account_id}`}>{r.account}</Link> : r.account}</td>
              <td>{r.description}</td><td>{r.account_type}</td>
              <td className="right mono">{Number(r.debit) ? fmt(r.debit) : ''}</td><td className="right mono">{Number(r.credit) ? fmt(r.credit) : ''}</td>
              <td className="right mono muted">{fmt(r.period_activity)}</td></tr>))}
          <tr className="total"><td colSpan={3}>{tb.balanced ? 'Debits equal credits' : <span className="bad">Out of balance</span>}</td>
            <td className="right mono">{fmt(tb.total_debit)}</td><td className="right mono">{fmt(tb.total_credit)}</td><td /></tr>
        </tbody>
      </table>}
    </div>
  )
}

// ------------------------------------------------------------------ Account transactions

export function Transactions() {
  const { can } = useAuth()
  const params = new URLSearchParams(location.search)
  const [accounts] = useLoad('/gl/accounts')
  const [f, setF] = useState({ account: params.get('account') || '', from: '2026-01-01', to: '2026-12-31' })
  const [data, error] = useLoad(f.account ? `/gl/transactions?account_id=${f.account}&date_from=${f.from}&date_to=${f.to}` : null)
  if (!can('GL_TRANSACTIONS')) return <NoAccess />
  return (
    <div className="page">
      <div className="titlebar">
        <h1>Account Transactions</h1>
        {data && can('GL_TRANSACTIONS', 'print') && <button onClick={() => downloadCsv(`account-${data.account.full_number}.csv`, [['Date', 'Seq', 'Batch', 'Source', 'Description', 'Reference', 'Debit', 'Credit', 'Balance'], ...data.rows.map((r) => [r.date, r.posting_seq, r.batch_id, r.source, r.description, r.reference, r.debit, r.credit, r.balance])])}>Export CSV</button>}
      </div>
      <div className="row filters">
        <label className="grow">Account<select value={f.account} onChange={(e) => setF({ ...f, account: e.target.value })}>
          <option value="">Choose…</option>{(accounts || []).map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}
        </select></label>
        <label>From<input type="date" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></label>
        <label>To<input type="date" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></label>
      </div>
      <ErrorBox error={error} />
      {data && <table className="grid">
        <thead><tr><th>Date</th><th>Seq.</th><th>Batch</th><th>Description</th><th>Ref</th><th className="right">Debit</th><th className="right">Credit</th><th className="right">Balance</th></tr></thead>
        <tbody>
          <tr className="total"><td colSpan={7}>Opening balance</td><td className="right mono">{fmt(data.opening_balance)}</td></tr>
          {data.rows.map((r) => (
            <tr key={r.id}><td>{r.date}</td><td>{r.posting_seq}</td><td><Link to={`/gl/batches/${r.batch_id}`}>{r.batch_id}</Link></td>
              <td>{r.description}</td><td className="muted">{r.reference}</td>
              <td className="right mono">{Number(r.debit) ? fmt(r.debit) : ''}</td><td className="right mono">{Number(r.credit) ? fmt(r.credit) : ''}</td>
              <td className="right mono">{fmt(r.balance)}</td></tr>))}
          <tr className="total"><td colSpan={7}>Closing balance (debit positive)</td><td className="right mono">{fmt(data.closing_balance)}</td></tr>
        </tbody>
      </table>}
    </div>
  )
}
