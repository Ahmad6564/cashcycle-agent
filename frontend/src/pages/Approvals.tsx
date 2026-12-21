import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Fetcher } from '../components/Fetcher'
import { StateBadge } from '../components/Badge'
import { api, type Action } from '../lib/api'

const STATUSES = ['proposed', 'approved', 'executed', 'rejected', 'failed']

export function Approvals() {
  const [status, setStatus] = useState<string>('proposed')
  return (
    <div className="grid gap-4">
      <div className="flex gap-1 flex-wrap">
        {STATUSES.map((s) => (
          <button key={s} className={`btn text-xs ${status === s ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setStatus(s)}>{s}</button>
        ))}
      </div>
      <Fetcher<Action[]>
        deps={[status]}
        load={() => api.get<Action[]>(`/actions?status=${status}&limit=100`)}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No “{status}” actions.</div>}
      >
        {(rows, refresh) => (
          <div className="grid gap-3">
            {rows.map((a) => <ActionCard key={a.id} action={a} onChanged={refresh} />)}
          </div>
        )}
      </Fetcher>
    </div>
  )
}

function ActionCard({ action, onChanged }: { action: Action; onChanged: () => void }) {
  const [busy, setBusy] = useState<null | 'approve' | 'reject'>(null)
  const [err, setErr] = useState<string | null>(null)
  const payload = action.payload as Record<string, unknown>

  const call = async (which: 'approve' | 'reject') => {
    try {
      setBusy(which); setErr(null)
      await api.post(`/actions/${action.id}/${which}`, which === 'reject' ? { reason: 'rejected' } : undefined)
      onChanged()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  return (
    <div className="card">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="badge">{action.type}</span>
            <StateBadge value={action.status} />
            <span className="badge">risk: {action.risk_level}</span>
          </div>
          <div className="text-sm text-text/90">{action.rationale ?? '—'}</div>
          {action.invoice_id && (
            <Link className="text-accent text-xs mt-1 inline-block" to={`/invoices/${action.invoice_id}`}>
              Open invoice →
            </Link>
          )}
        </div>
        {action.status === 'proposed' && (
          <div className="flex gap-2 shrink-0">
            <button className="btn btn-primary" disabled={busy !== null} onClick={() => call('approve')}>
              {busy === 'approve' ? '…' : 'Approve'}
            </button>
            <button className="btn" disabled={busy !== null} onClick={() => call('reject')}>
              {busy === 'reject' ? '…' : 'Reject'}
            </button>
          </div>
        )}
      </div>
      {payload && (
        <details className="mt-3">
          <summary className="label cursor-pointer">Payload</summary>
          <pre className="mt-2 text-xs font-mono whitespace-pre-wrap text-muted">{JSON.stringify(payload, null, 2)}</pre>
        </details>
      )}
      {action.error && <div className="mt-2 text-xs text-bad">{action.error}</div>}
      {err && <div className="mt-2 text-xs text-bad">{err}</div>}
    </div>
  )
}
