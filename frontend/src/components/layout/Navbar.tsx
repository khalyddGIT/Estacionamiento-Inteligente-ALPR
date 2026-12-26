import { Activity, ExternalLink } from 'lucide-react'

import { cn } from '../../lib/utils'
import { TabsList, TabsTrigger } from '../ui/tabs'
import type { HealthResponse } from '../../api/types'

interface NavbarProps {
  health?: HealthResponse
  healthError: boolean
  historyCount: number
}

export function Navbar({ health, healthError, historyCount }: NavbarProps) {
  const ready = Boolean(health?.engine_loaded) && !healthError
  const loading = !health && !healthError

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-line bg-panel/90 px-4 backdrop-blur">
      <div className="flex min-w-0 items-center gap-5">
        <a href="/" className="flex shrink-0 items-center gap-2.5" aria-label="ALPR Perú">
          <span className="flex h-7 w-7 items-center justify-center rounded-md bg-brand font-mono text-[11px] font-bold text-white shadow-sm">
            PE
          </span>
          <span className="hidden text-[15px] font-semibold tracking-tight text-fg sm:inline">
            ALPR Perú
          </span>
        </a>

        <TabsList
          className="flex items-center gap-1 overflow-x-auto"
          aria-label="Vistas"
        >
          {(
            [
              ['single', 'Imagen'],
              ['batch', 'Lote'],
              ['video', 'Video'],
            ] as const
          ).map(([value, label]) => (
            <TabsTrigger
              key={value}
              value={value}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium whitespace-nowrap text-muted transition-colors hover:text-fg data-[state=active]:bg-elevated data-[state=active]:text-fg data-[state=active]:shadow-sm"
            >
              {label}
            </TabsTrigger>
          ))}
          <TabsTrigger
            value="history"
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium whitespace-nowrap text-muted transition-colors hover:text-fg data-[state=active]:bg-elevated data-[state=active]:text-fg data-[state=active]:shadow-sm"
          >
            Historial
            <span className="rounded-full bg-elevated px-1.5 py-0.5 font-mono text-[10px] leading-none text-muted tabular-nums">
              {historyCount}
            </span>
          </TabsTrigger>
        </TabsList>
      </div>

      <div className="flex shrink-0 items-center gap-3">
        <div
          className="flex items-center gap-2 rounded-full border border-line bg-panel2 px-2.5 py-1 text-[11.5px] text-muted"
          title="Estado del motor local"
        >
          <span
            className={cn(
              'h-1.5 w-1.5 rounded-full',
              ready && 'bg-ok shadow-[0_0_8px_rgba(34,197,94,0.7)]',
              loading && 'animate-pulse bg-warn',
              healthError && 'bg-brand-strong',
            )}
            aria-hidden="true"
          />
          <span className="hidden items-center gap-1.5 md:inline-flex">
            <Activity size={11} className="text-subtle" />
            {healthError ? 'Sin conexión' : ready ? 'Motor ONNX activo' : loading ? 'Conectando' : 'Listo'}
          </span>
        </div>

        <a
          href="/docs"
          target="_blank"
          rel="noopener"
          className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-muted transition-colors hover:text-fg"
          title="Documentación OpenAPI"
        >
          <span>API</span>
          <ExternalLink size={12} />
        </a>
      </div>
    </header>
  )
}
