import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, Search, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { api } from '../../api/client'
import type { HistoryEntry } from '../../api/types'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Input } from '../ui/input'

function formatTime(timestamp: string): string {
  const dt = new Date(timestamp)
  return Number.isNaN(dt.getTime()) ? timestamp : dt.toLocaleTimeString()
}

export function HistoryView() {
  const queryClient = useQueryClient()
  const [query, setQuery] = useState('')

  const { data: rows = [], isFetching, isError, refetch } = useQuery<HistoryEntry[]>({
    queryKey: ['history'],
    queryFn: api.history,
    retry: 1,
  })

  const clearMutation = useMutation({
    mutationFn: api.clearHistory,
    onSuccess: () => {
      setQuery('')
      queryClient.invalidateQueries({ queryKey: ['history'] })
      toast.success('Historial limpiado')
    },
    onError: () => toast.error('No se pudo limpiar el historial'),
  })

  const q = query.trim().toLowerCase()
  const filtered = q
    ? rows.filter((r) =>
        [r.source_type, r.filename, ...(r.plates ?? [])].join(' ').toLowerCase().includes(q),
      )
    : rows

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-7xl space-y-5 p-4 sm:p-6">
        {/* Toolbar */}
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-fg">Historial de sesión</h1>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-muted">
              Registro en memoria de las lecturas realizadas desde el inicio del servicio.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full sm:w-60">
              <Search
                size={13}
                className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-subtle"
              />
              <Input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Filtrar placa o archivo..."
                autoComplete="off"
                aria-label="Filtrar historial por placa, archivo u origen"
                className="pl-8 text-xs"
              />
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={() => void refetch()}
              disabled={isFetching}
            >
              <RefreshCw size={14} className={isFetching ? 'animate-spin' : undefined} />
              <span>Actualizar</span>
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => clearMutation.mutate()}
              disabled={rows.length === 0 || clearMutation.isPending}
              className="text-red-300 hover:bg-brand/10 hover:text-red-200"
            >
              <Trash2 size={14} />
              <span>Limpiar</span>
            </Button>
          </div>
        </div>

        {isError ? (
          <div
            role="alert"
            className="rounded-xl border border-brand/40 bg-brand/10 px-4 py-3 text-xs text-red-200"
          >
            No se pudo conectar con el servidor para cargar el historial.
          </div>
        ) : null}

        {/* Table */}
        <div className="overflow-hidden rounded-xl border border-line-soft bg-panel">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-panel2 text-[11px] tracking-wider text-muted uppercase">
                <tr>
                  <th className="px-4 py-3 font-medium">Hora</th>
                  <th className="px-4 py-3 font-medium">Origen</th>
                  <th className="px-4 py-3 font-medium">Archivo</th>
                  <th className="px-4 py-3 font-medium">Placas</th>
                  <th className="px-4 py-3 text-right font-medium">Válidas PE</th>
                  <th className="px-4 py-3 text-right font-medium">Latencia</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? (
                  <tr className="border-t border-line-soft">
                    <td colSpan={6} className="px-4 py-10 text-center text-xs text-muted">
                      Sin lecturas registradas todavía.
                    </td>
                  </tr>
                ) : filtered.length === 0 ? (
                  <tr className="border-t border-line-soft">
                    <td colSpan={6} className="px-4 py-10 text-center text-xs text-muted">
                      Sin registros que coincidan con &quot;{query}&quot;.
                    </td>
                  </tr>
                ) : (
                  filtered.map((row) => (
                    <tr
                      key={row.id}
                      className="border-t border-line-soft transition-colors hover:bg-panel2/40"
                    >
                      <td className="px-4 py-3 font-mono text-xs whitespace-nowrap text-muted">
                        {formatTime(row.timestamp)}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant="outline">{row.source_type}</Badge>
                      </td>
                      <td
                        className="max-w-[280px] truncate px-4 py-3 font-mono text-xs text-fg"
                        title={row.filename}
                      >
                        {row.filename}
                      </td>
                      <td className="px-4 py-3">
                        {row.plates.length ? (
                          <div className="flex flex-wrap gap-1.5">
                            {row.plates.map((plate, idx) => (
                              <span
                                key={`${row.id}-${plate}-${idx}`}
                                className="rounded-md border border-line bg-panel2 px-1.5 py-0.5 font-mono text-[11px] text-fg"
                              >
                                {plate}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-xs text-muted">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-xs tabular-nums">
                        {row.valid_count}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-xs whitespace-nowrap text-muted tabular-nums">
                        {row.processing_ms.toFixed(0)} ms
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}
