import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { Layout } from './ui'
import { DevMailbox, ForgotPassword, Home, Login, Profile, ResetPassword } from './pages/authPages'
import { Accounts, BatchDetail, Batches, Periods, Transactions, TrialBalance } from './pages/glPages'
import { Audit, Groups, Users } from './pages/adminPages'
import { Activity, Aging, DocumentPage, Documents, Parties, PaymentPage, Payments } from './pages/subledgerPages'
import { BankAccounts, BankRegister, JobCosts, JobReport, Jobs, Reconcile } from './pages/jcBankPages'
import './styles.css'

function RequireLogin() {
  const { user, ready } = useAuth()
  const loc = useLocation()
  if (!ready) return <div className="page">Loading…</div>
  if (!user) return <Navigate to="/login" replace state={{ from: loc }} />
  return <Layout />
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/dev-mailbox" element={<DevMailbox />} />
          <Route element={<RequireLogin />}>
            <Route path="/" element={<Home />} />
            <Route path="/profile" element={<Profile />} />
            <Route path="/gl/accounts" element={<Accounts />} />
            <Route path="/gl/periods" element={<Periods />} />
            <Route path="/gl/batches" element={<Batches />} />
            <Route path="/gl/batches/:id" element={<BatchDetail />} />
            <Route path="/gl/trial-balance" element={<TrialBalance />} />
            <Route path="/gl/transactions" element={<Transactions />} />
            <Route path="/ap/parties" element={<Parties ledger="ap" key="app" />} />
            <Route path="/ap/documents" element={<Documents ledger="ap" key="apd" />} />
            <Route path="/ap/documents/:id" element={<DocumentPage ledger="ap" key="apdd" />} />
            <Route path="/ap/payments" element={<Payments ledger="ap" key="apy" />} />
            <Route path="/ap/payments/:id" element={<PaymentPage ledger="ap" key="apyy" />} />
            <Route path="/ap/aging" element={<Aging ledger="ap" key="apa" />} />
            <Route path="/ap/activity/:id" element={<Activity ledger="ap" key="apv" />} />
            <Route path="/ar/parties" element={<Parties ledger="ar" key="arp" />} />
            <Route path="/ar/documents" element={<Documents ledger="ar" key="ard" />} />
            <Route path="/ar/documents/:id" element={<DocumentPage ledger="ar" key="ardd" />} />
            <Route path="/ar/payments" element={<Payments ledger="ar" key="ary" />} />
            <Route path="/ar/payments/:id" element={<PaymentPage ledger="ar" key="aryy" />} />
            <Route path="/ar/aging" element={<Aging ledger="ar" key="ara" />} />
            <Route path="/ar/activity/:id" element={<Activity ledger="ar" key="arv" />} />
            <Route path="/jc/jobs" element={<Jobs />} />
            <Route path="/jc/costs" element={<JobCosts />} />
            <Route path="/jc/report" element={<JobReport />} />
            <Route path="/bank/accounts" element={<BankAccounts />} />
            <Route path="/bank/register" element={<BankRegister />} />
            <Route path="/bank/reconcile" element={<Reconcile />} />
            <Route path="/admin/users" element={<Users />} />
            <Route path="/admin/groups" element={<Groups />} />
            <Route path="/admin/audit" element={<Audit />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </React.StrictMode>,
)
