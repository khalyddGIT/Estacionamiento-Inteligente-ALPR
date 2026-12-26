import {
  Braces,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Copy,
  RefreshCw,
  Search,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import type { ImageRecognitionResponse, InferenceParams, PlateDetection } from '../../api/types'
import { cn, copyTextToClipboard, shortCategoryLabel } from '../../lib/utils'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Input } from '../ui/input'
import { Slider } from '../ui/slider'
import { Switch } from '../ui/switch'
import { PlateDetail } from '../PlateDetail'
import { PlateSwatch } from '../PlateSwatch'
import { toast } from 'sonner'

export type PlateFilter = 'all' | 'valid' | 'special'

export interface PlateEntry {
  plate: PlateDetection
  index: number
}

interface PlateInspectorProps {
  result: ImageRecognitionResponse | null
  entries: PlateEntry[]
  loading: boolean
  hasFile: boolean
  params: InferenceParams
  onSliderValueChange: (value: number) => void
  onSliderCommit: (value: number) => void
  onTogglePeru: (checked: boolean) => void
  onRerun: () => void
  selectedIndex: number
  hoveredIndex: number | null
  onSelect: (index: number) => void
  onHover: (index: number | null) => void
  showSearch: boolean
  showFilters: boolean
  filter: PlateFilter
  query: string
  counts: { total: number; valid: number; special: number }
  onFilterChange: (filter: PlateFilter) => void
  onQueryChange: (query: string) => void
  onResetFilters: () => void
  modelLabel: string
}

export function PlateInspector({
  result,
  entries,
  loading,
  hasFile,
  params,
  onSliderValueChange,
  onSliderCommit,
  onTogglePeru,
  onRerun,
  selectedIndex,
  hoveredIndex,
  onSelect,
  onHover,
  showSearch,
  showFilters,
  filter,
  query,
  counts,
  onFilterChange,
  onQueryChange,
  onResetFilters,
  modelLabel,
}: PlateInspectorProps) {
  const listRef = useRef<HTMLDivElement>(null)
  const [copiedAll, setCopiedAll] = useState(false)
  const [copiedJson, setCopiedJson] = useState(false)
  const copiedTimer = useRef<number | null>(null)
  const jsonTimer = useRef<number | null>(null)

  const plates = result?.plates ?? []
  const accordion = plates.length >= 3

  useEffect(
    () => () => {
      if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
      if (jsonTimer.current) window.clearTimeout(jsonTimer.current)
    },
    [],
  )

  // Keep the selected entry visible inside the inspector scroll area.
  useEffect(() => {
    const list = listRef.current
    if (!list) return
    const el = list.querySelector<HTMLElement>(`[data-entry-index="${selectedIndex}"]`)
    if (!el) return
    const id = window.requestAnimationFrame(() => {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    })
    return () => window.cancelAnimationFrame(id)
  }, [selectedIndex, entries.length, filter, query])

  const handleCopyAll = async () => {
    if (!entries.length) return
    const text = entries
      .map((e) => e.plate.plate)
      .filter(Boolean)
      .join('\n')
    await copyTextToClipboard(text)
    setCopiedAll(true)
    toast.success(entries.length === 1 ? `Placa ${text} copiada` : `${entries.length} placas copiadas`)
    if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
    copiedTimer.current = window.setTimeout(() => setCopiedAll(false), 1400)
  }

  const handleCopyJson = async () => {
    if (!result) return
    const clean = {
      ...result,
      annotated_image_base64: result.annotated_image_base64 ? '[omitido]' : null,
      plates: result.plates.map((p) => ({
        ...p,
        crop_base64: p.crop_base64 ? '[omitido]' : null,
      })),
    }
    await copyTextToClipboard(JSON.stringify(clean, null, 2))
    setCopiedJson(true)
    toast.success('JSON copiado')
    if (jsonTimer.current) window.clearTimeout(jsonTimer.current)
    jsonTimer.current = window.setTimeout(() => setCopiedJson(false), 1400)
  }

  const stepSelectedPlate = (delta: number) => {
    if (entries.length <= 1) return
    const curPos = entries.findIndex((item) => item.index === selectedIndex)
    const nextPos = curPos === -1 ? 0 : (curPos + delta + entries.length) % entries.length
    onSelect(entries[nextPos].index)
  }

  return (
    <aside
      className="flex flex-col border-t border-line bg-panel lg:min-h-0 lg:border-t-0 lg:border-l"
      aria-label="Inspector de detección"
    >
      {/* Inference parameters */}
      <div className="space-y-3 border-b border-line-soft p-4">
        <div className="flex items-center gap-3">
          <label htmlFor="conf-threshold" className="shrink-0 text-xs text-muted">
            Umbral
          </label>
          <Slider
            id="conf-threshold"
            min={0.1}
            max={0.9}
            step={0.05}
            value={[params.minConfidence]}
            onValueChange={(v) => onSliderValueChange(v[0] ?? params.minConfidence)}
            onValueCommit={(v) => onSliderCommit(v[0] ?? params.minConfidence)}
            aria-label="Umbral de confianza"
          />
          <output className="w-9 shrink-0 text-right font-mono text-xs text-fg tabular-nums">
            {params.minConfidence.toFixed(2)}
          </output>
          {hasFile ? (
            <Button
              type="button"
              variant="secondary"
              size="iconSm"
              onClick={onRerun}
              disabled={loading}
              title="Reanalizar"
              aria-label="Reanalizar"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin' : undefined} />
            </Button>
          ) : null}
        </div>

        <label className="flex cursor-pointer items-center justify-between gap-3">
          <span className="text-xs text-muted">Validación Perú (MTC)</span>
          <Switch checked={params.applyPeruCorrection} onCheckedChange={onTogglePeru} />
        </label>
      </div>

      {/* Results header */}
      <div className="flex items-center justify-between gap-2 px-4 pt-4">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold tracking-tight text-fg">Lecturas</h2>
          <span className="rounded-full bg-elevated px-2 py-0.5 font-mono text-[11px] text-muted tabular-nums">
            {counts.total}
          </span>
        </div>

        <div className="flex items-center gap-1">
          {plates.length >= 2 ? (
            <div className="mr-1 flex items-center rounded-lg border border-line bg-panel2">
              <button
                type="button"
                className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-l-md text-muted transition-colors hover:text-fg disabled:cursor-default disabled:opacity-35"
                onClick={() => stepSelectedPlate(-1)}
                disabled={entries.length < 2}
                title="Lectura anterior (↑)"
                aria-label="Lectura anterior"
              >
                <ChevronUp size={14} />
              </button>
              <span className="h-4 w-px bg-line" />
              <button
                type="button"
                className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-r-md text-muted transition-colors hover:text-fg disabled:cursor-default disabled:opacity-35"
                onClick={() => stepSelectedPlate(1)}
                disabled={entries.length < 2}
                title="Siguiente lectura (↓)"
                aria-label="Siguiente lectura"
              >
                <ChevronDown size={14} />
              </button>
            </div>
          ) : null}

          {plates.length >= 1 ? (
            <Button type="button" variant="secondary" size="xs" onClick={() => void handleCopyAll()} title="Copiar lista de placas">
              {copiedAll ? <Check size={13} className="text-ok" /> : <Copy size={13} />}
              <span>{copiedAll ? 'Copiado' : 'Copiar'}</span>
            </Button>
          ) : null}

          {result ? (
            <Button
              type="button"
              variant="secondary"
              size="iconSm"
              onClick={() => void handleCopyJson()}
              title="Copiar JSON"
              aria-label="Copiar JSON"
            >
              {copiedJson ? <Check size={13} className="text-ok" /> : <Braces size={13} />}
            </Button>
          ) : null}
        </div>
      </div>

      {/* Progressive filter / search bar */}
      {showSearch || showFilters ? (
        <div className="flex flex-wrap items-center gap-2 px-4 pt-3">
          {showSearch ? (
            <div className="relative min-w-[160px] flex-1">
              <Search
                size={13}
                className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-subtle"
              />
              <Input
                type="text"
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
                placeholder="Buscar placa o categoría..."
                autoComplete="off"
                aria-label="Buscar placa o categoría"
                className="h-8 pr-8 pl-8 text-xs"
              />
              {query ? (
                <button
                  type="button"
                  onClick={() => onQueryChange('')}
                  className="absolute top-1/2 right-2 inline-flex h-5 w-5 -translate-y-1/2 cursor-pointer items-center justify-center rounded text-subtle hover:text-fg"
                  aria-label="Limpiar búsqueda"
                  title="Limpiar"
                >
                  <X size={12} />
                </button>
              ) : null}
            </div>
          ) : null}

          {showFilters ? (
            <div
              className="flex items-center gap-0.5 rounded-lg border border-line-soft bg-panel2 p-0.5"
              role="group"
              aria-label="Filtrar lecturas"
            >
              {(
                [
                  ['all', 'Todas', counts.total],
                  ['valid', 'Válidas', counts.valid],
                  ['special', 'Especiales', counts.special],
                ] as const
              ).map(([value, label, count]) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => onFilterChange(value)}
                  className={cn(
                    'inline-flex cursor-pointer items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors',
                    filter === value
                      ? 'bg-elevated text-fg shadow-sm'
                      : 'text-muted hover:text-fg',
                  )}
                >
                  <span>{label}</span>
                  <span className="font-mono text-[10px] opacity-70 tabular-nums">{count}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Detection entries */}
      <div
        ref={listRef}
        className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3 pt-3 lg:max-h-none"
      >
        {!result ? (
          <p className="px-1 py-2 text-xs leading-relaxed text-muted">
            {loading
              ? 'Analizando imagen...'
              : 'Carga una imagen para inspeccionar las placas detectadas, recortes, perfil visual MTC y validación SUNARP.'}
          </p>
        ) : plates.length === 0 ? (
          <p className="px-1 py-2 text-xs leading-relaxed text-muted">
            No se detectaron placas con el umbral actual ({params.minConfidence.toFixed(2)}). Ajusta
            el umbral o pulsa Reanalizar.
          </p>
        ) : entries.length === 0 ? (
          <p className="px-1 py-2 text-xs leading-relaxed text-muted">
            Sin coincidencias para el filtro actual.{' '}
            <button
              type="button"
              onClick={onResetFilters}
              className="cursor-pointer font-medium text-brand-strong hover:underline"
            >
              Restablecer filtro
            </button>
          </p>
        ) : (
          entries.map(({ plate, index }) => {
            const isSelected = index === selectedIndex
            const isExpanded = !accordion || isSelected
            const isHovered = hoveredIndex === index

            if (!isExpanded) {
              return (
                <article
                  key={index}
                  data-entry-index={index}
                  onMouseEnter={() => onHover(index)}
                  onMouseLeave={() => onHover(null)}
                  className={cn(
                    'rounded-lg border bg-panel2/50 transition-colors',
                    isHovered ? 'border-info/40' : 'border-line-soft hover:border-line',
                  )}
                >
                  <button
                    type="button"
                    onClick={() => onSelect(index)}
                    aria-expanded={false}
                    className="flex w-full cursor-pointer items-center gap-2 px-2.5 py-2 text-left"
                  >
                    <span className="font-mono text-[11px] text-subtle tabular-nums">
                      #{index + 1}
                    </span>
                    <span className="font-mono text-[13px] font-semibold tracking-wide text-fg">
                      {plate.plate || '—'}
                    </span>
                    {plate.special_prefix_detected ? (
                      <span
                        className="rounded border border-warn/40 bg-warn/10 px-1 font-mono text-[9px] font-bold text-amber-300"
                        title="Prefijo E reducido"
                      >
                        E
                      </span>
                    ) : null}
                    <PlateSwatch visualColor={plate.visual_color} />
                    <span
                      className="min-w-0 flex-1 truncate text-[11.5px] text-muted"
                      title={plate.vehicle_category}
                    >
                      {shortCategoryLabel(plate.vehicle_category)}
                    </span>
                    <span className="font-mono text-[11px] text-muted tabular-nums">
                      {Math.round((Number(plate.ocr_confidence) || 0) * 100)}%
                    </span>
                    <ChevronRight size={14} className="shrink-0 text-subtle" />
                  </button>
                </article>
              )
            }

            return (
              <article
                key={index}
                data-entry-index={index}
                onMouseEnter={() => onHover(index)}
                onMouseLeave={() => onHover(null)}
                onClick={() => {
                  if (index !== selectedIndex) onSelect(index)
                }}
                className={cn(
                  'rounded-xl border p-3 transition-colors',
                  isSelected
                    ? 'border-brand/45 bg-panel2 shadow-[0_0_0_1px_rgba(217,45,32,0.12)]'
                    : 'border-line-soft bg-panel2/50 hover:border-line',
                  isHovered && !isSelected && 'border-info/40',
                  accordion && 'cursor-pointer',
                )}
              >
                <PlateDetail plate={plate} index={index} showIndexBadge={plates.length > 1} />
              </article>
            )
          })
        )}
      </div>

      <footer className="border-t border-line-soft px-4 py-2.5">
        <span
          className="block truncate font-mono text-[11px] text-subtle"
          title={modelLabel}
        >
          {modelLabel}
        </span>
      </footer>
    </aside>
  )
}

// Re-exported so other views can show the same validation badge style if needed.
export function ValidationBadge({ valid, formatCode }: { valid: boolean; formatCode?: string }) {
  return valid ? (
    <Badge variant="valid">Válida · {formatCode}</Badge>
  ) : (
    <Badge variant="invalid">No estándar</Badge>
  )
}
