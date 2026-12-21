import { useState } from 'react'
import { api, type ClockState } from '../lib/api'

export function Demo() {
  const [days, setDays] = useState(14)
  const [state, setState] = useState<ClockState | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const call = async (which: string, body?: unknown) => {
    try {
      setBusy(which); setErr(null)
      const r = await api.post<ClockState>(`/demo/${which}`, body)
      setState(r)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  return (
    <div className="grid gap-4 max-w-2xl">
      <div className="card">
        <h2 className="text-sm font-semibold mb-2">Virtual clock</h2>
        <p className="text-sm text-muted mb-3">
          The demo clock runs per-tenant. Advance it to make chase cadences and escalations fire for the review.
        </p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="col-span-2">
            <div className="label mb-1">Days to advance</div>
            <input type="number" min={0} max={400} className="input" value={days} onChange={(e) => setDays(Number(e.target.value))} />
          </div>
          <button className="btn btn-primary self-end" disabled={busy !== null} onClick={() => call('advance-clock', { days })}>
            {busy === 'advance-clock' ? '…' : 'Advance clock'}
          </button>
          <button className="btn self-end" disabled={busy !== null} onClick={() => call('reset-clock')}>Reset</button>
        </div>
        <div className="mt-4 flex gap-2">
          <button className="btn" disabled={busy !== null} onClick={() => call('chase-sweep')}>Run chase sweep</button>
          <button className="btn" disabled={busy !== null} onClick={() => call('escalation-sweep')}>Run escalation sweep</button>
        </div>
      </div>

      {state && (
        <div className="card">
          <div className="label">Clock state</div>
          <dl className="grid grid-cols-2 gap-2 mt-2 text-sm">
            <dt className="text-muted">Today</dt><dd className="font-mono">{state.today}</dd>
            <dt className="text-muted">Offset</dt><dd className="font-mono">{state.offset_days} day(s)</dd>
            <dt className="text-muted">Chases fired</dt><dd className="font-mono">{state.chases_fired}</dd>
            <dt className="text-muted">Escalations fired</dt><dd className="font-mono">{state.escalations_fired ?? 0}</dd>
          </dl>
        </div>
      )}
      {err && <div className="card border-bad/60 text-bad text-sm">{err}</div>}
    </div>
  )
}
