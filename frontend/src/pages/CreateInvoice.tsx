import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type InvoiceDetail } from '../lib/api'

interface LineForm { description: string; qty: string; unit_price: string; vat_rate: string; tax_category: string; line_total: string }

const BLANK_LINE: LineForm = { description: '', qty: '1', unit_price: '0', vat_rate: '5', tax_category: 'S', line_total: '0' }

export function CreateInvoice() {
  const nav = useNavigate()
  const [buyerId, setBuyerId] = useState('')
  const [number, setNumber] = useState('')
  const [issueDate, setIssueDate] = useState(new Date().toISOString().slice(0, 10))
  const [dueDate, setDueDate] = useState(new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10))
  const [currency, setCurrency] = useState('AED')
  const [poNumber, setPoNumber] = useState('')
  const [dnNumber, setDnNumber] = useState('')
  const [lines, setLines] = useState<LineForm[]>([{ ...BLANK_LINE }])
  const [validateNow, setValidateNow] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const subtotal = lines.reduce((s, l) => s + (Number(l.line_total) || 0), 0)
  const vat = lines.reduce((s, l) => s + (Number(l.line_total) || 0) * (Number(l.vat_rate) || 0) / 100, 0)
  const total = subtotal + vat

  const onSubmit = async () => {
    try {
      setBusy(true); setErr(null)
      const detail = await api.post<InvoiceDetail>('/invoices', {
        buyer_id: buyerId.trim(),
        number: number.trim(),
        issue_date: issueDate,
        due_date: dueDate,
        currency,
        subtotal: subtotal.toFixed(2),
        vat_amount: vat.toFixed(2),
        total: total.toFixed(2),
        po_number: poNumber.trim() || null,
        dn_number: dnNumber.trim() || null,
        lines: lines.map((l) => ({ ...l, qty: l.qty, unit_price: l.unit_price, vat_rate: l.vat_rate, line_total: l.line_total })),
        supporting_docs: [],
        validate_now: validateNow,
      })
      nav(`/invoices/${detail.id}`)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  return (
    <div className="grid gap-4 max-w-3xl">
      <div className="card">
        <h2 className="text-sm font-semibold mb-3">Create invoice</h2>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Buyer ID (UUID)"><input className="input font-mono text-xs" value={buyerId} onChange={(e) => setBuyerId(e.target.value)} placeholder="Copy from /api/buyers once that exists; for now from seed" /></Field>
          <Field label="Invoice number"><input className="input" value={number} onChange={(e) => setNumber(e.target.value)} placeholder="INV-2026-0001" /></Field>
          <Field label="Issue date"><input type="date" className="input" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} /></Field>
          <Field label="Due date"><input type="date" className="input" value={dueDate} onChange={(e) => setDueDate(e.target.value)} /></Field>
          <Field label="Currency"><input className="input" value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} /></Field>
          <Field label="PO number"><input className="input" value={poNumber} onChange={(e) => setPoNumber(e.target.value)} /></Field>
          <Field label="DN number"><input className="input" value={dnNumber} onChange={(e) => setDnNumber(e.target.value)} /></Field>
          <Field label="Validate now">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-accent" checked={validateNow} onChange={(e) => setValidateNow(e.target.checked)} />
              Run the validator + ASP cascade immediately
            </label>
          </Field>
        </div>
      </div>

      <div className="card">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-sm font-semibold">Lines</h3>
          <button className="btn" onClick={() => setLines((ls) => [...ls, { ...BLANK_LINE }])}>+ Line</button>
        </div>
        <table className="table">
          <thead><tr><th>Description</th><th>Qty</th><th>Unit price</th><th>VAT %</th><th>Tax cat.</th><th>Line total</th><th></th></tr></thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                {(['description', 'qty', 'unit_price', 'vat_rate', 'tax_category', 'line_total'] as const).map((f) => (
                  <td key={f}><input className="input" value={l[f]} onChange={(e) => setLines((ls) => ls.map((x, j) => j === i ? { ...x, [f]: e.target.value } : x))} /></td>
                ))}
                <td><button className="btn btn-ghost" onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}>×</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-3 flex gap-6 text-sm">
          <div><span className="label">Subtotal</span> <div className="font-mono mt-1">{subtotal.toFixed(2)}</div></div>
          <div><span className="label">VAT</span> <div className="font-mono mt-1">{vat.toFixed(2)}</div></div>
          <div><span className="label">Total</span> <div className="font-mono mt-1">{total.toFixed(2)} {currency}</div></div>
        </div>
      </div>

      {err && <div className="card border-bad/60 text-bad text-sm">{err}</div>}
      <div className="flex gap-2">
        <button className="btn btn-primary" onClick={onSubmit} disabled={busy}>{busy ? 'Creating…' : 'Create invoice'}</button>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><div className="label mb-1">{label}</div>{children}</div>
}
