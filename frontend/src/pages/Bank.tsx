import { useState } from 'react'
import { Fetcher } from '../components/Fetcher'
import { StateBadge } from '../components/Badge'
import { Money } from '../components/Money'
import { api, type BankLine } from '../lib/api'

export function Bank() {
  const [csv, setCsv] = useState('txn_date,amount,reference,counterparty\n2026-12-01,5250.00,Payment INV-2026-1035,Marina Towers FM\n')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [nonce, setNonce] = useState(0)

  const upload = async () => {
    try {
      setBusy(true); setMsg(null); setErr(null)
      const r = await api.post<{ lines_ingested: number; matched: number; review: number; unmatched: number }>(
        '/bank/statements', { filename: 'upload.csv', source_type: 'csv', csv_text: csv }
      )
      setMsg(`Ingested ${r.lines_ingested} lines · matched ${r.matched} · review ${r.review} · unmatched ${r.unmatched}`)
      setNonce((n) => n + 1)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }
  const reconcile = async () => {
    try {
      setBusy(true); setMsg(null); setErr(null)
      const r = await api.post<{ matched: number; review: number; unmatched: number }>('/bank/reconcile')
      setMsg(`Reconcile · matched ${r.matched} · review ${r.review} · unmatched ${r.unmatched}`)
      setNonce((n) => n + 1)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  return (
    <div className="grid gap-4">
      <div className="card">
        <h2 className="text-sm font-semibold mb-2">Upload bank statement (CSV)</h2>
        <textarea className="input font-mono text-xs min-h-[140px]" value={csv} onChange={(e) => setCsv(e.target.value)} />
        <div className="mt-3 flex gap-2">
          <button className="btn btn-primary" disabled={busy || !csv.trim()} onClick={upload}>{busy ? 'Working…' : 'Ingest + reconcile'}</button>
          <button className="btn" disabled={busy} onClick={reconcile}>Reconcile unmatched</button>
        </div>
        {msg && <div className="mt-3 text-ok text-sm">{msg}</div>}
        {err && <div className="mt-3 text-bad text-sm">{err}</div>}
      </div>

      <Fetcher<BankLine[]>
        deps={[nonce]}
        load={() => api.get<BankLine[]>('/bank/lines?limit=200')}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No bank lines yet — upload a statement above.</div>}
      >
        {(rows) => (
          <div className="card !p-0 overflow-hidden">
            <table className="table">
              <thead><tr><th>Date</th><th>Reference</th><th>Counterparty</th><th className="text-right">Amount</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="text-muted">{r.txn_date}</td>
                    <td>{r.reference ?? '—'}</td>
                    <td>{r.counterparty ?? '—'}</td>
                    <td className="text-right font-mono"><Money value={r.amount} currency={r.currency} /></td>
                    <td><StateBadge value={r.match_status} /></td>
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
