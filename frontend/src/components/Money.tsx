export function Money({ value, currency = 'AED' }: { value: string | number | undefined; currency?: string }) {
  if (value === undefined || value === null || value === '') return <span className="text-muted">—</span>
  const n = typeof value === 'string' ? Number(value) : value
  if (Number.isNaN(n)) return <span>{String(value)}</span>
  const fmt = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return <span>{fmt.format(n)} <span className="text-muted">{currency}</span></span>
}
