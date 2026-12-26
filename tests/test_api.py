"""Pruebas de integración de la API FastAPI y del motor ALPR."""

from __future__ import annotations

import io
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.alpr.engine import (
    ALPREngine,
    _deduplicate_detections,
    _is_oversized_merged_invalid,
    alpr_engine,
    draw_peru_annotations,
)
from app.alpr.plate_analysis import analyze_plate_visuals, deskew_plate_crop, enhance_glare_plate
from app.main import app
from app.schemas import BoundingBoxSchema, PlateDetectionSchema

client = TestClient(app)


def _create_synthetic_peru_car_image(plate_text: str = "ABC-123") -> bytes:
    """Genera una escena sintética de parte trasera de auto con placa estilo Perú."""
    img = np.full((600, 900, 3), (42, 48, 56), dtype=np.uint8)

    # Carrocería del vehículo (gris metálico oscuro)
    cv2.rectangle(img, (140, 120), (760, 520), (65, 72, 82), -1)
    cv2.rectangle(img, (170, 150), (730, 300), (35, 40, 48), -1)  # Parabrisas trasero
    # Luces traseras rojas
    cv2.rectangle(img, (165, 325), (265, 385), (30, 35, 195), -1)
    cv2.rectangle(img, (635, 325), (735, 385), (30, 35, 195), -1)
    # Parachoques inferior
    cv2.rectangle(img, (150, 455), (750, 520), (38, 42, 48), -1)

    # Marco negro de la placa
    px1, py1, px2, py2 = 325, 345, 575, 435
    cv2.rectangle(img, (px1 - 6, py1 - 6), (px2 + 6, py2 + 6), (18, 18, 18), -1)

    # Placa blanca peruana
    cv2.rectangle(img, (px1, py1), (px2, py2), (242, 245, 248), -1)
    # Franja superior PERU
    cv2.rectangle(img, (px1, py1 + 22), (px2, py1 + 26), (35, 16, 217), -1)
    cv2.putText(
        img,
        "PERU",
        (px1 + 98, py1 + 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (25, 25, 25),
        2,
        cv2.LINE_AA,
    )
    # Texto de la placa en negro grueso
    cv2.putText(
        img,
        plate_text,
        (px1 + 18, py1 + 74),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.55,
        (12, 12, 12),
        4,
        cv2.LINE_AA,
    )

    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def _create_synthetic_peru_special_car_image(
    body_text: str = "GA-002",
    bg_bgr: tuple[int, int, int] = (242, 245, 248),
    ink_bgr: tuple[int, int, int] = (15, 15, 15),
    border_bgr: tuple[int, int, int] = (40, 40, 40),
    body_thickness: int = 4,
) -> bytes:
    """Genera una escena sintética con placa especial MTC y prefijo 'E' inferior izquierdo reducido."""
    img = np.full((600, 900, 3), (42, 48, 56), dtype=np.uint8)

    cv2.rectangle(img, (140, 120), (760, 520), (65, 72, 82), -1)
    cv2.rectangle(img, (170, 150), (730, 300), (35, 40, 48), -1)
    cv2.rectangle(img, (165, 325), (265, 385), (30, 35, 195), -1)
    cv2.rectangle(img, (635, 325), (735, 385), (30, 35, 195), -1)
    cv2.rectangle(img, (150, 455), (750, 520), (38, 42, 48), -1)

    px1, py1, px2, py2 = 315, 340, 585, 440
    cv2.rectangle(img, (px1 - 6, py1 - 6), (px2 + 6, py2 + 6), (18, 18, 18), -1)
    cv2.rectangle(img, (px1, py1), (px2, py2), bg_bgr, -1)
    cv2.rectangle(img, (px1 + 2, py1 + 2), (px2 - 2, py2 - 2), border_bgr, 2)

    cv2.putText(
        img,
        "PERU",
        (px1 + 106, py1 + 22),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        ink_bgr,
        2,
        cv2.LINE_AA,
    )
    # Prefijo 'E' de media altura alineado a la base inferior izquierda
    cv2.putText(
        img,
        "E",
        (px1 + 14, py1 + 84),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.90,
        ink_bgr,
        3,
        cv2.LINE_AA,
    )
    # Cuerpo principal de altura completa (2 letras + guion + 3 dígitos)
    cv2.putText(
        img,
        body_text,
        (px1 + 48, py1 + 84),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.50,
        ink_bgr,
        body_thickness,
        cv2.LINE_AA,
    )

    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def test_health_endpoint():
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "yolo" in body["detector_model"]
    assert "cct" in body["ocr_model"]


def test_ui_homepage_served():
    res = client.get("/")
    assert res.status_code == 200
    assert "ALPR Perú" in res.text


def test_validate_endpoint_peru():
    res = client.get("/api/validate", params={"plate": "A1B085"})
    assert res.status_code == 200
    body = res.json()
    assert body["is_valid_peru"] is True
    assert body["formatted_plate"] == "A1B-085"
    assert "Lima y Callao" in body["registry_zone"]


def test_recognize_image_rejects_empty():
    res = client.post(
        "/api/recognize/image",
        files={"file": ("vacia.jpg", b"", "image/jpeg")},
    )
    assert res.status_code == 400


def test_recognize_image_end_to_end():
    img_bytes = _create_synthetic_peru_car_image("F4K-729")
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.25, "apply_peru_correction": True},
        files={"file": ("auto_peru.jpg", io.BytesIO(img_bytes), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["image_width"] == 900
    assert body["image_height"] == 600
    assert body["annotated_image_base64"].startswith("data:image/jpeg;base64,")
    assert body["total_detected"] >= 1
    top = body["plates"][0]
    assert top["is_valid_peru"] is True
    assert top["plate"] == "F4K-729"
    assert "Lima y Callao" in top["registry_zone"]
    assert top["special_prefix_detected"] is False
    assert top["visual_color"] == "Blanco"


def test_recognize_occluded_cgy361_with_ocr_verifier():
    """Regresión caso real: dígito final '1' ocluido por bolígrafo/dedo se leía como 'CGY-366'."""
    fixture = Path(__file__).resolve().parent / "fixtures" / "cgy361_pen_occluded.jpg"
    res = client.post(
        "/api/recognize/image",
        params={"apply_peru_correction": True},
        files={"file": ("imagenes.jpg", fixture.read_bytes(), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_detected"] == 1
    top = body["plates"][0]
    assert top["plate"] == "CGY-361"
    assert top["is_valid_peru"] is True
    assert top["format_code"] == "PE_AUTO_6"
    assert top["raw_ocr"] == "CGY366"
    assert top["visual_color"] == "Amarillo"
    assert any("Relectura OCR verificadora" in note for note in top["corrections"])


def test_recognize_special_plate_gubernamental_ega():
    """Verifica placa especial blanca EGA-002 con prefijo 'E' reducido (split-OCR)."""
    img_bytes = _create_synthetic_peru_special_car_image(
        body_text="GA-002",
        bg_bgr=(242, 245, 248),
        ink_bgr=(15, 15, 15),
        border_bgr=(40, 40, 40),
    )
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.25, "apply_peru_correction": True},
        files={"file": ("especial_ega.jpg", io.BytesIO(img_bytes), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_detected"] >= 1
    top = body["plates"][0]
    assert top["is_valid_peru"] is True
    assert top["plate"] == "EGA-002"
    assert top["format_code"] == "PE_SPECIAL_6"
    assert top["special_prefix_detected"] is True
    assert top["visual_color"] == "Blanco"
    assert "Gubernamental" in top["vehicle_category"]
    assert any("split-OCR" in note for note in top["corrections"])


def test_recognize_special_plate_emergencia_eua():
    """Verifica placa especial roja con texto blanco EUA-000 y prefijo 'E' reducido."""
    img_bytes = _create_synthetic_peru_special_car_image(
        body_text="UA-000",
        bg_bgr=(45, 42, 165),
        ink_bgr=(245, 245, 245),
        border_bgr=(240, 240, 240),
        body_thickness=5,
    )
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.15, "apply_peru_correction": True},
        files={"file": ("especial_eua.jpg", io.BytesIO(img_bytes), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_detected"] >= 1
    top = body["plates"][0]
    assert top["is_valid_peru"] is True
    assert top["plate"] == "EUA-000"
    assert top["format_code"] == "PE_SPECIAL_6"
    assert top["special_prefix_detected"] is True
    assert top["visual_color"] == "Rojo · texto blanco"
    assert "Emergencia" in top["vehicle_category"]
    assert any("split-OCR" in note for note in top["corrections"])


def test_plate_analysis_resilience_and_speed():
    """Valida robustez ante recortes borde/pequeños y latencia promedio <3ms por recorte."""
    for edge in (
        None,
        np.empty((0, 0, 3), dtype=np.uint8),
        np.zeros((6, 12, 3), dtype=np.uint8),
        np.full((32, 90), 210, dtype=np.uint8),
        np.full((40, 100, 4), (30, 30, 190, 255), dtype=np.uint8),
        np.full((12, 640, 3), (240, 240, 240), dtype=np.uint8),
    ):
        prof = analyze_plate_visuals(edge)
        assert isinstance(prof.summary, str)
        assert prof.has_small_left_prefix is False

    # Benchmark en recorte sintético realista de placa especial
    img_bytes = _create_synthetic_peru_special_car_image("GA-002")
    frame = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    crop = frame[340:440, 315:585]
    analyze_plate_visuals(crop)  # warmup
    n_runs = 20
    t0 = time.perf_counter()
    for _ in range(n_runs):
        prof = analyze_plate_visuals(crop)
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / n_runs
    assert prof.has_small_left_prefix is True
    assert prof.body_crop_bgr is not None
    assert avg_ms < 3.0, f"analyze_plate_visuals tardó {avg_ms:.2f}ms (>3ms)"


def test_draw_peru_annotations_dense_layout():
    """Verifica renderizado compacto sin fallos cuando hay >= 5 placas cercanas."""
    canvas = np.full((360, 600, 3), 235, dtype=np.uint8)
    dets = [
        PlateDetectionSchema(
            plate=f"A1A-00{i}",
            raw_ocr=f"A1A00{i}",
            is_valid_peru=True,
            format_code="PE_AUTO_6",
            vehicle_category="Particular (Cat. M1)",
            registry_zone="Zona IX — Lima y Callao",
            visual_color="Blanco",
            special_prefix_detected=False,
            detection_confidence=0.9,
            ocr_confidence=0.98,
            combined_confidence=0.95,
            sharpness=120.0,
            bbox=BoundingBoxSchema(
                x1=20 + (i % 3) * 110,
                y1=40 + (i // 3) * 62,
                x2=120 + (i % 3) * 110,
                y2=95 + (i // 3) * 62,
                width=100,
                height=55,
            ),
        )
        for i in range(6)
    ]
    annotated = draw_peru_annotations(canvas, dets)
    assert annotated.shape == canvas.shape
    assert not np.array_equal(annotated, canvas)


def test_recognize_video_end_to_end(tmp_path: Path):
    """Genera un mini video MP4 de 1 segundo con una placa peruana y valida la fusión multi-frame."""
    video_file = tmp_path / "prueba_peru.mp4"
    img_bytes = _create_synthetic_peru_car_image("V2M-418")
    frame = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)

    writer = cv2.VideoWriter(
        str(video_file),
        cv2.VideoWriter_fourcc(*"mp4v"),
        10.0,
        (frame.shape[1], frame.shape[0]),
    )
    for dx in range(-12, 13, 3):
        shifted = np.roll(frame, dx, axis=1)
        writer.write(shifted)
    writer.release()

    with video_file.open("rb") as fh:
        res = client.post(
            "/api/recognize/video",
            params={"sample_fps": 5.0, "min_confidence": 0.25},
            files={"file": ("prueba_peru.mp4", fh, "video/mp4")},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["frames_analyzed"] >= 3
    assert len(body["unique_plates"]) >= 1
    top = body["unique_plates"][0]
    assert top["plate"] == "V2M-418"
    assert "Arequipa" in top["registry_zone"]
    assert top["appearances"] >= 2


def test_filter_short_and_padded_ocr_false_positives():
    """Verifica que falsos positivos con relleno '_' o < 4 caracteres alfanuméricos se descarten."""
    frame = np.full((240, 400, 3), 230, dtype=np.uint8)
    fake_items = [
        # Falso positivo tipo bus azul de infografía: "_D" (1 carácter con pad '_')
        SimpleNamespace(
            detection=SimpleNamespace(
                confidence=0.45,
                bounding_box=SimpleNamespace(x1=20, y1=20, x2=114, y2=69),
            ),
            ocr=SimpleNamespace(text="_D", confidence=0.82),
        ),
        # Solo tokens de relleno '_'
        SimpleNamespace(
            detection=SimpleNamespace(
                confidence=0.72,
                bounding_box=SimpleNamespace(x1=130, y1=20, x2=230, y2=70),
            ),
            ocr=SimpleNamespace(text="___", confidence=0.99),
        ),
        # Texto corto de 2 caracteres (no es placa real)
        SimpleNamespace(
            detection=SimpleNamespace(
                confidence=0.80,
                bounding_box=SimpleNamespace(x1=250, y1=20, x2=350, y2=70),
            ),
            ocr=SimpleNamespace(text="AB", confidence=0.91),
        ),
        # Lectura de 3 caracteres con guion y pad
        SimpleNamespace(
            detection=SimpleNamespace(
                confidence=0.65,
                bounding_box=SimpleNamespace(x1=20, y1=100, x2=120, y2=150),
            ),
            ocr=SimpleNamespace(text="_A-12_", confidence=0.88),
        ),
        # Placa válida con tokens de relleno '_' residuales que SÍ debe conservarse
        SimpleNamespace(
            detection=SimpleNamespace(
                confidence=0.88,
                bounding_box=SimpleNamespace(x1=140, y1=100, x2=260, y2=160),
            ),
            ocr=SimpleNamespace(text="__ABC123_", confidence=0.96),
        ),
    ]

    class _FakeALPR:
        class _FakeOCR:
            def predict(self, _crop):
                return SimpleNamespace(text="___", confidence=0.99)

        ocr = _FakeOCR()

        def predict(self, _img):
            return fake_items

    engine = ALPREngine()
    engine._alpr = _FakeALPR()  # Evitar cargar ONNX en prueba unitaria determinista
    detections = engine.predict_frame(
        frame,
        min_confidence=0.20,
        apply_peru_correction=True,
        include_crops=False,
    )
    assert len(detections) == 1
    assert detections[0].plate == "ABC-123"
    assert detections[0].raw_ocr == "ABC123"
    assert detections[0].is_valid_peru is True


def test_recognize_stretched_anamorphic_plates_fallback():
    """Verifica recuperación por reescalado de aspecto cuando el pase primario da 0 detecciones."""
    car_bytes = _create_synthetic_peru_car_image("F4K-729")
    car_bgr = cv2.imdecode(np.frombuffer(car_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    squashed = cv2.resize(car_bgr, (900, 160), interpolation=cv2.INTER_AREA)

    # Confirmar que sin fallback el detector primario devuelve 0 en la escena aplastada
    primary_only = alpr_engine.predict_frame(
        squashed,
        min_confidence=0.35,
        apply_peru_correction=True,
        include_crops=False,
        enable_aspect_fallback=False,
    )
    assert primary_only == []

    ok, buf = cv2.imencode(".jpg", squashed, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.35, "apply_peru_correction": True},
        files={"file": ("auto_estirado.jpg", io.BytesIO(buf.tobytes()), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["image_width"] == 900
    assert body["image_height"] == 160
    assert body["total_detected"] == 1

    top = body["plates"][0]
    assert top["plate"] == "F4K-729"
    assert top["is_valid_peru"] is True
    assert top["ocr_confidence"] >= 0.90
    bb = top["bbox"]
    assert 300 <= bb["x1"] < bb["x2"] <= 600
    assert 80 <= bb["y1"] < bb["y2"] <= 130


def test_recognize_non_plate_text_image_returns_zero():
    """Verifica que el fallback de cero detecciones no produzca falsos positivos en imágenes sin placas."""
    blank = np.full((360, 640, 3), 255, dtype=np.uint8)
    ok_blank, buf_blank = cv2.imencode(".jpg", blank, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok_blank

    res_blank = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.15, "apply_peru_correction": True},
        files={"file": ("blanca.jpg", io.BytesIO(buf_blank.tobytes()), "image/jpeg")},
    )
    assert res_blank.status_code == 200
    assert res_blank.json()["total_detected"] == 0

    banner = np.full((360, 640, 3), 250, dtype=np.uint8)
    cv2.putText(
        banner,
        "TIPOS DE PLACAS DE RODAJE",
        (30, 100),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.1,
        (10, 10, 10),
        3,
        cv2.LINE_AA,
    )
    cv2.putText(
        banner,
        "ESTACIONAMIENTO 24 HORAS",
        (40, 180),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        banner,
        "BIENVENIDOS AL LOCAL",
        (60, 260),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    ok, buf = cv2.imencode(".jpg", banner, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok

    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.15, "apply_peru_correction": True},
        files={"file": ("solo_texto.jpg", io.BytesIO(buf.tobytes()), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_detected"] == 0
    assert body["plates"] == []


def _create_synthetic_tilted_rotativa_image() -> bytes:
    """Genera una placa Rotativa peruana E RI-317 inclinada ~30° sobre fondo oscuro/rojo ruidoso."""
    rng = np.random.default_rng(42)
    scene = np.full((640, 640, 3), (40, 44, 52), dtype=np.uint8)
    # Carrocería roja superior izquierda y enganche/parachoques oscuro inferior derecho
    cv2.rectangle(scene, (0, 0), (420, 340), (32, 28, 175), -1)
    cv2.rectangle(scene, (260, 320), (580, 560), (26, 28, 32), -1)
    noise = rng.integers(-10, 11, size=scene.shape, dtype=np.int16)
    scene = np.clip(scene.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    pw, ph = 260, 128
    plate = np.full((ph, pw, 3), (244, 246, 248), dtype=np.uint8)
    blue_ink = (185, 65, 20)
    cv2.rectangle(plate, (3, 3), (pw - 4, ph - 4), blue_ink, 3)
    cv2.rectangle(plate, (14, 10), (24, 28), (30, 30, 205), -1)
    cv2.rectangle(plate, (24, 10), (34, 28), (245, 245, 245), -1)
    cv2.rectangle(plate, (34, 10), (44, 28), (30, 30, 205), -1)
    cv2.putText(plate, "PERU", (98, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.68, blue_ink, 2, cv2.LINE_AA)
    cv2.putText(plate, "E", (18, 106), cv2.FONT_HERSHEY_SIMPLEX, 1.05, blue_ink, 3, cv2.LINE_AA)
    cv2.putText(
        plate, "RI-317", (54, 106), cv2.FONT_HERSHEY_SIMPLEX, 1.75, blue_ink, 5, cv2.LINE_AA
    )

    cx, cy = 320.0, 320.0
    m_rot = cv2.getRotationMatrix2D((pw / 2.0, ph / 2.0), 30.0, 1.0)
    m_rot[0, 2] += cx - pw / 2.0
    m_rot[1, 2] += cy - ph / 2.0
    warped = cv2.warpAffine(plate, m_rot, (640, 640), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    mask = cv2.warpAffine(
        np.full((ph, pw), 255, dtype=np.uint8), m_rot, (640, 640), flags=cv2.INTER_NEAREST
    )
    scene[mask > 127] = warped[mask > 127]

    ok, buf = cv2.imencode(".jpg", scene, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def test_recognize_tilted_rotativa_plate_eri317():
    """Verifica deskew automático, tinta azul, prefijo E reducido y preservación de ERI-317."""
    img_bytes = _create_synthetic_tilted_rotativa_image()
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.25, "apply_peru_correction": True},
        files={"file": ("rotativa_inclinada_eri317.jpg", io.BytesIO(img_bytes), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_detected"] == 1

    top = body["plates"][0]
    assert top["plate"] == "ERI-317"
    assert top["is_valid_peru"] is True
    assert top["format_code"] == "PE_SPECIAL_6"
    assert top["vehicle_category"] == "Placa Rotativa (ERA–ERZ)"
    assert top["visual_color"] == "Blanco · texto azul"
    assert top["special_prefix_detected"] is True

    # Verificar deskew_plate_crop directamente en el recorte inclinado vs un recorte horizontal
    frame = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    bb = top["bbox"]
    tilted_crop = frame[bb["y1"] : bb["y2"], bb["x1"] : bb["x2"]]
    rectified, angle, did_deskew = deskew_plate_crop(tilted_crop)
    assert did_deskew is True
    assert 20.0 <= abs(angle) <= 45.0
    assert rectified is not None and rectified.shape[1] > rectified.shape[0]

    horiz_bytes = _create_synthetic_peru_car_image("F4K-729")
    horiz_frame = cv2.imdecode(np.frombuffer(horiz_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    _, h_angle, h_did = deskew_plate_crop(horiz_frame[345:435, 325:575])
    assert h_did is False
    assert h_angle == 0.0


def test_oversized_merged_refinement_and_glare_recovery():
    """Verifica separación de cajas gigantes fusionadas (placas apiladas) y recuperación de reflejo."""
    # Escena 554x554 con dos placas grandes apiladas en primer plano sobre fondo oscuro
    img = np.full((554, 554, 3), (20, 18, 22), dtype=np.uint8)
    for y0, txt in [(34, "C2Q-131"), (286, "B4M-519")]:
        x0, pw, ph = 36, 482, 234
        cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (242, 245, 248), -1)
        cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (35, 35, 35), 3)
        cv2.rectangle(img, (x0 + 22, y0 + 16), (x0 + 38, y0 + 48), (30, 30, 210), -1)
        cv2.rectangle(img, (x0 + 38, y0 + 16), (x0 + 54, y0 + 48), (245, 245, 245), -1)
        cv2.rectangle(img, (x0 + 54, y0 + 16), (x0 + 70, y0 + 48), (30, 30, 210), -1)
        cv2.putText(
            img, "PERU", (x0 + 185, y0 + 48), cv2.FONT_HERSHEY_SIMPLEX, 1.15, (20, 20, 20), 3, cv2.LINE_AA
        )
        cv2.putText(
            img, txt, (x0 + 22, y0 + 190), cv2.FONT_HERSHEY_SIMPLEX, 3.05, (18, 18, 18), 9, cv2.LINE_AA
        )

    # 1) Validar compuerta estricta _is_oversized_merged_invalid
    giant_invalid = PlateDetectionSchema(
        plate="C2013",
        raw_ocr="C2013",
        is_valid_peru=False,
        format_code="UNKNOWN",
        vehicle_category="Formato no estándar / Extranjero",
        registry_zone=None,
        detection_confidence=0.84,
        ocr_confidence=0.92,
        combined_confidence=0.89,
        sharpness=100.0,
        bbox=BoundingBoxSchema(x1=20, y1=25, x2=534, y2=530, width=514, height=505),
    )
    valid_same_box = giant_invalid.model_copy(update={"is_valid_peru": True, "plate": "C2Q-131"})
    small_invalid = giant_invalid.model_copy(
        update={"bbox": BoundingBoxSchema(x1=100, y1=100, x2=220, y2=160, width=120, height=60)}
    )
    assert _is_oversized_merged_invalid(giant_invalid, 554, 554) is True
    assert _is_oversized_merged_invalid(valid_same_box, 554, 554) is False
    assert _is_oversized_merged_invalid(small_invalid, 554, 554) is False

    # 2) Verificar que _refine_oversized_detection separa la caja gigante en placa peruana válida
    alpr_engine.load()
    refined = alpr_engine._refine_oversized_detection(
        bgr_image=img,
        det=giant_invalid,
        threshold=0.35,
        apply_peru_correction=True,
        include_crops=False,
    )
    assert len(refined) >= 1
    assert any(p.plate == "C2Q-131" and p.is_valid_peru for p in refined)
    assert all(p.bbox.height < 350 for p in refined)

    # 3) Verificar deduplicación IoU de cajas solapadas
    dup = refined[0].model_copy(update={"combined_confidence": 0.50})
    deduped = _deduplicate_detections([dup, refined[0]], iou_thresh=0.45)
    assert len(deduped) == 1
    assert deduped[0].combined_confidence == refined[0].combined_confidence

    # 4) Verificar integración vía API en primer plano apilado (ambas placas válidas)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    res = client.post(
        "/api/recognize/image",
        params={"min_confidence": 0.35, "apply_peru_correction": True},
        files={"file": ("primer_plano_apilado.jpg", io.BytesIO(buf.tobytes()), "image/jpeg")},
    )
    assert res.status_code == 200
    body = res.json()
    plates_found = {p["plate"] for p in body["plates"]}
    assert "C2Q-131" in plates_found
    assert "B4M-519" in plates_found

    # 5) Verificar enhance_glare_plate en recorte con reflejo de flash y borde oscuro
    assert enhance_glare_plate(None) is None
    crop = img[34:268, 36:518].copy().astype(np.float32)
    yy, xx = np.mgrid[0 : crop.shape[0], 0 : crop.shape[1]]
    flash = 0.94 * np.exp(-(((xx - 435.0) / 55.0) ** 2 + ((yy - 140.0) / 40.0) ** 2))
    glare = np.clip(crop * (1.0 - flash[..., None]) + 245.0 * flash[..., None], 0, 255).astype(
        np.uint8
    )
    enh = enhance_glare_plate(glare)
    assert enh is not None and enh.shape[0] == 120 and enh.shape[2] == 3
    ocr_enh = alpr_engine._predict_ocr_crop(enh)
    assert ocr_enh is not None and "C2Q131" in (ocr_enh.text or "").replace("_", "")


def test_dark_dealership_frame_trimmed_for_stripe_and_ink_analysis():
    """Verifica que un portaplacas plástico negro grueso ('TURBO') no contamine stripe_color ni text_color."""
    # Caso 1: marco negro oscuro y Caso 2: marco plástico brillante con reflejo de cielo azul (H~108, S~85, V~75)
    for frame_bgr in ((28, 24, 20), (76, 58, 50)):
        framed = np.full((150, 260, 3), frame_bgr, dtype=np.uint8)
        cv2.rectangle(framed, (18, 28), (242, 126), (35, 205, 235), -1)
        cv2.putText(
            framed, "PE", (112, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (68, 48, 36), 2, cv2.LINE_AA
        )
        cv2.putText(
            framed,
            "CGY-361",
            (28, 108),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.45,
            (68, 48, 36),
            4,
            cv2.LINE_AA,
        )

        prof = analyze_plate_visuals(framed)
        assert prof.background_color == "Amarillo"
        assert prof.stripe_color == "Amarillo"
        assert prof.text_color == "Negro"
        assert prof.summary == "Amarillo"


def test_history_lifecycle():
    res = client.get("/api/history")
    assert res.status_code == 200
    assert isinstance(res.json(), list)

    cleared = client.delete("/api/history")
    assert cleared.status_code == 200
    assert client.get("/api/history").json() == []
