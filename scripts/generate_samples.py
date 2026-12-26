"""Genera imágenes de prueba sintéticas con placas estilo Perú para validar el módulo rápidamente."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples"


def render_peru_car_scene(
    plate_text: str,
    body_color: tuple[int, int, int],
    bg_color: tuple[int, int, int],
    header_color: tuple[int, int, int] = (35, 16, 217),
    plate_bg: tuple[int, int, int] = (242, 245, 248),
) -> np.ndarray:
    """Dibuja una escena limpia de vehículo con placa peruana legible por YOLO + OCR."""
    img = np.full((620, 920, 3), bg_color, dtype=np.uint8)

    # Piso / asfalto
    cv2.rectangle(img, (0, 470), (920, 620), (34, 38, 44), -1)

    # Silueta trasera del vehículo
    cv2.rectangle(img, (150, 120), (770, 520), body_color, -1)
    cv2.rectangle(img, (190, 150), (730, 295), (30, 36, 44), -1)  # Ventana trasera
    # Luces traseras
    cv2.rectangle(img, (175, 325), (275, 385), (35, 35, 200), -1)
    cv2.rectangle(img, (645, 325), (745, 385), (35, 35, 200), -1)
    # Parachoques
    cv2.rectangle(img, (160, 455), (760, 520), (38, 42, 48), -1)

    # Marco y placa peruana
    px1, py1, px2, py2 = 320, 342, 600, 438
    cv2.rectangle(img, (px1 - 6, py1 - 6), (px2 + 6, py2 + 6), (16, 16, 16), -1)
    cv2.rectangle(img, (px1, py1), (px2, py2), plate_bg, -1)
    cv2.rectangle(img, (px1, py1 + 24), (px2, py1 + 28), header_color, -1)
    cv2.putText(
        img,
        "PERU",
        (px1 + 112, py1 + 19),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (24, 24, 24),
        2,
        cv2.LINE_AA,
    )

    scale = 1.55 if len(plate_text) <= 7 else 1.38
    (tw, th), _ = cv2.getTextSize(plate_text, cv2.FONT_HERSHEY_SIMPLEX, scale, 4)
    tx = px1 + max(10, (px2 - px1 - tw) // 2)
    ty = py1 + 34 + (py2 - py1 - 34 + th) // 2 - 4
    cv2.putText(
        img,
        plate_text,
        (tx, ty),
        cv2.FONT_HERSHEY_SIMPLEX,
        scale,
        (12, 12, 12),
        4,
        cv2.LINE_AA,
    )
    return img


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    cases = [
        ("auto_lima_F4K729.jpg", "F4K-729", (72, 82, 96), (48, 56, 66), (35, 16, 217), (242, 245, 248)),
        ("auto_arequipa_V2M418.jpg", "V2M-418", (95, 58, 45), (50, 52, 58), (35, 16, 217), (242, 245, 248)),
        ("taxi_lima_C8B504.jpg", "C8B-504", (45, 155, 210), (45, 50, 55), (0, 185, 240), (242, 245, 248)),
        ("moto_trujillo_TBC1234.jpg", "TBC-1234", (55, 55, 65), (44, 48, 54), (190, 95, 20), (242, 245, 248)),
    ]

    for filename, plate, body, bg, hdr, pbg in cases:
        img = render_peru_car_scene(plate, body, bg, hdr, pbg)
        out_path = SAMPLES_DIR / filename
        cv2.imwrite(str(out_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
        print(f"Generado: {out_path}")


if __name__ == "__main__":
    main()
