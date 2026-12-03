import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from './auth'

export const MENU = [
  { module: 'General Ledger', items: [
    { to: '/gl/batches', label: 'Journal Entry Batches', screen: 'GL_BATCHES' },
    { to: '/gl/accounts', label: 'Chart of Accounts', screen: 'GL_ACCOUNTS' },
    { to: '/gl/periods', label: 'Fiscal Periods', screen: 'GL_PERIODS' },
    { to: '/gl/transactions', label: 'Account Transactions', screen: 'GL_TRANSACTIONS' },
    { to: '/gl/trial-balance', label: 'Trial Balance', screen: 'GL_TRIAL_BALANCE' },
  ] },
  { module: 'Accounts Payable', items: [
    { to: '/ap/parties', label: 'Vendors', screen: 'AP_VENDORS' },
    { to: '/ap/documents', label: 'Invoices & Credit Notes', screen: 'AP_INVOICES' },
    { to: '/ap/payments', label: 'Payments', screen: 'AP_PAYMENTS' },
    { to: '/ap/aging', label: 'AP Aging', screen: 'AP_REPORTS' },
  ] },
  { module: 'Accounts Receivable', items: [
    { to: '/ar/parties', label: 'Customers', screen: 'AR_CUSTOMERS' },
    { to: '/ar/documents', label: 'Invoices & Credit Notes', screen: 'AR_INVOICES' },
    { to: '/ar/payments', label: 'Receipts', screen: 'AR_RECEIPTS' },
    { to: '/ar/aging', label: 'AR Aging', screen: 'AR_REPORTS' },
  ] },
  { module: 'Job Cost', items: [
    { to: '/jc/jobs', label: 'Jobs & Budgets', screen: 'JC_JOBS' },
    { to: '/jc/costs', label: 'Job Cost Entries', screen: 'JC_COSTS' },
    { to: '/jc/report', label: 'Job Profitability & WIP', screen: 'JC_REPORTS' },
  ] },
  { module: 'Bank', items: [
    { to: '/bank/accounts', label: 'Bank Accounts', screen: 'BK_ACCOUNTS' },
    { to: '/bank/register', label: 'Bank Register', screen: 'BK_TRANSACTIONS' },
    { to: '/bank/reconcile', label: 'Reconciliation', screen: 'BK_RECONCILE' },
  ] },
  { module: 'Administration', items: [
    { to: '/admin/users', label: 'Users', screen: 'ADMIN_USERS' },
    { to: '/admin/groups', label: 'Groups & Rights', screen: 'ADMIN_GROUPS' },
    { to: '/admin/audit', label: 'Audit Log', screen: 'ADMIN_AUDIT' },
  ] },
]

export function Layout() {
  const { user, logout, can } = useAuth()
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Ledger<span>Gator Supply Co.</span></div>
        <nav>
          <NavLink to="/" end className="navlink">Home</NavLink>
          {MENU.map((m) => {
            const items = m.items.filter((i) => !i.screen || can(i.screen))
            if (!items.length) return null
            return (
              <div key={m.module}>
                <div className="navhead">{m.module}</div>
                {items.map((i) => i.to
                  ? <NavLink key={i.to} to={i.to} className="navlink">{i.label}</NavLink>
                  : <span key={i.label} className="navlink disabled">{i.label}</span>)}
              </div>
            )
          })}
        </nav>
        <div className="me">
          <NavLink to="/profile" className="navlink">{user.full_name}</NavLink>
          <small>{user.groups.join(', ')}</small>
          <button className="link" onClick={logout}>Sign out</button>
        </div>
      </aside>
      <main className="content"><Outlet /></main>
    </div>
  )
}

export function ErrorBox({ error }) {
  if (!error) return null
  return (
    <div className="alert error">
      <strong>{error.message}</strong>
      {error.errors?.length > 0 && <ul>{error.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
    </div>
  )
}

export function Notice({ children }) {
  return children ? <div className="alert ok">{children}</div> : null
}

export function Modal({ title, onClose, children }) {
  return (
    <div className="backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="modal-head"><h2>{title}</h2><button className="link" onClick={onClose}>Close</button></div>
        {children}
      </div>
    </div>
  )
}

export function Badge({ status }) {
  return <span className={`badge ${status?.toLowerCase()}`}>{status}</span>
}

export function NoAccess() {
  return <div className="page"><h1>No access</h1><p>You don't have rights to this screen. Ask an administrator to add you to a group that grants it.</p></div>
}
