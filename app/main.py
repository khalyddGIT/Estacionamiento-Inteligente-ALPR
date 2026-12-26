"""API REST (FastAPI) e interfaz web local para el módulo ALPR Perú."""

from __future__ import annotations

import tempfile
from collections import deque
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.alpr.engine import alpr_engine
from app.alpr.peru_validator import validate_peru_plate
from app.alpr.video_processor import analyze_video_file
from app.config import FRONTEND_DIST_DIR, settings
from app.schemas import (
    BatchImageRecognitionResponse,
    HealthResponse,
    HistoryEntrySchema,
    ImageRecognitionResponse,
    VideoRecognitionResponse,
)

app = FastAPI(
    title="ALPR Perú — Módulo de Reconocimiento de Placas",
    description=(
        "Módulo independiente de reconocimiento automático de placas vehiculares "
        "optimizado para formatos de Perú (MTC / SUNARP) usando fast-alpr (YOLO + OCR ONNX local)."
    ),
    version="1.0.0",
)

# Permitir integración directa desde futuros frontends del sistema de estacionamiento
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Sirve el frontend React compilado con Vite (frontend/dist)
if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="assets",
    )

_history: deque[HistoryEntrySchema] = deque(maxlen=settings.history_limit)

_ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
_ALLOWED_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}


def _record_history(
    entry_id: str,
    timestamp: str,
    source_type: str,
    filename: str,
    plates: list[str],
    valid_count: int,
    processing_ms: float,
) -> None:
    _history.appendleft(
        HistoryEntrySchema(
            id=entry_id,
            timestamp=timestamp,
            source_type=source_type,
            filename=filename,
            plates=plates,
            valid_count=valid_count,
            processing_ms=processing_ms,
        )
    )


def _validate_upload_extension(filename: str | None, allowed: set[str], label: str) -> str:
    safe_name = Path(filename or f"archivo{next(iter(allowed))}").name
    ext = Path(safe_name).suffix.lower()
    if ext and ext not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Formato de {label} no soportado ({ext}). Permitidos: {', '.join(sorted(allowed))}",
        )
    return safe_name


@app.get("/", include_in_schema=False)
async def serve_ui() -> FileResponse:
    index_path = FRONTEND_DIST_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Interfaz web no encontrada. Ejecuta `npm run build` dentro de frontend/.",
        )
    return FileResponse(str(index_path))


@app.get("/api/health", response_model=HealthResponse, tags=["Sistema"])
async def health() -> HealthResponse:
    """Verifica el estado del servicio y la configuración de modelos ONNX."""
    return HealthResponse(
        status="ok",
        detector_model=settings.detector_model,
        ocr_model=settings.ocr_model,
        engine_loaded=alpr_engine.is_loaded,
    )


@app.get("/api/validate", tags=["Perú MTC/SUNARP"])
async def validate_plate_text(
    plate: Annotated[str, Query(min_length=1, max_length=20, description="Texto de placa a validar")],
    apply_correction: Annotated[bool, Query(description="Aplicar matriz de confusión OCR")] = True,
) -> dict:
    """Valida y normaliza una cadena de texto contra los formatos oficiales de Perú."""
    res = validate_peru_plate(plate, max_edits=2 if apply_correction else 0)
    return {
        "raw_text": res.raw_text,
        "cleaned_text": res.cleaned_text,
        "formatted_plate": res.formatted_plate,
        "is_valid_peru": res.is_valid_peru,
        "format_code": res.format_code,
        "vehicle_category": res.vehicle_category,
        "registry_zone": res.registry_zone,
        "corrections": res.corrections,
    }


@app.post(
    "/api/recognize/image",
    response_model=ImageRecognitionResponse,
    tags=["Reconocimiento"],
)
async def recognize_image(
    file: UploadFile = File(..., description="Imagen del vehículo (JPG, PNG, WEBP)"),
    min_confidence: Annotated[float, Query(ge=0.10, le=0.95)] = settings.default_min_confidence,
    apply_peru_correction: Annotated[bool, Query()] = True,
    include_annotated: Annotated[bool, Query()] = True,
    include_crops: Annotated[bool, Query()] = True,
) -> ImageRecognitionResponse:
    """Detecta y lee placas vehiculares en una imagen individual."""
    filename = _validate_upload_extension(file.filename, _ALLOWED_IMAGE_EXTS, "imagen")
    raw_bytes = await file.read()

    max_bytes = settings.max_image_size_mb * 1024 * 1024
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo de imagen está vacío.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"La imagen supera el límite permitido de {settings.max_image_size_mb} MB.",
        )

    try:
        result = await run_in_threadpool(
            alpr_engine.analyze_image_bytes,
            raw_bytes,
            filename,
            min_confidence,
            apply_peru_correction,
            include_annotated,
            include_crops,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _record_history(
        entry_id=result.id,
        timestamp=result.timestamp,
        source_type="Imagen",
        filename=result.filename,
        plates=[p.plate for p in result.plates if p.plate],
        valid_count=sum(1 for p in result.plates if p.is_valid_peru),
        processing_ms=result.processing_ms,
    )
    return result


@app.post(
    "/api/recognize/batch",
    response_model=BatchImageRecognitionResponse,
    tags=["Reconocimiento"],
)
async def recognize_batch(
    files: list[UploadFile] = File(..., description="Lista de imágenes para evaluar en lote"),
    min_confidence: Annotated[float, Query(ge=0.10, le=0.95)] = settings.default_min_confidence,
    apply_peru_correction: Annotated[bool, Query()] = True,
    include_annotated: Annotated[bool, Query()] = True,
) -> BatchImageRecognitionResponse:
    """Procesa múltiples imágenes en lote para pruebas de precisión."""
    if not files:
        raise HTTPException(status_code=400, detail="Debes adjuntar al menos una imagen.")
    if len(files) > 50:
        raise HTTPException(status_code=400, detail="Máximo 50 imágenes por lote.")

    results: list[ImageRecognitionResponse] = []
    max_bytes = settings.max_image_size_mb * 1024 * 1024

    for upload in files:
        filename = _validate_upload_extension(upload.filename, _ALLOWED_IMAGE_EXTS, "imagen")
        raw_bytes = await upload.read()
        if not raw_bytes or len(raw_bytes) > max_bytes:
            continue
        try:
            res = await run_in_threadpool(
                alpr_engine.analyze_image_bytes,
                raw_bytes,
                filename,
                min_confidence,
                apply_peru_correction,
                include_annotated,
                False,
            )
            results.append(res)
            _record_history(
                entry_id=res.id,
                timestamp=res.timestamp,
                source_type="Lote",
                filename=res.filename,
                plates=[p.plate for p in res.plates if p.plate],
                valid_count=sum(1 for p in res.plates if p.is_valid_peru),
                processing_ms=res.processing_ms,
            )
        except ValueError:
            continue

    total_plates = sum(r.total_detected for r in results)
    total_ms = round(sum(r.processing_ms for r in results), 2)
    return BatchImageRecognitionResponse(
        total_images=len(results),
        total_plates=total_plates,
        total_processing_ms=total_ms,
        results=results,
    )


@app.post(
    "/api/recognize/video",
    response_model=VideoRecognitionResponse,
    tags=["Reconocimiento"],
)
async def recognize_video(
    file: UploadFile = File(..., description="Video de prueba (MP4, AVI, MOV, MKV)"),
    sample_fps: Annotated[float, Query(ge=0.5, le=15.0)] = settings.default_video_sample_fps,
    min_confidence: Annotated[float, Query(ge=0.10, le=0.95)] = settings.default_min_confidence,
    apply_peru_correction: Annotated[bool, Query()] = True,
) -> VideoRecognitionResponse:
    """Analiza un video con votación multi-frame ponderada por confianza y nitidez."""
    filename = _validate_upload_extension(file.filename, _ALLOWED_VIDEO_EXTS, "video")
    raw_bytes = await file.read()

    max_bytes = settings.max_video_size_mb * 1024 * 1024
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="El archivo de video está vacío.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"El video supera el límite permitido de {settings.max_video_size_mb} MB.",
        )

    suffix = Path(filename).suffix.lower() or ".mp4"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(raw_bytes)
            tmp_path = Path(tmp.name)

        result = await run_in_threadpool(
            analyze_video_file,
            tmp_path,
            filename,
            alpr_engine,
            sample_fps,
            min_confidence,
            apply_peru_correction,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    _record_history(
        entry_id=result.id,
        timestamp=result.timestamp,
        source_type="Video",
        filename=result.filename,
        plates=[p.plate for p in result.unique_plates],
        valid_count=sum(1 for p in result.unique_plates if p.is_valid_peru),
        processing_ms=result.processing_ms,
    )
    return result


@app.get("/api/history", response_model=list[HistoryEntrySchema], tags=["Historial"])
async def get_history() -> list[HistoryEntrySchema]:
    """Devuelve el historial reciente de lecturas en esta sesión."""
    return list(_history)


@app.delete("/api/history", tags=["Historial"])
async def clear_history() -> dict[str, str]:
    """Limpia el historial de lecturas en memoria."""
    _history.clear()
    return {"status": "cleared"}
