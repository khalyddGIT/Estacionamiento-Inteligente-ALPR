export interface BoundingBox {
  x1: number
  y1: number
  x2: number
  y2: number
  width: number
  height: number
}

export interface PlateDetection {
  plate: string
  raw_ocr: string
  is_valid_peru: boolean
  format_code: string
  vehicle_category: string
  registry_zone: string | null
  visual_color: string | null
  special_prefix_detected: boolean
  corrections: string[]
  detection_confidence: number
  ocr_confidence: number
  combined_confidence: number
  sharpness: number
  bbox: BoundingBox
  crop_base64: string | null
}

export interface ImageRecognitionResponse {
  id: string
  timestamp: string
  filename: string
  image_width: number
  image_height: number
  processing_ms: number
  total_detected: number
  plates: PlateDetection[]
  annotated_image_base64: string | null
}

export interface BatchImageRecognitionResponse {
  total_images: number
  total_plates: number
  total_processing_ms: number
  results: ImageRecognitionResponse[]
}

export interface VideoPlateSummary {
  plate: string
  raw_votes: Record<string, number>
  is_valid_peru: boolean
  format_code: string
  vehicle_category: string
  registry_zone: string | null
  corrections: string[]
  appearances: number
  weighted_confidence: number
  best_frame_index: number
  first_seen_sec: number
  last_seen_sec: number
  best_crop_base64: string | null
  best_frame_base64: string | null
}

export interface VideoRecognitionResponse {
  id: string
  timestamp: string
  filename: string
  duration_sec: number
  source_fps: number
  sample_fps: number
  frames_analyzed: number
  processing_ms: number
  unique_plates: VideoPlateSummary[]
}

export interface HealthResponse {
  status: string
  detector_model: string
  ocr_model: string
  engine_loaded: boolean
  country_profile: string
}

export interface HistoryEntry {
  id: string
  timestamp: string
  source_type: string
  filename: string
  plates: string[]
  processing_ms: number
  valid_count: number
}

export interface InferenceParams {
  minConfidence: number
  applyPeruCorrection: boolean
}
