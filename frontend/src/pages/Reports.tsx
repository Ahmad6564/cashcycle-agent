import { Fetcher } from '../components/Fetcher'
import { Money } from '../components/Money'
import { api, type ReportSummary } from '../lib/api'

export function Reports() {
  return (
    <Fetcher<ReportSummary> load={() => api.get<ReportSummary>('/reports/summary')}>
      {(r) => (
        <div className="grid gap-5">
          <section className="card">
            <h2 className="text-sm font-semibold">Snapshot — {r.as_of}</h2>
            {r.narrative && <p className="mt-3 text-sm text-text/90 whitespace-pre-wrap">{r.narrative}</p>}
          </section>

          <section className="card">
            <h3 className="text-sm font-semibold mb-3">Aging</h3>
            <table className="table">
              <thead><tr><th>Bucket</th><th className="text-right">Count</th><th className="text-right">Amount</th></tr></thead>
              <tbody>
                {r.aging.map((a) => (
                  <tr key={a.bucket}>
                    <td>{a.bucket}</td>
                    <td className="text-right font-mono">{a.count}</td>
                    <td className="text-right font-mono"><Money value={a.amount} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="card">
            <h3 className="text-sm font-semibold mb-3">13-week cash-flow forecast</h3>
            <table className="table">
              <thead><tr><th>Week</th><th className="text-right">Expected</th><th className="text-right">Low</th><th className="text-right">High</th></tr></thead>
              <tbody>
                {r.forecast_13w.map((w) => (
                  <tr key={w.week}>
                    <td className="text-muted">{w.week}</td>
                    <td className="text-right font-mono"><Money value={w.expected} /></td>
                    <td className="text-right font-mono text-muted"><Money value={w.low} /></td>
                    <td className="text-right font-mono text-muted"><Money value={w.high} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="card">
            <h3 className="text-sm font-semibold mb-3">Buyers</h3>
            <table className="table">
              <thead><tr><th>Buyer</th><th className="text-right">Reliability</th><th className="text-right">Open</th><th className="text-right">Overdue</th><th className="text-right">Avg days late</th></tr></thead>
              <tbody>
                {r.buyers.map((b) => (
                  <tr key={b.buyer_id}>
                    <td>{b.name}</td>
                    <td className="text-right font-mono">{b.reliability_score ?? '—'}</td>
                    <td className="text-right font-mono"><Money value={b.open_amount} /></td>
                    <td className="text-right font-mono"><Money value={b.overdue_amount} /></td>
                    <td className="text-right font-mono">{b.average_days_late ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </Fetcher>
  )
}
