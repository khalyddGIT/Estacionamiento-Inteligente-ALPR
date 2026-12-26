"""Procesador de video con muestreo configurable y votación multi-frame ponderada."""

from __future__ import annotations

import math
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from app.alpr.engine import ALPREngine, draw_peru_annotations, encode_image_data_uri
from app.alpr.peru_validator import format_plate_for_comparison, validate_peru_plate
from app.alpr.plate_analysis import analyze_plate_visuals
from app.schemas import PlateDetectionSchema, VideoPlateSummarySchema, VideoRecognitionResponse


def _levenshtein_1(a: str, b: str) -> bool:
    """Devuelve True si las cadenas difieren en como máximo 1 sustitución/inserción/borrado."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(c1 != c2 for c1, c2 in zip(a, b)) <= 1
    # Asegurar que `a` sea la más corta
    if len(a) > len(b):
        a, b = b, a
    i = j = diffs = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


@dataclass
class _PlateCluster:
    key: str
    plate_weights: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    raw_votes: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    appearances: int = 0
    total_weight: float = 0.0
    weighted_conf_sum: float = 0.0
    first_seen_sec: float = float("inf")
    last_seen_sec: float = 0.0
    best_score: float = -1.0
    best_frame_index: int = 0
    best_crop_b64: str | None = None
    best_frame_bgr: np.ndarray | None = None
    best_det: PlateDetectionSchema | None = None


def analyze_video_file(
    video_path: Path,
    filename: str,
    engine: ALPREngine,
    sample_fps: float = 4.0,
    min_confidence: float | None = None,
    apply_peru_correction: bool = True,
    max_frames: int = 600,
) -> VideoRecognitionResponse:
    """Analiza un video aplicando votación multi-frame ponderada por confianza y nitidez."""
    t0 = time.perf_counter()
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("No se pudo abrir el archivo de video. Verifica el códec/formato.")

    try:
        source_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if source_fps <= 0 or math.isnan(source_fps):
            source_fps = 25.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration_sec = round(total_frames / source_fps, 2) if total_frames > 0 else 0.0

        effective_sample_fps = max(0.5, min(sample_fps, source_fps))
        frame_step = max(1, int(round(source_fps / effective_sample_fps)))

        clusters: list[_PlateCluster] = []
        frame_idx = 0
        frames_analyzed = 0

        while frames_analyzed < max_frames:
            ok, frame = cap.read()
            if not ok:
                break

            if frame_idx % frame_step == 0:
                timestamp_sec = frame_idx / source_fps
                detections = engine.predict_frame(
                    frame,
                    min_confidence=min_confidence,
                    apply_peru_correction=apply_peru_correction,
                    include_crops=True,
                )
                frames_analyzed += 1

                for det in detections:
                    key = format_plate_for_comparison(det.plate or det.raw_ocr)
                    if len(key) < 4:
                        continue

                    # Peso de calidad: confianza combinada * factor logarítmico de nitidez * bono Perú
                    sharp_factor = min(2.0, math.log1p(max(0.0, det.sharpness)) / 4.0)
                    peru_bonus = 1.25 if det.is_valid_peru else 0.85
                    weight = max(0.05, det.combined_confidence * max(0.25, sharp_factor) * peru_bonus)

                    # Buscar clúster existente (coincidencia exacta o distancia Levenshtein <= 1 en ventana cercana)
                    cluster = _find_matching_cluster(clusters, key, timestamp_sec)
                    if cluster is None:
                        cluster = _PlateCluster(key=key)
                        clusters.append(cluster)

                    plate_label = det.plate or det.raw_ocr
                    cluster.plate_weights[plate_label] += weight
                    cluster.raw_votes[det.raw_ocr or plate_label] += 1
                    cluster.appearances += 1
                    cluster.total_weight += weight
                    cluster.weighted_conf_sum += det.combined_confidence * weight
                    cluster.first_seen_sec = min(cluster.first_seen_sec, timestamp_sec)
                    cluster.last_seen_sec = max(cluster.last_seen_sec, timestamp_sec)

                    if weight > cluster.best_score:
                        cluster.best_score = weight
                        cluster.best_frame_index = frame_idx
                        cluster.best_crop_b64 = det.crop_base64
                        cluster.best_frame_bgr = frame.copy()
                        cluster.best_det = det

            frame_idx += 1

        if duration_sec == 0.0 and frame_idx > 0:
            duration_sec = round(frame_idx / source_fps, 2)
    finally:
        cap.release()

    summaries: list[VideoPlateSummarySchema] = []
    for cl in clusters:
        winning_plate = max(cl.plate_weights.items(), key=lambda kv: kv[1])[0]
        best_visual = None
        if cl.best_frame_bgr is not None and cl.best_det is not None:
            b = cl.best_det.bbox
            best_crop = cl.best_frame_bgr[b.y1 : b.y2, b.x1 : b.x2]
            if best_crop.size > 0:
                best_visual = analyze_plate_visuals(best_crop)

        validation = validate_peru_plate(
            winning_plate,
            max_edits=2 if apply_peru_correction else 0,
            visual_profile=best_visual,
        )
        final_plate = validation.formatted_plate if validation.is_valid_peru else winning_plate
        avg_conf = round(cl.weighted_conf_sum / max(cl.total_weight, 1e-6), 4)

        best_frame_b64: str | None = None
        if cl.best_frame_bgr is not None and cl.best_det is not None:
            annotated = draw_peru_annotations(cl.best_frame_bgr, [cl.best_det])
            best_frame_b64 = encode_image_data_uri(annotated, ext=".jpg", quality=82, max_dim=960)

        sorted_votes = dict(
            sorted(cl.raw_votes.items(), key=lambda kv: kv[1], reverse=True)
        )

        summaries.append(
            VideoPlateSummarySchema(
                plate=final_plate,
                raw_votes=sorted_votes,
                is_valid_peru=validation.is_valid_peru,
                format_code=validation.format_code,
                vehicle_category=validation.vehicle_category,
                registry_zone=validation.registry_zone,
                corrections=validation.corrections,
                appearances=cl.appearances,
                weighted_confidence=avg_conf,
                best_frame_index=cl.best_frame_index,
                first_seen_sec=round(cl.first_seen_sec, 2),
                last_seen_sec=round(cl.last_seen_sec, 2),
                best_crop_base64=cl.best_crop_b64,
                best_frame_base64=best_frame_b64,
            )
        )

    summaries.sort(
        key=lambda s: (s.is_valid_peru, s.appearances, s.weighted_confidence),
        reverse=True,
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return VideoRecognitionResponse(
        id=uuid.uuid4().hex[:12],
        timestamp=datetime.now(timezone.utc).isoformat(),
        filename=filename,
        duration_sec=duration_sec,
        source_fps=round(source_fps, 2),
        sample_fps=round(effective_sample_fps, 2),
        frames_analyzed=frames_analyzed,
        processing_ms=elapsed_ms,
        unique_plates=summaries,
    )


def _find_matching_cluster(
    clusters: list[_PlateCluster],
    key: str,
    timestamp_sec: float,
    max_gap_sec: float = 12.0,
) -> _PlateCluster | None:
    """Agrupa lecturas del mismo vehículo considerando errores de 1 carácter en ventanas cercanas."""
    for cl in clusters:
        if cl.key == key:
            return cl
    for cl in clusters:
        if abs(timestamp_sec - cl.last_seen_sec) <= max_gap_sec and _levenshtein_1(cl.key, key):
            return cl
    return None
