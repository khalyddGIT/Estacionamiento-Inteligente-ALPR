import { Download, FileJson, ImagePlus, Images } from 'lucide-react'
import { useRef, useState } from 'react'

import { api } from '../../api/client'
import type {
  BatchImageRecognitionResponse,
  ImageRecognitionResponse,
  InferenceParams,
} from '../../api/types'
import { useGlobalDrop } from '../../hooks/useGlobalDrop'
import { cn, downloadBlob, pct } from '../../lib/utils'
import { GlobalDropOverlay } from '../GlobalDropOverlay'
import { MetricsStrip } from '../MetricsStrip'
import { PlateDetail } from '../PlateDetail'
import { PlateSwatch } from '../PlateSwatch'
import { Button } from '../ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog'

interface BatchViewProps {
  active: boolean
  params: InferenceParams
  onRecognized: () => void
}

function exportBatchCsv(data: BatchImageRecognitionResponse) {
  const rows: (string | number)[][] = [
    [
      'archivo',
      'placa',
      'ocr_crudo',
      'valida_peru',
      'categoria',
      'color_visual',
      'prefijo_e_reducido',
      'zona_sunarp',
      'conf_det',
      'conf_ocr',
      'tiempo_ms',
    ],
  ]
  data.results.forEach((item) => {
    if (!item.plates.length) {
      rows.push([
        item.filename,
        '',
        '',
        'false',
        '',
        '',
        'false',
        '',
        '',
        '',
        item.processing_ms.toFixed(1),
      ])
    } else {
      item.plates.forEach((p) => {
        rows.push([
          item.filename,
          p.plate,
          p.raw_ocr,
          String(p.is_valid_peru),
          p.vehicle_category,
          p.visual_color ?? '',
          String(Boolean(p.special_prefix_detected)),
          p.registry_zone ?? '',
          p.detection_confidence.toFixed(3),
          p.ocr_confidence.toFixed(3),
          item.processing_ms.toFixed(1),
        ])
      })
    }
  })
  const csv = rows
    .map((row) => row.map((value) => `"${String(value).replaceAll('"', '""')}"`).join(','))
    .join('\n')
  downloadBlob(csv, 'lote_alpr_peru.csv', 'text/csv;charset=utf-8;')
}

function exportBatchJson(data: BatchImageRecognitionResponse) {
  const stripped = {
    ...data,
    results: data.results.map((r) => ({
      ...r,
      annotated_image_base64: undefined,
      plates: r.plates.map((p) => ({ ...p, crop_base64: undefined })),
    })),
  }
  downloadBlob(JSON.stringify(stripped, null, 2), 'lote_alpr_peru.json', 'application/json')
}

export function BatchView({ active, params, onRecognized }: BatchViewProps) {
  const [result, setResult] = useState<BatchImageRecognitionResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [progressText, setProgressText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<ImageRecognitionResponse | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const openFileDialog = () => inputRef.current?.click()

  const analyzeBatch = async (incoming: File[]) => {
    const files = incoming.filter((f) => f.type.startsWith('image/') || /\.(jpe?g|png|webp|bmp|tiff)$/i.test(f.name))
    if (!files.length) return
    setError(null)
    setResult(null)
    setLoading(true)
    setProgressText(`Analizando ${files.length} imagen(es)...`)
    try {
      const data = await api.recognizeBatch(files, params)
      setResult(data)
      onRecognized()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error desconocido')
    } finally {
      setLoading(false)
    }
  }

  const isDragging = useGlobalDrop('batch', active, (files) => {
    void analyzeBatch(files)
  })

  const validTotal = result
    ? result.results.reduce(
        (acc, item) => acc + item.plates.filter((p) => p.is_valid_peru).length,
        0,
      )
    : 0

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-7xl space-y-5 p-4 sm:p-6">
        {/* Toolbar */}
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="min-w-0 flex-1">
            <h1 className="text-xl font-semibold tracking-tight text-fg">Pruebas en lote</h1>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-muted">
              Evalúa múltiples imágenes con los parámetros activos y exporta las métricas. Haz
              clic en una tarjeta para inspeccionarla.
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <span className="rounded-lg border border-line bg-panel2 px-2.5 py-1.5 font-mono text-[11px] text-muted">
              Umbral {params.minConfidence.toFixed(2)} · Perú {params.applyPeruCorrection ? 'sí' : 'no'}
            </span>
            <input
              ref={inputRef}
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => {
                const files = Array.from(e.target.files ?? [])
                if (files.length) void analyzeBatch(files)
                e.target.value = ''
              }}
            />
            <Button type="button" onClick={openFileDialog}>
              <ImagePlus size={15} />
              <span>Seleccionar imágenes</span>
            </Button>
            {result ? (
              <>
                <Button type="button" variant="secondary" onClick={() => exportBatchCsv(result)}>
                  <Download size={14} />
                  <span>Exportar CSV</span>
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => exportBatchJson(result)}
                >
                  <FileJson size={14} />
                  <span>Exportar JSON</span>
                </Button>
              </>
            ) : null}
          </div>
        </div>

        {/* Dropzone */}
        <div
          role="button"
          tabIndex={0}
          aria-label="Arrastrar varias imágenes"
          onClick={openFileDialog}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault()
              openFileDialog()
            }
          }}
          className={cn(
            'flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-line bg-panel/40 px-4 py-4 text-center text-xs text-muted transition-colors hover:border-line/80 hover:bg-panel/70 focus-visible:ring-2 focus-visible:ring-info/40 focus-visible:outline-none',
            isDragging && 'border-brand/70 bg-brand/5',
          )}
        >
          <Images size={14} className="shrink-0 text-subtle" />
          <span>
            Suelta aquí un conjunto de fotos (hasta 50 imágenes por lote) o haz clic para elegir
            archivos.
          </span>
        </div>

        {/* Status */}
        {loading ? (
          <div
            className="flex items-center gap-2.5 rounded-xl border border-line bg-panel px-4 py-3 text-xs text-muted"
            aria-live="polite"
          >
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-brand-strong" />
            <span>{progressText}</span>
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="rounded-xl border border-brand/40 bg-brand/10 px-4 py-3 text-xs text-red-200"
          >
            Error procesando lote: {error}
          </div>
        ) : null}

        {/* Results */}
        {result ? (
          <div className="space-y-5">
            <MetricsStrip
              items={[
                { label: 'Imágenes', value: result.total_images },
                { label: 'Placas detectadas', value: result.total_plates },
                { label: 'Válidas Perú', value: validTotal, tone: 'ok' },
                { label: 'Tiempo total', value: `${result.total_processing_ms.toFixed(0)} ms` },
              ]}
            />

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {result.results.map((item, idx) => (
                <button
                  key={`${item.id}-${idx}`}
                  type="button"
                  onClick={() => setSelected(item)}
                  aria-label={`Inspeccionar ${item.filename}`}
                  className="group flex cursor-pointer flex-col overflow-hidden rounded-xl border border-line-soft bg-panel text-left transition-colors hover:border-line hover:bg-panel2/60 focus-visible:ring-2 focus-visible:ring-info/40 focus-visible:outline-none"
                >
                  <div className="flex aspect-[16/10] w-full items-center justify-center overflow-hidden border-b border-line-soft bg-black/40">
                    {item.annotated_image_base64 ? (
                      <img
                        src={item.annotated_image_base64}
                        alt={item.filename}
                        loading="lazy"
                        className="h-full w-full object-contain transition-transform duration-300 group-hover:scale-[1.02]"
                      />
                    ) : null}
                  </div>
                  <div className="space-y-2 p-3">
                    <span
                      className="block truncate font-mono text-xs font-medium text-fg"
                      title={item.filename}
                    >
                      {item.filename}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {item.plates.length ? (
                        item.plates.map((p, plateIdx) => (
                          <span
                            key={plateIdx}
                            className={cn(
                              'inline-flex items-center gap-1.5 rounded-md border px-1.5 py-0.5 font-mono text-[11px]',
                              p.is_valid_peru
                                ? 'border-line bg-panel2 text-fg'
                                : 'border-brand/30 bg-brand/10 text-red-300',
                            )}
                          >
                            <PlateSwatch visualColor={p.visual_color} />
                            <span>{p.plate}</span>
                            <span className="opacity-60">{pct(p.ocr_confidence)}</span>
                          </span>
                        ))
                      ) : (
                        <span className="text-[11px] text-muted">Sin detecciones</span>
                      )}
                    </div>
                    <span className="block font-mono text-[11px] text-subtle">
                      {item.image_width}×{item.image_height}px · {item.processing_ms.toFixed(0)} ms
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </div>

      {/* Batch item detail dialog */}
      <Dialog
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open) setSelected(null)
        }}
      >
        <DialogContent className="max-w-5xl">
          <div className="border-b border-line-soft px-5 py-4 pr-14">
            <DialogTitle className="truncate font-mono text-sm">
              {selected?.filename ?? ''}
            </DialogTitle>
            <DialogDescription className="mt-0.5 font-mono text-[11px]">
              {selected
                ? `${selected.image_width}×${selected.image_height}px · ${selected.processing_ms.toFixed(0)} ms`
                : ''}
            </DialogDescription>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">
            {selected ? (
              <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,350px)]">
                <div className="canvas-grid flex items-center justify-center self-start rounded-xl border border-line bg-black/40 p-2 md:sticky md:top-0">
                  {selected.annotated_image_base64 ? (
                    <img
                      src={selected.annotated_image_base64}
                      alt={`Vista previa anotada de ${selected.filename}`}
                      className="max-h-[68vh] w-full rounded-lg object-contain"
                    />
                  ) : (
                    <p className="p-8 text-xs text-muted">Sin imagen anotada disponible.</p>
                  )}
                </div>
                <div className="space-y-3">
                  {selected.plates.length ? (
                    selected.plates.map((plate, idx) => (
                      <div
                        key={idx}
                        className="rounded-xl border border-line-soft bg-panel2/60 p-3"
                      >
                        <PlateDetail
                          plate={plate}
                          index={idx}
                          showIndexBadge={selected.plates.length > 1}
                        />
                      </div>
                    ))
                  ) : (
                    <p className="rounded-xl border border-line-soft bg-panel2/60 p-4 text-xs text-muted">
                      No se detectaron placas en esta imagen.
                    </p>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </DialogContent>
      </Dialog>

      {isDragging ? <GlobalDropOverlay mode="batch" /> : null}
    </div>
  )
}
