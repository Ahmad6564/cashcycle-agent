import { Link } from 'react-router-dom'
import { Fetcher } from '../components/Fetcher'
import { Money } from '../components/Money'
import { StateBadge } from '../components/Badge'
import { api, type InvoiceSummary, type ReportSummary } from '../lib/api'

export function Overview() {
  return (
    <div className="grid grid-cols-1 gap-6">
      <Fetcher<ReportSummary> load={() => api.get<ReportSummary>('/reports/summary?persist=false')}>
        {(r) => <Kpis report={r} />}
      </Fetcher>
      <Fetcher<InvoiceSummary[]>
        load={() => api.get<InvoiceSummary[]>('/invoices?limit=8')}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No invoices yet. Create one from <Link className="text-accent" to="/invoices/new">Invoices → New</Link>.</div>}
      >
        {(xs) => <RecentInvoices rows={xs} />}
      </Fetcher>
    </div>
  )
}

function Kpis({ report }: { report: ReportSummary }) {
  const k = report.kpis
  const tiles = [
    { label: 'DSO', value: k.dso ?? '—' },
    { label: 'Open invoices', value: k.invoices_open ?? '—' },
    { label: 'Overdue', value: <Money value={k.overdue_total as string | undefined} /> },
    { label: 'Outstanding', value: <Money value={k.outstanding_total as string | undefined} /> },
  ]
  return (
    <>
      <section className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {tiles.map((t) => (
          <div key={t.label} className="card">
            <div className="label">{t.label}</div>
            <div className="mt-2 text-2xl font-semibold">{t.value}</div>
          </div>
        ))}
      </section>
      {report.narrative && (
        <div className="card">
          <div className="label mb-2">Narrative</div>
          <p className="whitespace-pre-wrap text-sm text-text/90 leading-relaxed">{report.narrative}</p>
        </div>
      )}
    </>
  )
}

function RecentInvoices({ rows }: { rows: InvoiceSummary[] }) {
  return (
    <div className="card">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold">Recent invoices</h2>
        <Link to="/invoices" className="btn btn-ghost">View all →</Link>
      </div>
      <table className="table">
        <thead><tr><th>Number</th><th>Buyer</th><th>State</th><th className="text-right">Total</th><th>Due</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="hover:bg-panel/40">
              <td><Link className="text-accent" to={`/invoices/${r.id}`}>{r.number}</Link></td>
              <td>{r.buyer_name}</td>
              <td><StateBadge value={r.state} /></td>
              <td className="text-right font-mono"><Money value={r.total} currency={r.currency} /></td>
              <td className="text-muted">{r.due_date}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
