import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import type { PlateDetection } from '../api/types'
import { copyTextToClipboard } from '../lib/utils'
import { Badge } from './ui/badge'
import { Button } from './ui/button'
import { ConfidenceMeter } from './ConfidenceMeter'
import { PlateSwatch } from './PlateSwatch'
import { toast } from 'sonner'

interface PlateDetailProps {
  plate: PlateDetection
  index: number
  showIndexBadge?: boolean
}

export function CopyPlateButton({
  plateText,
  className,
  showLabel = true,
}: {
  plateText: string
  className?: string
  showLabel?: boolean
}) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | null>(null)

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current)
    },
    [],
  )

  const handleCopy = async () => {
    await copyTextToClipboard(plateText)
    setCopied(true)
    toast.success(`Placa ${plateText} copiada`)
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopied(false), 1400)
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="xs"
      onClick={(e) => {
        e.stopPropagation()
        void handleCopy()
      }}
      className={`shrink-0 text-muted hover:text-fg ${className ?? ''}`}
      title="Copiar placa"
    >
      {copied ? <Check size={13} className="text-ok" /> : <Copy size={13} />}
      {showLabel ? <span>{copied ? 'Copiado' : 'Copiar'}</span> : null}
    </Button>
  )
}

/** Full detection readout: plate, MTC validation, crop and technical details. */
export function PlateDetail({ plate, index, showIndexBadge = false }: PlateDetailProps) {
  const sharpness = Number.isFinite(Number(plate.sharpness)) ? Number(plate.sharpness).toFixed(0) : '—'
  const bboxText = plate.bbox ? `${plate.bbox.width}×${plate.bbox.height}px` : '—'

  return (
    <div className="space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          {showIndexBadge ? (
            <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-muted">
              #{index + 1}
            </span>
          ) : null}
          <span className="font-mono text-lg leading-none font-bold tracking-wider text-fg">
            {plate.plate || '—'}
          </span>
          {plate.is_valid_peru ? (
            <Badge variant="valid">Válida · {plate.format_code}</Badge>
          ) : (
            <Badge variant="invalid">No estándar</Badge>
          )}
          {plate.special_prefix_detected ? <Badge variant="special">Prefijo E reducido</Badge> : null}
        </div>
        <CopyPlateButton plateText={plate.plate || ''} />
      </div>

      {plate.crop_base64 ? (
        <div className="flex justify-center rounded-lg border border-line bg-black/40 p-2">
          <img
            src={plate.crop_base64}
            alt={`Recorte de placa ${plate.plate}`}
            decoding="async"
            className="max-h-16 w-auto max-w-full rounded-sm object-contain"
          />
        </div>
      ) : null}

      <dl className="grid grid-cols-[104px_minmax(0,1fr)] gap-x-3 gap-y-2 text-[12.5px] leading-snug">
        <dt className="text-muted">Categoría</dt>
        <dd className="min-w-0 break-words">{plate.vehicle_category || '—'}</dd>

        <dt className="text-muted">Color / Franja</dt>
        <dd className="flex min-w-0 items-center gap-2">
          <PlateSwatch visualColor={plate.visual_color} />
          <span className="min-w-0 break-words">{plate.visual_color || '—'}</span>
        </dd>

        <dt className="text-muted">Zona SUNARP</dt>
        <dd className="min-w-0 break-words">{plate.registry_zone || '—'}</dd>

        <dt className="text-muted">OCR crudo</dt>
        <dd className="font-mono text-xs break-all">{plate.raw_ocr || '—'}</dd>

        <dt className="text-muted">Detección</dt>
        <dd>
          <ConfidenceMeter value={plate.detection_confidence} tone="brand" />
        </dd>

        <dt className="text-muted">Confianza OCR</dt>
        <dd>
          <ConfidenceMeter value={plate.ocr_confidence} tone="ok" />
        </dd>

        <dt className="text-muted">Nitidez / Caja</dt>
        <dd className="font-mono text-xs">
          {sharpness} · {bboxText}
        </dd>
      </dl>

      {plate.corrections?.length ? (
        <p className="rounded-md border border-warn/25 bg-warn/10 px-2.5 py-1.5 text-[11.5px] text-amber-200/90">
          Corrección: {plate.corrections.join(' · ')}
        </p>
      ) : null}
    </div>
  )
}
