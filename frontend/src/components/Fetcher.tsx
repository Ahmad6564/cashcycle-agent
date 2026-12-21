import { ReactNode, useEffect, useState } from 'react'
import { ApiError } from '../lib/api'

interface Props<T> {
  load: () => Promise<T>
  deps?: unknown[]
  children: (data: T, refresh: () => void) => ReactNode
  empty?: ReactNode
  isEmpty?: (data: T) => boolean
}

export function Fetcher<T>({ load, deps = [], children, empty, isEmpty }: Props<T>) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true); setError(null)
    load()
      .then((d) => { if (!cancelled) setData(d) })
      .catch((e) => {
        if (cancelled) return
        if (e instanceof ApiError) setError(`${e.status}: ${e.message}`)
        else setError(String(e))
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
    // Deps are declared by the caller — intentional dep spread.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce])

  if (loading) return <div className="card text-muted">Loading…</div>
  if (error) return <div className="card border-bad/60 text-bad">Error · {error}</div>
  if (data === null) return null
  if (isEmpty && isEmpty(data)) return <>{empty ?? <div className="card text-muted">Nothing here yet.</div>}</>
  return <>{children(data, () => setNonce((n) => n + 1))}</>
}
