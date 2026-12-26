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

    # --- MVP de estacionamiento ---
    data_dir: Path = Path(os.getenv("ALPR_DATA_DIR", str(BASE_DIR / "data")))
    auth_enabled: bool = os.getenv("ALPR_AUTH_ENABLED", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    auth_token_ttl_hours: int = int(os.getenv("ALPR_AUTH_TOKEN_TTL_HOURS", "12"))
    admin_username: str = os.getenv("ALPR_ADMIN_USER", "admin")
    admin_password: str = os.getenv("ALPR_ADMIN_PASSWORD", "admin123")
    operator_username: str = os.getenv("ALPR_OPERATOR_USER", "operador")
    operator_password: str = os.getenv("ALPR_OPERATOR_PASSWORD", "operador123")
    cors_origins: str = os.getenv(
        "ALPR_CORS_ORIGINS",
        "http://127.0.0.1:8000,http://localhost:8000,http://localhost:5173,http://127.0.0.1:5173",
    )
    default_capacity: int = int(os.getenv("ALPR_DEFAULT_CAPACITY", "20"))
    default_hourly_rate_cents: int = int(os.getenv("ALPR_DEFAULT_HOURLY_RATE_CENTS", "500"))
    default_tolerance_minutes: int = int(os.getenv("ALPR_DEFAULT_TOLERANCE_MINUTES", "0"))
    default_evidence_retention_days: int = int(os.getenv("ALPR_EVIDENCE_RETENTION_DAYS", "30"))
    max_evidence_bytes: int = int(os.getenv("ALPR_MAX_EVIDENCE_MB", "4")) * 1024 * 1024
    auto_dedupe_seconds: int = int(os.getenv("ALPR_AUTO_DEDUPE_SECONDS", "30"))
    login_max_attempts: int = int(os.getenv("ALPR_LOGIN_MAX_ATTEMPTS", "8"))
    login_window_seconds: int = int(os.getenv("ALPR_LOGIN_WINDOW_SECONDS", "60"))


settings = ALPRConfig()
