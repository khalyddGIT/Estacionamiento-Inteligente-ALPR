export interface MetricItem {
  label: string
  value: string | number
  tone?: 'default' | 'ok'
}

interface MetricsStripProps {
  items: MetricItem[]
}

export function MetricsStrip({ items }: MetricsStripProps) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {items.map((item) => (
        <div
          key={item.label}
          className="rounded-xl border border-line-soft bg-panel px-4 py-3"
        >
          <dt className="text-[11px] font-medium tracking-wide text-muted uppercase">
            {item.label}
          </dt>
          <dd
            className={`mt-1 font-mono text-2xl font-semibold tabular-nums ${
              item.tone === 'ok' ? 'text-emerald-300' : 'text-fg'
            }`}
          >
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  )
}
