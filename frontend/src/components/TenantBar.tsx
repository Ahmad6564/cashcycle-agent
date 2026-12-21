import { useEffect, useState } from 'react'
import { getTenantId, setTenantId } from '../lib/api'

export function TenantBar() {
  const [value, setValue] = useState(getTenantId() ?? '')
  const [saved, setSaved] = useState(false)
  useEffect(() => { if (saved) { const t = setTimeout(() => setSaved(false), 900); return () => clearTimeout(t) } }, [saved])
  return (
    <div className="flex items-center gap-2">
      <label className="label" htmlFor="tenant">Tenant</label>
      <input
        id="tenant"
        className="input !w-[320px] text-xs"
        placeholder="X-Tenant-ID (leave empty for default tenant)"
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <button
        className="btn"
        onClick={() => { setTenantId(value.trim() || null); setSaved(true) }}
      >
        {saved ? 'Saved' : 'Set'}
      </button>
    </div>
  )
}
