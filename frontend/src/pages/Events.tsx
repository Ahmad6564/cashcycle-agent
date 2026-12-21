import { useState } from 'react'
import { Fetcher } from '../components/Fetcher'
import { api, type EventOut } from '../lib/api'

export function Events() {
  const [type, setType] = useState('')
  return (
    <div className="grid gap-4">
      <div className="flex items-center gap-3 flex-wrap">
        <input className="input !w-[280px]" placeholder="Filter by event type (e.g. invoice.validate_requested)" value={type} onChange={(e) => setType(e.target.value)} />
        {type && <button className="btn btn-ghost text-xs" onClick={() => setType('')}>Clear</button>}
      </div>
      <Fetcher<EventOut[]>
        deps={[type]}
        load={() => api.get<EventOut[]>(`/events?limit=200${type ? `&type=${encodeURIComponent(type)}` : ''}`)}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No events in the window.</div>}
      >
        {(rows) => (
          <div className="card !p-0 overflow-hidden">
            <table className="table">
              <thead><tr><th>Time (UTC)</th><th>Type</th><th>Payload</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((e) => (
                  <tr key={e.id} className="hover:bg-panel/40">
                    <td className="text-muted font-mono text-xs">{e.occurred_at}</td>
                    <td className="font-mono text-xs">{e.type}</td>
                    <td className="font-mono text-xs truncate max-w-[520px]" title={JSON.stringify(e.payload)}>
                      {JSON.stringify(e.payload)}
                    </td>
                    <td className="text-muted text-xs">{e.status}</td>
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
