import { useParams } from 'react-router-dom'
import { useState } from 'react'
import { Fetcher } from '../components/Fetcher'
import { StateBadge } from '../components/Badge'
import { Money } from '../components/Money'
import { api, type InvoiceDetail as Invoice, type MessageOut } from '../lib/api'

export function InvoiceDetail() {
  const { id } = useParams<{ id: string }>()
  if (!id) return <div className="card text-bad">Missing invoice id.</div>
  return (
    <Fetcher<Invoice> deps={[id]} load={() => api.get<Invoice>(`/invoices/${id}`)}>
      {(inv, refresh) => <Detail inv={inv} refresh={refresh} />}
    </Fetcher>
  )
}

function Detail({ inv, refresh }: { inv: Invoice; refresh: () => void }) {
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const act = async (path: string, body?: unknown) => {
    try { setBusy(path); setErr(null); await api.post(path, body); refresh() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }
  const vr = inv.validation_result as (null | { passed?: boolean; issues?: Array<{ code: string; plain_english?: string; suggested_fix?: string; fixable_by?: string }>; mismatches?: Array<{ type: string; line_ref?: string; detail?: string }>; rule_findings?: Array<{ rule_id: string; severity: string; message: string }>; dispute_review?: boolean })

  return (
    <div className="grid gap-5">
      <section className="card">
        <div className="flex flex-wrap items-start gap-4 justify-between">
          <div>
            <div className="label">Invoice</div>
            <h2 className="mt-1 text-xl font-semibold">{inv.number}</h2>
            <div className="text-muted mt-1">To: {inv.buyer_name}</div>
          </div>
          <div className="flex flex-wrap gap-2">
            <StateBadge value={inv.state} />
            <span className="badge">ASP: {inv.asp_status}</span>
            {inv.pint_ae_version && <span className="badge">PINT {inv.pint_ae_version}</span>}
            {inv.escalation_level > 0 && <span className="badge">L{inv.escalation_level}</span>}
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-4">
          <Tile label="Subtotal"><Money value={inv.subtotal} currency={inv.currency} /></Tile>
          <Tile label="VAT"><Money value={inv.vat_amount} currency={inv.currency} /></Tile>
          <Tile label="Total"><Money value={inv.total} currency={inv.currency} /></Tile>
          <Tile label="Due">{inv.due_date}</Tile>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <button className="btn" disabled={busy !== null} onClick={() => act(`/invoices/${inv.id}/validate`)}>
            {busy === `/invoices/${inv.id}/validate` ? 'Validating…' : 'Re-run validation'}
          </button>
          <RecordInbound invoiceId={inv.id} onDone={refresh} />
        </div>
        {err && <div className="mt-3 text-bad text-sm">{err}</div>}
      </section>

      <section className="card">
        <h3 className="text-sm font-semibold mb-3">Lines</h3>
        {inv.lines.length === 0 ? <div className="text-muted text-sm">No lines on this invoice.</div> : (
          <table className="table">
            <thead><tr><th>#</th><th>Description</th><th className="text-right">Qty</th><th className="text-right">Unit</th><th className="text-right">Line total</th></tr></thead>
            <tbody>
              {inv.lines.map((l, i) => (
                <tr key={i}>
                  <td className="text-muted">{i + 1}</td>
                  <td>{String(l.description ?? '')}</td>
                  <td className="text-right font-mono">{String(l.qty ?? '')}</td>
                  <td className="text-right font-mono">{String(l.unit_price ?? '')}</td>
                  <td className="text-right font-mono">{String(l.line_total ?? '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card">
        <h3 className="text-sm font-semibold mb-3">Validation</h3>
        {!vr ? (
          <div className="text-muted text-sm">Validation has not run yet.</div>
        ) : (
          <>
            <div className="flex items-center gap-3">
              <StateBadge value={vr.passed ? 'VALIDATED' : 'VALIDATION_FAILED'} />
              {vr.dispute_review && <span className="badge">dispute review</span>}
            </div>
            <Findings
              title="Rule findings (PINT AE)"
              items={(vr.rule_findings ?? []).map((f) => ({ key: f.rule_id, head: `${f.rule_id} · ${f.severity}`, body: f.message }))}
            />
            <Findings
              title="Document mismatches"
              items={(vr.mismatches ?? []).map((m, i) => ({ key: String(i), head: `${m.type}${m.line_ref ? ' · ' + m.line_ref : ''}`, body: m.detail ?? '' }))}
            />
            <Findings
              title="Issues"
              items={(vr.issues ?? []).map((iss, i) => ({
                key: iss.code ?? String(i),
                head: `${iss.code ?? 'issue'}${iss.fixable_by ? ' · fixable by ' + iss.fixable_by : ''}`,
                body: [iss.plain_english, iss.suggested_fix].filter(Boolean).join(' — '),
              }))}
            />
          </>
        )}
      </section>

      <Fetcher<MessageOut[]>
        deps={[inv.id]}
        load={() => api.get<MessageOut[]>(`/messages?invoice_id=${inv.id}&limit=50`)}
        isEmpty={(xs) => xs.length === 0}
        empty={<div className="card text-muted">No messages yet.</div>}
      >
        {(msgs) => (
          <section className="card">
            <h3 className="text-sm font-semibold mb-3">Thread</h3>
            <ul className="flex flex-col gap-3">
              {msgs.map((m) => (
                <li key={m.id} className="rounded-lg border border-border/60 p-3">
                  <div className="flex items-center gap-2 text-xs text-muted">
                    <span className="badge">{m.direction}</span>
                    <span className="badge">{m.channel}</span>
                    {m.intent && m.intent !== 'unknown' && <span className="badge">{m.intent}</span>}
                    <span className="ml-auto">{m.sent_at ?? ''}</span>
                  </div>
                  {m.subject && <div className="mt-2 font-medium">{m.subject}</div>}
                  <div className="mt-1 whitespace-pre-wrap text-sm text-text/90">{m.body_masked ?? ''}</div>
                </li>
              ))}
            </ul>
          </section>
        )}
      </Fetcher>
    </div>
  )
}

function Tile({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><div className="label">{label}</div><div className="mt-1 font-mono">{children}</div></div>
}

function Findings({ title, items }: { title: string; items: Array<{ key: string; head: string; body: string }> }) {
  if (items.length === 0) return null
  return (
    <div className="mt-4">
      <div className="label">{title}</div>
      <ul className="mt-2 flex flex-col gap-2">
        {items.map((f) => (
          <li key={f.key} className="rounded-md border border-border/50 bg-panel/40 px-3 py-2">
            <div className="text-xs font-semibold">{f.head}</div>
            {f.body && <div className="text-xs text-muted mt-0.5">{f.body}</div>}
          </li>
        ))}
      </ul>
    </div>
  )
}

function RecordInbound({ invoiceId, onDone }: { invoiceId: string; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [intent, setIntent] = useState('promise')
  const [body, setBody] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (!open) return <button className="btn" onClick={() => setOpen(true)}>Record inbound message</button>
  return (
    <div className="w-full mt-2 rounded-lg border border-border bg-panel/40 p-3 flex flex-col gap-2">
      <div className="flex gap-2 text-xs items-center">
        <span className="label">Intent</span>
        {['promise', 'dispute', 'ack', 'query', 'paid_claim'].map((i) => (
          <button key={i} className={`btn text-xs ${intent === i ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setIntent(i)}>{i}</button>
        ))}
      </div>
      <textarea className="input min-h-[80px] font-mono text-xs" placeholder="Body (emails, replies — will be PII-masked before storage)" value={body} onChange={(e) => setBody(e.target.value)} />
      {err && <div className="text-bad text-xs">{err}</div>}
      <div className="flex gap-2">
        <button
          className="btn btn-primary"
          disabled={busy || !body.trim()}
          onClick={async () => {
            try {
              setBusy(true); setErr(null)
              await api.post('/messages/inbound', { invoice_id: invoiceId, channel: 'email', intent, body })
              setOpen(false); setBody(''); onDone()
            } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
            finally { setBusy(false) }
          }}
        >{busy ? 'Sending…' : 'Record'}</button>
        <button className="btn" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  )
}
