import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Fetcher } from '../components/Fetcher'
import { Money } from '../components/Money'
import { StateBadge } from '../components/Badge'
import { api, type InvoiceSummary } from '../lib/api'

const STATES = [
  'ALL', 'DRAFT', 'VALIDATED', 'VALIDATION_FAILED', 'SENT', 'ACKNOWLEDGED',
  'CHASING', 'PROMISED', 'DISPUTED', 'PARTIALLY_PAID', 'PAID', 'ESCALATED',
]

export function Invoices() {
  const [filter, setFilter] = useState('ALL')
  const q = filter === 'ALL' ? '' : `&state=${filter}`
  return (
    <div className="grid gap-4">
      <div className="flex items-center gap-3">
        <div className="flex gap-1 flex-wrap">
          {STATES.map((s) => (
            <button
              key={s}
              className={`btn text-xs ${filter === s ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setFilter(s)}
            >
              {s.replaceAll('_', ' ').toLowerCase()}
            </button>
          ))}
        </div>
        <div className="ml-auto">
          <Link to="/invoices/new" className="btn btn-primary">+ New invoice</Link>
        </div>
      </div>
      <Fetcher<InvoiceSummary[]>
        deps={[filter]}
        load={() => api.get<InvoiceSummary[]>(`/invoices?limit=100${q}`)}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No invoices match “{filter.toLowerCase()}”.</div>}
      >
        {(rows) => (
          <div className="card !p-0 overflow-hidden">
            <table className="table">
              <thead><tr><th>Number</th><th>Buyer</th><th>State</th><th className="text-right">Total</th><th>Due</th><th>ASP</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="hover:bg-panel/40">
                    <td><Link className="text-accent" to={`/invoices/${r.id}`}>{r.number}</Link></td>
                    <td>{r.buyer_name}</td>
                    <td><StateBadge value={r.state} /></td>
                    <td className="text-right font-mono"><Money value={r.total} currency={r.currency} /></td>
                    <td className="text-muted">{r.due_date}</td>
                    <td className="text-muted text-xs">{r.asp_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Fetcher>
    </div>
  )
}
