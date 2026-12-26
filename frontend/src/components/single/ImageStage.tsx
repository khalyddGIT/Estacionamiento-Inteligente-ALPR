import { useCallback, useEffect, useRef, useState } from 'react'

import type { ImageRecognitionResponse, PlateDetection } from '../../api/types'
import { cn } from '../../lib/utils'

export type ViewMode = 'interactive' | 'annotated' | 'original'

interface ImageStageProps {
  result: ImageRecognitionResponse | null
  originalUrl: string
  viewMode: ViewMode
  zoom: number
  loading: boolean
  selectedIndex: number
  hoveredIndex: number | null
  visibleIndices: number[]
  onHover: (index: number | null) => void
  onSelect: (index: number) => void
}

interface BadgeLayout {
  chosenX: number
  chosenY: number
  pillW: number
  pillH: number
  padX: number
  fontSize: number
  radius: number
  label: string
}

function rectsOverlap(
  a: { x1: number; y1: number; x2: number; y2: number },
  b: { x1: number; y1: number; x2: number; y2: number },
) {
  return !(a.x2 <= b.x1 || a.x1 >= b.x2 || a.y2 <= b.y1 || a.y1 >= b.y2)
}

/** Places one label pill per plate avoiding other boxes/pills and image edges. */
function computeBadgeLayouts(
  plates: PlateDetection[],
  imgW: number,
  imgH: number,
  pxScale: number,
  selectedIndex: number,
): BadgeLayout[] {
  const compactMobilePills = plates.length >= 6 && imgW * pxScale < 520
  const dense = plates.length >= 6
  const fontSize = (compactMobilePills ? 9.5 : dense ? 10 : 11) / pxScale
  const padX = (compactMobilePills ? 3.5 : dense ? 4.5 : 5.5) / pxScale
  const pillH = (compactMobilePills ? 14 : dense ? 16 : 18) / pxScale
  const gap = (compactMobilePills ? 2 : 3) / pxScale
  const radius = 3.5 / pxScale
  const charW = fontSize * 0.62

  const plateBoxes = plates.map((p) => ({
    x1: p.bbox.x1,
    y1: p.bbox.y1,
    x2: p.bbox.x2,
    y2: p.bbox.y2,
  }))
  const placedPills: { x1: number; y1: number; x2: number; y2: number }[] = []

  return plates.map((plate, idx) => {
    const { x1, y1, width, y2 } = plate.bbox
    const showCompactOnly = compactMobilePills && idx !== selectedIndex
    const label = showCompactOnly ? `#${idx + 1}` : `#${idx + 1} ${plate.plate || '—'}`
    const pillW = Math.min(imgW - 4 / pxScale, label.length * charW + padX * 2)

    const clampX = (x: number) => Math.max(2 / pxScale, Math.min(imgW - pillW - 2 / pxScale, x))
    const candidates = [
      { x: clampX(x1), y: y1 - pillH - gap, penalty: 0 },
      { x: clampX(x1), y: y2 + gap, penalty: 0.5 },
      { x: clampX(x1 + width - pillW), y: y1 - pillH - gap, penalty: 0.5 },
      { x: clampX(x1 + width - pillW), y: y2 + gap, penalty: 1 },
      { x: clampX(x1 + 2 / pxScale), y: y1 + 2 / pxScale, penalty: 8 },
    ]

    let chosen = candidates[0]
    let bestScore = Infinity

    for (const cand of candidates) {
      if (cand.y < 1 / pxScale || cand.y + pillH > imgH - 1 / pxScale) continue
      const rect = { x1: cand.x, y1: cand.y, x2: cand.x + pillW, y2: cand.y + pillH }
      let score = cand.penalty
      for (let j = 0; j < plateBoxes.length; j += 1) {
        if (j !== idx && rectsOverlap(rect, plateBoxes[j])) score += 4
      }
      for (const placed of placedPills) {
        if (rectsOverlap(rect, placed)) score += 6
      }
      if (score < bestScore) {
        bestScore = score
        chosen = cand
        if (score === 0) break
      }
    }

    let chosenY = chosen.y
    let chosenX = chosen.x
    if (chosenY < 1 / pxScale) {
      chosenX = clampX(x1)
      chosenY = Math.min(imgH - pillH - 1 / pxScale, y2 + gap)
    }
    placedPills.push({ x1: chosenX, y1: chosenY, x2: chosenX + pillW, y2: chosenY + pillH })

    return { chosenX, chosenY, pillW, pillH, padX, fontSize, radius, label }
  })
}

function SvgOverlay({
  data,
  baseScale,
  selectedIndex,
  hoveredIndex,
  visibleIndices,
  onHover,
  onSelect,
}: {
  data: ImageRecognitionResponse
  baseScale: number
  selectedIndex: number
  hoveredIndex: number | null
  visibleIndices: number[]
  onHover: (index: number | null) => void
  onSelect: (index: number) => void
}) {
  const imgW = data.image_width
  const imgH = data.image_height
  const pxScale = Math.max(0.22, baseScale || 0.75)
  const layouts = computeBadgeLayouts(data.plates, imgW, imgH, pxScale, selectedIndex)
  const visibleSet = new Set(visibleIndices)
  const hasHover = hoveredIndex !== null
  const hasMultiple = data.plates.length > 1

  // Draw non-selected boxes first so the selected one stays on top.
  const order = data.plates
    .map((_, idx) => idx)
    .sort((a, b) => Number(a === selectedIndex) - Number(b === selectedIndex))

  return (
    <svg
      className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
      viewBox={`0 0 ${imgW} ${imgH}`}
      preserveAspectRatio="xMidYMid meet"
      aria-label="Cuadros delimitadores de placas detectadas"
    >
      {order.map((idx) => {
        const plate = data.plates[idx]
        const layout = layouts[idx]
        const { x1, y1, width, height } = plate.bbox
        const isSelected = idx === selectedIndex
        const isHovered = idx === hoveredIndex
        const isVisible = visibleSet.has(idx)
        const isDimmed = hasMultiple && !isSelected && !isHovered && isVisible
        const textY = layout.chosenY + layout.pillH * 0.73

        return (
          <g
            key={idx}
            className={cn(
              'plate-box pointer-events-auto',
              plate.is_valid_peru ? 'is-valid' : 'is-invalid',
              isSelected && 'is-selected',
              isHovered && 'is-hovered',
              hasHover && isHovered && 'is-hovered',
              isDimmed && 'is-dimmed',
              !isVisible && 'is-filtered-out',
            )}
            role="button"
            tabIndex={0}
            aria-label={`Placa ${idx + 1}: ${plate.plate || '—'}`}
            onMouseEnter={() => onHover(idx)}
            onMouseLeave={() => onHover(null)}
            onClick={(e) => {
              e.stopPropagation()
              onSelect(idx)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                onSelect(idx)
              }
            }}
          >
            <rect
              className="box-halo"
              x={x1}
              y={y1}
              width={width}
              height={height}
              rx={2 / pxScale}
            />
            <rect
              className="box-rect"
              x={x1}
              y={y1}
              width={width}
              height={height}
              rx={2 / pxScale}
            />
            <rect
              className="box-label-bg"
              x={layout.chosenX.toFixed(1)}
              y={layout.chosenY.toFixed(1)}
              width={layout.pillW.toFixed(1)}
              height={layout.pillH.toFixed(1)}
              rx={layout.radius.toFixed(1)}
            />
            <text
              className="box-label-text"
              x={(layout.chosenX + layout.padX).toFixed(1)}
              y={textY.toFixed(1)}
              fontSize={layout.fontSize.toFixed(2)}
            >
              {layout.label}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

export function ImageStage({
  result,
  originalUrl,
  viewMode,
  zoom,
  loading,
  selectedIndex,
  hoveredIndex,
  visibleIndices,
  onHover,
  onSelect,
}: ImageStageProps) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const frameRef = useRef<HTMLDivElement>(null)
  const imgRef = useRef<HTMLImageElement>(null)
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null)
  const [baseScale, setBaseScale] = useState(1)

  const imgW = result?.image_width || natural?.w || 0
  const imgH = result?.image_height || natural?.h || 0

  const recompute = useCallback(() => {
    const el = scrollRef.current
    if (!el || !imgW || !imgH) return
    const pad = 36
    const availW = Math.max(120, el.clientWidth - pad)
    const availH = Math.max(120, el.clientHeight - pad)
    const next = Math.min(availW / imgW, availH / imgH, 2)
    setBaseScale((prev) => (Math.abs(prev - next) > 0.002 ? next : prev))
  }, [imgW, imgH])

  useEffect(() => {
    recompute()
    const el = scrollRef.current
    if (!el) return
    const observer = new ResizeObserver(recompute)
    observer.observe(el)
    window.addEventListener('resize', recompute)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', recompute)
    }
  }, [recompute])

  useEffect(() => {
    recompute()
  }, [result, zoom, viewMode, recompute])

  // When zoomed, keep the selected plate centered in the viewport.
  useEffect(() => {
    if (zoom <= 1 || !result?.plates?.[selectedIndex]) return
    const area = scrollRef.current
    const frame = frameRef.current
    const plate = result.plates[selectedIndex]
    if (!area || !frame) return
    const scale = baseScale * zoom
    const cx = frame.offsetLeft + (plate.bbox.x1 + plate.bbox.width / 2) * scale - area.clientWidth / 2
    const cy = frame.offsetTop + (plate.bbox.y1 + plate.bbox.height / 2) * scale - area.clientHeight / 2
    area.scrollTo({ left: Math.max(0, cx), top: Math.max(0, cy), behavior: 'smooth' })
  }, [selectedIndex, zoom, baseScale, result])

  const displaySrc =
    viewMode === 'annotated' && result?.annotated_image_base64
      ? result.annotated_image_base64
      : originalUrl

  const targetW = imgW ? Math.max(1, Math.round(imgW * baseScale * zoom)) : undefined
  const targetH = imgH ? Math.max(1, Math.round(imgH * baseScale * zoom)) : undefined
  const showOverlay =
    viewMode === 'interactive' && result !== null && result.plates.length > 0 && !!imgW && !!imgH

  return (
    <div className="canvas-grid relative h-full min-h-0 w-full overflow-hidden rounded-xl border border-line">
      <div ref={scrollRef} className="absolute inset-0 overflow-auto">
        <div className="flex min-h-full w-max min-w-full items-center justify-center p-4">
          <div
            ref={frameRef}
            className="relative shrink-0 rounded-sm bg-black/50 shadow-2xl ring-1 ring-white/5"
            style={{ width: targetW, height: targetH }}
          >
            <img
              ref={imgRef}
              src={displaySrc}
              alt="Vista previa de detección de placa"
              draggable={false}
              onLoad={(e) => {
                const img = e.currentTarget
                if (img.naturalWidth && img.naturalHeight) {
                  setNatural({ w: img.naturalWidth, h: img.naturalHeight })
                }
                recompute()
              }}
              className="block h-full w-full rounded-sm select-none"
              style={!targetW ? { maxHeight: '60vh', width: 'auto' } : undefined}
            />
            {showOverlay ? (
              <SvgOverlay
                data={result}
                baseScale={baseScale}
                selectedIndex={selectedIndex}
                hoveredIndex={hoveredIndex}
                visibleIndices={visibleIndices}
                onHover={onHover}
                onSelect={onSelect}
              />
            ) : null}
          </div>
        </div>
      </div>

      {loading ? (
        <div
          className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-bg/65 backdrop-blur-[2px]"
          aria-live="polite"
        >
          <span className="h-7 w-7 animate-spin rounded-full border-2 border-line border-t-brand-strong" />
          <span className="text-xs font-medium text-muted">Ejecutando detección y OCR...</span>
        </div>
      ) : null}
    </div>
  )
}
