const styles: Record<string, string> = {
  DRAFT: 'bg-panel text-muted border-border',
  VALIDATED: 'bg-accent/15 text-accent border-accent/30',
  VALIDATION_FAILED: 'bg-bad/15 text-bad border-bad/30',
  SENT: 'bg-accent/15 text-accent border-accent/30',
  ACKNOWLEDGED: 'bg-accent/15 text-accent border-accent/30',
  CHASING: 'bg-warn/15 text-warn border-warn/30',
  PROMISED: 'bg-ok/15 text-ok border-ok/30',
  DISPUTED: 'bg-bad/15 text-bad border-bad/30',
  PARTIALLY_PAID: 'bg-ok/15 text-ok border-ok/30',
  PAID: 'bg-ok/20 text-ok border-ok/30',
  ESCALATED: 'bg-bad/20 text-bad border-bad/30',
  WRITTEN_OFF: 'bg-muted/15 text-muted border-border',
  proposed: 'bg-warn/15 text-warn border-warn/30',
  approved: 'bg-accent/15 text-accent border-accent/30',
  executed: 'bg-ok/15 text-ok border-ok/30',
  rejected: 'bg-bad/15 text-bad border-bad/30',
  edited: 'bg-accent/15 text-accent border-accent/30',
  failed: 'bg-bad/20 text-bad border-bad/30',
  unmatched: 'bg-panel text-muted border-border',
  matched: 'bg-ok/15 text-ok border-ok/30',
  needs_review: 'bg-warn/15 text-warn border-warn/30',
}

export function StateBadge({ value }: { value: string }) {
  const style = styles[value] ?? 'bg-panel text-muted border-border'
  return <span className={`badge ${style}`}>{value.replaceAll('_', ' ').toLowerCase()}</span>
}
