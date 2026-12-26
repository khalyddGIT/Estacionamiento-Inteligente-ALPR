import { Upload } from 'lucide-react'

import type { DropMode } from '../hooks/useGlobalDrop'

const COPY: Record<DropMode, { title: string; sub: string }> = {
  single: {
    title: 'Suelta la imagen para analizar',
    sub: 'Detección YOLO + OCR + perfil visual MTC',
  },
  batch: {
    title: 'Suelta las imágenes para analizar en lote',
    sub: 'Hasta 50 imágenes con los parámetros activos',
  },
  video: {
    title: 'Suelta el video para consolidar lecturas',
    sub: 'MP4, AVI, MOV o MKV con votación multi-frame',
  },
}

export function GlobalDropOverlay({ mode }: { mode: DropMode }) {
  const copy = COPY[mode]
  return (
    <div
      className="pointer-events-none fixed inset-0 z-[100] flex items-center justify-center bg-bg/80 backdrop-blur-sm"
      aria-hidden="true"
    >
      <div className="flex flex-col items-center gap-3 rounded-2xl border-2 border-dashed border-brand/70 bg-panel px-12 py-9 shadow-2xl">
        <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand/15 text-brand-strong">
          <Upload size={24} />
        </div>
        <p className="text-base font-medium text-fg">{copy.title}</p>
        <p className="text-xs text-muted">{copy.sub}</p>
      </div>
    </div>
  )
}
