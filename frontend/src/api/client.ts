import type {
  BatchImageRecognitionResponse,
  HealthResponse,
  HistoryEntry,
  ImageRecognitionResponse,
  InferenceParams,
  VideoRecognitionResponse,
} from './types'

async function toError(res: Response): Promise<Error> {
  let detail: unknown
  try {
    const data = (await res.json()) as { detail?: unknown }
    detail = data?.detail
  } catch {
    // ignore non-JSON error bodies
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (typeof item === 'object' && item && 'msg' in item ? String(item.msg) : ''))
      .filter(Boolean)
    if (messages.length) return new Error(messages.join('; '))
  }
  if (typeof detail === 'string' && detail) return new Error(detail)
  return new Error(`Error HTTP ${res.status}`)
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    throw new Error('No se pudo conectar con el servidor local.')
  }
  if (!res.ok) throw await toError(res)
  return (await res.json()) as T
}

function inferenceQuery(params: InferenceParams, extra?: Record<string, string | number | boolean>) {
  return new URLSearchParams({
    min_confidence: String(params.minConfidence),
    apply_peru_correction: String(params.applyPeruCorrection),
    ...(extra
      ? Object.fromEntries(Object.entries(extra).map(([k, v]) => [k, String(v)]))
      : {}),
  })
}

export const api = {
  health: () => request<HealthResponse>('/api/health'),

  history: () => request<HistoryEntry[]>('/api/history'),

  clearHistory: async () => {
    await fetch('/api/history', { method: 'DELETE' })
  },

  recognizeImage: (file: File, params: InferenceParams) => {
    const form = new FormData()
    form.append('file', file)
    const qs = inferenceQuery(params, { include_annotated: true, include_crops: true })
    return request<ImageRecognitionResponse>(`/api/recognize/image?${qs}`, {
      method: 'POST',
      body: form,
    })
  },

  recognizeBatch: (files: File[], params: InferenceParams) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    const qs = inferenceQuery(params, { include_annotated: true })
    return request<BatchImageRecognitionResponse>(`/api/recognize/batch?${qs}`, {
      method: 'POST',
      body: form,
    })
  },

  recognizeVideo: (file: File, params: InferenceParams, sampleFps: number) => {
    const form = new FormData()
    form.append('file', file)
    const qs = inferenceQuery(params, { sample_fps: sampleFps })
    return request<VideoRecognitionResponse>(`/api/recognize/video?${qs}`, {
      method: 'POST',
      body: form,
    })
  },
}
