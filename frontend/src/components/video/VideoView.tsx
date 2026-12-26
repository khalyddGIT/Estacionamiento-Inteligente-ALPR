import { Film, Video } from 'lucide-react'
import { useRef, useState } from 'react'

import { api } from '../../api/client'
import type { InferenceParams, VideoRecognitionResponse } from '../../api/types'
import { useGlobalDrop } from '../../hooks/useGlobalDrop'
import { cn, pct } from '../../lib/utils'
import { GlobalDropOverlay } from '../GlobalDropOverlay'
import { MetricsStrip } from '../MetricsStrip'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'

interface VideoViewProps {
  active: boolean
  params: InferenceParams
  onRecognized: () => void
}

const FPS_OPTIONS = [2, 4, 6, 10]

export function VideoView({ active, params, onRecognized }: VideoViewProps) {
  const [result, setResult] = useState<VideoRecognitionResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sampleFps, setSampleFps] = useState(4)
  const inputRef = useRef<HTMLInputElement>(null)

  const openFileDialog = () => inputRef.current?.click()

  const analyzeVideo = async (file: File) => {
    setError(null)
    setResult(null)
    setLoading(true)
    try {
      const data = await api.recognizeVideo(file, params, sampleFps)
      setResult(data)
      onRecognized()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error desconocido')
    } finally {
      setLoading(false)
    }
  }

  const isDragging = useGlobalDrop('video', active, (files) => {
    const vid = files.find((f) => f.type.startsWith('video/')) ?? files[0]
    if (vid) void analyzeVideo(vid)
  })

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-7xl space-y-5 p-4 sm:p-6">
        {/* Toolbar */}
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-fg">Análisis de video</h1>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-muted">
              Consolida lecturas por votación ponderada de confianza y nitidez entre fotogramas.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-lg border border-line bg-panel2 px-2.5 py-1.5 font-mono text-[11px] text-muted">
              Umbral {params.minConfidence.toFixed(2)} · Perú {params.applyPeruCorrection ? 'sí' : 'no'}
            </span>
            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-line bg-panel2 px-3 py-1.5 text-xs text-muted">
              <span>Muestreo</span>
              <select
                value={sampleFps}
                onChange={(e) => setSampleFps(Number(e.target.value))}
                className="cursor-pointer bg-transparent font-mono text-xs font-medium text-fg outline-none"
                aria-label="Fotogramas por segundo a analizar"
              >
                {FPS_OPTIONS.map((fps) => (
                  <option key={fps} value={fps} className="bg-panel text-fg">
                    {fps} FPS
                  </option>
                ))}
              </select>
            </label>
            <input
              ref={inputRef}
              type="file"
              accept="video/*"
              className="hidden"
              onChange={(e) => {
                const selected = e.target.files?.[0]
                if (selected) void analyzeVideo(selected)
                e.target.value = ''
              }}
            />
            <Button type="button" onClick={openFileDialog}>
              <Video size={15} />
              <span>Seleccionar video</span>
            </Button>
          </div>
        </div>

        {/* Dropzone */}
        <div
          role="button"
          tabIndex={0}
          aria-label="Arrastrar video"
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
          <Film size={14} className="shrink-0 text-subtle" />
          <span>
            Suelta aquí un archivo de video (MP4, AVI, MOV, MKV) para ejecutar votación
            multi-frame.
          </span>
        </div>

        {loading ? (
          <div
            className="flex items-center gap-2.5 rounded-xl border border-line bg-panel px-4 py-3 text-xs text-muted"
            aria-live="polite"
          >
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-brand-strong" />
            <span>Extrayendo fotogramas y consolidando lecturas...</span>
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="rounded-xl border border-brand/40 bg-brand/10 px-4 py-3 text-xs text-red-200"
          >
            Error procesando video: {error}
          </div>
        ) : null}

        {result ? (
          <div className="space-y-5">
            <MetricsStrip
              items={[
                { label: 'Duración', value: `${result.duration_sec.toFixed(1)} s` },
                { label: 'Fotogramas analizados', value: result.frames_analyzed },
                {
                  label: 'Placas únicas',
                  value: result.unique_plates.length,
                  tone: 'ok',
                },
                {
                  label: 'Tiempo proceso',
                  value: `${(result.processing_ms / 1000).toFixed(2)} s`,
                },
              ]}
            />

            {result.unique_plates.length === 0 ? (
              <p className="rounded-xl border border-line-soft bg-panel px-4 py-5 text-xs text-muted">
                No se detectaron placas en los fotogramas analizados.
              </p>
            ) : (
              <div className="space-y-3">
                {result.unique_plates.map((item) => (
                  <article
                    key={item.plate}
                    className="grid gap-4 rounded-xl border border-line-soft bg-panel p-4 md:grid-cols-[220px_minmax(0,1fr)]"
                  >
                    <div className="flex aspect-video w-full items-center justify-center overflow-hidden rounded-lg border border-line-soft bg-black/50 md:aspect-auto md:h-full md:min-h-[150px]">
                      {item.best_frame_base64 ? (
                        <img
                          src={item.best_frame_base64}
                          alt={`Cuadro de ${item.plate}`}
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <span className="text-[11px] text-subtle">Sin cuadro</span>
                      )}
                    </div>

                    <div className="min-w-0 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-lg leading-none font-bold tracking-wider text-fg">
                            {item.plate}
                          </span>
                          {item.is_valid_peru ? (
                            <Badge variant="valid">Válida · {item.format_code}</Badge>
                          ) : (
                            <Badge variant="invalid">No estándar</Badge>
                          )}
                        </div>
                        {item.best_crop_base64 ? (
                          <img
                            src={item.best_crop_base64}
                            alt={`Recorte de ${item.plate}`}
                            className="h-9 w-auto max-w-[160px] rounded border border-line bg-black/40 object-contain"
                          />
                        ) : null}
                      </div>

                      <dl className="grid grid-cols-[140px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[12.5px] leading-snug">
                        <dt className="text-muted">Categoría</dt>
                        <dd className="min-w-0 break-words">{item.vehicle_category || '—'}</dd>
                        <dt className="text-muted">Zona SUNARP</dt>
                        <dd className="min-w-0 break-words">{item.registry_zone || '—'}</dd>
                        <dt className="text-muted">Apariciones / Consenso</dt>
                        <dd className="font-mono text-xs">
                          {item.appearances} frames · {pct(item.weighted_confidence)}
                        </dd>
                        <dt className="text-muted">Ventana temporal</dt>
                        <dd className="font-mono text-xs">
                          {item.first_seen_sec.toFixed(1)}s – {item.last_seen_sec.toFixed(1)}s
                        </dd>
                      </dl>

                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(item.raw_votes).map(([text, count]) => (
                          <span
                            key={text}
                            className="rounded-md border border-line bg-panel2 px-2 py-0.5 font-mono text-[11px] text-muted"
                          >
                            {text} <span className="opacity-60">({count})</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </div>
        ) : null}
      </div>

      {isDragging ? <GlobalDropOverlay mode="video" /> : null}
    </div>
  )
}
