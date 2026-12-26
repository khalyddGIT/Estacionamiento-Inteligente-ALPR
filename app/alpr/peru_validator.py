"""Validador, normalizador y corrector posicional de placas vehiculares de Perú (MTC / SUNARP v2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.alpr.plate_analysis import PlateVisualProfile

SlotType = Literal[
    "E",         # Prefijo literal 'E' obligatorio para Placas Especiales MTC
    "Z_ORD",     # Letra de Zona Registral SUNARP ordinaria (excluye E y Ñ; preserva letras válidas)
    "L_CORR",    # Letra correlativa estricta (excluye Ñ; corrige solo dígitos a letras)
    "L_SPEC",    # Letra en placa especial MTC (excluye Ñ; corrige solo dígitos a letras)
    "L_LEGACY",  # Letra en placa diplomática/antigua (excluye E en pos 1 y Ñ; corrige solo dígitos)
    "A_CORR",    # Alfanumérico correlativo (0-9 o letra A-Z; excluye Ñ; nunca muta letras válidas)
    "D",         # Dígito estricto (0-9; aplica CHAR_TO_DIGIT)
]

# Tabla oficial completa de las 14 Zonas Registrales SUNARP (Anexo II D.S. 017-2008-MTC) + E Nacional
SUNARP_ZONES: dict[str, str] = {
    "P": "Zona I — Piura (Piura y Tumbes)",
    "M": "Zona II — Chiclayo (Lambayeque, Cajamarca y Amazonas)",
    "K": "Zona II — Chiclayo (Lambayeque, Cajamarca y Amazonas)",
    "S": "Zona III — Moyobamba (San Martín)",
    "L": "Zona IV — Iquitos (Loreto)",
    "T": "Zona V — Trujillo (La Libertad)",
    "U": "Zona VI — Pucallpa (Ucayali)",
    "H": "Zona VII — Huaraz (Áncash)",
    "W": "Zona VIII — Huancayo (Junín, Huánuco y Pasco)",
    "A": "Zona IX — Lima y Callao",
    "B": "Zona IX — Lima y Callao",
    "C": "Zona IX — Lima y Callao",
    "D": "Zona IX — Lima y Callao",
    "F": "Zona IX — Lima y Callao",
    "X": "Zona X — Cusco (Cusco, Apurímac y Madre de Dios)",
    "Y": "Zona XI — Ica (Ica, Ayacucho y Huancavelica)",
    "V": "Zona XII — Arequipa",
    "Z": "Zona XIII — Tacna (Tacna, Moquegua y Puno)",
    "I": "Zona XIV — Ayacucho",
    "E": "Nacional (Placa Especial)",
}

# Prefijos exactos de 3 letras para Placas de Gracia (MTC)
SPECIAL_PREFIXES_3: dict[str, str] = {
    "ECD": "Placa de Gracia — Cuerpo Diplomático (ECD)",
    "ECC": "Placa de Gracia — Cuerpo Consular (ECC)",
    "EMI": "Placa de Gracia — Misión Internacional (EMI)",
    "ETA": "Placa de Gracia — Técnico Administrativo (ETA)",
}

# Subprefijos de 2 letras para Placas Especiales MTC y formato diplomático clásico
SPECIAL_SUBPREFIXES: dict[str, str] = {
    "EG": "Placa Gubernamental (EGA–EGZ)",
    "EP": "Placa Policial — PNP (EPA–EPZ)",
    "EU": "Placa de Emergencia / Bomberos (EUA–EUZ)",
    "EC": "Placa de Gracia — Cuerpo Diplomático / Consular (EC*)",
    "EM": "Placa de Gracia — Misión Internacional (EM*)",
    "ET": "Placa de Gracia — Técnico Administrativo (ET*)",
    "ER": "Placa Rotativa (ERA–ERZ)",
    "EE": "Placa de Exhibición (EEX–EEZ)",
    "EZ": "Placa Temporal (EZA–EZZ)",
    "CD": "Cuerpo Diplomático",
    "CC": "Cuerpo Consular",
    "MI": "Misión Internacional",
}

# Matriz de confusión OCR típica en placas metálicas (alfabeto MTC: sin O, Q, Ñ)
CHAR_TO_DIGIT: dict[str, str] = {
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "J": "1",
    "Z": "2",
    "A": "4",
    "S": "5",
    "G": "6",
    "T": "7",
    "B": "8",
}

DIGIT_TO_CHAR: dict[str, str] = {
    "0": "D",
    "1": "L",
    "2": "Z",
    "4": "A",
    "5": "S",
    "6": "G",
    "7": "T",
    "8": "B",
}

_MTC_SPECIAL_2LETTER_CODES: frozenset[str] = frozenset(
    {"GA", "PA", "UA", "CD", "CC", "MI", "TA", "RM", "EX", "ZA"}
)

_MTC_SPECIAL_SECOND_LETTERS: frozenset[str] = frozenset(
    {"G", "P", "U", "C", "M", "T", "R", "E", "Z"}
)


@dataclass(frozen=True)
class PlateValidationResult:
    """Resultado estructurado de la validación y normalización para Perú."""

    raw_text: str
    cleaned_text: str
    formatted_plate: str
    is_valid_peru: bool
    format_code: str
    vehicle_category: str
    registry_zone: str | None
    corrections: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _FormatSpec:
    code: str
    pattern: tuple[SlotType, ...]
    hyphen_index: int
    category: str
    zone_index: int | None
    priority: int  # Menor número = mayor prioridad en empate


_PERU_FORMATS: tuple[_FormatSpec, ...] = (
    # Placas Especiales MTC (prefijo E reducido + 2 letras + 3 dígitos): EGA-002, EPA-000, EUA-000...
    _FormatSpec(
        code="PE_SPECIAL_6",
        pattern=("E", "L_SPEC", "L_SPEC", "D", "D", "D"),
        hyphen_index=3,
        category="Placa Especial / Oficial (MTC)",
        zone_index=0,
        priority=0,
    ),
    # Motos / trimotos placa azul (D.S. 017-2008-MTC): A1-0000 / A1-6000 (1 letra + 5 dígitos)
    _FormatSpec(
        code="PE_MOTO_BLUE_6",
        pattern=("Z_ORD", "D", "D", "D", "D", "D"),
        hyphen_index=2,
        category="Moto Particular (Cat. L1–L4 — Placa Azul)",
        zone_index=0,
        priority=0,
    ),
    # Autos, camionetas, taxis, buses, carga y remolques (Placa Única Nacional): XXX-123 / A1A-002
    _FormatSpec(
        code="PE_AUTO_6",
        pattern=("Z_ORD", "A_CORR", "A_CORR", "D", "D", "D"),
        hyphen_index=3,
        category="Particular (Cat. M1)",
        zone_index=0,
        priority=1,
    ),
    # Motos y vehículos menores — Nuevo formato D.S. 021-2024/2025-MTC: ABC-1234
    _FormatSpec(
        code="PE_MOTO_NEW_7",
        pattern=("Z_ORD", "L_CORR", "L_CORR", "D", "D", "D", "D"),
        hyphen_index=3,
        category="Moto / Vehículo Menor (Cat. L1–L4 / L6–L7 — Nuevo Formato)",
        zone_index=0,
        priority=1,
    ),
    # Motos y mototaxis — Serie invertida clásica (D.S. 016-2012-MTC): 1234-5A / 1234-AB
    _FormatSpec(
        code="PE_MOTO_CLASSIC_6",
        pattern=("D", "D", "D", "D", "A_CORR", "Z_ORD"),
        hyphen_index=4,
        category="Moto Particular (Cat. L1–L4 — Formato Clásico)",
        zone_index=5,
        priority=2,
    ),
    # Placas diplomáticas clásicas o antiguas de 2 letras + 4 dígitos: CD-1234 / AB-1234
    _FormatSpec(
        code="PE_LEGACY_OR_DIP_6",
        pattern=("L_LEGACY", "L_LEGACY", "D", "D", "D", "D"),
        hyphen_index=2,
        category="Diplomática / Formato Antiguo",
        zone_index=0,
        priority=3,
    ),
)


def _strip_peru_header(alnum: str) -> tuple[str, list[str]]:
    """Elimina la palabra 'PERU' si el OCR incluyó el encabezado superior de la placa."""
    notes: list[str] = []
    if len(alnum) in (10, 11):
        if alnum.startswith("PERU"):
            notes.append("Encabezado 'PERU' removido al inicio")
            return alnum[4:], notes
        if alnum.endswith("PERU"):
            notes.append("Encabezado 'PERU' removido al final")
            return alnum[:-4], notes
    elif len(alnum) == 9:
        if alnum.startswith("PERU") and alnum[4:6] in _MTC_SPECIAL_2LETTER_CODES:
            notes.append("Encabezado 'PERU' removido al inicio")
            return alnum[4:], notes
        if alnum.endswith("PERU") and alnum[:2] in _MTC_SPECIAL_2LETTER_CODES:
            notes.append("Encabezado 'PERU' removido al final")
            return alnum[:-4], notes
    return alnum, notes


def _recover_tiny_e_prefix(alnum: str) -> tuple[str, list[str]]:
    """Recupera la 'E' pequeña lateral en placas especiales MTC (ej. PA000 → EPA000)."""
    if len(alnum) == 5 and alnum[:2] in _MTC_SPECIAL_2LETTER_CODES:
        if all(ch.isdigit() or ch in CHAR_TO_DIGIT for ch in alnum[2:]):
            return "E" + alnum, ["Prefijo especial 'E' inferido (normativa MTC)"]
    return alnum, []


def _apply_visual_corrections(
    alnum: str,
    visual_profile: PlateVisualProfile,
) -> tuple[str, list[str]]:
    """Aplica desambiguación cruzada con color oficial MTC y geometría del prefijo 'E'."""
    notes: list[str] = []
    bg = visual_profile.background_color
    ink = visual_profile.text_color
    small_e = visual_profile.has_small_left_prefix

    # Si OCR omitió la 'E' pequeña (5 chars) pero la geometría confirmó prefijo reducido
    if (
        len(alnum) == 5
        and small_e
        and all(ch.isdigit() or ch in CHAR_TO_DIGIT for ch in alnum[2:])
    ):
        first_letter = alnum[0] if alnum[0].isalpha() else DIGIT_TO_CHAR.get(alnum[0], "")
        second_ok = (alnum[1].isalpha() and alnum[1] != "Ñ") or alnum[1] in DIGIT_TO_CHAR
        if first_letter in _MTC_SPECIAL_SECOND_LETTERS and second_ok:
            alnum = "E" + alnum
            notes.append("Prefijo especial 'E' recuperado por geometría visual")

    if len(alnum) != 6:
        return alnum, notes

    # 1) Emergencia (Rojo + Texto Blanco -> EUA–EUZ)
    if bg == "Rojo" and ink == "Blanco":
        if alnum[0] != "E" and (alnum[1:3] == "UA" or (small_e and alnum[1] == "U")):
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(f"Pos 1: '{orig}' → 'E' (color Rojo/Blanco = Emergencia MTC EU*)")
        elif alnum[0] == "E" and alnum[1] != "U":
            orig = alnum[1]
            alnum = "EU" + alnum[2:]
            notes.append(f"Pos 2: '{orig}' → 'U' (color Rojo/Blanco = Emergencia MTC EU*)")
        return alnum, notes

    # 2) Temporal (Amarillo + Prefijo E reducido o texto Azul -> EZA–EZZ)
    if bg == "Amarillo" and (small_e or ink == "Azul"):
        if alnum.startswith("E") and alnum[1] != "Z":
            orig = alnum[1]
            alnum = "EZ" + alnum[2:]
            notes.append(
                f"Pos 2: '{orig}' → 'Z' (color Amarillo + prefijo E = Temporal MTC EZ*)"
            )
        elif not alnum.startswith("E") and alnum[1] == "Z":
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(
                f"Pos 1: '{orig}' → 'E' (color Amarillo + prefijo E = Temporal MTC EZ*)"
            )
        return alnum, notes

    # 3) Gubernamental (Blanco + Texto Negro + Prefijo E reducido -> EGA–EGZ)
    if bg == "Blanco" and ink == "Negro" and small_e:
        if alnum.startswith("EE"):
            alnum = "EG" + alnum[2:]
            notes.append(
                "Pos 2: 'E' → 'G' (color Blanco/Negro + prefijo E = Gubernamental MTC EG*)"
            )
        elif not alnum.startswith("E") and alnum[1:3] == "GA":
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(
                f"Pos 1: '{orig}' → 'E' (color Blanco/Negro + prefijo E = Gubernamental MTC EG*)"
            )
        return alnum, notes

    # 4) Policial PNP (Fondo Verde -> EPA–EPZ)
    if bg == "Verde":
        if alnum[0] != "E" and (alnum[1] == "P" or small_e):
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(f"Pos 1: '{orig}' → 'E' (color Verde = Policial PNP MTC EP*)")
        elif alnum[0] == "E" and alnum[1] != "P" and small_e:
            orig = alnum[1]
            alnum = "EP" + alnum[2:]
            notes.append(f"Pos 2: '{orig}' → 'P' (color Verde = Policial PNP MTC EP*)")
        return alnum, notes

    # 5) Exhibición (Fondo Naranja -> EEX–EEZ)
    if bg == "Naranja":
        if alnum[0] != "E" and (alnum[1:3] in ("EX", "EY", "EZ") or small_e):
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(f"Pos 1: '{orig}' → 'E' (color Naranja = Exhibición MTC EE*)")
        elif alnum[0] == "E" and alnum[1] != "E" and small_e:
            orig = alnum[1]
            alnum = "EE" + alnum[2:]
            notes.append(f"Pos 2: '{orig}' → 'E' (color Naranja = Exhibición MTC EE*)")
        return alnum, notes

    # 6) De Gracia / Diplomática (Fondo Blanco + Texto Rojo -> ECD/ECC/EMI/ETA)
    if bg == "Blanco" and ink == "Rojo":
        if alnum[0] != "E" and (
            alnum[1:3] in ("CD", "CC", "MI", "TA")
            or (small_e and alnum[1] in ("C", "M", "T"))
        ):
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(f"Pos 1: '{orig}' → 'E' (color Blanco/Rojo = Placa de Gracia MTC)")
        return alnum, notes

    # 7) Rotativa (Fondo Blanco + Texto Azul -> ERA–ERZ)
    if bg == "Blanco" and ink == "Azul":
        if alnum[0] != "E" and (alnum[1] == "R" or small_e):
            orig = alnum[0]
            alnum = "E" + alnum[1:]
            notes.append(f"Pos 1: '{orig}' → 'E' (color Blanco/Azul = Rotativa MTC ER*)")
        elif alnum[0] == "E" and alnum[1] != "R" and small_e:
            orig = alnum[1]
            alnum = "ER" + alnum[2:]
            notes.append(f"Pos 2: '{orig}' → 'R' (color Blanco/Azul = Rotativa MTC ER*)")
        return alnum, notes

    return alnum, notes


def _fit_to_spec(
    alnum: str,
    spec: _FormatSpec,
    max_edits: int,
) -> tuple[str, list[str], int] | None:
    """Ajusta la cadena al patrón oficial MTC aplicando correcciones OCR solo en slots incompatibles."""
    if len(alnum) != len(spec.pattern):
        return None

    chars = list(alnum)
    corrections: list[str] = []

    for idx, (ch, expected) in enumerate(zip(chars, spec.pattern)):
        # La letra Ñ nunca existe en placas peruanas
        if ch == "Ñ":
            return None

        if expected == "E":
            if ch != "E":
                return None

        elif expected == "D":
            if ch.isdigit():
                continue
            replacement = CHAR_TO_DIGIT.get(ch)
            if replacement is None:
                return None
            chars[idx] = replacement
            corrections.append(f"Pos {idx + 1}: '{ch}' → '{replacement}'")

        elif expected == "Z_ORD":
            # Zona registral ordinaria: 'E' es exclusiva de Placas Especiales; preserva cualquier otra letra
            if ch == "E":
                return None
            if ch.isalpha():
                continue
            replacement = DIGIT_TO_CHAR.get(ch)
            if replacement is None:
                return None
            chars[idx] = replacement
            corrections.append(f"Pos {idx + 1}: '{ch}' → '{replacement}'")

        elif expected == "A_CORR":
            # Alfanumérico: permite cualquier dígito 0-9 o letra A-Z sin mutar letras válidas
            if ch.isdigit() or ch.isalpha():
                continue
            return None

        elif expected == "L_CORR":
            # Letra estricta (pos 2-3 en PE_MOTO_NEW_7): preserva letras; corrige solo dígitos
            if ch.isalpha():
                continue
            replacement = DIGIT_TO_CHAR.get(ch)
            if replacement is None:
                return None
            chars[idx] = replacement
            corrections.append(f"Pos {idx + 1}: '{ch}' → '{replacement}'")

        elif expected == "L_SPEC":
            # Letras de placa especial: preserva cualquier letra válida (ej. ERI-317, EMI-008); corrige solo dígitos
            if ch.isalpha():
                continue
            if idx == 2 and chars[1] == "M" and ch == "1":
                replacement = "I"
            else:
                replacement = DIGIT_TO_CHAR.get(ch)
            if replacement is None:
                return None
            chars[idx] = replacement
            corrections.append(f"Pos {idx + 1}: '{ch}' → '{replacement}'")

        elif expected == "L_LEGACY":
            # Letras en formato diplomático/antiguo: excluye 'E' en pos 1; preserva cualquier otra letra
            if idx == 0 and ch == "E":
                return None
            if ch.isalpha():
                continue
            if idx == 1 and chars[0] == "M" and ch == "1":
                replacement = "I"
            else:
                replacement = DIGIT_TO_CHAR.get(ch)
            if replacement is None:
                return None
            chars[idx] = replacement
            corrections.append(f"Pos {idx + 1}: '{ch}' → '{replacement}'")

        if len(corrections) > max_edits:
            return None

    return "".join(chars), corrections, len(corrections)


def _classify_auto_6(
    candidate: str,
    visual_profile: PlateVisualProfile | None = None,
) -> str:
    """Clasifica vehículos ordinarios de 6 caracteres (PE_AUTO_6) por color MTC y rango numérico."""
    if visual_profile is not None:
        bg = visual_profile.background_color
        stripe = visual_profile.stripe_color
        # El color físico oficial MTC prevalece para identificar servicio (incluyendo series
        # agotadas o ejemplos ilustrativos como ABC-123 con franja de color)
        if bg == "Blanco" and stripe == "Amarillo":
            return "Taxi / Colectivo (Cat. M1)"
        if bg == "Blanco" and stripe == "Verde":
            return "Transporte Urbano / Interurbano (Cat. M2/M3)"
        if bg == "Blanco" and stripe == "Naranja":
            return "Transporte Interprovincial (Cat. M2/M3)"
        if bg == "Amarillo":
            # Ninguna placa de auto particular M1 es amarilla sólida; una franja "Negro"/"Otro"
            # suele provenir del marco plástico o tornillos, no de la placa oficial
            if stripe == "Blanco":
                return "Remolque / Semirremolque (Cat. O)"
            return "Transporte de Mercancías / Carga (Cat. N)"

    num = int(candidate[3:6])
    if num <= 599:
        return "Particular (Cat. M1)"
    if num <= 699:
        return "Taxi / Colectivo (Cat. M1)"
    if num <= 799:
        return "Transporte Urbano / Interurbano (Cat. M2/M3)"
    if num <= 949:
        return "Transporte de Mercancías / Carga (Cat. N)"
    if num <= 969:
        return "Transporte Interprovincial (Cat. M2/M3)"
    return "Remolque / Semirremolque (Cat. O)"


def _classify_special_6(candidate: str) -> str:
    """Clasifica placas especiales MTC (PE_SPECIAL_6: E + 2 letras + 3 dígitos)."""
    prefix3 = candidate[:3]
    if prefix3 in SPECIAL_PREFIXES_3:
        return SPECIAL_PREFIXES_3[prefix3]
    prefix2 = candidate[:2]
    return SPECIAL_SUBPREFIXES.get(prefix2, "Placa Especial / Oficial (MTC)")


def _resolve_category_and_zone(
    code: str,
    candidate: str,
    default_category: str,
    zone_index: int | None,
    visual_profile: PlateVisualProfile | None = None,
) -> tuple[str, str | None]:
    """Determina la categoría vehicular exacta MTC y zona registral SUNARP."""
    is_yellow_stripe = visual_profile is not None and visual_profile.stripe_color == "Amarillo"

    if code == "PE_SPECIAL_6":
        return _classify_special_6(candidate), SUNARP_ZONES["E"]

    if code == "PE_AUTO_6":
        return _classify_auto_6(candidate, visual_profile=visual_profile), SUNARP_ZONES.get(
            candidate[0]
        )

    if code == "PE_MOTO_BLUE_6":
        num = int(candidate[2:6])
        category = (
            "Mototaxi / Trimoto (Cat. L5 — Placa Azul)"
            if (num >= 6000 or is_yellow_stripe)
            else "Moto Particular (Cat. L1–L4 — Placa Azul)"
        )
        return category, SUNARP_ZONES.get(candidate[0])

    if code == "PE_MOTO_CLASSIC_6":
        num = int(candidate[0:4])
        category = (
            "Mototaxi / Trimoto (Cat. L5 — Formato Clásico)"
            if (num >= 6000 or is_yellow_stripe)
            else "Moto Particular (Cat. L1–L4 — Formato Clásico)"
        )
        return category, SUNARP_ZONES.get(candidate[5])

    if code == "PE_MOTO_NEW_7":
        if is_yellow_stripe:
            category = "Mototaxi / Trimoto (Cat. L5 — Nuevo Formato)"
        else:
            category = "Moto / Vehículo Menor (Cat. L1–L4 / L6–L7 — Nuevo Formato)"
        return category, SUNARP_ZONES.get(candidate[0])

    if code == "PE_LEGACY_OR_DIP_6" and candidate[:2] in ("CD", "CC", "MI"):
        return SPECIAL_SUBPREFIXES[candidate[:2]], "Ministerio de Relaciones Exteriores"

    zone_letter = candidate[zone_index] if zone_index is not None else None
    zone = SUNARP_ZONES.get(zone_letter) if zone_letter else None
    return default_category, zone


def validate_peru_plate(
    raw_text: str,
    max_edits: int = 2,
    visual_profile: PlateVisualProfile | None = None,
) -> PlateValidationResult:
    """Normaliza, corrige y valida una lectura OCR contra la normativa peruana (MTC/SUNARP v2).

    Args:
        raw_text: Texto devuelto directamente por el modelo OCR.
        max_edits: Máximo número de sustituciones permitidas por matriz de confusión.
        visual_profile: Perfil visual opcional (color HSV y geometría del prefijo E).
    """
    raw_clean = (raw_text or "").strip().upper()
    has_hyphen_at_2 = bool(re.fullmatch(r"[A-Z0-9Ñ]{2}-[A-Z0-9Ñ]{4}", raw_clean))
    has_hyphen_at_3 = bool(re.fullmatch(r"[A-Z0-9Ñ]{3}-[A-Z0-9Ñ]{3}", raw_clean))
    has_hyphen_at_4 = bool(re.fullmatch(r"[A-Z0-9Ñ]{4}-[A-Z0-9Ñ]{2}", raw_clean))
    alnum = re.sub(r"[^A-Z0-9Ñ]", "", raw_clean)

    alnum, pre_notes = _strip_peru_header(alnum)
    if max_edits > 0:
        alnum, special_notes = _recover_tiny_e_prefix(alnum)
        pre_notes = pre_notes + special_notes
        if visual_profile is not None:
            alnum, visual_notes = _apply_visual_corrections(alnum, visual_profile)
            pre_notes = pre_notes + visual_notes

    if not alnum:
        return PlateValidationResult(
            raw_text=raw_text,
            cleaned_text="",
            formatted_plate="",
            is_valid_peru=False,
            format_code="EMPTY",
            vehicle_category="No detectada",
            registry_zone=None,
            corrections=pre_notes,
        )

    is_blue_bg = visual_profile is not None and visual_profile.background_color == "Azul"
    candidates: list[tuple[int, int, _FormatSpec, str, list[str]]] = []

    for spec in _PERU_FORMATS:
        fitted = _fit_to_spec(alnum, spec, max_edits=max_edits)
        if fitted is None:
            continue
        corrected_str, edits, edit_count = fitted

        effective_priority = spec.priority
        if spec.code == "PE_LEGACY_OR_DIP_6":
            if corrected_str[:2] in ("CD", "CC", "MI") or has_hyphen_at_2 or is_blue_bg:
                effective_priority = 0
        elif spec.code == "PE_AUTO_6" and has_hyphen_at_3 and not is_blue_bg:
            effective_priority = 0
        elif spec.code == "PE_MOTO_BLUE_6" and has_hyphen_at_3 and not is_blue_bg:
            effective_priority = 1
        elif spec.code == "PE_MOTO_CLASSIC_6" and has_hyphen_at_4:
            effective_priority = 0

        # Penalizar levemente si la letra de zona SUNARP (o subprefijo especial) no está asignada
        zone_penalty = 0
        if spec.code == "PE_SPECIAL_6":
            if corrected_str[1] not in _MTC_SPECIAL_SECOND_LETTERS:
                zone_penalty = 1
        elif spec.zone_index is not None and corrected_str[spec.zone_index] not in SUNARP_ZONES:
            zone_penalty = 1

        candidates.append(
            (edit_count, effective_priority * 2 + zone_penalty, spec, corrected_str, edits)
        )

    if not candidates:
        return PlateValidationResult(
            raw_text=raw_text,
            cleaned_text=alnum,
            formatted_plate=alnum,
            is_valid_peru=False,
            format_code="UNKNOWN",
            vehicle_category="Formato no estándar / Extranjero",
            registry_zone=None,
            corrections=pre_notes,
        )

    candidates.sort(key=lambda item: (item[0], item[1]))
    _, _, best_spec, best_str, best_edits = candidates[0]

    # En placas de fondo Azul (MTC vehículos menores), el formato LL-DDDD (ej. AB-1234)
    # corresponde oficialmente a la Serie 2010 de Motos/Mototaxis (PE_MOTO_BLUE_6), no diplomática
    resolved_code = (
        "PE_MOTO_BLUE_6"
        if best_spec.code == "PE_LEGACY_OR_DIP_6" and is_blue_bg
        else best_spec.code
    )

    formatted = f"{best_str[:best_spec.hyphen_index]}-{best_str[best_spec.hyphen_index:]}"
    category, zone = _resolve_category_and_zone(
        resolved_code,
        best_str,
        best_spec.category,
        best_spec.zone_index,
        visual_profile=visual_profile,
    )

    return PlateValidationResult(
        raw_text=raw_text,
        cleaned_text=alnum,
        formatted_plate=formatted,
        is_valid_peru=True,
        format_code=resolved_code,
        vehicle_category=category,
        registry_zone=zone,
        corrections=pre_notes + best_edits,
    )


def format_plate_for_comparison(plate: str) -> str:
    """Devuelve la clave alfanumérica sin guiones para deduplicación o búsqueda."""
    return re.sub(r"[^A-Z0-9]", "", (plate or "").upper())
