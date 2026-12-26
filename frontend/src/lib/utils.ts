import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function pct(value: number): string {
  return `${Math.round((Number(value) || 0) * 100)}%`
}

export function shortCategoryLabel(category: string | null | undefined): string {
  const text = String(category ?? '').trim()
  if (!text) return '—'
  return text.replace(/\s*\([^)]*\)\s*/g, ' ').replace(/\s+/g, ' ').trim()
}

export async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // fall back below
  }
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
    return true
  } catch {
    return false
  }
}

export function downloadBlob(content: BlobPart, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

// --- Peruvian plate color swatch parsing ---

const PLATE_COLOR_MAP: Record<string, string> = {
  blanco: '#ffffff',
  blanca: '#ffffff',
  amarillo: '#facc15',
  amarilla: '#facc15',
  azul: '#38bdf8',
  rojo: '#dc2626',
  roja: '#dc2626',
  verde: '#15803d',
  naranja: '#f97316',
  negro: '#181a1f',
  negra: '#181a1f',
}

const PLATE_INK_MAP: Record<string, string> = {
  negro: '#181a1f',
  blanco: '#ffffff',
  rojo: '#b91c1c',
  azul: '#1d4ed8',
}

export interface PlateVisualColors {
  bg: string
  stripe: string | null
  ink: string
}

export function parsePlateVisualColors(visualColor: string | null | undefined): PlateVisualColors | null {
  const raw = String(visualColor ?? '').trim()
  if (!raw) return null

  const parts = raw
    .split('·')
    .map((p) => p.trim().toLowerCase())
    .filter(Boolean)

  if (!parts.length) return null

  const bgKey = parts[0].split(/\s+/)[0]
  const bg = PLATE_COLOR_MAP[bgKey] ?? '#f0f0ed'
  let stripe: string | null = null
  let ink = '#181a1f'

  for (let i = 1; i < parts.length; i += 1) {
    const seg = parts[i]
    if (seg.startsWith('franja ')) {
      const colorWord = seg.slice(7).trim().split(/\s+/)[0]
      stripe = PLATE_COLOR_MAP[colorWord] ?? null
    } else if (seg.startsWith('texto ')) {
      const colorWord = seg.slice(6).trim().split(/\s+/)[0]
      ink = PLATE_INK_MAP[colorWord] ?? '#181a1f'
    }
  }

  return { bg, stripe, ink }
}
