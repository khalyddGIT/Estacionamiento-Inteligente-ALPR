"""Motor modular ALPR basado en fast-alpr (YOLO + CCT OCR sobre ONNX Runtime)."""

from __future__ import annotations

import base64
import re
import statistics
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import cv2
import numpy as np

from app.alpr.peru_validator import validate_peru_plate
from app.alpr.plate_analysis import analyze_plate_visuals, enhance_glare_plate
from app.config import ALPRConfig, settings
from app.schemas import (
    BoundingBoxSchema,
    ImageRecognitionResponse,
    PlateDetectionSchema,
)


def compute_sharpness(bgr_crop: np.ndarray) -> float:
    """Calcula la nitidez de un recorte usando la varianza del operador Laplaciano."""
    if bgr_crop is None or bgr_crop.size == 0:
        return 0.0
    gray = cv2.cvtColor(bgr_crop, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def encode_image_data_uri(
    bgr_image: np.ndarray,
    ext: str = ".jpg",
    quality: int = 88,
    max_dim: int | None = None,
) -> str:
    """Codifica una imagen OpenCV BGR a data URI base64."""
    img = bgr_image
    if max_dim is not None:
        h, w = img.shape[:2]
        longest = max(h, w)
        if longest > max_dim:
            scale = max_dim / float(longest)
            img = cv2.resize(
                img,
                (max(1, int(w * scale)), max(1, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )

    params = [int(cv2.IMWRITE_JPEG_QUALITY), quality] if ext == ".jpg" else []
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        return ""
    mime = "image/jpeg" if ext == ".jpg" else "image/png"
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def decode_image_bytes(raw_bytes: bytes) -> np.ndarray:
    """Decodifica bytes de imagen (JPG/PNG/WEBP/BMP) a un arreglo OpenCV BGR."""
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("No se pudo decodificar la imagen. Verifica que el formato sea válido.")
    return img


def _rect_overlap_area(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> int:
    """Calcula el área de intersección entre dos rectángulos (x1, y1, x2, y2)."""
    ox = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    oy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ox * oy


def _place_non_overlapping_label(
    bbox: tuple[int, int, int, int],
    lw: int,
    lh: int,
    img_w: int,
    img_h: int,
    own_idx: int,
    plate_boxes: list[tuple[int, int, int, int]],
    placed_labels: list[tuple[int, int, int, int]],
    dense: bool,
) -> tuple[int, int, int, int]:
    """Selecciona la posición de etiqueta con menor solapamiento con otras etiquetas y placas."""
    x1, y1, x2, y2 = bbox
    lw_clamped = min(lw, img_w)
    lh_clamped = min(lh, img_h)

    raw_candidates = [
        (x1, y1 - lh_clamped - 2),
        (x2 - lw_clamped, y1 - lh_clamped - 2),
        (x1, y2 + 2),
        (x2 - lw_clamped, y2 + 2),
    ]
    if dense:
        raw_candidates.extend(
            [
                (x1 + 2, y1 + 2),
                (x2 - lw_clamped - 2, y1 + 2),
                (x1 + 2, y2 - lh_clamped - 2),
                (x1, y1 - 2 * lh_clamped - 4),
                (x1, y2 + lh_clamped + 4),
            ]
        )

    own_digits_box = (x1, y1 + int((y2 - y1) * 0.28), x2, y2)
    best_rect: tuple[int, int, int, int] | None = None
    best_score: tuple[int, int, int, int] | None = None

    for pref_idx, (cx, cy) in enumerate(raw_candidates):
        lx1 = max(0, min(cx, img_w - lw_clamped))
        ly1 = max(0, min(cy, img_h - lh_clamped))
        cand = (lx1, ly1, min(img_w, lx1 + lw_clamped), min(img_h, ly1 + lh_clamped))

        label_ov = sum(_rect_overlap_area(cand, other) for other in placed_labels)
        plate_ov = sum(
            _rect_overlap_area(cand, pb)
            for idx_p, pb in enumerate(plate_boxes)
            if idx_p != own_idx
        )
        digits_ov = _rect_overlap_area(cand, own_digits_box)
        score = (label_ov, plate_ov, digits_ov, pref_idx)

        if best_score is None or score < best_score:
            best_score = score
            best_rect = cand
            if label_ov == 0 and plate_ov == 0 and digits_ov == 0:
                break

    assert best_rect is not None
    return best_rect


def draw_peru_annotations(
    bgr_image: np.ndarray,
    plates: list[PlateDetectionSchema],
) -> np.ndarray:
    """Dibuja cajas delimitadoras y etiquetas compactas no solapadas según validez en Perú."""
    canvas = bgr_image.copy()
    if not plates:
        return canvas

    h, w = canvas.shape[:2]
    dense = len(plates) >= 5
    if dense:
        font_scale = min(0.80, max(0.35, w / 1600.0))
        thickness = 1 if font_scale < 0.65 else 2
        pad_x, pad_y = 3, 2
        box_thickness = max(1, int(round(w / 520.0)))
    else:
        font_scale = min(1.05, max(0.50, w / 1050.0))
        thickness = 1 if font_scale < 0.65 else 2
        pad_x, pad_y = 8, 6
        box_thickness = 2

    ordered = sorted(plates, key=lambda d: (d.bbox.y1, d.bbox.x1))
    plate_boxes = [(d.bbox.x1, d.bbox.y1, d.bbox.x2, d.bbox.y2) for d in ordered]

    # Dibujar primero todos los recuadros para que nunca tapen una etiqueta
    for det in ordered:
        color = (100, 190, 60) if det.is_valid_peru else (20, 155, 235)  # BGR
        cv2.rectangle(
            canvas,
            (det.bbox.x1, det.bbox.y1),
            (det.bbox.x2, det.bbox.y2),
            color,
            box_thickness,
        )

    placed_labels: list[tuple[int, int, int, int]] = []
    for idx, det in enumerate(ordered):
        color = (100, 190, 60) if det.is_valid_peru else (20, 155, 235)  # BGR
        label = (
            det.plate or det.raw_ocr or "?"
            if dense
            else f"{det.plate or det.raw_ocr or '?'} ({det.ocr_confidence * 100:.0f}%)"
        )
        (tw, th), baseline = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness
        )
        lw = tw + pad_x * 2
        lh = th + pad_y * 2

        label_left, label_top, label_right, label_bottom = _place_non_overlapping_label(
            bbox=plate_boxes[idx],
            lw=lw,
            lh=lh,
            img_w=w,
            img_h=h,
            own_idx=idx,
            plate_boxes=plate_boxes,
            placed_labels=placed_labels,
            dense=dense,
        )
        placed_labels.append((label_left, label_top, label_right, label_bottom))

        cv2.rectangle(canvas, (label_left, label_top), (label_right, label_bottom), color, -1)
        cv2.putText(
            canvas,
            label,
            (label_left + pad_x, label_bottom - pad_y - baseline // 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            (15, 23, 42),
            thickness,
            cv2.LINE_AA,
        )

    return canvas


def _extract_ocr_confidence(raw_conf: Any) -> float:
    if raw_conf is None:
        return 0.0
    if isinstance(raw_conf, (list, tuple)):
        return float(statistics.mean(raw_conf)) if raw_conf else 0.0
    return float(raw_conf)


def _normalize_raw_ocr_text(text: str | None) -> str:
    """Elimina tokens de relleno '_' de fast-plate-ocr y espacios sobrantes."""
    if not text:
        return ""
    return text.replace("_", "").strip()


_OCR_VERIFY_CHAR_CONF_THRESHOLD = 0.85
_OCR_VERIFY_ACCEPT_CONF_THRESHOLD = 0.90
_OCR_VERIFY_PAD_RATIO = 0.20


def _alnum_with_confidences(
    text: str | None, raw_conf: Any
) -> tuple[str, list[float]]:
    """Devuelve el texto alfanumérico en mayúsculas y su confianza por carácter alineada."""
    if not text:
        return "", []
    confs: list[float] = []
    if isinstance(raw_conf, (list, tuple)):
        confs = [max(0.0, min(1.0, float(c))) for c in raw_conf]
    elif raw_conf is not None:
        confs = [max(0.0, min(1.0, float(raw_conf)))] * len(text)
    fallback = statistics.mean(confs) if confs else 0.0

    chars: list[str] = []
    char_confs: list[float] = []
    for idx, ch in enumerate(text):
        upper = ch.upper()
        if not ("A" <= upper <= "Z" or "0" <= upper <= "9"):
            continue
        chars.append(upper)
        char_confs.append(confs[idx] if idx < len(confs) else fallback)
    return "".join(chars), char_confs


def _bbox_iou(a: BoundingBoxSchema, b: BoundingBoxSchema) -> float:
    """Calcula Intersection-over-Union entre dos cajas delimitadoras."""
    ix1 = max(a.x1, b.x1)
    iy1 = max(a.y1, b.y1)
    ix2 = min(a.x2, b.x2)
    iy2 = min(a.y2, b.y2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter == 0:
        return 0.0
    union = (a.width * a.height) + (b.width * b.height) - inter
    return float(inter) / float(max(1, union))


def _deduplicate_detections(
    detections: list[PlateDetectionSchema],
    iou_thresh: float = 0.45,
) -> list[PlateDetectionSchema]:
    """Elimina detecciones duplicadas muy solapadas conservando la de mayor calidad."""
    ordered = sorted(
        detections,
        key=lambda d: (d.is_valid_peru, d.combined_confidence, d.ocr_confidence),
        reverse=True,
    )
    kept: list[PlateDetectionSchema] = []
    for cand in ordered:
        if any(_bbox_iou(cand.bbox, prev.bbox) >= iou_thresh for prev in kept):
            continue
        kept.append(cand)
    return kept


def _is_oversized_merged_invalid(
    det: PlateDetectionSchema,
    img_w: int,
    img_h: int,
) -> bool:
    """Identifica cajas gigantes casi cuadradas e inválidas (p. ej. 2 placas apiladas en primer plano)."""
    if det.is_valid_peru:
        return False
    img_area = max(1, img_w * img_h)
    box_area = det.bbox.width * det.bbox.height
    aspect = det.bbox.width / max(1.0, float(det.bbox.height))
    return (box_area / float(img_area)) >= 0.25 and aspect < 1.55


class ALPREngine:
    """Envoltorio thread-safe sobre fast-alpr con validación MTC/SUNARP para Perú."""

    def __init__(self, config: ALPRConfig = settings) -> None:
        self.config = config
        self._alpr: Any = None
        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._verifier: Any = None
        self._verifier_unavailable: bool = False
        self._verifier_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._alpr is not None

    def load(self) -> None:
        """Carga perezosa (y segura en hilos) de los modelos ONNX."""
        if self._alpr is not None:
            return
        with self._load_lock:
            if self._alpr is not None:
                return
            from fast_alpr import ALPR

            self._alpr = ALPR(
                detector_model=self.config.detector_model,
                detector_conf_thresh=self.config.internal_detector_conf_thresh,
                detector_providers=["CPUExecutionProvider"],
                ocr_model=self.config.ocr_model,
                ocr_device="cpu",
                ocr_providers=["CPUExecutionProvider"],
            )

    def _predict_ocr_crop(self, crop_bgr: np.ndarray) -> Any:
        """Ejecuta únicamente el modelo OCR sobre un recorte BGR de forma thread-safe."""
        if crop_bgr is None or crop_bgr.size == 0 or self._alpr is None:
            return None
        with self._infer_lock:
            return self._alpr.ocr.predict(crop_bgr)

    def _get_ocr_verifier(self) -> Any:
        """Carga perezosa del OCR verificador (modelo pequeño para desempatar caracteres dudosos)."""
        if not self.config.ocr_verifier_model or self._verifier_unavailable:
            return None
        if self._verifier is not None:
            return self._verifier
        with self._verifier_lock:
            if self._verifier is not None:
                return self._verifier
            if self._verifier_unavailable:
                return None
            try:
                from fast_plate_ocr import LicensePlateRecognizer

                self._verifier = LicensePlateRecognizer(
                    hub_ocr_model=self.config.ocr_verifier_model,
                    device="cpu",
                    providers=["CPUExecutionProvider"],
                )
            except Exception:
                self._verifier = None
                self._verifier_unavailable = True
            return self._verifier

    def _read_verified_plate(
        self, crop_bgr: np.ndarray
    ) -> tuple[str, list[float]] | None:
        """Relee el recorte con padding del 20% usando el OCR verificador."""
        if crop_bgr is None or crop_bgr.size == 0 or crop_bgr.ndim != 3:
            return None
        verifier = self._get_ocr_verifier()
        if verifier is None:
            return None
        h, w = crop_bgr.shape[:2]
        pad_y = int(round(h * _OCR_VERIFY_PAD_RATIO))
        pad_x = int(round(w * _OCR_VERIFY_PAD_RATIO))
        padded = cv2.copyMakeBorder(
            crop_bgr, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_REPLICATE
        )
        cfg = verifier.config
        if cfg.image_color_mode == "grayscale":
            model_input = cv2.cvtColor(padded, cv2.COLOR_BGR2GRAY)
        elif cfg.image_color_mode == "rgb":
            model_input = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        else:
            model_input = padded
        try:
            with self._infer_lock:
                prediction = verifier.run_one(model_input, return_confidence=True)
        except Exception:
            return None
        raw_conf = getattr(prediction, "char_probs", None)
        conf_list = raw_conf.tolist() if hasattr(raw_conf, "tolist") else raw_conf
        return _alnum_with_confidences(getattr(prediction, "plate", None), conf_list)

    def _read_split_body_ocr(self, body_bgr: np.ndarray) -> tuple[str, float]:
        """Lee y limpia el cuerpo principal (5 chars) en el pase split-OCR."""
        body_ocr = self._predict_ocr_crop(body_bgr)
        if body_ocr is None:
            return "", 0.0
        body_text = _normalize_raw_ocr_text(body_ocr.text)
        body_conf = (
            max(0.0, min(1.0, _extract_ocr_confidence(body_ocr.confidence)))
            if body_text
            else 0.0
        )
        body_alnum = re.sub(r"[^A-Z0-9]", "", body_text.upper())
        if len(body_alnum) == 9 and body_alnum.startswith("PERU"):
            body_alnum = body_alnum[4:]
        elif len(body_alnum) == 9 and body_alnum.endswith("PERU"):
            body_alnum = body_alnum[:-4]
        return body_alnum, body_conf

    def _run_detection_pass(
        self,
        source_bgr: np.ndarray,
        detect_bgr: np.ndarray,
        threshold: float,
        apply_peru_correction: bool,
        include_crops: bool,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        offset_x: int = 0,
        offset_y: int = 0,
        strict_fallback_filter: bool = False,
    ) -> list[PlateDetectionSchema]:
        """Ejecuta detección + análisis visual + OCR y mapea coordenadas a `source_bgr`."""
        with self._infer_lock:
            raw_results = self._alpr.predict(detect_bgr)

        orig_h, orig_w = source_bgr.shape[:2]
        det_h, det_w = detect_bgr.shape[:2]
        detections: list[PlateDetectionSchema] = []

        for item in raw_results:
            det_conf = float(item.detection.confidence)
            if det_conf < threshold:
                continue

            bbox = item.detection.bounding_box
            dx1 = max(0, min(det_w - 1, int(bbox.x1)))
            dy1 = max(0, min(det_h - 1, int(bbox.y1)))
            dx2 = max(dx1 + 1, min(det_w, int(bbox.x2)))
            dy2 = max(dy1 + 1, min(det_h, int(bbox.y2)))

            # Mapear coordenadas de regreso a la imagen original cuando hubo reescalado o subrecorte
            if scale_x != 1.0 or scale_y != 1.0 or offset_x != 0 or offset_y != 0:
                x1 = max(0, min(orig_w - 1, int(round(dx1 / scale_x)) + offset_x))
                y1 = max(0, min(orig_h - 1, int(round(dy1 / scale_y)) + offset_y))
                x2 = max(x1 + 1, min(orig_w, int(round(dx2 / scale_x)) + offset_x))
                y2 = max(y1 + 1, min(orig_h, int(round(dy2 / scale_y)) + offset_y))
            else:
                x1, y1, x2, y2 = dx1, dy1, dx2, dy2

            # Usar el recorte en proporción normalizada (detect_bgr) para análisis visual y OCR
            detect_crop = detect_bgr[dy1:dy2, dx1:dx2]
            orig_crop = source_bgr[y1:y2, x1:x2]
            sharpness = compute_sharpness(orig_crop)
            visual = analyze_plate_visuals(detect_crop)

            primary_ocr_text = item.ocr.text if item.ocr is not None else ""
            primary_ocr_conf = item.ocr.confidence if item.ocr is not None else None
            raw_text = _normalize_raw_ocr_text(primary_ocr_text)
            ocr_conf = (
                _extract_ocr_confidence(primary_ocr_conf if item.ocr is not None else 0.0)
                if raw_text
                else 0.0
            )
            ocr_conf = max(0.0, min(1.0, ocr_conf))
            det_conf_clamped = max(0.0, min(1.0, det_conf))
            max_edits = 2 if apply_peru_correction else 0

            # Descartar falsos positivos de baja confianza sin texto OCR (p. ej. stickers),
            # salvo cuando la geometría, inclinación o polaridad amerita un segundo pase OCR.
            if (
                not raw_text
                and det_conf < 0.35
                and not visual.has_small_left_prefix
                and not visual.is_light_text
                and visual.deskewed_crop_bgr is None
            ):
                continue

            text_for_validation = raw_text
            display_raw_ocr = raw_text
            pre_corrections: list[str] = []
            verify_source: np.ndarray | None = detect_crop
            verify_enabled = True
            current_char_confs = _alnum_with_confidences(
                primary_ocr_text, primary_ocr_conf
            )[1]

            # 0) Fallback OCR sobre recorte rectificado cuando la placa estaba inclinada
            if visual.deskewed_crop_bgr is not None:
                orig_alnum = re.sub(r"[^A-Z0-9]", "", raw_text.upper())
                orig_valid = (
                    validate_peru_plate(
                        raw_text,
                        max_edits=max_edits,
                        visual_profile=visual,
                    ).is_valid_peru
                    if len(orig_alnum) >= 4
                    else False
                )
                if ocr_conf < 0.85 or len(orig_alnum) < 4 or not orig_valid:
                    deskew_input = (
                        cv2.bitwise_not(visual.deskewed_crop_bgr)
                        if visual.is_light_text
                        else visual.deskewed_crop_bgr
                    )
                    deskew_ocr = self._predict_ocr_crop(deskew_input)
                    if deskew_ocr is not None:
                        dk_text = _normalize_raw_ocr_text(deskew_ocr.text)
                        dk_conf = (
                            max(0.0, min(1.0, _extract_ocr_confidence(deskew_ocr.confidence)))
                            if dk_text
                            else 0.0
                        )
                        dk_alnum = re.sub(r"[^A-Z0-9]", "", dk_text.upper())
                        if len(dk_alnum) >= 4:
                            dk_valid = validate_peru_plate(
                                dk_text,
                                max_edits=max_edits,
                                visual_profile=visual,
                            ).is_valid_peru
                            use_deskew = (
                                (len(orig_alnum) < 4)
                                or (dk_valid and not orig_valid and dk_conf >= 0.45)
                                or (dk_valid == orig_valid and dk_conf > ocr_conf)
                            )
                            if use_deskew:
                                text_for_validation = dk_text
                                ocr_conf = dk_conf
                                verify_source = deskew_input
                                current_char_confs = _alnum_with_confidences(
                                    dk_text, deskew_ocr.confidence
                                )[1]
                                pre_corrections.append(
                                    f"Rectificación de inclinación ({visual.deskew_angle_deg:+.1f}°)"
                                )
                                if not display_raw_ocr:
                                    display_raw_ocr = dk_text

            # 1) Split-OCR geométrico para placas especiales MTC con prefijo 'E' de media altura
            if visual.has_small_left_prefix and visual.body_crop_bgr is not None:
                body_input = (
                    cv2.bitwise_not(visual.body_crop_bgr)
                    if visual.is_light_text
                    else visual.body_crop_bgr
                )
                body_alnum, body_conf = self._read_split_body_ocr(body_input)
                if len(body_alnum) != 5 or body_conf < 0.50:
                    padded_body = cv2.copyMakeBorder(
                        body_input, 0, 0, 10, 6, cv2.BORDER_REPLICATE
                    )
                    pad_alnum, pad_conf = self._read_split_body_ocr(padded_body)
                    if len(pad_alnum) == 5 and pad_conf >= 0.50:
                        body_alnum, body_conf = pad_alnum, pad_conf

                if len(body_alnum) == 5 and body_conf >= 0.50:
                    text_for_validation = "E" + body_alnum
                    ocr_conf = max(ocr_conf, body_conf)
                    verify_enabled = False
                    pre_corrections.append(
                        "Prefijo 'E' reducido detectado por geometría (split-OCR)"
                    )
                    if not display_raw_ocr:
                        display_raw_ocr = text_for_validation

            # 2) Fallback de contraste invertido para placas de texto claro sobre fondo oscuro
            elif (
                visual.is_light_text
                and (
                    ocr_conf < 0.75
                    or len(re.sub(r"[^A-Z0-9]", "", text_for_validation.upper())) < 4
                )
                and detect_crop.size > 0
            ):
                inv_source = (
                    visual.deskewed_crop_bgr
                    if visual.deskewed_crop_bgr is not None
                    else detect_crop
                )
                inv_ocr = self._predict_ocr_crop(cv2.bitwise_not(inv_source))
                if inv_ocr is not None:
                    inv_text = _normalize_raw_ocr_text(inv_ocr.text)
                    inv_conf = (
                        max(0.0, min(1.0, _extract_ocr_confidence(inv_ocr.confidence)))
                        if inv_text
                        else 0.0
                    )
                    inv_alnum = re.sub(r"[^A-Z0-9]", "", inv_text.upper())
                    orig_alnum = re.sub(r"[^A-Z0-9]", "", text_for_validation.upper())

                    if inv_alnum:
                        orig_valid = (
                            validate_peru_plate(
                                text_for_validation,
                                max_edits=max_edits,
                                visual_profile=visual,
                            ).is_valid_peru
                            if orig_alnum
                            else False
                        )
                        inv_valid = validate_peru_plate(
                            inv_text,
                            max_edits=max_edits,
                            visual_profile=visual,
                        ).is_valid_peru

                        use_inv = (
                            (len(orig_alnum) < 4 and len(inv_alnum) >= 4)
                            or (inv_valid and not orig_valid and inv_conf >= 0.45)
                            or (inv_valid == orig_valid and len(inv_alnum) >= 4 and inv_conf > ocr_conf)
                        )
                        if use_inv:
                            text_for_validation = inv_text
                            ocr_conf = inv_conf
                            verify_source = cv2.bitwise_not(inv_source)
                            current_char_confs = _alnum_with_confidences(
                                inv_text, inv_ocr.confidence
                            )[1]
                            pre_corrections.append(
                                "Contraste invertido aplicado (texto claro sobre fondo oscuro)"
                            )
                            if not display_raw_ocr:
                                display_raw_ocr = inv_text

            # 2.5) Relectura con OCR verificador si el OCR primario dudó de algún carácter
            # (p. ej. último dígito '1' ocluido por un dedo/bolígrafo y confundido con '6').
            current_alnum = re.sub(r"[^A-Z0-9]", "", text_for_validation.upper())
            if (
                verify_enabled
                and verify_source is not None
                and verify_source.size > 0
                and verify_source.ndim == 3
                and 5 <= len(current_alnum) <= 7
                and len(current_char_confs) == len(current_alnum)
                and any(c < _OCR_VERIFY_CHAR_CONF_THRESHOLD for c in current_char_confs)
            ):
                verified = self._read_verified_plate(verify_source)
                if verified is not None:
                    v_alnum, v_confs = verified
                    if (
                        v_alnum != current_alnum
                        and len(v_confs) == len(v_alnum)
                        and min(v_confs) >= _OCR_VERIFY_ACCEPT_CONF_THRESHOLD
                    ):
                        accept_verified = False
                        if len(v_alnum) == len(current_alnum):
                            # Cambios permitidos solo en posiciones donde el OCR primario dudaba
                            changed_positions = [
                                idx
                                for idx, (old_ch, new_ch) in enumerate(
                                    zip(current_alnum, v_alnum)
                                )
                                if old_ch != new_ch
                            ]
                            accept_verified = bool(changed_positions) and all(
                                current_char_confs[idx] < _OCR_VERIFY_CHAR_CONF_THRESHOLD
                                and v_confs[idx] >= _OCR_VERIFY_ACCEPT_CONF_THRESHOLD
                                for idx in changed_positions
                            )
                        elif (
                            len(current_alnum) < len(v_alnum) <= 7
                            and v_alnum.startswith(current_alnum)
                        ):
                            # El OCR primario pudo truncar el último carácter (p. ej. CGY36 → CGY361)
                            primary_validation = validate_peru_plate(
                                current_alnum,
                                max_edits=max_edits,
                                visual_profile=visual,
                            )
                            accept_verified = not primary_validation.is_valid_peru
                        if accept_verified:
                            v_validation = validate_peru_plate(
                                v_alnum,
                                max_edits=max_edits,
                                visual_profile=visual,
                            )
                            if v_validation.is_valid_peru:
                                pre_corrections.append(
                                    f"Relectura OCR verificadora: {current_alnum} → {v_alnum}"
                                )
                                text_for_validation = v_alnum
                                ocr_conf = max(ocr_conf, statistics.mean(v_confs))
                                current_char_confs = v_confs

            # Ninguna placa vehicular real tiene menos de 4 caracteres alfanuméricos
            # (filtra falsos positivos de YOLO como íconos o tokens de relleno tipo "_D").
            cleaned_alnum = re.sub(r"[^A-Z0-9]", "", text_for_validation.upper())
            if len(cleaned_alnum) < 4:
                continue

            validation = validate_peru_plate(
                text_for_validation,
                max_edits=max_edits,
                visual_profile=visual,
            )

            # 3) Recuperación de contraste local por reflejo/flash (solo si la lectura aún es inválida)
            if (
                not validation.is_valid_peru
                and not visual.is_light_text
                and detect_crop.size > 0
            ):
                glare_source = (
                    visual.deskewed_crop_bgr
                    if visual.deskewed_crop_bgr is not None
                    else detect_crop
                )
                glare_crop = enhance_glare_plate(glare_source)
                if glare_crop is not None:
                    glare_ocr = self._predict_ocr_crop(glare_crop)
                    if glare_ocr is not None:
                        glare_text = _normalize_raw_ocr_text(glare_ocr.text)
                        glare_conf = (
                            max(0.0, min(1.0, _extract_ocr_confidence(glare_ocr.confidence)))
                            if glare_text
                            else 0.0
                        )
                        glare_alnum = re.sub(r"[^A-Z0-9]", "", glare_text.upper())
                        if len(glare_alnum) >= 5 and glare_conf >= 0.70:
                            glare_val = validate_peru_plate(
                                glare_text,
                                max_edits=max_edits,
                                visual_profile=visual,
                            )
                            if glare_val.is_valid_peru:
                                validation = glare_val
                                cleaned_alnum = glare_alnum
                                ocr_conf = max(ocr_conf, glare_conf)
                                pre_corrections.append(
                                    "Contraste local aplicado (recuperación de reflejo/flash)"
                                )
                                if not display_raw_ocr:
                                    display_raw_ocr = glare_text

            # En pases de recuperación (imágenes estiradas/anamórficas), exigir alta certeza OCR
            # y formato plausible de placa para evitar falsos positivos en letreros de texto.
            if strict_fallback_filter:
                if validation.is_valid_peru:
                    if ocr_conf < 0.70:
                        continue
                else:
                    has_digit = any(ch.isdigit() for ch in cleaned_alnum)
                    if (
                        det_conf < max(threshold, 0.35)
                        or ocr_conf < 0.75
                        or not (5 <= len(cleaned_alnum) <= 8)
                        or not has_digit
                    ):
                        continue

            corrections = pre_corrections + list(validation.corrections)
            display_plate = (
                validation.formatted_plate
                if apply_peru_correction or validation.is_valid_peru
                else validation.cleaned_text
            )

            # Recorte visual con un pequeño margen de contexto (8%) para facilitar lectura humana
            crop_b64: str | None = None
            if include_crops and orig_crop.size > 0:
                pad_x = max(2, int((x2 - x1) * 0.08))
                pad_y = max(2, int((y2 - y1) * 0.12))
                cx1, cy1 = max(0, x1 - pad_x), max(0, y1 - pad_y)
                cx2, cy2 = min(orig_w, x2 + pad_x), min(orig_h, y2 + pad_y)
                crop_b64 = encode_image_data_uri(
                    source_bgr[cy1:cy2, cx1:cx2], ext=".png", max_dim=400
                )

            combined = round((det_conf_clamped * 0.35) + (ocr_conf * 0.65), 4)

            detections.append(
                PlateDetectionSchema(
                    plate=display_plate,
                    raw_ocr=display_raw_ocr,
                    is_valid_peru=validation.is_valid_peru,
                    format_code=validation.format_code,
                    vehicle_category=validation.vehicle_category,
                    registry_zone=validation.registry_zone,
                    visual_color=visual.summary,
                    special_prefix_detected=visual.has_small_left_prefix,
                    corrections=corrections,
                    detection_confidence=round(det_conf_clamped, 4),
                    ocr_confidence=round(ocr_conf, 4),
                    combined_confidence=combined,
                    sharpness=round(sharpness, 2),
                    bbox=BoundingBoxSchema(
                        x1=x1,
                        y1=y1,
                        x2=x2,
                        y2=y2,
                        width=x2 - x1,
                        height=y2 - y1,
                    ),
                    crop_base64=crop_b64,
                )
            )

        return detections

    def _refine_oversized_detection(
        self,
        bgr_image: np.ndarray,
        det: PlateDetectionSchema,
        threshold: float,
        apply_peru_correction: bool,
        include_crops: bool,
    ) -> list[PlateDetectionSchema]:
        """Separa placas apiladas o en primer plano extremo cuando YOLO fusiona una caja gigante inválida."""
        img_h, img_w = bgr_image.shape[:2]
        by1, by2 = det.bbox.y1, det.bbox.y2
        bh = max(1, by2 - by1)
        margin_y = int(round(bh * 0.05))

        refined_candidates: list[PlateDetectionSchema] = []

        # 1) Bandas verticales solapadas (55% superior y 55% inferior) para separar placas apiladas
        split_bands = (
            (max(0, by1 - margin_y), min(img_h, by1 + int(round(bh * 0.55)))),
            (max(0, by1 + int(round(bh * 0.45))), min(img_h, by2 + margin_y)),
        )
        for y_start, y_end in split_bands:
            if y_end - y_start < 40:
                continue
            band = bgr_image[y_start:y_end, :]
            sub_dets = self._run_detection_pass(
                source_bgr=bgr_image,
                detect_bgr=band,
                threshold=threshold,
                apply_peru_correction=apply_peru_correction,
                include_crops=include_crops,
                offset_x=0,
                offset_y=y_start,
            )
            for sub in sub_dets:
                if sub.is_valid_peru and sub.ocr_confidence >= 0.65:
                    refined_candidates.append(sub)

        # 2) Si las bandas no aislaron una placa válida (p. ej. una sola placa gigante),
        # añadir margen oscuro (35%) para devolver la escala al rango entrenado de YOLO.
        if not refined_candidates:
            pad_x = max(24, int(round(img_w * 0.35)))
            pad_y = max(24, int(round(img_h * 0.35)))
            padded = cv2.copyMakeBorder(
                bgr_image,
                pad_y,
                pad_y,
                pad_x,
                pad_x,
                cv2.BORDER_CONSTANT,
                value=(24, 26, 30),
            )
            pad_dets = self._run_detection_pass(
                source_bgr=bgr_image,
                detect_bgr=padded,
                threshold=threshold,
                apply_peru_correction=apply_peru_correction,
                include_crops=include_crops,
                offset_x=-pad_x,
                offset_y=-pad_y,
            )
            for sub in pad_dets:
                if sub.is_valid_peru and sub.ocr_confidence >= 0.65:
                    refined_candidates.append(sub)

        return _deduplicate_detections(refined_candidates, iou_thresh=0.45)

    def predict_frame(
        self,
        bgr_image: np.ndarray,
        min_confidence: float | None = None,
        apply_peru_correction: bool = True,
        include_crops: bool = True,
        enable_aspect_fallback: bool = True,
    ) -> list[PlateDetectionSchema]:
        """Ejecuta detección + análisis visual + OCR + normalización peruana sobre un frame BGR."""
        self.load()
        threshold = (
            self.config.default_min_confidence
            if min_confidence is None
            else float(min_confidence)
        )

        detections = self._run_detection_pass(
            source_bgr=bgr_image,
            detect_bgr=bgr_image,
            threshold=threshold,
            apply_peru_correction=apply_peru_correction,
            include_crops=include_crops,
        )

        # Fallback sin sobrecoste en imágenes normales: solo si el pase primario devuelve 0 placas,
        # reintentar normalizando relación de aspecto (imágenes/cámaras anamórficas estiradas).
        if not detections and enable_aspect_fallback:
            orig_h, orig_w = bgr_image.shape[:2]
            if orig_h >= 24 and orig_w >= 24:
                for sx, sy in ((1.0, 1.85), (1.75, 1.0), (1.0, 2.35)):
                    scaled_w = max(32, min(2048, int(round(orig_w * sx))))
                    scaled_h = max(32, min(2048, int(round(orig_h * sy))))
                    if scaled_w == orig_w and scaled_h == orig_h:
                        continue
                    scaled_bgr = cv2.resize(
                        bgr_image,
                        (scaled_w, scaled_h),
                        interpolation=cv2.INTER_LINEAR,
                    )
                    fallback_dets = self._run_detection_pass(
                        source_bgr=bgr_image,
                        detect_bgr=scaled_bgr,
                        threshold=threshold,
                        apply_peru_correction=apply_peru_correction,
                        include_crops=include_crops,
                        scale_x=scaled_w / float(orig_w),
                        scale_y=scaled_h / float(orig_h),
                        strict_fallback_filter=True,
                    )
                    if fallback_dets:
                        detections = fallback_dets
                        break

        # Refinamiento estrictamente acotado: si alguna detección (primaria o tras fallback)
        # es una caja gigante casi cuadrada e inválida (p. ej. 2 placas apiladas en primer plano),
        # separar en bandas solapadas / recorte con margen para aislar las placas reales.
        if detections:
            orig_h, orig_w = bgr_image.shape[:2]
            if any(_is_oversized_merged_invalid(d, orig_w, orig_h) for d in detections):
                refined_all: list[PlateDetectionSchema] = []
                for d in detections:
                    if _is_oversized_merged_invalid(d, orig_w, orig_h):
                        sub = self._refine_oversized_detection(
                            bgr_image=bgr_image,
                            det=d,
                            threshold=threshold,
                            apply_peru_correction=apply_peru_correction,
                            include_crops=include_crops,
                        )
                        refined_all.extend(sub if sub else [d])
                    else:
                        refined_all.append(d)
                detections = _deduplicate_detections(refined_all, iou_thresh=0.45)

        # Ordenar priorizando placas válidas de Perú y luego mayor confianza combinada
        detections.sort(
            key=lambda d: (d.is_valid_peru, d.combined_confidence),
            reverse=True,
        )
        return detections

    def analyze_image_bytes(
        self,
        raw_bytes: bytes,
        filename: str,
        min_confidence: float | None = None,
        apply_peru_correction: bool = True,
        include_annotated: bool = True,
        include_crops: bool = True,
    ) -> ImageRecognitionResponse:
        """Procesa una imagen completa desde bytes y construye la respuesta de la API."""
        t0 = time.perf_counter()
        bgr = decode_image_bytes(raw_bytes)
        plates = self.predict_frame(
            bgr,
            min_confidence=min_confidence,
            apply_peru_correction=apply_peru_correction,
            include_crops=include_crops,
        )

        annotated_b64: str | None = None
        if include_annotated:
            annotated = draw_peru_annotations(bgr, plates)
            annotated_b64 = encode_image_data_uri(annotated, ext=".jpg", quality=86, max_dim=1400)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        h, w = bgr.shape[:2]

        return ImageRecognitionResponse(
            id=uuid.uuid4().hex[:12],
            timestamp=datetime.now(timezone.utc).isoformat(),
            filename=filename,
            image_width=w,
            image_height=h,
            processing_ms=elapsed_ms,
            total_detected=len(plates),
            plates=plates,
            annotated_image_base64=annotated_b64,
        )


alpr_engine = ALPREngine(settings)
