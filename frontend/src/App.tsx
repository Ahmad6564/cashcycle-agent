import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { Overview } from './pages/Overview'
import { Invoices } from './pages/Invoices'
import { InvoiceDetail } from './pages/InvoiceDetail'
import { CreateInvoice } from './pages/CreateInvoice'
import { Approvals } from './pages/Approvals'
import { Bank } from './pages/Bank'
import { Reports } from './pages/Reports'
import { Events } from './pages/Events'
import { Demo } from './pages/Demo'
import { TenantBar } from './components/TenantBar'

const nav = [
  { to: '/overview', label: 'Overview' },
  { to: '/invoices', label: 'Invoices' },
  { to: '/approvals', label: 'Approvals' },
  { to: '/bank', label: 'Bank & reconcile' },
  { to: '/reports', label: 'Reports' },
  { to: '/events', label: 'Activity' },
  { to: '/demo', label: 'Demo controls' },
]

export function App() {
  const loc = useLocation()
  const titleFor = (path: string) =>
    nav.find((n) => path.startsWith(n.to))?.label ?? 'CashCycle'
  return (
    <div className="flex min-h-screen">
      <aside className="w-60 shrink-0 border-r border-border bg-surface/80 backdrop-blur">
        <div className="px-5 pt-6 pb-3">
          <div className="text-xs uppercase tracking-widest text-muted">CashCycle</div>
          <div className="mt-1 text-lg font-semibold">UAE SME receivables</div>
        </div>
        <nav className="px-2 py-3 flex flex-col gap-1">
          {nav.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                `px-3 py-2 rounded-lg text-sm ${
                  isActive ? 'bg-panel text-text' : 'text-muted hover:bg-panel/60 hover:text-text'
                }`
              }
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-4 py-3 text-[11px] text-muted">
          PINT AE · Demo build
        </div>
      </aside>
      <main className="flex-1 min-w-0">
        <header className="sticky top-0 z-10 bg-bg/85 backdrop-blur border-b border-border px-6 py-3 flex items-center justify-between">
          <h1 className="text-lg font-semibold">{titleFor(loc.pathname)}</h1>
          <TenantBar />
        </header>
        <div className="p-6 max-w-7xl mx-auto">
          <Routes>
            <Route path="/" element={<Navigate to="/overview" replace />} />
            <Route path="/overview" element={<Overview />} />
            <Route path="/invoices" element={<Invoices />} />
            <Route path="/invoices/new" element={<CreateInvoice />} />
            <Route path="/invoices/:id" element={<InvoiceDetail />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="/bank" element={<Bank />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/events" element={<Events />} />
            <Route path="/demo" element={<Demo />} />
            <Route path="*" element={<div className="card">Page not found</div>} />
          </Routes>
        </div>
      </main>
    </div>
  )
}
