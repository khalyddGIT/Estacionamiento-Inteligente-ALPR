import { Download, FolderOpen, ImagePlus, Minus, Plus, Upload } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'

import { api } from '../../api/client'
import type { ImageRecognitionResponse, InferenceParams } from '../../api/types'
import { useGlobalDrop } from '../../hooks/useGlobalDrop'
import { cn } from '../../lib/utils'
import { GlobalDropOverlay } from '../GlobalDropOverlay'
import { Button } from '../ui/button'
import { ImageStage, type ViewMode } from './ImageStage'
import {
  PlateInspector,
  type PlateEntry,
  type PlateFilter,
} from './PlateInspector'

const ZOOM_STEPS = [1, 1.5, 2, 2.5]

interface SingleViewProps {
  active: boolean
  params: InferenceParams
  onParamsChange: (params: InferenceParams) => void
  onRecognized: () => void
  modelLabel: string
}

export function SingleView({
  active,
  params,
  onParamsChange,
  onRecognized,
  modelLabel,
}: SingleViewProps) {
  const [file, setFile] = useState<File | null>(null)
  const [originalUrl, setOriginalUrl] = useState<string | null>(null)
  const [result, setResult] = useState<ImageRecognitionResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [viewMode, setViewMode] = useState<ViewMode>('interactive')
  const [zoom, setZoom] = useState(1)
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null)
  const [filter, setFilter] = useState<PlateFilter>('all')
  const [query, setQuery] = useState('')

  const inputRef = useRef<HTMLInputElement>(null)
  const urlRef = useRef<string | null>(null)
  const seqRef = useRef(0)
  const paramsRef = useRef(params)

  paramsRef.current = params

  useEffect(
    () => () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current)
    },
    [],
  )

  const analyze = useCallback(
    async (targetFile: File, opts?: { isNew?: boolean; params?: InferenceParams }) => {
      const seq = ++seqRef.current
      const isNew = opts?.isNew ?? false
      setError(null)
      setFile(targetFile)

      if (isNew) {
        if (urlRef.current) URL.revokeObjectURL(urlRef.current)
        const url = URL.createObjectURL(targetFile)
        urlRef.current = url
        setOriginalUrl(url)
        setResult(null)
        setViewMode('interactive')
        setZoom(1)
        setSelectedIndex(0)
        setHoveredIndex(null)
        setFilter('all')
        setQuery('')
      }

      setLoading(true)
      try {
        const data = await api.recognizeImage(targetFile, opts?.params ?? paramsRef.current)
        if (seq !== seqRef.current) return
        setResult(data)
        setSelectedIndex(0)
        setHoveredIndex(null)
        onRecognized()
      } catch (err) {
        if (seq !== seqRef.current) return
        setError(err instanceof Error ? err.message : 'Error desconocido')
      } finally {
        if (seq === seqRef.current) setLoading(false)
      }
    },
    [onRecognized],
  )

  const handleNewFile = useCallback(
    (nextFile: File) => {
      void analyze(nextFile, { isNew: true })
    },
    [analyze],
  )

  const openFileDialog = () => inputRef.current?.click()

  const isDragging = useGlobalDrop('single', active, (files) => {
    const img = files.find((f) => f.type.startsWith('image/')) ?? files[0]
    if (img) handleNewFile(img)
  })

  // Paste from clipboard (Ctrl+V) while the image view is active.
  useEffect(() => {
    if (!active) return
    const handlePaste = (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.items ?? [])
      const imgItem = items.find((item) => item.type.startsWith('image/'))
      if (!imgItem) return
      const pasted = imgItem.getAsFile()
      if (!pasted) return
      const named = new File([pasted], `captura_${Date.now()}.png`, { type: pasted.type })
      handleNewFile(named)
    }
    window.addEventListener('paste', handlePaste)
    return () => window.removeEventListener('paste', handlePaste)
  }, [active, handleNewFile])

  // --- Derived filtering state (shared by stage overlay and inspector) ---
  const plates = useMemo(() => result?.plates ?? [], [result])

  const counts = useMemo(
    () => ({
      total: plates.length,
      valid: plates.filter((p) => p.is_valid_peru).length,
      special: plates.filter((p) => p.special_prefix_detected).length,
    }),
    [plates],
  )

  const showSearch = counts.total >= 4
  const showFilters = counts.total >= 2 && (counts.special > 0 || counts.valid < counts.total)
  const effectiveFilter = showFilters ? filter : 'all'
  const effectiveQuery = showSearch ? query.trim().toLowerCase() : ''

  const entries: PlateEntry[] = useMemo(() => {
    return plates
      .map((plate, index) => ({ plate, index }))
      .filter(({ plate }) => {
        if (effectiveFilter === 'valid' && !plate.is_valid_peru) return false
        if (effectiveFilter === 'special' && !plate.special_prefix_detected) return false
        if (!effectiveQuery) return true
        const haystack = [
          plate.plate,
          plate.raw_ocr,
          plate.vehicle_category,
          plate.visual_color,
          plate.registry_zone,
          plate.format_code,
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase()
        return haystack.includes(effectiveQuery)
      })
  }, [plates, effectiveFilter, effectiveQuery])

  // Keep a visible entry selected when filters hide the current one.
  useEffect(() => {
    if (!result || entries.length === 0) return
    if (!entries.some((e) => e.index === selectedIndex)) {
      setSelectedIndex(entries[0].index)
    }
  }, [result, entries, selectedIndex])

  const selectPlate = useCallback(
    (index: number, opts?: { clearFilterIfHidden?: boolean }) => {
      if (index < 0 || index >= plates.length) return
      if (opts?.clearFilterIfHidden) {
        const isVisible = entries.some((e) => e.index === index)
        if (!isVisible) {
          setFilter('all')
          setQuery('')
        }
      }
      setSelectedIndex(index)
    },
    [plates.length, entries],
  )

  // Keyboard shortcuts (ArrowUp / ArrowDown navigate readings).
  useEffect(() => {
    if (!active) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      const tag = (document.activeElement as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (entries.length <= 1) return
      e.preventDefault()
      const curPos = entries.findIndex((item) => item.index === selectedIndex)
      const delta = e.key === 'ArrowDown' ? 1 : -1
      const nextPos = curPos === -1 ? 0 : (curPos + delta + entries.length) % entries.length
      selectPlate(entries[nextPos].index)
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [active, entries, selectedIndex, selectPlate])

  // --- Parameter handlers (re-run automatically on change) ---
  const handleSliderValueChange = (value: number) => {
    onParamsChange({ ...params, minConfidence: value })
  }

  const handleSliderCommit = (value: number) => {
    const next = { ...params, minConfidence: value }
    onParamsChange(next)
    if (file) void analyze(file, { params: next })
  }

  const handleTogglePeru = (checked: boolean) => {
    const next = { ...params, applyPeruCorrection: checked }
    onParamsChange(next)
    if (file) void analyze(file, { params: next })
  }

  const handleRerun = () => {
    if (file) void analyze(file)
  }

  // --- Viewer toolbar handlers ---
  const stepZoom = (direction: number) => {
    const curIdx = ZOOM_STEPS.findIndex((z) => z >= zoom - 0.01)
    const baseIdx = curIdx === -1 ? 0 : curIdx
    const nextIdx = Math.max(0, Math.min(ZOOM_STEPS.length - 1, baseIdx + direction))
    setZoom(ZOOM_STEPS[nextIdx])
  }

  const handleDownload = () => {
    if (!result) return
    const dataUri = result.annotated_image_base64
    const baseName = (result.filename || 'placa').replace(/\.[^.]+$/, '')
    if (dataUri) {
      const a = document.createElement('a')
      a.href = dataUri
      a.download = `${baseName}_anotada.jpg`
      a.click()
      toast.success('Imagen anotada descargada')
    } else if (originalUrl) {
      const a = document.createElement('a')
      a.href = originalUrl
      a.download = result.filename || 'imagen.jpg'
      a.click()
    }
  }

  const metricsText = loading
    ? 'Analizando...'
    : result
      ? `${result.image_width}×${result.image_height}px · ${result.processing_ms.toFixed(0)} ms`
      : ''

  return (
    <div className="h-full overflow-y-auto lg:overflow-hidden">
      <div className="grid min-h-full grid-cols-1 lg:h-full lg:min-h-0 lg:grid-cols-[minmax(0,1fr)_430px]">
        {/* Stage column */}
        <section className="flex min-h-[62vh] flex-col gap-3 p-3 sm:p-4 lg:min-h-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2.5">
              <span className="truncate font-mono text-xs font-medium text-fg">
                {file ? (result?.filename ?? file.name) : 'Sin archivo cargado'}
              </span>
              <span className="shrink-0 font-mono text-[11px] text-subtle">{metricsText}</span>
            </div>

            {file ? (
              <div className="flex flex-wrap items-center gap-2">
                {result ? (
                  <>
                    <Segmented>
                      {(
                        [
                          ['interactive', 'Interactiva'],
                          ['annotated', 'Anotada'],
                          ['original', 'Original'],
                        ] as const
                      ).map(([mode, label]) => (
                        <SegButton
                          key={mode}
                          active={viewMode === mode}
                          onClick={() => setViewMode(mode)}
                        >
                          {label}
                        </SegButton>
                      ))}
                    </Segmented>

                    <Segmented>
                      <SegButton
                        active={false}
                        onClick={() => stepZoom(-1)}
                        disabled={zoom <= ZOOM_STEPS[0]}
                        title="Alejar"
                        aria-label="Alejar"
                        iconOnly
                      >
                        <Minus size={13} />
                      </SegButton>
                      <SegButton
                        active={false}
                        onClick={() => setZoom(1)}
                        title="Ajustar imagen a la vista"
                        aria-label="Ajustar imagen a la vista"
                        mono
                      >
                        {zoom === 1 ? 'Ajustar' : `${Math.round(zoom * 100)}%`}
                      </SegButton>
                      <SegButton
                        active={false}
                        onClick={() => stepZoom(1)}
                        disabled={zoom >= ZOOM_STEPS[ZOOM_STEPS.length - 1]}
                        title="Acercar"
                        aria-label="Acercar"
                        iconOnly
                      >
                        <Plus size={13} />
                      </SegButton>
                    </Segmented>
                  </>
                ) : null}

                {result ? (
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={handleDownload}
                    title="Descargar imagen anotada (JPEG)"
                  >
                    <Download size={13} />
                    <span>Descargar</span>
                  </Button>
                ) : null}

                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={openFileDialog}
                  title="Cargar otra imagen"
                >
                  <FolderOpen size={13} />
                  <span>Cambiar</span>
                </Button>
              </div>
            ) : null}
          </div>

          {error ? (
            <div
              role="alert"
              className="rounded-lg border border-brand/40 bg-brand/10 px-3 py-2 text-xs text-red-200"
            >
              Error al analizar la imagen: {error}
            </div>
          ) : null}

          {file && originalUrl ? (
            <div className="relative min-h-0 flex-1">
              <ImageStage
                result={result}
                originalUrl={originalUrl}
                viewMode={viewMode}
                zoom={zoom}
                loading={loading}
                selectedIndex={selectedIndex}
                hoveredIndex={hoveredIndex}
                visibleIndices={entries.map((e) => e.index)}
                onHover={setHoveredIndex}
                onSelect={(idx) => selectPlate(idx, { clearFilterIfHidden: true })}
              />
            </div>
          ) : (
            <div
              role="button"
              tabIndex={0}
              aria-label="Subir imagen de vehículo"
              onClick={openFileDialog}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  openFileDialog()
                }
              }}
              className={cn(
                'canvas-grid flex min-h-[55vh] flex-1 cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-line px-6 py-10 text-center transition-colors hover:border-line/80 hover:bg-panel/40 focus-visible:ring-2 focus-visible:ring-info/40 focus-visible:outline-none lg:min-h-0',
                isDragging && 'border-brand/70 bg-brand/5',
              )}
            >
              <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-line bg-panel2 text-muted">
                <Upload size={22} />
              </div>
              <p className="text-sm font-medium text-fg">
                Arrastra una imagen de vehículo o selecciónala
              </p>
              <p className="text-xs text-muted">
                JPG, PNG, WEBP · Pega desde el portapapeles con{' '}
                <kbd className="rounded border border-line bg-panel2 px-1 py-0.5 font-mono text-[10px] text-fg">
                  Ctrl
                </kbd>
                +
                <kbd className="rounded border border-line bg-panel2 px-1 py-0.5 font-mono text-[10px] text-fg">
                  V
                </kbd>
              </p>
              <Button
                type="button"
                className="mt-1"
                onClick={(e) => {
                  e.stopPropagation()
                  openFileDialog()
                }}
              >
                <ImagePlus size={15} />
                <span>Seleccionar imagen</span>
              </Button>
            </div>
          )}

          <input
            ref={inputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              const selected = e.target.files?.[0]
              if (selected) handleNewFile(selected)
              e.target.value = ''
            }}
          />
        </section>

        {/* Inspector column */}
        <PlateInspector
          result={result}
          entries={entries}
          loading={loading}
          hasFile={Boolean(file)}
          params={params}
          onSliderValueChange={handleSliderValueChange}
          onSliderCommit={handleSliderCommit}
          onTogglePeru={handleTogglePeru}
          onRerun={handleRerun}
          selectedIndex={selectedIndex}
          hoveredIndex={hoveredIndex}
          onSelect={selectPlate}
          onHover={setHoveredIndex}
          showSearch={showSearch}
          showFilters={showFilters}
          filter={effectiveFilter}
          query={query}
          counts={counts}
          onFilterChange={(next) => {
            setFilter(next)
            setQuery('')
          }}
          onQueryChange={setQuery}
          onResetFilters={() => {
            setFilter('all')
            setQuery('')
          }}
          modelLabel={modelLabel}
        />
      </div>

      {isDragging ? <GlobalDropOverlay mode="single" /> : null}
    </div>
  )
}

function Segmented({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-0.5 rounded-lg border border-line bg-panel2 p-0.5">
      {children}
    </div>
  )
}

function SegButton({
  children,
  active,
  onClick,
  disabled,
  title,
  mono,
  iconOnly,
  'aria-label': ariaLabel,
}: {
  children: ReactNode
  active: boolean
  onClick: () => void
  disabled?: boolean
  title?: string
  mono?: boolean
  iconOnly?: boolean
  'aria-label'?: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={ariaLabel}
      className={cn(
        'inline-flex h-7 cursor-pointer items-center justify-center rounded-md px-2.5 text-xs font-medium transition-colors disabled:cursor-default disabled:opacity-35',
        iconOnly && 'w-7 px-0',
        mono && 'min-w-[56px] font-mono tabular-nums',
        active ? 'bg-elevated text-fg shadow-sm' : 'text-muted hover:text-fg',
      )}
    >
      {children}
    </button>
  )
}
