// Accounts Payable and Accounts Receivable screens. Both ledgers share these components;
// the `ledger` prop ('ap' | 'ar') picks the API, wording and rights.
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fmt } from '../api'
import { useAuth } from '../auth'
import { downloadCsv, today, useLoad } from '../hooks'
import { Badge, ErrorBox, Modal, NoAccess, Notice } from '../ui'

export const L = {
  ap: { party: 'Vendor', parties: 'Vendors', doc: 'Invoice', pay: 'Payment', pays: 'Payments',
    S: { party: 'AP_VENDORS', doc: 'AP_INVOICES', pay: 'AP_PAYMENTS', rep: 'AP_REPORTS' },
    owe: 'We owe', docNoHint: "Vendor's invoice number", base: '/ap' },
  ar: { party: 'Customer', parties: 'Customers', doc: 'Invoice', pay: 'Receipt', pays: 'Receipts',
    S: { party: 'AR_CUSTOMERS', doc: 'AR_INVOICES', pay: 'AR_RECEIPTS', rep: 'AR_REPORTS' },
    owe: 'Owes us', docNoHint: 'Leave blank to number automatically', base: '/ar' },
}

// ------------------------------------------------------------------ vendors / customers

export function Parties({ ledger }) {
  const c = L[ledger]
  const { can } = useAuth()
  const [rows, error, reload] = useLoad(`/${ledger}/parties`)
  const [accounts] = useLoad('/gl/accounts')
  const [editing, setEditing] = useState(null)
  const [q, setQ] = useState('')
  if (!can(c.S.party)) return <NoAccess />
  const shown = (rows || []).filter((r) => `${r.code} ${r.name} ${r.email}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <div className="page">
      <div className="titlebar"><h1>{c.parties}</h1>
        {can(c.S.party, 'add') && <button className="primary" onClick={() => setEditing({ code: '', name: '', email: '', phone: '', address: '', terms_days: 30, credit_limit: '0', default_account_id: '', is_1099: false, is_active: true })}>New {c.party.toLowerCase()}</button>}
      </div>
      <input className="search" placeholder={`Search ${c.parties.toLowerCase()}…`} value={q} onChange={(e) => setQ(e.target.value)} />
      <ErrorBox error={error} />
      <table className="grid">
        <thead><tr><th>Code</th><th>Name</th><th>Email</th><th>Terms</th>{ledger === 'ar' ? <th className="right">Credit limit</th> : <th>1099</th>}<th>Status</th><th /></tr></thead>
        <tbody>{shown.map((p) => (
          <tr key={p.id} className={p.is_active ? '' : 'dim'}>
            <td className="mono">{p.code}</td><td>{p.name}</td><td>{p.email}</td><td>Net {p.terms_days}</td>
            {ledger === 'ar' ? <td className="right mono">{fmt(p.credit_limit)}</td> : <td>{p.is_1099 ? 'Yes' : ''}</td>}
            <td>{p.is_active ? 'Active' : 'Inactive'}</td>
            <td className="right">
              {can(c.S.rep) && <Link to={`${c.base}/activity/${p.id}`}>Activity</Link>}
              {can(c.S.party, 'edit') && <button className="link" onClick={() => setEditing({ ...p, default_account_id: p.default_account_id || '' })}>Edit</button>}
            </td>
          </tr>))}</tbody>
      </table>
      {editing && <PartyForm ledger={ledger} party={editing} accounts={accounts || []} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
    </div>
  )
}

function PartyForm({ ledger, party, accounts, onClose, onSaved }) {
  const c = L[ledger]
  const [p, setP] = useState(party)
  const [error, setError] = useState(null)
  const set = (k) => (e) => setP({ ...p, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const save = async (e) => {
    e.preventDefault()
    try {
      await api(p.id ? `/${ledger}/parties/${p.id}` : `/${ledger}/parties`, { method: p.id ? 'PUT' : 'POST', body: { ...p, default_account_id: p.default_account_id ? Number(p.default_account_id) : null, terms_days: Number(p.terms_days) } })
      onSaved()
    } catch (err) { setError(err) }
  }
  return (
    <Modal title={p.id ? `Edit ${p.code}` : `New ${c.party.toLowerCase()}`} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <div className="row">
          <label>Code<input value={p.code} disabled={!!p.id} onChange={set('code')} required /></label>
          <label className="grow">Name<input value={p.name} onChange={set('name')} required /></label>
        </div>
        <div className="row">
          <label className="grow">Email<input type="email" value={p.email} onChange={set('email')} /></label>
          <label>Phone<input value={p.phone} onChange={set('phone')} /></label>
        </div>
        <label>Address<input value={p.address} onChange={set('address')} /></label>
        <div className="row">
          <label>Terms (days)<input type="number" min="0" value={p.terms_days} onChange={set('terms_days')} /></label>
          {ledger === 'ar' && <label>Credit limit<input type="number" step="0.01" value={p.credit_limit} onChange={set('credit_limit')} /></label>}
          <label className="grow">Default {ledger === 'ap' ? 'expense' : 'revenue'} account<select value={p.default_account_id} onChange={set('default_account_id')}>
            <option value="">(none)</option>{accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}
          </select></label>
        </div>
        {ledger === 'ap' && <label className="check"><input type="checkbox" checked={p.is_1099} onChange={set('is_1099')} /> Issue a 1099 to this vendor</label>}
        <label className="check"><input type="checkbox" checked={p.is_active} onChange={set('is_active')} /> Active</label>
        <ErrorBox error={error} />
        <button className="primary">Save</button>
      </form>
    </Modal>
  )
}

// ------------------------------------------------------------------ invoices & credit notes

export function Documents({ ledger }) {
  const c = L[ledger]
  const { can } = useAuth()
  const nav = useNavigate()
  const [status, setStatus] = useState('')
  const [rows, error] = useLoad(`/${ledger}/documents${status ? `?status=${status}` : ''}`)
  if (!can(c.S.doc)) return <NoAccess />
  return (
    <div className="page">
      <div className="titlebar"><h1>{ledger.toUpperCase()} Invoices & Credit Notes</h1>
        {can(c.S.doc, 'add') && <button className="primary" onClick={() => nav(`${c.base}/documents/new`)}>New document</button>}</div>
      <p className="muted">Save as Draft, then someone with the post right posts it to the General Ledger{ledger === 'ap' ? ' (and to the job, for job lines)' : ''}. Posted documents can't be changed; enter a credit note instead.</p>
      <div className="filters">{['', 'Draft', 'Posted'].map((s) => <button key={s} className={status === s ? 'chip on' : 'chip'} onClick={() => setStatus(s)}>{s || 'All'}</button>)}</div>
      <ErrorBox error={error} />
      <table className="grid clickable">
        <thead><tr><th>Date</th><th>{c.party}</th><th>Type</th><th>Number</th><th>Description</th><th>Due</th><th>Status</th><th className="right">Total</th><th className="right">Open balance</th></tr></thead>
        <tbody>{(rows || []).map((d) => (
          <tr key={d.id} onClick={() => nav(`${c.base}/documents/${d.id}`)}>
            <td>{d.doc_date}</td><td>{d.party}</td><td>{d.doc_type}</td><td className="mono">{d.doc_no}</td><td>{d.description}</td>
            <td>{d.due_date}</td><td><Badge status={d.status} /></td>
            <td className="right mono">{fmt(d.doc_type === 'Credit' ? -d.total : d.total)}</td>
            <td className="right mono">{d.status === 'Posted' ? fmt(d.balance) : ''}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

const blankLine = () => ({ account_id: '', description: '', amount: '', job_id: '', cost_code_id: '' })

export function DocumentPage({ ledger }) {
  const c = L[ledger]
  const { id } = useParams()
  const isNew = id === 'new'
  const { can } = useAuth()
  const nav = useNavigate()
  const [doc, error, , setDoc] = useLoad(isNew ? null : `/${ledger}/documents/${id}`)
  const [parties] = useLoad(`/${ledger}/parties`)
  const [accounts] = useLoad('/gl/accounts')
  const [jobs] = useLoad('/jc/jobs')
  const [codes] = useLoad('/jc/cost-codes')
  const [form, setForm] = useState(null)
  const [err, setErr] = useState(null)
  const [msg, setMsg] = useState('')
  if (!can(c.S.doc)) return <NoAccess />
  if (error) return <div className="page"><ErrorBox error={error} /></div>

  const draft = isNew || doc?.status === 'Draft'
  const editable = draft && can(c.S.doc, isNew ? 'add' : 'edit')
  const f = form || (isNew
    ? { party_id: '', doc_type: 'Invoice', doc_no: '', doc_date: today(), due_date: '', description: '', lines: [blankLine()] }
    : doc && { ...doc, due_date: doc.due_date || '', lines: doc.lines.map((l) => ({ ...l, job_id: l.job_id || '', cost_code_id: l.cost_code_id || '' })) })
  if (!f) return <div className="page">Loading…</div>
  const set = (patch) => setForm({ ...f, ...patch })
  const setLine = (i, patch) => set({ lines: f.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)) })
  const party = parties?.find((p) => p.id === Number(f.party_id))
  const total = f.lines.reduce((s, l) => s + (Number(l.amount) || 0), 0)
  const openJobs = (jobs || []).filter((j) => j.status === 'Open')

  const save = async () => {
    setErr(null); setMsg('')
    const body = { ...f, party_id: Number(f.party_id), due_date: f.due_date || null,
      lines: f.lines.filter((l) => l.account_id).map((l) => ({ account_id: Number(l.account_id), description: l.description || '', amount: l.amount || 0, job_id: l.job_id ? Number(l.job_id) : null, cost_code_id: l.cost_code_id ? Number(l.cost_code_id) : null })) }
    try {
      const r = await api(isNew ? `/${ledger}/documents` : `/${ledger}/documents/${id}`, { method: isNew ? 'POST' : 'PUT', body })
      setForm(null); setDoc(r); setMsg('Saved as draft.')
      if (isNew) nav(`${c.base}/documents/${r.id}`, { replace: true })
    } catch (e) { setErr(e) }
  }
  const post = async () => {
    if (!confirm('Post this document to the General Ledger? It can never be edited afterward.')) return
    setErr(null)
    try { const r = await api(`/${ledger}/documents/${id}/post`, { method: 'POST' }); setForm(null); setDoc(r); setMsg(`Posted. GL batch ${r.gl_batch_id}.`) } catch (e) { setErr(e) }
  }
  const remove = async () => {
    if (!confirm('Delete this draft?')) return
    try { await api(`/${ledger}/documents/${id}`, { method: 'DELETE' }); nav(`${c.base}/documents`) } catch (e) { setErr(e) }
  }
  return (
    <div className="page">
      <Link to={`${c.base}/documents`}>← All documents</Link>
      <div className="titlebar">
        <h1>{isNew ? `New ${ledger.toUpperCase()} document` : `${f.doc_type} ${f.doc_no}`} {!isNew && <Badge status={doc.status} />}</h1>
        <div className="actions">
          {editable && <button className="primary" onClick={save}>Save draft</button>}
          {!isNew && draft && can(c.S.doc, 'post') && !form && <button className="primary" onClick={post}>Post</button>}
          {!isNew && draft && can(c.S.doc, 'delete') && <button className="danger" onClick={remove}>Delete</button>}
          {doc?.gl_batch_id && can('GL_BATCHES') && <Link to={`/gl/batches/${doc.gl_batch_id}`}>View GL batch {doc.gl_batch_id}</Link>}
        </div>
      </div>
      {form && !isNew && <p className="muted">Unsaved changes. Save before posting.</p>}
      <ErrorBox error={err} /><Notice>{msg}</Notice>
      <div className="card stack">
        <div className="row">
          <label className="grow">{c.party}<select value={f.party_id} disabled={!editable} onChange={(e) => {
            const p = parties.find((x) => x.id === Number(e.target.value))
            set({ party_id: e.target.value, lines: f.lines.map((l) => (l.account_id || !p?.default_account_id ? l : { ...l, account_id: p.default_account_id })) })
          }}>
            <option value="">Choose…</option>{(parties || []).filter((p) => p.is_active || p.id === Number(f.party_id)).map((p) => <option key={p.id} value={p.id}>{p.code} — {p.name}</option>)}
          </select></label>
          <label>Type<select value={f.doc_type} disabled={!editable} onChange={(e) => set({ doc_type: e.target.value })}><option>Invoice</option><option value="Credit">Credit note</option></select></label>
          <label>Number<input value={f.doc_no} disabled={!editable} placeholder={c.docNoHint} onChange={(e) => set({ doc_no: e.target.value })} /></label>
        </div>
        <div className="row">
          <label>Date<input type="date" value={f.doc_date} disabled={!editable} onChange={(e) => set({ doc_date: e.target.value })} /></label>
          <label>Due date<input type="date" value={f.due_date} disabled={!editable} onChange={(e) => set({ due_date: e.target.value })} /></label>
          <label className="grow">Description<input value={f.description} disabled={!editable} onChange={(e) => set({ description: e.target.value })} /></label>
        </div>
        {party && editable && <p className="muted">Terms net {party.terms_days}; leave the due date blank to use them.</p>}
        <table className="grid compact lines">
          <thead><tr><th>{ledger === 'ap' ? 'Expense' : 'Revenue'} account</th><th>Description</th><th>Job</th><th>{ledger === 'ap' ? 'Cost code' : ''}</th><th className="right">Amount</th><th /></tr></thead>
          <tbody>
            {f.lines.map((l, i) => (
              <tr key={i}>
                <td><select value={l.account_id} disabled={!editable} onChange={(e) => setLine(i, { account_id: e.target.value })}>
                  <option value="">Choose account…</option>
                  {(accounts || []).filter((a) => (a.is_active && a.allow_posting) || a.id === Number(l.account_id)).map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}
                </select></td>
                <td><input value={l.description} disabled={!editable} onChange={(e) => setLine(i, { description: e.target.value })} /></td>
                <td><select value={l.job_id} disabled={!editable} onChange={(e) => setLine(i, { job_id: e.target.value })}>
                  <option value="">(no job)</option>{(jobs || []).filter((j) => j.status === 'Open' || j.id === Number(l.job_id)).map((j) => <option key={j.id} value={j.id}>{j.code}</option>)}
                </select></td>
                <td>{ledger === 'ap' && <select value={l.cost_code_id} disabled={!editable || !l.job_id} onChange={(e) => setLine(i, { cost_code_id: e.target.value })}>
                  <option value="">–</option>{(codes || []).map((k) => <option key={k.id} value={k.id}>{k.code} {k.name}</option>)}
                </select>}</td>
                <td><input className="num" type="number" step="0.01" min="0" value={l.amount} disabled={!editable} onChange={(e) => setLine(i, { amount: e.target.value })} /></td>
                <td>{editable && <button type="button" className="link" onClick={() => set({ lines: f.lines.filter((_, j) => j !== i) })}>✕</button>}</td>
              </tr>))}
            <tr className="total">
              <td colSpan={4}>{editable && <button type="button" className="link" onClick={() => set({ lines: [...f.lines, blankLine()] })}>+ Add line</button>}</td>
              <td className="right mono">{fmt(total)}</td><td />
            </tr>
          </tbody>
        </table>
        {!isNew && doc.status === 'Posted' && <p>Open balance: <strong className="mono">{fmt(doc.balance)}</strong></p>}
        {editable && openJobs.length > 0 && <p className="muted">{ledger === 'ap' ? 'Lines with a job and cost code are charged to that job when posted.' : 'Lines with a job count as billings on that job when posted.'}</p>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ payments / receipts

export function Payments({ ledger }) {
  const c = L[ledger]
  const { can } = useAuth()
  const nav = useNavigate()
  const [status, setStatus] = useState('')
  const [rows, error] = useLoad(`/${ledger}/payments${status ? `?status=${status}` : ''}`)
  if (!can(c.S.pay)) return <NoAccess />
  return (
    <div className="page">
      <div className="titlebar"><h1>{ledger.toUpperCase()} {c.pays}</h1>
        {can(c.S.pay, 'add') && <button className="primary" onClick={() => nav(`${c.base}/payments/new`)}>New {c.pay.toLowerCase()}</button>}</div>
      <div className="filters">{['', 'Draft', 'Posted'].map((s) => <button key={s} className={status === s ? 'chip on' : 'chip'} onClick={() => setStatus(s)}>{s || 'All'}</button>)}</div>
      <ErrorBox error={error} />
      <table className="grid clickable">
        <thead><tr><th>Date</th><th>{c.party}</th><th>Method</th><th>Reference</th><th>Bank</th><th>Status</th><th className="right">Amount</th></tr></thead>
        <tbody>{(rows || []).map((p) => (
          <tr key={p.id} onClick={() => nav(`${c.base}/payments/${p.id}`)}>
            <td>{p.pay_date}</td><td>{p.party}</td><td>{p.method}</td><td className="mono">{p.reference}</td><td>{p.bank}</td>
            <td><Badge status={p.status} /></td><td className="right mono">{fmt(p.amount)}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

export function PaymentPage({ ledger }) {
  const c = L[ledger]
  const { id } = useParams()
  const isNew = id === 'new'
  const { can } = useAuth()
  const nav = useNavigate()
  const [pay, error, , setPay] = useLoad(isNew ? null : `/${ledger}/payments/${id}`)
  const [parties] = useLoad(`/${ledger}/parties`)
  const [banks] = useLoad('/bank/accounts')
  const [form, setForm] = useState(null)
  const f = form || (isNew ? { party_id: '', bank_account_id: '', pay_date: today(), method: ledger === 'ap' ? 'Check' : 'Check', reference: '', description: '', amounts: {} }
    : pay && { ...pay, amounts: Object.fromEntries(pay.applications.map((a) => [a.document_id, a.amount])) })
  const [openDocs] = useLoad(f?.party_id && (isNew || pay?.status === 'Draft') ? `/${ledger}/documents?party_id=${f.party_id}&open_only=true` : null, [f?.party_id])
  const [err, setErr] = useState(null)
  const [msg, setMsg] = useState('')
  const total = useMemo(() => Object.values(f?.amounts || {}).reduce((s, v) => s + (Number(v) || 0), 0), [f])
  if (!can(c.S.pay)) return <NoAccess />
  if (error) return <div className="page"><ErrorBox error={error} /></div>
  if (!f) return <div className="page">Loading…</div>

  const draft = isNew || pay.status === 'Draft'
  const editable = draft && can(c.S.pay, isNew ? 'add' : 'edit')
  const set = (patch) => setForm({ ...f, ...patch })
  const save = async () => {
    setErr(null); setMsg('')
    const body = { party_id: Number(f.party_id), bank_account_id: Number(f.bank_account_id), pay_date: f.pay_date, method: f.method, reference: f.reference, description: f.description,
      applications: Object.entries(f.amounts).filter(([, v]) => Number(v)).map(([k, v]) => ({ document_id: Number(k), amount: v })) }
    try {
      const r = await api(isNew ? `/${ledger}/payments` : `/${ledger}/payments/${id}`, { method: isNew ? 'POST' : 'PUT', body })
      setForm(null); setPay(r); setMsg('Saved as draft.')
      if (isNew) nav(`${c.base}/payments/${r.id}`, { replace: true })
    } catch (e) { setErr(e) }
  }
  const post = async () => {
    if (!confirm(`Post this ${c.pay.toLowerCase()}? It updates the GL, the bank register and the open balances.`)) return
    setErr(null)
    try { const r = await api(`/${ledger}/payments/${id}/post`, { method: 'POST' }); setForm(null); setPay(r); setMsg(`Posted. Reference ${r.reference}; GL batch ${r.gl_batch_id}.`) } catch (e) { setErr(e) }
  }
  const remove = async () => {
    if (!confirm('Delete this draft?')) return
    try { await api(`/${ledger}/payments/${id}`, { method: 'DELETE' }); nav(`${c.base}/payments`) } catch (e) { setErr(e) }
  }
  // Documents to show: open ones for a draft, the applied ones for a posted payment.
  const docs = draft ? (openDocs || []).map((d) => ({ id: d.id, doc_no: d.doc_no, doc_type: d.doc_type, doc_date: d.doc_date, due_date: d.due_date, total: d.total, balance: d.balance }))
    : pay.applications.map((a) => ({ id: a.document_id, doc_no: a.doc_no, doc_type: a.doc_type, doc_date: a.doc_date, total: a.doc_total, balance: a.doc_balance }))
  return (
    <div className="page">
      <Link to={`${c.base}/payments`}>← All {c.pays.toLowerCase()}</Link>
      <div className="titlebar">
        <h1>{isNew ? `New ${c.pay.toLowerCase()}` : `${c.pay} ${pay.reference || `#${pay.id}`}`} {!isNew && <Badge status={pay.status} />}</h1>
        <div className="actions">
          {editable && <button className="primary" onClick={save}>Save draft</button>}
          {!isNew && draft && !form && can(c.S.pay, 'post') && <button className="primary" onClick={post}>Post</button>}
          {!isNew && draft && can(c.S.pay, 'delete') && <button className="danger" onClick={remove}>Delete</button>}
          {pay?.gl_batch_id && can('GL_BATCHES') && <Link to={`/gl/batches/${pay.gl_batch_id}`}>View GL batch {pay.gl_batch_id}</Link>}
        </div>
      </div>
      <ErrorBox error={err} /><Notice>{msg}</Notice>
      <div className="card stack">
        <div className="row">
          <label className="grow">{c.party}<select value={f.party_id} disabled={!editable} onChange={(e) => set({ party_id: e.target.value, amounts: {} })}>
            <option value="">Choose…</option>{(parties || []).map((p) => <option key={p.id} value={p.id}>{p.code} — {p.name}</option>)}
          </select></label>
          <label>Bank account<select value={f.bank_account_id} disabled={!editable} onChange={(e) => set({ bank_account_id: e.target.value })}>
            <option value="">Choose…</option>{(banks || []).filter((b) => b.is_active).map((b) => <option key={b.id} value={b.id}>{b.code} — {b.name}</option>)}
          </select></label>
        </div>
        <div className="row">
          <label>Date<input type="date" value={f.pay_date} disabled={!editable} onChange={(e) => set({ pay_date: e.target.value })} /></label>
          <label>Method<select value={f.method} disabled={!editable} onChange={(e) => set({ method: e.target.value })}><option>Check</option><option>ACH</option><option>Wire</option><option>Card</option></select></label>
          <label>Reference<input value={f.reference} disabled={!editable} placeholder={ledger === 'ap' ? 'Blank = next check no.' : "Customer's check no."} onChange={(e) => set({ reference: e.target.value })} /></label>
          <label className="grow">Description<input value={f.description} disabled={!editable} onChange={(e) => set({ description: e.target.value })} /></label>
        </div>
        <h2>Apply to documents</h2>
        {draft && !f.party_id && <p className="muted">Choose a {c.party.toLowerCase()} to see their open documents.</p>}
        {draft && f.party_id && docs.length === 0 && <p className="muted">Nothing open for this {c.party.toLowerCase()}.</p>}
        {docs.length > 0 && <table className="grid compact">
          <thead><tr><th>Document</th><th>Date</th><th>Due</th><th className="right">Total</th><th className="right">Open balance</th><th className="right">Apply</th>{editable && <th />}</tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>{d.doc_type} <span className="mono">{d.doc_no}</span></td><td>{d.doc_date}</td><td>{d.due_date}</td>
                <td className="right mono">{fmt(d.doc_type === 'Credit' ? -d.total : d.total)}</td><td className="right mono">{fmt(d.balance)}</td>
                <td className="right">{editable ? <input className="num" type="number" step="0.01" value={f.amounts[d.id] ?? ''} onChange={(e) => set({ amounts: { ...f.amounts, [d.id]: e.target.value } })} /> : <span className="mono">{fmt(f.amounts[d.id])}</span>}</td>
                {editable && <td><button className="link" onClick={() => set({ amounts: { ...f.amounts, [d.id]: d.balance } })}>Full</button></td>}
              </tr>))}
            <tr className="total"><td colSpan={5}>{c.pay} total</td><td className="right mono">{fmt(total)}</td>{editable && <td />}</tr>
          </tbody>
        </table>}
        {editable && <p className="muted">Credit notes show a negative balance; apply them as a negative amount to net them against invoices.</p>}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ aging & activity

export function Aging({ ledger }) {
  const c = L[ledger]
  const { can } = useAuth()
  const [asOf, setAsOf] = useState(today())
  const [data, error] = useLoad(`/${ledger}/aging?as_of=${asOf}`)
  const [open, setOpen] = useState({})
  if (!can(c.S.rep)) return <NoAccess />
  const B = data?.buckets || []
  return (
    <div className="page">
      <div className="titlebar"><h1>{ledger.toUpperCase()} Aging</h1>
        <div className="actions">
          <label>As of<input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></label>
          {data && can(c.S.rep, 'print') && <>
            <button onClick={() => downloadCsv(`${ledger}-aging-${asOf}.csv`, [[c.party, 'Name', ...B, 'Total'], ...data.rows.map((r) => [r.code, r.name, ...B.map((b) => r[b]), r.total]), ['', 'Total', ...B.map((b) => data.totals[b]), data.totals.total]])}>Export CSV</button>
            <button onClick={() => window.print()}>Print</button></>}
        </div>
      </div>
      <p className="muted">Open balances by days past the due date. Click a row to see its documents.</p>
      <ErrorBox error={error} />
      {data && <table className="grid">
        <thead><tr><th>{c.party}</th>{B.map((b) => <th key={b} className="right">{b}</th>)}<th className="right">Total</th></tr></thead>
        <tbody>
          {data.rows.map((r) => [
            <tr key={r.party_id} className="clickrow" onClick={() => setOpen({ ...open, [r.party_id]: !open[r.party_id] })}>
              <td>{open[r.party_id] ? '▾' : '▸'} <span className="mono">{r.code}</span> {r.name}</td>
              {B.map((b) => <td key={b} className={`right mono ${b === 'Over 90' && Number(r[b]) ? 'bad' : ''}`}>{Number(r[b]) ? fmt(r[b]) : ''}</td>)}
              <td className="right mono"><strong>{fmt(r.total)}</strong></td>
            </tr>,
            open[r.party_id] && r.documents.map((d) => (
              <tr key={`d${d.id}`} className="sub">
                <td><Link to={`${c.base}/documents/${d.id}`}>{d.doc_type} {d.doc_no}</Link> · due {d.due_date} · {d.days_past_due} days late</td>
                {B.map((b) => <td key={b} className="right mono">{b === d.bucket ? fmt(d.open) : ''}</td>)}<td />
              </tr>)),
          ])}
          <tr className="total"><td>Total</td>{B.map((b) => <td key={b} className="right mono">{fmt(data.totals[b])}</td>)}<td className="right mono">{fmt(data.totals.total)}</td></tr>
        </tbody>
      </table>}
    </div>
  )
}

export function Activity({ ledger }) {
  const c = L[ledger]
  const { id } = useParams()
  const { can } = useAuth()
  const [data, error] = useLoad(`/${ledger}/parties/${id}/activity`)
  if (!can(c.S.rep) && !can(c.S.party)) return <NoAccess />
  return (
    <div className="page">
      <Link to={`${c.base}/parties`}>← {c.parties}</Link>
      <ErrorBox error={error} />
      {data && <>
        <div className="titlebar"><h1>{ledger === 'ar' ? 'Statement' : 'Vendor activity'}: {data.party.name}</h1>
          <div className="actions"><button onClick={() => window.print()}>Print</button></div></div>
        <p className="muted">{data.party.code} · {data.party.email} · net {data.party.terms_days} · {c.owe}: <strong className="mono">{fmt(data.balance)}</strong></p>
        <table className="grid">
          <thead><tr><th>Date</th><th>Type</th><th>Number</th><th>Description</th><th>Due</th><th className="right">Amount</th><th className="right">Still open</th><th className="right">Balance</th></tr></thead>
          <tbody>{data.rows.map((r, i) => (
            <tr key={i}><td>{r.date}</td><td>{r.type}</td><td className="mono">{r.number}</td><td>{r.description}</td><td>{r.due_date}</td>
              <td className="right mono">{fmt(r.amount)}</td><td className="right mono muted">{r.open_balance != null ? fmt(r.open_balance) : ''}</td><td className="right mono">{fmt(r.balance)}</td></tr>))}
          </tbody>
        </table>
      </>}
    </div>
  )
}
