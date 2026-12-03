import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt, fmtDate } from '../api'
import { useAuth } from '../auth'
import { downloadCsv, today, useLoad } from '../hooks'
import { ErrorBox, Modal, NoAccess, Notice } from '../ui'

const pct = (v) => (v == null ? '' : `${Number(v).toFixed(0)}%`)

// ================================================================== JOB COST

export function Jobs() {
  const { can } = useAuth()
  const [jobs, error, reload] = useLoad('/jc/jobs')
  const [codes, , reloadCodes] = useLoad('/jc/cost-codes')
  const [customers] = useLoad('/ar/parties')
  const [editing, setEditing] = useState(null)
  const [err, setErr] = useState(null)
  if (!can('JC_JOBS')) return <NoAccess />
  const addCode = async () => {
    const code = prompt('New cost code (e.g. 05)'); if (!code) return
    const name = prompt('Cost code name (e.g. Permits)'); if (!name) return
    try { await api('/jc/cost-codes', { method: 'POST', body: { code, name } }); reloadCodes() } catch (e) { setErr(e) }
  }
  return (
    <div className="page">
      <div className="titlebar"><h1>Jobs & Budgets</h1>
        <div className="actions">
          {can('JC_JOBS', 'add') && <button onClick={addCode}>New cost code</button>}
          {can('JC_JOBS', 'add') && <button className="primary" onClick={() => setEditing({ code: '', name: '', customer_id: '', status: 'Open', contract_amount: '', billing_type: 'Progress billing', start_date: today(), budgets: [] })}>New job</button>}
        </div>
      </div>
      <p className="muted">Cost codes: {(codes || []).map((c) => `${c.code} ${c.name}`).join(' · ')}</p>
      <ErrorBox error={error || err} />
      <table className="grid">
        <thead><tr><th>Job</th><th>Name</th><th>Customer</th><th>Billing</th><th>Status</th><th className="right">Contract</th><th className="right">Budgeted cost</th><th /></tr></thead>
        <tbody>{(jobs || []).map((j) => (
          <tr key={j.id} className={j.status === 'Open' ? '' : 'dim'}>
            <td className="mono">{j.code}</td><td>{j.name}</td><td>{j.customer}</td><td>{j.billing_type}</td><td>{j.status}</td>
            <td className="right mono">{fmt(j.contract_amount)}</td><td className="right mono">{fmt(j.budget_total)}</td>
            <td className="right">{can('JC_JOBS', 'edit') && <button className="link" onClick={() => setEditing({ ...j, customer_id: j.customer_id || '', start_date: j.start_date || '' })}>Edit</button>}</td>
          </tr>))}</tbody>
      </table>
      {editing && <JobForm job={editing} codes={codes || []} customers={customers || []} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload() }} />}
    </div>
  )
}

function JobForm({ job, codes, customers, onClose, onSaved }) {
  const [j, setJ] = useState({ ...job, budgets: Object.fromEntries(job.budgets.map((b) => [b.cost_code_id, b.amount])) })
  const [error, setError] = useState(null)
  const set = (k) => (e) => setJ({ ...j, [k]: e.target.value })
  const total = Object.values(j.budgets).reduce((s, v) => s + (Number(v) || 0), 0)
  const save = async (e) => {
    e.preventDefault()
    const body = { ...j, customer_id: j.customer_id ? Number(j.customer_id) : null, contract_amount: j.contract_amount || 0, start_date: j.start_date || null,
      budgets: Object.entries(j.budgets).filter(([, v]) => Number(v)).map(([k, v]) => ({ cost_code_id: Number(k), amount: v })) }
    try { await api(j.id ? `/jc/jobs/${j.id}` : '/jc/jobs', { method: j.id ? 'PUT' : 'POST', body }); onSaved() } catch (err) { setError(err) }
  }
  return (
    <Modal title={j.id ? `Edit job ${j.code}` : 'New job'} onClose={onClose}>
      <form className="stack" onSubmit={save}>
        <div className="row">
          <label>Job code<input value={j.code} disabled={!!j.id} onChange={set('code')} required /></label>
          <label className="grow">Name<input value={j.name} onChange={set('name')} required /></label>
        </div>
        <div className="row">
          <label className="grow">Customer<select value={j.customer_id} onChange={set('customer_id')}><option value="">(none)</option>{customers.map((c) => <option key={c.id} value={c.id}>{c.code} — {c.name}</option>)}</select></label>
          <label>Billing<select value={j.billing_type} onChange={set('billing_type')}><option>Progress billing</option><option>Fixed fee</option><option>Time & materials</option></select></label>
          <label>Status<select value={j.status} onChange={set('status')}><option>Open</option><option>Closed</option></select></label>
        </div>
        <div className="row">
          <label>Contract amount<input type="number" step="0.01" value={j.contract_amount} onChange={set('contract_amount')} /></label>
          <label>Start date<input type="date" value={j.start_date} onChange={set('start_date')} /></label>
        </div>
        <fieldset><legend>Cost budget by cost code</legend>
          {codes.map((c) => (
            <label key={c.id} className="check"><span style={{ width: 200 }}>{c.code} {c.name}</span>
              <input className="num" type="number" step="0.01" value={j.budgets[c.id] ?? ''} onChange={(e) => setJ({ ...j, budgets: { ...j.budgets, [c.id]: e.target.value } })} /></label>))}
          <div>Total budget <strong className="mono">{fmt(total)}</strong>{Number(j.contract_amount) > 0 && <> · projected margin <strong>{pct((1 - total / j.contract_amount) * 100)}</strong></>}</div>
        </fieldset>
        <ErrorBox error={error} />
        <button className="primary">Save job</button>
      </form>
    </Modal>
  )
}

export function JobCosts() {
  const { can } = useAuth()
  const [jobs] = useLoad('/jc/jobs')
  const [codes] = useLoad('/jc/cost-codes')
  const [accounts] = useLoad(can('JC_COSTS', 'post') ? '/gl/accounts' : null)
  const [filter, setFilter] = useState('')
  const [txns, error, reload] = useLoad(`/jc/transactions${filter ? `?job_id=${filter}` : ''}`)
  const blank = { job_id: '', cost_code_id: '', txn_date: today(), description: '', reference: '', amount: '', offset_account_id: '' }
  const [f, setF] = useState(blank)
  const [err, setErr] = useState(null)
  const [msg, setMsg] = useState('')
  if (!can('JC_COSTS')) return <NoAccess />
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault(); setErr(null); setMsg('')
    try {
      const r = await api('/jc/costs', { method: 'POST', body: { ...f, job_id: Number(f.job_id), cost_code_id: Number(f.cost_code_id), offset_account_id: f.offset_account_id ? Number(f.offset_account_id) : null } })
      setMsg(`Posted to the job and GL batch ${r.gl_batch_id}.`); setF({ ...blank, job_id: f.job_id }); reload()
    } catch (e2) { setErr(e2) }
  }
  return (
    <div className="page">
      <h1>Job Cost Entries</h1>
      <p className="muted">Costs reach jobs from AP invoice lines and from direct entries here (crew labor, equipment from stock). Billings come from AR invoice lines.</p>
      {can('JC_COSTS', 'post') && <form className="card stack" onSubmit={submit}>
        <h2>Charge a cost to a job</h2>
        <div className="row">
          <label className="grow">Job<select value={f.job_id} onChange={set('job_id')} required><option value="">Choose…</option>{(jobs || []).filter((j) => j.status === 'Open').map((j) => <option key={j.id} value={j.id}>{j.code} {j.name}</option>)}</select></label>
          <label>Cost code<select value={f.cost_code_id} onChange={set('cost_code_id')} required><option value="">Choose…</option>{(codes || []).map((c) => <option key={c.id} value={c.id}>{c.code} {c.name}</option>)}</select></label>
          <label>Date<input type="date" value={f.txn_date} onChange={set('txn_date')} required /></label>
        </div>
        <div className="row">
          <label className="grow">Description<input value={f.description} onChange={set('description')} placeholder="e.g. Crew hours, week 48" required /></label>
          <label>Reference<input value={f.reference} onChange={set('reference')} placeholder="Timesheet no." /></label>
          <label>Amount<input className="num" type="number" step="0.01" value={f.amount} onChange={set('amount')} required /></label>
          <label>Credit account<select value={f.offset_account_id} onChange={set('offset_account_id')}><option value="">2100 Accrued Liabilities (default)</option>{(accounts || []).filter((a) => a.is_active && a.allow_posting).map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}</select></label>
        </div>
        <ErrorBox error={err} /><Notice>{msg}</Notice>
        <div><button className="primary">Post cost</button> <span className="muted">Debits 5100-300 Job Costs.</span></div>
      </form>}
      <div className="titlebar"><h2>Job transactions</h2>
        <select style={{ width: 'auto' }} value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">All jobs</option>{(jobs || []).map((j) => <option key={j.id} value={j.id}>{j.code}</option>)}</select></div>
      <ErrorBox error={error} />
      <table className="grid compact">
        <thead><tr><th>Date</th><th>Job</th><th>Code</th><th>Kind</th><th>Source</th><th>Reference</th><th>Description</th><th className="right">Amount</th></tr></thead>
        <tbody>{(txns || []).map((t) => (
          <tr key={t.id}><td>{t.date}</td><td className="mono">{t.job}</td><td>{t.cost_code}</td><td>{t.kind}</td><td className="mono">{t.source}</td><td>{t.reference}</td><td>{t.description}</td><td className="right mono">{fmt(t.amount)}</td></tr>))}</tbody>
      </table>
    </div>
  )
}

export function JobReport() {
  const { can } = useAuth()
  const [jobs, error] = useLoad('/jc/profitability')
  if (!can('JC_REPORTS')) return <NoAccess />
  return (
    <div className="page">
      <div className="titlebar"><h1>Job Profitability & WIP</h1>
        {jobs && can('JC_REPORTS', 'print') && <div className="actions">
          <button onClick={() => downloadCsv('job-wip.csv', [['Job', 'Name', 'Contract', 'Budget', 'Cost to date', '% complete', 'Earned revenue', 'Billed', 'Over/(under) billed', 'Gross profit to date'], ...jobs.map((j) => [j.code, j.name, j.contract_amount, j.budget_total, j.cost_to_date, j.pct_complete.toFixed(1), j.earned_revenue, j.billed_to_date, j.over_under_billed, j.gross_profit_to_date])])}>Export CSV</button>
          <button onClick={() => window.print()}>Print</button></div>}
      </div>
      <p className="muted">Percent complete = cost to date ÷ budgeted cost. Earned revenue = contract × percent complete. Billing more than earned is a liability (over-billed); less is an asset (under-billed).</p>
      <ErrorBox error={error} />
      {jobs && <table className="grid">
        <thead><tr><th>Job</th><th className="right">Contract</th><th className="right">Cost to date</th><th className="right">% complete</th><th className="right">Earned</th><th className="right">Billed</th><th className="right">Over/(under) billed</th><th className="right">Gross profit to date</th></tr></thead>
        <tbody>{jobs.map((j) => (
          <tr key={j.id}><td><span className="mono">{j.code}</span> {j.name}</td><td className="right mono">{fmt(j.contract_amount)}</td><td className="right mono">{fmt(j.cost_to_date)}</td>
            <td className="right">{pct(j.pct_complete)}</td><td className="right mono">{fmt(j.earned_revenue)}</td><td className="right mono">{fmt(j.billed_to_date)}</td>
            <td className={`right mono ${Number(j.over_under_billed) < 0 ? 'warnc' : ''}`}>{fmt(j.over_under_billed)}</td><td className="right mono">{fmt(j.gross_profit_to_date)}</td></tr>))}</tbody>
      </table>}
      {jobs?.map((j) => (
        <div key={j.id} className="card">
          <h2>{j.code} {j.name} <span className="muted">· {j.customer} · {j.status}</span></h2>
          <table className="grid compact">
            <thead><tr><th>Cost code</th><th className="right">Budget</th><th className="right">Actual</th><th className="right">Remaining</th><th>Used</th></tr></thead>
            <tbody>
              {j.lines.map((l) => (
                <tr key={l.cost_code}><td>{l.cost_code} {l.name}</td><td className="right mono">{fmt(l.budget)}</td><td className="right mono">{fmt(l.actual)}</td>
                  <td className={`right mono ${Number(l.variance) < 0 ? 'bad' : ''}`}>{fmt(l.variance)}</td>
                  <td><div className="bar"><div style={{ width: `${Math.min(l.pct_used || 0, 100)}%` }} className={l.pct_used > 100 ? 'over' : ''} /></div> {pct(l.pct_used)}</td></tr>))}
              <tr className="total"><td>Total</td><td className="right mono">{fmt(j.budget_total)}</td><td className="right mono">{fmt(j.cost_to_date)}</td><td className="right mono">{fmt(j.budget_total - j.cost_to_date)}</td><td>Projected profit {fmt(j.projected_profit)}</td></tr>
            </tbody>
          </table>
        </div>))}
    </div>
  )
}

// ================================================================== BANK

export function BankAccounts() {
  const { can } = useAuth()
  const [rows, error, reload] = useLoad('/bank/accounts')
  const [accounts] = useLoad(can('BK_ACCOUNTS', 'add') ? '/gl/accounts' : null)
  const [editing, setEditing] = useState(null)
  const [err, setErr] = useState(null)
  if (!can('BK_ACCOUNTS')) return <NoAccess />
  const save = async (e) => {
    e.preventDefault()
    try { await api(editing.id ? `/bank/accounts/${editing.id}` : '/bank/accounts', { method: editing.id ? 'PUT' : 'POST', body: { ...editing, gl_account_id: Number(editing.gl_account_id), next_check_no: Number(editing.next_check_no) } }); setEditing(null); reload() } catch (e2) { setErr(e2) }
  }
  const set = (k) => (e) => setEditing({ ...editing, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  return (
    <div className="page">
      <div className="titlebar"><h1>Bank Accounts</h1>
        {can('BK_ACCOUNTS', 'add') && <button className="primary" onClick={() => setEditing({ code: '', name: '', bank_name: '', account_last4: '', gl_account_id: '', next_check_no: 1001, is_active: true })}>New bank account</button>}</div>
      <ErrorBox error={error} />
      <table className="grid">
        <thead><tr><th>Code</th><th>Name</th><th>Bank</th><th>GL account</th><th>Next check</th><th className="right">Book balance</th><th>Reconciled through</th><th className="right">Reconciled balance</th><th>Open items</th><th /></tr></thead>
        <tbody>{(rows || []).map((b) => (
          <tr key={b.id}><td className="mono">{b.code}</td><td>{b.name}</td><td>{b.bank_name} ••{b.account_last4}</td><td className="mono">{b.gl_account}</td><td>{b.next_check_no}</td>
            <td className="right mono">{fmt(b.book_balance)}</td><td>{b.reconciled_through}</td><td className="right mono">{fmt(b.reconciled_balance)}</td><td>{b.unreconciled_count}</td>
            <td className="right">
              {can('BK_TRANSACTIONS') && <Link to={`/bank/register?account=${b.id}`}>Register</Link>}
              {can('BK_ACCOUNTS', 'edit') && <button className="link" onClick={() => setEditing({ ...b })}>Edit</button>}
            </td></tr>))}</tbody>
      </table>
      {editing && <Modal title={editing.id ? `Edit ${editing.code}` : 'New bank account'} onClose={() => setEditing(null)}>
        <form className="stack" onSubmit={save}>
          <div className="row"><label>Code<input value={editing.code} disabled={!!editing.id} onChange={set('code')} required /></label><label className="grow">Name<input value={editing.name} onChange={set('name')} required /></label></div>
          <div className="row"><label className="grow">Bank<input value={editing.bank_name} onChange={set('bank_name')} /></label><label>Last 4 digits<input maxLength={4} value={editing.account_last4} onChange={set('account_last4')} /></label><label>Next check no.<input type="number" value={editing.next_check_no} onChange={set('next_check_no')} /></label></div>
          <label>GL cash account<select value={editing.gl_account_id} disabled={!!editing.id} onChange={set('gl_account_id')} required><option value="">Choose…</option>{(accounts || []).filter((a) => a.account_type === 'Asset').map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}</select></label>
          <label className="check"><input type="checkbox" checked={editing.is_active} onChange={set('is_active')} /> Active</label>
          <ErrorBox error={err} /><button className="primary">Save</button>
        </form>
      </Modal>}
    </div>
  )
}

export function BankRegister() {
  const { can } = useAuth()
  const params = new URLSearchParams(location.search)
  const [banks, , reloadBanks] = useLoad('/bank/accounts')
  const [acctId, setAcctId] = useState(params.get('account') || '')
  const bankId = acctId || banks?.[0]?.id
  const [txns, error, reload] = useLoad(bankId ? `/bank/transactions?bank_account_id=${bankId}` : null, [bankId])
  const [accounts] = useLoad(can('BK_TRANSACTIONS', 'post') ? '/gl/accounts' : null)
  const [mode, setMode] = useState(null)
  if (!can('BK_TRANSACTIONS')) return <NoAccess />
  const bank = banks?.find((b) => b.id === Number(bankId))
  const done = () => { setMode(null); reload(); reloadBanks() }
  return (
    <div className="page">
      <div className="titlebar"><h1>Bank Register</h1>
        <div className="actions">
          <select value={bankId || ''} onChange={(e) => setAcctId(e.target.value)}>{(banks || []).map((b) => <option key={b.id} value={b.id}>{b.code} — {b.name}</option>)}</select>
          {can('BK_TRANSACTIONS', 'post') && <><button onClick={() => setMode('entry')}>Deposit / withdrawal / fee</button><button onClick={() => setMode('transfer')}>Transfer</button></>}
        </div>
      </div>
      {bank && <p className="muted">Book balance <strong className="mono">{fmt(bank.book_balance)}</strong> · reconciled through {bank.reconciled_through} at {fmt(bank.reconciled_balance)}. AP payments and AR receipts appear here automatically when posted.</p>}
      <ErrorBox error={error} />
      <table className="grid compact">
        <thead><tr><th>Date</th><th>Type</th><th>Reference</th><th>Payee / description</th><th>Source</th><th className="right">Deposit</th><th className="right">Withdrawal</th><th>Cleared</th></tr></thead>
        <tbody>{(txns || []).map((t) => (
          <tr key={t.id}><td>{t.date}</td><td>{t.kind}</td><td className="mono">{t.reference}</td><td>{t.payee} <span className="muted">{t.description}</span></td><td className="mono">{t.source}</td>
            <td className="right mono">{Number(t.amount) > 0 ? fmt(t.amount) : ''}</td><td className="right mono">{Number(t.amount) < 0 ? fmt(-t.amount) : ''}</td><td>{t.reconciled ? '✓' : ''}</td></tr>))}</tbody>
      </table>
      {mode === 'entry' && <BankEntryForm banks={banks} bankId={bankId} accounts={accounts || []} onClose={() => setMode(null)} onDone={done} />}
      {mode === 'transfer' && <TransferForm banks={banks} bankId={bankId} onClose={() => setMode(null)} onDone={done} />}
    </div>
  )
}

function BankEntryForm({ banks, bankId, accounts, onClose, onDone }) {
  const [f, setF] = useState({ bank_account_id: bankId, txn_date: today(), kind: 'Deposit', reference: '', payee: '', description: '', amount: '', offset_account_id: '' })
  const [err, setErr] = useState(null)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('/bank/entries', { method: 'POST', body: { ...f, bank_account_id: Number(f.bank_account_id), offset_account_id: Number(f.offset_account_id) } }); onDone() } catch (e2) { setErr(e2) }
  }
  return (
    <Modal title="Bank entry" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <div className="row">
          <label>Bank<select value={f.bank_account_id} onChange={set('bank_account_id')}>{banks.map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}</select></label>
          <label>Type<select value={f.kind} onChange={set('kind')}><option>Deposit</option><option>Withdrawal</option><option>Fee</option><option>Interest</option></select></label>
          <label>Date<input type="date" value={f.txn_date} onChange={set('txn_date')} /></label>
          <label>Amount<input className="num" type="number" step="0.01" min="0" value={f.amount} onChange={set('amount')} required /></label>
        </div>
        <div className="row"><label>Reference<input value={f.reference} onChange={set('reference')} /></label><label className="grow">Payee<input value={f.payee} onChange={set('payee')} /></label></div>
        <label>Description<input value={f.description} onChange={set('description')} required /></label>
        <label>{['Deposit', 'Interest'].includes(f.kind) ? 'Credit' : 'Debit'} account<select value={f.offset_account_id} onChange={set('offset_account_id')} required><option value="">Choose…</option>{accounts.filter((a) => a.is_active && a.allow_posting).map((a) => <option key={a.id} value={a.id}>{a.full_number} {a.description}</option>)}</select></label>
        <ErrorBox error={err} /><button className="primary">Post</button>
      </form>
    </Modal>
  )
}

function TransferForm({ banks, bankId, onClose, onDone }) {
  const [f, setF] = useState({ from_account_id: bankId, to_account_id: banks.find((b) => b.id !== Number(bankId))?.id || '', txn_date: today(), amount: '', description: 'Transfer' })
  const [err, setErr] = useState(null)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('/bank/transfers', { method: 'POST', body: { ...f, from_account_id: Number(f.from_account_id), to_account_id: Number(f.to_account_id) } }); onDone() } catch (e2) { setErr(e2) }
  }
  return (
    <Modal title="Transfer between bank accounts" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <div className="row">
          <label>From<select value={f.from_account_id} onChange={set('from_account_id')}>{banks.map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}</select></label>
          <label>To<select value={f.to_account_id} onChange={set('to_account_id')}>{banks.map((b) => <option key={b.id} value={b.id}>{b.code}</option>)}</select></label>
          <label>Date<input type="date" value={f.txn_date} onChange={set('txn_date')} /></label>
          <label>Amount<input className="num" type="number" step="0.01" min="0" value={f.amount} onChange={set('amount')} required /></label>
        </div>
        <label>Description<input value={f.description} onChange={set('description')} /></label>
        <ErrorBox error={err} /><button className="primary">Post transfer</button>
      </form>
    </Modal>
  )
}

export function Reconcile() {
  const { can } = useAuth()
  const [banks, , reloadBanks] = useLoad('/bank/accounts')
  const [acctId, setAcctId] = useState('')
  const bankId = acctId || banks?.[0]?.id
  const bank = banks?.find((b) => b.id === Number(bankId))
  const [txns, error, reload] = useLoad(bankId ? `/bank/transactions?bank_account_id=${bankId}&unreconciled_only=true` : null, [bankId])
  const [history, , reloadHist] = useLoad(bankId ? `/bank/reconciliations?bank_account_id=${bankId}` : null, [bankId])
  const [stmt, setStmt] = useState({ date: '', balance: '' })
  const [ticked, setTicked] = useState({})
  const [err, setErr] = useState(null)
  const [msg, setMsg] = useState('')
  if (!can('BK_RECONCILE')) return <NoAccess />
  const rows = (txns || []).slice().reverse()
  const clearedSum = rows.filter((t) => ticked[t.id]).reduce((s, t) => s + Number(t.amount), 0)
  const cleared = Number(bank?.reconciled_balance || 0) + clearedSum
  const diff = stmt.balance === '' ? null : Math.round((Number(stmt.balance) - cleared) * 100) / 100
  const finish = async () => {
    setErr(null); setMsg('')
    try {
      await api('/bank/reconciliations', { method: 'POST', body: { bank_account_id: Number(bankId), statement_date: stmt.date, statement_balance: stmt.balance, transaction_ids: Object.keys(ticked).filter((k) => ticked[k]).map(Number) } })
      setMsg('Reconciliation saved.'); setTicked({}); setStmt({ date: '', balance: '' }); reload(); reloadBanks(); reloadHist()
    } catch (e) { setErr(e) }
  }
  return (
    <div className="page">
      <div className="titlebar"><h1>Bank Reconciliation</h1>
        <select style={{ width: 'auto' }} value={bankId || ''} onChange={(e) => { setAcctId(e.target.value); setTicked({}) }}>{(banks || []).map((b) => <option key={b.id} value={b.id}>{b.code} — {b.name}</option>)}</select></div>
      <p className="muted">Enter the bank statement's date and ending balance, then tick every transaction that appears on the statement. You can finish when the difference is zero.</p>
      <div className="card row">
        <label>Statement date<input type="date" value={stmt.date} onChange={(e) => setStmt({ ...stmt, date: e.target.value })} /></label>
        <label>Statement ending balance<input className="num" type="number" step="0.01" value={stmt.balance} onChange={(e) => setStmt({ ...stmt, balance: e.target.value })} /></label>
        <div className="recon-sum">
          <div>Last reconciled <span className="mono">{fmt(bank?.reconciled_balance)}</span></div>
          <div>+ Cleared now <span className="mono">{fmt(clearedSum)}</span></div>
          <div><strong>= Cleared balance <span className="mono">{fmt(cleared)}</span></strong></div>
          <div className={diff === 0 ? 'ok' : 'bad'}>Difference <span className="mono">{diff == null ? '–' : fmt(diff)}</span></div>
        </div>
        {can('BK_RECONCILE', 'edit') && <button className="primary" disabled={diff !== 0 || !stmt.date} onClick={finish}>Finish reconciliation</button>}
      </div>
      <ErrorBox error={error || err} /><Notice>{msg}</Notice>
      <table className="grid compact">
        <thead><tr><th><input type="checkbox" onChange={(e) => setTicked(Object.fromEntries(rows.filter((t) => !stmt.date || t.date <= stmt.date).map((t) => [t.id, e.target.checked])))} /></th><th>Date</th><th>Type</th><th>Reference</th><th>Payee / description</th><th className="right">Deposit</th><th className="right">Withdrawal</th></tr></thead>
        <tbody>{rows.map((t) => (
          <tr key={t.id} className={ticked[t.id] ? 'picked' : ''} onClick={() => setTicked({ ...ticked, [t.id]: !ticked[t.id] })} style={{ cursor: 'pointer' }}>
            <td><input type="checkbox" checked={!!ticked[t.id]} readOnly /></td><td>{t.date}</td><td>{t.kind}</td><td className="mono">{t.reference}</td><td>{t.payee} <span className="muted">{t.description}</span></td>
            <td className="right mono">{Number(t.amount) > 0 ? fmt(t.amount) : ''}</td><td className="right mono">{Number(t.amount) < 0 ? fmt(-t.amount) : ''}</td></tr>))}</tbody>
      </table>
      {history?.length > 0 && <><h2>Past reconciliations</h2>
        <table className="grid compact"><thead><tr><th>Statement date</th><th className="right">Statement balance</th><th>Completed</th></tr></thead>
          <tbody>{history.map((h) => <tr key={h.id}><td>{h.statement_date}</td><td className="right mono">{fmt(h.statement_balance)}</td><td>{fmtDate(h.completed_at)}</td></tr>)}</tbody></table></>}
    </div>
  )
}
