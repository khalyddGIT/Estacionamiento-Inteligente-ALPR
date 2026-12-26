"""Configuración centralizada del módulo ALPR."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"


@dataclass(frozen=True)
class ALPRConfig:
    """Parámetros del motor ALPR sobre ONNX CPU."""

    detector_model: str = os.getenv(
        "ALPR_DETECTOR_MODEL",
        "yolo-v9-s-608-license-plate-end2end",
    )
    ocr_model: str = os.getenv(
        "ALPR_OCR_MODEL",
        "cct-s-v2-global-model",
    )
    # Modelo OCR ligero usado solo para desempatar caracteres dudosos del OCR primario
    # (vacío para desactivar la relectura verificadora)
    ocr_verifier_model: str = os.getenv(
        "ALPR_OCR_VERIFIER_MODEL",
        "cct-xs-v2-global-model",
    )
    # Umbral bajo interno para permitir filtrar dinámicamente por request sin recargar el modelo
    internal_detector_conf_thresh: float = 0.10
    default_min_confidence: float = float(os.getenv("ALPR_DETECTOR_CONF", "0.35"))
    max_image_size_mb: int = int(os.getenv("ALPR_MAX_IMAGE_MB", "15"))
    max_video_size_mb: int = int(os.getenv("ALPR_MAX_VIDEO_MB", "120"))
    history_limit: int = int(os.getenv("ALPR_HISTORY_LIMIT", "50"))
    default_video_sample_fps: float = float(os.getenv("ALPR_VIDEO_SAMPLE_FPS", "4.0"))


settings = ALPRConfig()
