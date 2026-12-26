"""Pruebas unitarias para el validador y corrector de placas peruanas (MTC / SUNARP v2)."""

from __future__ import annotations

import pytest

from app.alpr.peru_validator import SUNARP_ZONES, validate_peru_plate
from app.alpr.plate_analysis import PlateVisualProfile


def _make_profile(
    bg: str = "Blanco",
    stripe: str | None = None,
    ink: str = "Negro",
    small_e: bool = False,
) -> PlateVisualProfile:
    st = bg if stripe is None else stripe
    return PlateVisualProfile(
        background_color=bg,
        stripe_color=st,
        text_color=ink,
        summary=f"{bg} · {st} · {ink}",
        is_light_text=(ink == "Blanco"),
        has_small_left_prefix=small_e,
        left_glyph_height_ratio=0.58 if small_e else 1.0,
        body_crop_bgr=None,
    )


# ---------------------------------------------------------------------------
# 1. Las 14 Zonas Registrales SUNARP + E Nacional
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("letter", "expected_fragment"),
    [
        ("P", "Zona I"),
        ("M", "Zona II"),
        ("K", "Zona II"),
        ("S", "Zona III"),
        ("L", "Zona IV"),
        ("T", "Zona V"),
        ("U", "Zona VI"),
        ("H", "Zona VII"),
        ("W", "Zona VIII"),
        ("A", "Zona IX"),
        ("B", "Zona IX"),
        ("C", "Zona IX"),
        ("D", "Zona IX"),
        ("F", "Zona IX"),
        ("X", "Zona X"),
        ("Y", "Zona XI"),
        ("V", "Zona XII"),
        ("Z", "Zona XIII"),
        ("I", "Zona XIV"),
    ],
)
def test_all_14_sunarp_registry_zones(letter: str, expected_fragment: str):
    res = validate_peru_plate(f"{letter}1A-002")
    assert res.is_valid_peru is True
    assert res.formatted_plate == f"{letter}1A-002"
    assert res.format_code == "PE_AUTO_6"
    assert res.registry_zone is not None
    assert expected_fragment in res.registry_zone
    assert res.corrections == []


def test_zone_xiv_ayacucho_and_special_e_zone():
    res_i = validate_peru_plate("I1A-002")
    assert res_i.is_valid_peru is True
    assert res_i.registry_zone == SUNARP_ZONES["I"]
    assert "Ayacucho" in (res_i.registry_zone or "")

    res_e = validate_peru_plate("EGA-002")
    assert res_e.is_valid_peru is True
    assert res_e.format_code == "PE_SPECIAL_6"
    assert res_e.registry_zone == "Nacional (Placa Especial)"


# ---------------------------------------------------------------------------
# 2. Clasificación por rangos numéricos MTC (PE_AUTO_6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("plate", "expected_category_fragment"),
    [
        ("A1A-000", "Particular (Cat. M1)"),
        ("A1A-002", "Particular (Cat. M1)"),
        ("A1A-599", "Particular (Cat. M1)"),
        ("A1A-600", "Taxi / Colectivo (Cat. M1)"),
        ("A1A-602", "Taxi / Colectivo (Cat. M1)"),
        ("A1A-699", "Taxi / Colectivo (Cat. M1)"),
        ("A1A-700", "Transporte Urbano / Interurbano (Cat. M2/M3)"),
        ("A1A-702", "Transporte Urbano / Interurbano (Cat. M2/M3)"),
        ("A1A-799", "Transporte Urbano / Interurbano (Cat. M2/M3)"),
        ("A1A-800", "Transporte de Mercancías / Carga (Cat. N)"),
        ("A1A-802", "Transporte de Mercancías / Carga (Cat. N)"),
        ("A1A-949", "Transporte de Mercancías / Carga (Cat. N)"),
        ("A1A-950", "Transporte Interprovincial (Cat. M2/M3)"),
        ("A1A-969", "Transporte Interprovincial (Cat. M2/M3)"),
        ("A1A-970", "Remolque / Semirremolque (Cat. O)"),
        ("A1A-999", "Remolque / Semirremolque (Cat. O)"),
    ],
)
def test_ordinary_auto_numeric_ranges(plate: str, expected_category_fragment: str):
    res = validate_peru_plate(plate)
    assert res.is_valid_peru is True
    assert res.format_code == "PE_AUTO_6"
    assert res.formatted_plate == plate
    assert expected_category_fragment in res.vehicle_category


# ---------------------------------------------------------------------------
# 3. Preservación de letras válidas (I, O, Q), rechazo de Ñ y corrección en slots numéricos/letras
# ---------------------------------------------------------------------------


def test_valid_letters_preserved_without_false_mutations():
    # Placa rotativa real ERI-317 (con letra 'I' en pos 3) no debe mutar a ERL-317
    res_eri = validate_peru_plate("ERI317")
    assert res_eri.is_valid_peru is True
    assert res_eri.formatted_plate == "ERI-317"
    assert res_eri.format_code == "PE_SPECIAL_6"
    assert res_eri.vehicle_category == "Placa Rotativa (ERA–ERZ)"
    assert res_eri.registry_zone == "Nacional (Placa Especial)"
    assert res_eri.corrections == []

    # Placas ordinarias con letra 'I' en pos 2 (ej. SUTRAN HIJ-965, BIW-993) se preservan exactas
    res_hij = validate_peru_plate("HIJ-965")
    assert res_hij.is_valid_peru is True
    assert res_hij.formatted_plate == "HIJ-965"
    assert res_hij.format_code == "PE_AUTO_6"
    assert res_hij.corrections == []

    res_biw = validate_peru_plate("BIW-993")
    assert res_biw.is_valid_peru is True
    assert res_biw.formatted_plate == "BIW-993"
    assert res_biw.format_code == "PE_AUTO_6"
    assert res_biw.corrections == []

    # Pos 1 = 'I' (Zona XIV Ayacucho) y letras O/Q en slots que ya aceptan letras no se mutan
    res_i1 = validate_peru_plate("I1A002", max_edits=0)
    assert res_i1.is_valid_peru is True
    assert res_i1.formatted_plate == "I1A-002"
    assert "Ayacucho" in (res_i1.registry_zone or "")
    assert res_i1.corrections == []

    res_emi = validate_peru_plate("EMI-000")
    assert res_emi.is_valid_peru is True
    assert res_emi.formatted_plate == "EMI-000"
    assert res_emi.corrections == []


def test_strict_numeric_and_letter_slot_corrections_and_enye_rejection():
    # En slots estrictamente numéricos (D), O/Q/I/B/S sí se corrigen a dígitos
    res_ob = validate_peru_plate("F2AOB5")
    assert res_ob.is_valid_peru is True
    assert res_ob.formatted_plate == "F2A-085"
    assert len(res_ob.corrections) == 2

    res_o15 = validate_peru_plate("A1B-O15")
    assert res_o15.is_valid_peru is True
    assert res_o15.formatted_plate == "A1B-015"
    assert len(res_o15.corrections) == 1

    res_qi = validate_peru_plate("A1A-QI2")
    assert res_qi.is_valid_peru is True
    assert res_qi.formatted_plate == "A1A-012"
    assert len(res_qi.corrections) == 2

    res_s = validate_peru_plate("A1A-5S2")
    assert res_s.is_valid_peru is True
    assert res_s.formatted_plate == "A1A-552"
    assert len(res_s.corrections) == 1

    # En slots estrictamente de letra (Z_ORD / L), dígitos sí se corrigen a letras
    res_01 = validate_peru_plate("01A123")
    assert res_01.is_valid_peru is True
    assert res_01.formatted_plate == "D1A-123"
    assert "Lima" in (res_01.registry_zone or "")
    assert len(res_01.corrections) == 1

    res_81 = validate_peru_plate("81K456")
    assert res_81.is_valid_peru is True
    assert res_81.formatted_plate == "B1K-456"
    assert len(res_81.corrections) == 1

    # Ñ nunca existe en placas peruanas
    assert validate_peru_plate("AÑA002").is_valid_peru is False
    assert validate_peru_plate("Ñ1A002").is_valid_peru is False
    assert validate_peru_plate("PAÑ002").is_valid_peru is False


def test_car_plate_ocr_confusion_and_header_strip():
    res = validate_peru_plate("F2AOB5")
    assert res.is_valid_peru is True
    assert res.formatted_plate == "F2A-085"
    assert len(res.corrections) == 2
    assert "Lima" in (res.registry_zone or "")

    res_digit = validate_peru_plate("81K456")
    assert res_digit.is_valid_peru is True
    assert res_digit.formatted_plate == "B1K-456"

    res_header = validate_peru_plate("PERUC4X789")
    assert res_header.is_valid_peru is True
    assert res_header.formatted_plate == "C4X-789"
    assert "Urbano" in res_header.vehicle_category
    assert any("PERU" in c for c in res_header.corrections)


# ---------------------------------------------------------------------------
# 4. Motocicletas y Mototaxis (Cat. L1-L4 vs Cat. L5, Azul / Clásica / Nueva 7)
# ---------------------------------------------------------------------------


def test_blue_motorcycle_l1_l4_vs_l5():
    res_moto = validate_peru_plate("A10000")
    assert res_moto.is_valid_peru is True
    assert res_moto.formatted_plate == "A1-0000"
    assert res_moto.format_code == "PE_MOTO_BLUE_6"
    assert "L1–L4" in res_moto.vehicle_category
    assert "Lima" in (res_moto.registry_zone or "")

    res_moto_edge = validate_peru_plate("V1-5999")
    assert res_moto_edge.is_valid_peru is True
    assert res_moto_edge.format_code == "PE_MOTO_BLUE_6"
    assert "L1–L4" in res_moto_edge.vehicle_category
    assert "Arequipa" in (res_moto_edge.registry_zone or "")

    res_trimoto = validate_peru_plate("A1-6000")
    assert res_trimoto.is_valid_peru is True
    assert res_trimoto.formatted_plate == "A1-6000"
    assert res_trimoto.format_code == "PE_MOTO_BLUE_6"
    assert "L5" in res_trimoto.vehicle_category
    assert "Mototaxi" in res_trimoto.vehicle_category


def test_blue_motorcycle_two_letter_ab1234_with_visual_profile():
    # Fondo Azul + AB1234 (con o sin guion) -> PE_MOTO_BLUE_6 Moto Particular (Cat. L1-L4)
    blue_moto = _make_profile(bg="Azul", stripe="Azul", ink="Negro")
    for raw in ("AB-1234", "AB1234"):
        res = validate_peru_plate(raw, visual_profile=blue_moto)
        assert res.is_valid_peru is True
        assert res.formatted_plate == "AB-1234"
        assert res.format_code == "PE_MOTO_BLUE_6"
        assert "L1–L4" in res.vehicle_category
        assert "Lima" in (res.registry_zone or "")

    # Fondo Azul + franja Amarilla + AB1234 -> PE_MOTO_BLUE_6 Mototaxi (Cat. L5)
    blue_mototaxi = _make_profile(bg="Azul", stripe="Amarillo", ink="Negro")
    for raw in ("AB-1234", "AB1234"):
        res = validate_peru_plate(raw, visual_profile=blue_mototaxi)
        assert res.is_valid_peru is True
        assert res.formatted_plate == "AB-1234"
        assert res.format_code == "PE_MOTO_BLUE_6"
        assert "L5" in res.vehicle_category
        assert "Mototaxi" in res.vehicle_category
        assert "Lima" in (res.registry_zone or "")

    # Sin fondo azul: AB1234 sin guion sigue siendo auto AB1-234; AB-1234 con guion es formato antiguo
    res_auto = validate_peru_plate("AB1234")
    assert res_auto.formatted_plate == "AB1-234"
    assert res_auto.format_code == "PE_AUTO_6"

    res_legacy = validate_peru_plate("AB-1234")
    assert res_legacy.formatted_plate == "AB-1234"
    assert res_legacy.format_code == "PE_LEGACY_OR_DIP_6"


@pytest.mark.parametrize(
    ("bg", "stripe", "expected_fragment"),
    [
        ("Blanco", "Blanco", "Particular (Cat. M1)"),
        ("Blanco", "Amarillo", "Taxi / Colectivo (Cat. M1)"),
        ("Blanco", "Verde", "Transporte Urbano / Interurbano (Cat. M2/M3)"),
        ("Blanco", "Naranja", "Transporte Interprovincial (Cat. M2/M3)"),
        ("Amarillo", "Amarillo", "Transporte de Mercancías / Carga (Cat. N)"),
        ("Amarillo", "Negro", "Transporte de Mercancías / Carga (Cat. N)"),
        ("Amarillo", "Otro", "Transporte de Mercancías / Carga (Cat. N)"),
        ("Amarillo", "Blanco", "Remolque / Semirremolque (Cat. O)"),
    ],
)
def test_ordinary_auto_visual_color_service_classification(
    bg: str, stripe: str, expected_fragment: str
):
    profile = _make_profile(bg=bg, stripe=stripe, ink="Negro")
    res = validate_peru_plate("ABC-123", visual_profile=profile)
    assert res.is_valid_peru is True
    assert res.formatted_plate == "ABC-123"
    assert res.format_code == "PE_AUTO_6"
    assert expected_fragment in res.vehicle_category


def test_classic_motorcycle_l1_l4_vs_l5():
    res_l1 = validate_peru_plate("12345A")
    assert res_l1.is_valid_peru is True
    assert res_l1.formatted_plate == "1234-5A"
    assert res_l1.format_code == "PE_MOTO_CLASSIC_6"
    assert "L1–L4" in res_l1.vehicle_category
    assert "Lima" in (res_l1.registry_zone or "")

    res_l5 = validate_peru_plate("9876XV")
    assert res_l5.is_valid_peru is True
    assert res_l5.formatted_plate == "9876-XV"
    assert res_l5.format_code == "PE_MOTO_CLASSIC_6"
    assert "L5" in res_l5.vehicle_category
    assert "Arequipa" in (res_l5.registry_zone or "")

    # Zona XIV Ayacucho en última posición de moto clásica
    res_ayacucho = validate_peru_plate("62005I")
    assert res_ayacucho.is_valid_peru is True
    assert res_ayacucho.formatted_plate == "6200-5I"
    assert "Ayacucho" in (res_ayacucho.registry_zone or "")
    assert "L5" in res_ayacucho.vehicle_category


def test_new_motorcycle_7_char_with_visual_profile():
    # Sin perfil visual -> Cat. L1-L4 / L6-L7
    res_default = validate_peru_plate("TBC1234")
    assert res_default.is_valid_peru is True
    assert res_default.formatted_plate == "TBC-1234"
    assert res_default.format_code == "PE_MOTO_NEW_7"
    assert "Trujillo" in (res_default.registry_zone or "")
    assert "L1–L4" in res_default.vehicle_category

    # Franja blanca -> Cat. L1-L4 / L6-L7
    white_profile = _make_profile(bg="Blanco", stripe="Blanco")
    res_white = validate_peru_plate("ABC1234", visual_profile=white_profile)
    assert res_white.is_valid_peru is True
    assert res_white.format_code == "PE_MOTO_NEW_7"
    assert "L1–L4" in res_white.vehicle_category

    # Franja amarilla -> Cat. L5 Mototaxi
    yellow_stripe_profile = _make_profile(bg="Blanco", stripe="Amarillo")
    res_l5 = validate_peru_plate("ABC1234", visual_profile=yellow_stripe_profile)
    assert res_l5.is_valid_peru is True
    assert res_l5.formatted_plate == "ABC-1234"
    assert res_l5.format_code == "PE_MOTO_NEW_7"
    assert "L5" in res_l5.vehicle_category
    assert "Mototaxi" in res_l5.vehicle_category


# ---------------------------------------------------------------------------
# 5. Placas Especiales MTC (PE_SPECIAL_6) y cruce visual con PlateVisualProfile
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("plate", "expected_fragment"),
    [
        ("EGA-002", "Gubernamental"),
        ("EPA-000", "Policial"),
        ("EUA-000", "Emergencia"),
        ("ECD-002", "Diplomático"),
        ("ECC-015", "Consular"),
        ("EMI-008", "Misión Internacional"),
        ("ETA-010", "Técnico Administrativo"),
        ("ERM-000", "Placa Rotativa (ERA–ERZ)"),
        ("ERI-317", "Placa Rotativa (ERA–ERZ)"),
        ("EEX-002", "Exhibición"),
        ("EZA-000", "Temporal"),
    ],
)
def test_all_special_e_plates(plate: str, expected_fragment: str):
    res = validate_peru_plate(plate)
    assert res.is_valid_peru is True
    assert res.formatted_plate == plate
    assert res.format_code == "PE_SPECIAL_6"
    assert expected_fragment in res.vehicle_category
    assert res.registry_zone == "Nacional (Placa Especial)"
    assert res.corrections == []


def test_tiny_e_prefix_recovery_without_visual_profile():
    for raw, expected_plate, cat_frag in [
        ("PA000", "EPA-000", "Policial"),
        ("GA002", "EGA-002", "Gubernamental"),
        ("UA000", "EUA-000", "Emergencia"),
        ("CD002", "ECD-002", "Diplomático"),
        ("CC001", "ECC-001", "Consular"),
        ("MI005", "EMI-005", "Misión Internacional"),
        ("TA009", "ETA-009", "Técnico Administrativo"),
        ("RM000", "ERM-000", "Rotativa"),
        ("EX002", "EEX-002", "Exhibición"),
        ("ZA000", "EZA-000", "Temporal"),
    ]:
        res = validate_peru_plate(raw)
        assert res.is_valid_peru is True
        assert res.formatted_plate == expected_plate
        assert res.format_code == "PE_SPECIAL_6"
        assert cat_frag in res.vehicle_category
        assert any("Prefijo especial" in c for c in res.corrections)


def test_visual_crosscheck_emergency_red_white():
    # OCR leyó LUA000 en placa ROJA con letras BLANCAS -> debe recuperar EUA-000
    red_white = _make_profile(bg="Rojo", stripe="Rojo", ink="Blanco", small_e=False)
    res = validate_peru_plate("LUA000", visual_profile=red_white)
    assert res.is_valid_peru is True
    assert res.formatted_plate == "EUA-000"
    assert res.format_code == "PE_SPECIAL_6"
    assert "Emergencia" in res.vehicle_category
    assert any("Rojo/Blanco" in c and "'E'" in c for c in res.corrections)


def test_visual_crosscheck_temporal_yellow_with_small_prefix():
    # OCR leyó EEA000 en placa AMARILLA con prefijo E reducido -> debe corregir a EZA-000
    yellow_special = _make_profile(bg="Amarillo", stripe="Amarillo", ink="Negro", small_e=True)
    res = validate_peru_plate("EEA000", visual_profile=yellow_special)
    assert res.is_valid_peru is True
    assert res.formatted_plate == "EZA-000"
    assert res.format_code == "PE_SPECIAL_6"
    assert "Temporal" in res.vehicle_category
    assert any("Amarillo" in c and "'Z'" in c for c in res.corrections)

    # Placa de carga amarilla SIN prefijo E reducido NO se altera
    yellow_cargo = _make_profile(bg="Amarillo", stripe="Amarillo", ink="Negro", small_e=False)
    res_cargo = validate_peru_plate("A1A802", visual_profile=yellow_cargo)
    assert res_cargo.is_valid_peru is True
    assert res_cargo.formatted_plate == "A1A-802"
    assert res_cargo.format_code == "PE_AUTO_6"
    assert "Carga" in res_cargo.vehicle_category
    assert res_cargo.corrections == []


def test_visual_crosscheck_gubernamental_white_black_with_small_prefix():
    # OCR leyó EEA002 en placa BLANCA/NEGRA con prefijo E reducido -> debe corregir a EGA-002
    white_special = _make_profile(bg="Blanco", stripe="Blanco", ink="Negro", small_e=True)
    res = validate_peru_plate("EEA002", visual_profile=white_special)
    assert res.is_valid_peru is True
    assert res.formatted_plate == "EGA-002"
    assert res.format_code == "PE_SPECIAL_6"
    assert "Gubernamental" in res.vehicle_category
    assert any("Gubernamental" in c and "'G'" in c for c in res.corrections)


def test_visual_crosscheck_police_exhibition_diplomatic_rotativa():
    green_pnp = _make_profile(bg="Verde", ink="Negro", small_e=True)
    res_pnp = validate_peru_plate("FPA000", visual_profile=green_pnp)
    assert res_pnp.formatted_plate == "EPA-000"
    assert res_pnp.format_code == "PE_SPECIAL_6"
    assert "Policial" in res_pnp.vehicle_category

    orange_ex = _make_profile(bg="Naranja", ink="Negro", small_e=True)
    res_ex = validate_peru_plate("FEX002", visual_profile=orange_ex)
    assert res_ex.formatted_plate == "EEX-002"
    assert res_ex.format_code == "PE_SPECIAL_6"
    assert "Exhibición" in res_ex.vehicle_category

    white_red = _make_profile(bg="Blanco", ink="Rojo", small_e=True)
    res_dip = validate_peru_plate("LCD002", visual_profile=white_red)
    assert res_dip.formatted_plate == "ECD-002"
    assert res_dip.format_code == "PE_SPECIAL_6"
    assert "Diplomático" in res_dip.vehicle_category

    white_blue = _make_profile(bg="Blanco", ink="Azul", small_e=True)
    res_rot = validate_peru_plate("LRM000", visual_profile=white_blue)
    assert res_rot.formatted_plate == "ERM-000"
    assert res_rot.format_code == "PE_SPECIAL_6"
    assert "Rotativa" in res_rot.vehicle_category


# ---------------------------------------------------------------------------
# 6. Compatibilidad diplomática clásica y rechazos
# ---------------------------------------------------------------------------


def test_legacy_diplomatic_plates():
    res_cd = validate_peru_plate("CD-1234")
    assert res_cd.is_valid_peru is True
    assert res_cd.formatted_plate == "CD-1234"
    assert res_cd.format_code == "PE_LEGACY_OR_DIP_6"
    assert "Diplomático" in res_cd.vehicle_category

    res_mi = validate_peru_plate("MI-1234")
    assert res_mi.is_valid_peru is True
    assert res_mi.formatted_plate == "MI-1234"
    assert res_mi.format_code == "PE_LEGACY_OR_DIP_6"
    assert "Misión Internacional" in res_mi.vehicle_category


def test_invalid_and_too_many_edits_rejected():
    res_bad = validate_peru_plate("INVALIDO999")
    assert res_bad.is_valid_peru is False
    assert res_bad.format_code == "UNKNOWN"

    res_many = validate_peru_plate("ABCDEF")
    assert res_many.is_valid_peru is False

    res_empty = validate_peru_plate("   ")
    assert res_empty.is_valid_peru is False
    assert res_empty.format_code == "EMPTY"


def test_plate_detection_schema_backward_compatible_and_new_fields():
    from app.schemas import BoundingBoxSchema, PlateDetectionSchema

    bbox = BoundingBoxSchema(x1=0, y1=0, x2=100, y2=40, width=100, height=40)

    # Compatibilidad hacia atrás (sin campos nuevos)
    legacy = PlateDetectionSchema(
        plate="A1A-002",
        raw_ocr="A1A002",
        is_valid_peru=True,
        format_code="PE_AUTO_6",
        vehicle_category="Particular (Cat. M1)",
        registry_zone="Zona IX — Lima y Callao",
        detection_confidence=0.95,
        ocr_confidence=0.98,
        combined_confidence=0.97,
        sharpness=250.0,
        bbox=bbox,
    )
    assert legacy.visual_color is None
    assert legacy.special_prefix_detected is False

    # Con campos nuevos poblados
    modern = PlateDetectionSchema(
        plate="EUA-000",
        raw_ocr="LUA000",
        is_valid_peru=True,
        format_code="PE_SPECIAL_6",
        vehicle_category="Placa de Emergencia / Bomberos (EUA–EUZ)",
        registry_zone="Nacional (Placa Especial)",
        visual_color="Rojo · texto blanco",
        special_prefix_detected=True,
        detection_confidence=0.92,
        ocr_confidence=0.91,
        combined_confidence=0.9135,
        sharpness=210.0,
        bbox=bbox,
    )
    assert modern.visual_color == "Rojo · texto blanco"
    assert modern.special_prefix_detected is True
