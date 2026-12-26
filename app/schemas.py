"""Esquemas Pydantic para la API REST del módulo ALPR."""

from __future__ import annotations

from pydantic import BaseModel, Field


class BoundingBoxSchema(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int
    width: int
    height: int


class PlateDetectionSchema(BaseModel):
    plate: str = Field(..., description="Placa formateada y normalizada para Perú (ej. ABC-123)")
    raw_ocr: str = Field(..., description="Lectura cruda devuelta por el modelo OCR")
    is_valid_peru: bool = Field(..., description="Si cumple un formato oficial MTC/SUNARP")
    format_code: str = Field(..., description="Código del formato peruano reconocido")
    vehicle_category: str = Field(..., description="Categoría estimada según normativa peruana")
    registry_zone: str | None = Field(None, description="Zona registral SUNARP inferida")
    visual_color: str | None = Field(
        None, description="Perfil visual de color MTC (fondo, franja, tinta)"
    )
    special_prefix_detected: bool = Field(
        False, description="Si se detectó geométricamente el prefijo E reducido"
    )
    corrections: list[str] = Field(default_factory=list, description="Correcciones OCR aplicadas")
    detection_confidence: float = Field(..., ge=0.0, le=1.0)
    ocr_confidence: float = Field(..., ge=0.0, le=1.0)
    combined_confidence: float = Field(..., ge=0.0, le=1.0)
    sharpness: float = Field(..., description="Índice de nitidez del recorte (varianza Laplaciano)")
    bbox: BoundingBoxSchema
    crop_base64: str | None = Field(None, description="Recorte de la placa en data URI PNG/JPEG")


class ImageRecognitionResponse(BaseModel):
    id: str
    timestamp: str
    filename: str
    image_width: int
    image_height: int
    processing_ms: float
    total_detected: int
    plates: list[PlateDetectionSchema]
    annotated_image_base64: str | None = Field(
        None,
        description="Imagen anotada con cuadros delimitadores y placa en data URI JPEG",
    )


class BatchImageRecognitionResponse(BaseModel):
    total_images: int
    total_plates: int
    total_processing_ms: float
    results: list[ImageRecognitionResponse]


class VideoPlateSummarySchema(BaseModel):
    plate: str
    raw_votes: dict[str, int]
    is_valid_peru: bool
    format_code: str
    vehicle_category: str
    registry_zone: str | None
    corrections: list[str]
    appearances: int
    weighted_confidence: float
    best_frame_index: int
    first_seen_sec: float
    last_seen_sec: float
    best_crop_base64: str | None = None
    best_frame_base64: str | None = None


class VideoRecognitionResponse(BaseModel):
    id: str
    timestamp: str
    filename: str
    duration_sec: float
    source_fps: float
    sample_fps: float
    frames_analyzed: int
    processing_ms: float
    unique_plates: list[VideoPlateSummarySchema]


class HealthResponse(BaseModel):
    status: str
    detector_model: str
    ocr_model: str
    engine_loaded: bool
    country_profile: str = "PE (Perú — MTC/SUNARP)"


class HistoryEntrySchema(BaseModel):
    id: str
    timestamp: str
    source_type: str
    filename: str
    plates: list[str]
    processing_ms: float
    valid_count: int
