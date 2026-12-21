// Thin typed wrapper over fetch. Every request carries X-Tenant-ID when set.

const TENANT_KEY = 'cashcycle.tenantId'

export function getTenantId(): string | null {
  try { return localStorage.getItem(TENANT_KEY) } catch { return null }
}
export function setTenantId(id: string | null) {
  try {
    if (id) localStorage.setItem(TENANT_KEY, id)
    else localStorage.removeItem(TENANT_KEY)
  } catch { /* storage denied */ }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init?.headers as Record<string, string> | undefined),
  }
  const tenant = getTenantId()
  if (tenant) headers['X-Tenant-ID'] = tenant
  const resp = await fetch(`/api${path}`, { ...init, headers })
  const text = await resp.text()
  const data = text ? JSON.parse(text) : null
  if (!resp.ok) {
    const detail = data?.detail ?? resp.statusText
    throw new ApiError(resp.status, typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return data as T
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, body?: unknown) =>
    request<T>(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined }),
}

// ---- types -----------------------------------------------------------------

export interface InvoiceSummary {
  id: string
  number: string
  buyer_name: string
  state: string
  asp_status: string
  total: string
  currency: string
  due_date: string
}

export interface InvoiceDetail extends InvoiceSummary {
  subtotal: string
  vat_amount: string
  escalation_level: number
  pint_ae_version: string | null
  validation_result: Record<string, unknown> | null
  asp_response: Record<string, unknown> | null
  lines: Array<Record<string, unknown>>
}

export interface Action {
  id: string
  type: string
  status: string
  risk_level: string
  requires_approval: boolean
  invoice_id: string | null
  buyer_id: string | null
  rationale: string | null
  payload: Record<string, unknown>
  error: string | null
}

export interface BankLine {
  id: string
  txn_date: string
  amount: string
  reference: string | null
  counterparty: string | null
  currency: string
  match_status: string
}

export interface MessageOut {
  id: string
  invoice_id: string | null
  buyer_id: string | null
  direction: string
  channel: string
  subject: string | null
  body_masked: string | null
  intent: string
  sent_at: string | null
  thread_id: string | null
}

export interface EventOut {
  id: string
  type: string
  payload: Record<string, unknown>
  status: string
  occurred_at: string
  idempotency_key: string | null
}

export interface Kpis {
  dso?: number
  invoices_total?: number
  invoices_open?: number
  overdue_total?: string
  outstanding_total?: string
  [k: string]: unknown
}

export interface AgingBucket { bucket: string; count: number; amount: string }

export interface ForecastWeek { week: string; expected: string; low: string; high: string }

export interface Buyer {
  buyer_id: string
  name: string
  reliability_score: string | number | null
  open_amount: string
  overdue_amount: string
  average_days_late: number | null
}

export interface ReportSummary {
  as_of: string
  kpis: Kpis
  aging: AgingBucket[]
  forecast_13w: ForecastWeek[]
  buyers: Buyer[]
  narrative?: string
}

export interface ClockState {
  today: string
  offset_days: number
  chases_fired: number
  escalations_fired?: number
}
