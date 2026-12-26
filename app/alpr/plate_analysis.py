"""Análisis visual (color HSV) y geométrico (prefijo 'E' reducido) para placas de Perú."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class PlateVisualProfile:
    """Características visuales y geométricas extraídas del recorte BGR de una placa."""

    background_color: str
    stripe_color: str
    text_color: str
    summary: str
    is_light_text: bool
    has_small_left_prefix: bool
    left_glyph_height_ratio: float
    body_crop_bgr: np.ndarray | None = None
    deskewed_crop_bgr: np.ndarray | None = None
    deskew_angle_deg: float = 0.0


_STRIPE_FEMININE: dict[str, str] = {
    "Amarillo": "amarilla",
    "Blanco": "blanca",
    "Rojo": "roja",
    "Negro": "negra",
}

# Combinaciones oficiales de franja superior distinta al fondo según el D.S. 017-2008-MTC
_MTC_VALID_STRIPES: dict[str, frozenset[str]] = {
    "Blanco": frozenset({"Amarillo", "Verde", "Naranja"}),
    "Amarillo": frozenset({"Blanco"}),
    "Azul": frozenset({"Amarillo"}),
}


def _fast_hsv_median(
    hsv_pixels: np.ndarray,
    default: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Calcula la mediana HSV exacta en O(N) con histograma uint8 (con wrap-around en Rojo)."""
    if hsv_pixels.size == 0:
        return default
    flat = hsv_pixels.reshape(-1, 3)
    n = flat.shape[0]
    if n == 1:
        return (float(flat[0, 0]), float(flat[0, 1]), float(flat[0, 2]))

    half = n // 2
    target = half + 1

    # Canal H (0..179): compensar discontinuidad circular del rojo alrededor de 0 / 179
    h_hist = np.bincount(flat[:, 0], minlength=180)[:180]
    if int(h_hist[:15].sum() + h_hist[165:].sum()) > half:
        shifted = np.concatenate((h_hist[90:], h_hist[:90]))
        h_med = float((int(np.searchsorted(np.cumsum(shifted), target)) + 90) % 180)
    else:
        h_med = float(int(np.searchsorted(np.cumsum(h_hist), target)))

    s_hist = np.bincount(flat[:, 1], minlength=256)
    s_med = float(int(np.searchsorted(np.cumsum(s_hist), target)))

    v_hist = np.bincount(flat[:, 2], minlength=256)
    v_med = float(int(np.searchsorted(np.cumsum(v_hist), target)))

    return (h_med, s_med, v_med)


def _classify_hsv_color(h: float, s: float, v: float, allow_white_black: bool = True) -> str:
    """Clasifica una mediana HSV de OpenCV (H: 0–179, S: 0–255, V: 0–255) en nombre de color."""
    if allow_white_black:
        if v < 60 or (v < 72 and s < 120):
            return "Negro"
        if s < 42 and v >= 115:
            return "Blanco"
        if s < 55 and v >= 155:
            return "Blanco"

    # Colores cromáticos (Hue en OpenCV es 0..179)
    if (h <= 6 or h >= 166) and s >= 55:
        return "Rojo"
    if 7 <= h <= 16 and s >= 65:
        return "Naranja"
    if 17 <= h <= 38 and s >= 65:
        return "Amarillo"
    if 39 <= h <= 94 and s >= 55:
        return "Verde"
    if 95 <= h <= 135 and s >= 55:
        return "Azul"

    if v < 90:
        return "Negro"
    return "Blanco"


def _classify_ink_color(
    h: float,
    s: float,
    v: float,
    is_light_text: bool,
    bg_color: str = "Blanco",
) -> str:
    """Clasifica el color de tinta de los caracteres (negro, blanco, rojo o azul)."""
    if is_light_text and v >= 135 and (s < 85 or (v >= 200 and s < 120)):
        return "Blanco"
    if bg_color != "Rojo" and (h <= 8 or h >= 165) and s >= 75 and v >= 75:
        return "Rojo"
    # La tinta azul oficial existe sobre blanco (Rotativa ERA–ERZ) o amarillo (Temporal EZA);
    # exigir brillo/saturación reales evita confundir pintura negra brillante bajo cielo azul.
    if bg_color == "Blanco" and 100 <= h <= 132 and s >= 95 and v >= 82:
        return "Azul"
    if bg_color in ("Amarillo", "Indeterminado") and 100 <= h <= 132 and s >= 105 and v >= 90:
        return "Azul"
    if v >= 175 and s < 50:
        return "Blanco"
    return "Negro"


def _normalize_mtc_stripe(bg: str, stripe: str) -> str:
    """Descarta franjas espurias (reflejo de cielo azul, pintura del auto o portaplacas)."""
    if stripe == bg or stripe == "Indeterminado":
        return stripe
    if stripe in _MTC_VALID_STRIPES.get(bg, frozenset()):
        return stripe
    return bg


def _build_visual_summary(bg: str, stripe: str, ink: str) -> str:
    parts = [bg]
    norm_stripe = _normalize_mtc_stripe(bg, stripe)
    if norm_stripe != bg and norm_stripe not in ("Otro", "Negro", "Indeterminado"):
        stripe_label = _STRIPE_FEMININE.get(norm_stripe, norm_stripe.lower())
        parts.append(f"franja {stripe_label}")
    if ink != "Negro" and ink != bg:
        parts.append(f"texto {ink.lower()}")
    return " · ".join(parts)


def _empty_profile() -> PlateVisualProfile:
    return PlateVisualProfile(
        background_color="Indeterminado",
        stripe_color="Indeterminado",
        text_color="Negro",
        summary="Indeterminado",
        is_light_text=False,
        has_small_left_prefix=False,
        left_glyph_height_ratio=1.0,
        body_crop_bgr=None,
    )


def _normalize_bgr_crop(bgr_crop: np.ndarray | None) -> np.ndarray | None:
    """Valida y normaliza un recorte de entrada a uint8 BGR de 3 canales."""
    if bgr_crop is None or not isinstance(bgr_crop, np.ndarray) or bgr_crop.size == 0:
        return None
    if bgr_crop.ndim == 2:
        crop = cv2.cvtColor(bgr_crop, cv2.COLOR_GRAY2BGR)
    elif bgr_crop.ndim == 3 and bgr_crop.shape[2] == 3:
        crop = bgr_crop
    elif bgr_crop.ndim == 3 and bgr_crop.shape[2] == 4:
        crop = bgr_crop[:, :, :3]
    else:
        return None

    if crop.shape[0] < 10 or crop.shape[1] < 20:
        return None
    if crop.dtype != np.uint8:
        crop = np.clip(crop, 0, 255).astype(np.uint8)
    return crop


def _order_rect_corners_upright(
    box: np.ndarray,
    center: np.ndarray,
    u: np.ndarray,
) -> np.ndarray | None:
    """Ordena los 4 vértices como [TL, TR, BR, BL] garantizando orientación vertical correcta."""
    # Con u.x > 0, v = (-u.y, u.x) siempre apunta hacia abajo (v.y > 0) y det([u, v]) = +1.
    v = np.array([-u[1], u[0]], dtype=np.float32)
    tl = tr = br = bl = None
    for pt in box:
        delta = pt - center
        pu = float(np.dot(delta, u))
        pv = float(np.dot(delta, v))
        if pu <= 0.0 and pv <= 0.0:
            tl = pt
        elif pu > 0.0 and pv <= 0.0:
            tr = pt
        elif pu > 0.0 and pv > 0.0:
            br = pt
        else:
            bl = pt
    if tl is None or tr is None or br is None or bl is None:
        return None
    return np.array([tl, tr, br, bl], dtype=np.float32)


def deskew_plate_crop(bgr_crop: np.ndarray | None) -> tuple[np.ndarray | None, float, bool]:
    """Detecta y rectifica una placa inclinada (>= 8°) dentro de un recorte YOLO axis-aligned.

    Devuelve `(recorte_rectificado, angulo_grados, fue_rectificada)`.
    Los recortes ya horizontales (`w / h >= 1.68` o `|ángulo| < 8°`) salen intactos sin sobrecoste.
    """
    crop = _normalize_bgr_crop(bgr_crop)
    if crop is None:
        return bgr_crop, 0.0, False

    h, w = crop.shape[:2]
    if h < 20 or w < 20 or (w / float(h)) >= 1.68:
        return crop, 0.0, False

    # Trabajar en copia reducida (<= 136px) para mantener latencia total < 4ms
    max_side = max(h, w)
    work_scale = min(1.0, 136.0 / float(max_side))
    if work_scale < 1.0:
        work = cv2.resize(
            crop,
            (max(16, int(round(w * work_scale))), max(16, int(round(h * work_scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = crop

    wh, ww = work.shape[:2]
    work_area = float(wh * ww)
    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)

    t_otsu, th_bright = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    _, th_hi = cv2.threshold(blur, min(245, int(t_otsu + 25)), 255, cv2.THRESH_BINARY)
    _, th_lo = cv2.threshold(blur, max(15, int(t_otsu - 25)), 255, cv2.THRESH_BINARY_INV)
    adap_light = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -2
    )
    adap_dark = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 21, 2
    )
    sat = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)[:, :, 1]
    _, th_sat = cv2.threshold(sat, 75, 255, cv2.THRESH_BINARY)

    best: tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float] | None = None
    best_score = -1.0
    min_cnt_area = work_area * 0.12
    max_cnt_area = work_area * 0.85

    for mask in (th_hi, adap_light, th_bright, th_lo, adap_dark, th_sat):
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_cnt_area or area > max_cnt_area:
                continue

            hull = cv2.convexHull(cnt)
            hull_area = cv2.contourArea(hull)
            rect = cv2.minAreaRect(hull)
            (rcx, rcy), (rw, rh), _ = rect
            long_s = max(rw, rh)
            short_s = min(rw, rh)
            if short_s < 10.0:
                continue

            ar = long_s / short_s
            rect_area = long_s * short_s
            area_ratio = rect_area / work_area
            if not (1.35 <= ar <= 3.5 and 0.15 <= area_ratio <= 0.85):
                continue

            dx = abs(rcx - ww * 0.5) / ww
            dy = abs(rcy - wh * 0.5) / wh
            if dx > 0.25 or dy > 0.25:
                continue

            rectangularity = hull_area / max(1.0, rect_area)
            if rectangularity < 0.78:
                continue

            box = cv2.boxPoints(rect)
            e0 = box[1] - box[0]
            e1 = box[2] - box[1]
            u = e0 if float(np.linalg.norm(e0)) >= float(np.linalg.norm(e1)) else e1
            u_norm = float(np.linalg.norm(u))
            if u_norm < 1e-6:
                continue
            u = u / u_norm
            if u[0] < 0.0:
                u = -u

            theta_deg = math.degrees(math.atan2(float(u[1]), float(u[0])))
            if not (8.0 <= abs(theta_deg) <= 60.0):
                continue

            ar_score = max(0.0, 1.0 - abs(ar - 2.0) / 1.5)
            center_score = max(0.0, 1.0 - (dx + dy) * 2.0)
            score = (
                rectangularity * 0.45
                + ar_score * 0.25
                + center_score * 0.20
                + min(1.0, area_ratio / 0.48) * 0.10
            )
            if score > best_score:
                best_score = score
                best = (
                    box / work_scale,
                    np.array([rcx / work_scale, rcy / work_scale], dtype=np.float32),
                    u.astype(np.float32),
                    long_s / work_scale,
                    short_s / work_scale,
                    theta_deg,
                )

    if best is None:
        return crop, 0.0, False

    box, center, u, long_s, short_s, theta_deg = best
    src_pts = _order_rect_corners_upright(box, center, u)
    if src_pts is None:
        return crop, 0.0, False

    dst_w = max(24, int(round(long_s)))
    dst_h = max(12, int(round(short_s)))
    dst_pts = np.array(
        [[0.0, 0.0], [dst_w - 1.0, 0.0], [dst_w - 1.0, dst_h - 1.0], [0.0, dst_h - 1.0]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(
        crop,
        matrix,
        (dst_w, dst_h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return warped, round(theta_deg, 2), True


def enhance_glare_plate(bgr_crop: np.ndarray | None) -> np.ndarray | None:
    """Recupera trazos oscuros lavados por reflejo/flash mediante normalización local por bandas."""
    crop = _normalize_bgr_crop(bgr_crop)
    if crop is None:
        return None

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ch, cw = gray.shape

    # Neutralizar zonas oscuras externas conectadas a los bordes del recorte (puertas,
    # parachoques o sombras) para que no aplasten el rango dinámico dentro del reflejo.
    dark = (gray < 85).astype(np.uint8)
    _, labels = cv2.connectedComponents(dark, connectivity=8)
    border_labels = (
        set(int(v) for v in labels[0, :])
        | set(int(v) for v in labels[-1, :])
        | set(int(v) for v in labels[:, 0])
        | set(int(v) for v in labels[:, -1])
    )
    border_labels.discard(0)
    if border_labels:
        gray = gray.copy()
        gray[np.isin(labels, list(border_labels))] = 245

    target_h = 120
    target_w = max(32, min(480, int(round(cw * (target_h / max(1.0, float(ch)))))))
    interp = cv2.INTER_AREA if ch > target_h else cv2.INTER_LINEAR
    g_norm = cv2.resize(gray, (target_w, target_h), interpolation=interp).astype(np.float32)

    kw = max(21, int(round(target_w * 0.14)) | 1)
    dw = max(15, int(round(target_w * 0.12)) | 1)
    bg = cv2.morphologyEx(
        g_norm,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kw, 3)),
    )
    diff = np.maximum(0.0, bg - g_norm)
    max_d = cv2.dilate(diff, cv2.getStructuringElement(cv2.MORPH_RECT, (dw, 5)))
    recovered = np.clip(255.0 - (diff / np.maximum(max_d, 8.0)) * 245.0, 0.0, 255.0).astype(
        np.uint8
    )
    return cv2.cvtColor(recovered, cv2.COLOR_GRAY2BGR)


def _is_dark_bgr_mean(bgr: np.ndarray) -> bool:
    """Evalúa un vector medio [B, G, R] para detectar plástico/marco oscuro acromático."""
    b, g, r = float(bgr[0]), float(bgr[1]), float(bgr[2])
    lum = 0.114 * b + 0.587 * g + 0.299 * r
    if lum >= 92.0:
        return False
    if lum < 55.0:
        return True
    c_max = max(b, g, r)
    c_min = min(b, g, r)
    sat = (255.0 * (c_max - c_min) / c_max) if c_max > 1.0 else 0.0
    return sat < 115.0


def _trim_dark_outer_frame(up_bgr: np.ndarray) -> np.ndarray:
    """Recorta marcos plásticos oscuros gruesos (>=6px, ej. portaplacas 'TURBO') sin copia extra."""
    uh, uw = up_bgr.shape[:2]
    if uh < 40 or uw < 60:
        return up_bgr

    cx1, cx2 = int(uw * 0.20), max(int(uw * 0.20) + 4, int(uw * 0.80))
    cy1, cy2 = int(uh * 0.20), max(int(uh * 0.20) + 4, int(uh * 0.80))

    # Dos promedios vectorizados con paso ::4 (~0.02ms) y salida inmediata si los bordes son claros
    row_means = up_bgr[:, cx1:cx2:4].mean(axis=1)
    max_top = int(uh * 0.24)
    top = 0
    while top < max_top and _is_dark_bgr_mean(row_means[top]):
        top += 1

    min_bot = int(uh * 0.76)
    bot = uh
    while bot > min_bot and _is_dark_bgr_mean(row_means[bot - 1]):
        bot -= 1

    col_means = up_bgr[cy1:cy2:4, :].mean(axis=0)
    max_left = int(uw * 0.16)
    left = 0
    while left < max_left and _is_dark_bgr_mean(col_means[left]):
        left += 1

    min_right = int(uw * 0.84)
    right = uw
    while right > min_right and _is_dark_bgr_mean(col_means[right - 1]):
        right -= 1

    # Solo recortar cuando existe un marco grueso real (>=6px), no filetes finos de 2-4px
    t_cut = top if top >= 6 else 0
    b_cut = bot if (uh - bot) >= 6 else uh
    l_cut = left if left >= 6 else 0
    r_cut = right if (uw - right) >= 6 else uw

    if (
        (t_cut > 0 or b_cut < uh or l_cut > 0 or r_cut < uw)
        and (b_cut - t_cut) >= int(uh * 0.56)
        and (r_cut - l_cut) >= int(uw * 0.68)
    ):
        return up_bgr[t_cut:b_cut, l_cut:r_cut]
    return up_bgr


def analyze_plate_visuals(bgr_crop: np.ndarray | None) -> PlateVisualProfile:
    """Analiza color oficial MTC y asimetría geométrica del prefijo 'E' en un recorte de placa."""
    crop = _normalize_bgr_crop(bgr_crop)
    if crop is None:
        return _empty_profile()

    # Rectificar automáticamente placas inclinadas (>= 8°) antes de medir HSV y geometría
    rectified, deskew_angle, did_deskew = deskew_plate_crop(crop)
    deskewed_crop: np.ndarray | None = None
    if did_deskew and rectified is not None:
        crop = rectified
        deskewed_crop = rectified

    # Normalizar a altura fija de 120px (con ancho acotado) para latencia <4ms y métricas estables
    h, w = crop.shape[:2]
    target_h = 120
    scale = target_h / float(h)
    target_w = max(24, min(480, int(round(w * scale))))
    interp = cv2.INTER_AREA if h > target_h else cv2.INTER_LINEAR
    up = cv2.resize(crop, (target_w, target_h), interpolation=interp)
    up = _trim_dark_outer_frame(up)
    uh, uw = up.shape[:2]

    # Banda principal de caracteres (excluye franja superior "PERU" y bordes externos)
    y_top = int(uh * 0.30)
    y_bot = int(uh * 0.92)
    x_left = int(uw * 0.04)
    x_right = int(uw * 0.96)
    band = up[y_top:y_bot, x_left:x_right]
    if band.size == 0 or band.shape[0] < 8 or band.shape[1] < 12:
        return _empty_profile()

    stripe_bgr = up[int(uh * 0.06) : int(uh * 0.24), int(uw * 0.18) : int(uw * 0.82)]
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)

    # Recorte plano / sin contraste legible: reportar color sin segmentar glifos falsos
    if int(gray.max()) - int(gray.min()) < 15:
        body_hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
        bg_h, bg_s, bg_v = _fast_hsv_median(body_hsv, (0.0, 0.0, 180.0))
        if stripe_bgr.size > 0:
            stripe_hsv = cv2.cvtColor(stripe_bgr, cv2.COLOR_BGR2HSV)
            st_h, st_s, st_v = _fast_hsv_median(stripe_hsv, (bg_h, bg_s, bg_v))
        else:
            st_h, st_s, st_v = (bg_h, bg_s, bg_v)
        bg_color = _classify_hsv_color(bg_h, bg_s, bg_v)
        stripe_color = _normalize_mtc_stripe(bg_color, _classify_hsv_color(st_h, st_s, st_v))
        return PlateVisualProfile(
            background_color=bg_color,
            stripe_color=stripe_color,
            text_color="Negro",
            summary=_build_visual_summary(bg_color, stripe_color, "Negro"),
            is_light_text=False,
            has_small_left_prefix=False,
            left_glyph_height_ratio=1.0,
            body_crop_bgr=None,
            deskewed_crop_bgr=deskewed_crop,
            deskew_angle_deg=deskew_angle,
        )

    # Detectar polaridad (texto oscuro sobre fondo claro vs texto blanco sobre fondo rojo/oscuro)
    _, th_dark = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    th_light = cv2.bitwise_not(th_dark)

    border_dark = (
        float(th_dark[0, :].mean())
        + float(th_dark[-1, :].mean())
        + float(th_dark[:, 0].mean())
        + float(th_dark[:, -1].mean())
    ) / 4.0
    border_light = 255.0 - border_dark
    light_frac = float(np.count_nonzero(th_light)) / float(th_light.size)

    # Combinar borde interno con fracción de área evita inversiones falsas en placas
    # azules/oscuras con marco pegado (ej. moto A1-0000) y soporta bordes blancos en EUA-000.
    is_light_text = (border_light < border_dark and light_frac <= 0.52) or (light_frac < 0.42)
    mask = th_light if is_light_text else th_dark

    # Segmentación de componentes conexos para medir altura relativa de caracteres
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    bh, bw = mask.shape
    glyphs: list[tuple[int, int, int, int, int]] = []
    min_gh = bh * 0.24
    max_gh = bh * 0.97
    max_gw = bw * 0.26
    for i in range(1, num_labels):
        gx = int(stats[i, cv2.CC_STAT_LEFT])
        gy = int(stats[i, cv2.CC_STAT_TOP])
        gw = int(stats[i, cv2.CC_STAT_WIDTH])
        gh = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        # Filtrar ruido, guiones cortos y bordes horizontales largos
        if min_gh <= gh <= max_gh and 3 <= gw <= max_gw and area >= 36:
            glyphs.append((gx, gy, gw, gh, area))
    glyphs.sort(key=lambda g: g[0])

    # Detectar el prefijo 'E' de media altura alineado abajo a la izquierda (placas especiales MTC)
    has_small_left = False
    height_ratio = 1.0
    body_crop_bgr: np.ndarray | None = None

    if len(glyphs) >= 5:
        main_heights = sorted(g[3] for g in glyphs[1:])
        med_h = float(main_heights[len(main_heights) // 2])
        first = glyphs[0]
        second = glyphs[1]

        height_ratio = first[3] / max(1.0, med_h)
        top_drop = (first[1] - second[1]) / max(1.0, med_h)
        bottom_diff = abs((first[1] + first[3]) - (second[1] + second[3])) / max(1.0, med_h)
        left_pos_ratio = first[0] / max(1.0, float(bw))
        first_ar = first[2] / max(1.0, float(first[3]))

        # Criterio geométrico estricto:
        # 1) Altura entre 42% y 78% de los caracteres principales (evita tornillos o letras normales)
        # 2) Borde superior visiblemente más bajo que el 2.° carácter (>= 14% de med_h)
        # 3) Base alineada con el 2.° carácter (<= 26% de med_h)
        # 4) Ubicado en el cuarto izquierdo con proporción de letra (evita líneas de borde)
        if (
            0.42 <= height_ratio <= 0.78
            and top_drop >= 0.14
            and bottom_diff <= 0.26
            and left_pos_ratio <= 0.22
            and 0.18 <= first_ar <= 1.05
            and (first[0] > 0 or first[2] >= 6)
        ):
            has_small_left = True
            first_right = first[0] + first[2]
            gap = second[0] - first_right
            margin = min(4, max(0, gap // 2))
            cut_x = max(0, x_left + second[0] - margin)
            if uw - cut_x >= 40:
                body_crop_bgr = up[:, cut_x:].copy()

    # Análisis de color HSV rápido (fondo de la banda, franja superior y tinta de caracteres)
    body_hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    bg_pixels = body_hsv[mask == 0]
    fg_pixels = body_hsv[mask > 0]

    bg_h, bg_s, bg_v = _fast_hsv_median(bg_pixels, (0.0, 0.0, 180.0))
    fg_h, fg_s, fg_v = _fast_hsv_median(fg_pixels, (0.0, 0.0, 30.0))
    if stripe_bgr.size > 0:
        stripe_hsv = cv2.cvtColor(stripe_bgr, cv2.COLOR_BGR2HSV)
        st_h, st_s, st_v = _fast_hsv_median(stripe_hsv, (bg_h, bg_s, bg_v))
    else:
        st_h, st_s, st_v = (bg_h, bg_s, bg_v)

    bg_color = _classify_hsv_color(bg_h, bg_s, bg_v)
    stripe_color = _normalize_mtc_stripe(bg_color, _classify_hsv_color(st_h, st_s, st_v))
    ink_color = _classify_ink_color(fg_h, fg_s, fg_v, is_light_text, bg_color=bg_color)

    # En placas de fondo rojo con texto blanco, normalizar polaridad si el marco alteró el borde
    if bg_color == "Rojo" and ink_color == "Blanco":
        is_light_text = True

    summary = _build_visual_summary(bg_color, stripe_color, ink_color)

    return PlateVisualProfile(
        background_color=bg_color,
        stripe_color=stripe_color,
        text_color=ink_color,
        summary=summary,
        is_light_text=is_light_text,
        has_small_left_prefix=has_small_left,
        left_glyph_height_ratio=round(height_ratio, 3),
        body_crop_bgr=body_crop_bgr,
        deskewed_crop_bgr=deskewed_crop,
        deskew_angle_deg=deskew_angle,
    )
