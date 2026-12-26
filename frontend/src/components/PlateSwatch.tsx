import { parsePlateVisualColors } from '../lib/utils'

interface PlateSwatchProps {
  visualColor: string | null | undefined
  className?: string
}

/** Miniature Peruvian plate color swatch (background, side stripe, ink). */
export function PlateSwatch({ visualColor, className = '' }: PlateSwatchProps) {
  const parsed = parsePlateVisualColors(visualColor)
  if (!parsed) return null

  return (
    <span
      title={visualColor ?? undefined}
      aria-hidden="true"
      className={`relative inline-block h-[11px] w-[18px] shrink-0 overflow-hidden rounded-[2px] border border-white/25 ${className}`}
      style={{ backgroundColor: parsed.bg }}
    >
      {parsed.stripe ? (
        <span
          className="absolute inset-y-0 left-0 w-[4px]"
          style={{ backgroundColor: parsed.stripe }}
        />
      ) : null}
      <span
        className="absolute top-1/2 left-1/2 h-[2px] w-[9px] -translate-x-1/2 -translate-y-1/2 rounded-full opacity-80"
        style={{ backgroundColor: parsed.ink }}
      />
    </span>
  )
}
