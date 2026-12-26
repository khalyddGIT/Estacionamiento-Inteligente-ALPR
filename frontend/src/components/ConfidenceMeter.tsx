import { pct } from '../lib/utils'

interface ConfidenceMeterProps {
  value: number
  tone?: 'brand' | 'ok' | 'info'
}

const TONE_CLASS: Record<NonNullable<ConfidenceMeterProps['tone']>, string> = {
  brand: 'bg-brand',
  ok: 'bg-ok',
  info: 'bg-info',
}

export function ConfidenceMeter({ value, tone = 'ok' }: ConfidenceMeterProps) {
  const percent = Math.max(0, Math.min(100, Math.round((Number(value) || 0) * 100)))
  return (
    <span className="inline-flex min-w-0 items-center gap-2">
      <span className="h-1.5 w-16 shrink-0 overflow-hidden rounded-full bg-line">
        <span
          className={`block h-full rounded-full ${TONE_CLASS[tone]}`}
          style={{ width: `${percent}%` }}
        />
      </span>
      <span className="font-mono text-xs tabular-nums">{pct(value)}</span>
    </span>
  )
}
