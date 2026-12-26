"""Lógica de negocio del estacionamiento: eventos, sesiones, cobro y ocupación."""

from __future__ import annotations

import base64
import binascii
import math
import sqlite3
import uuid
from collections.abc import Callable
from datetime import date as date_cls
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.alpr.peru_validator import validate_peru_plate
from app.config import settings
from app.db import data_dir, db_session, evidence_dir

# El Perú no aplica horario de verano: UTC-5 todo el año.
PERU_TZ = timezone(timedelta(hours=-5))
PAYMENT_METHODS = ("efectivo", "yape", "plin", "tarjeta", "otro")
EVENT_SOURCES = ("auto", "manual", "webcam")
EVENT_DIRECTIONS = ("entry", "exit", "auto")

_SETTING_INT_KEYS = {
    "capacity",
    "hourly_rate_cents",
    "tolerance_minutes",
    "evidence_retention_days",
    "manual_occupancy_offset",
}
_PUBLIC_SETTING_KEYS = (
    "site_name",
    "capacity",
    "hourly_rate_cents",
    "tolerance_minutes",
    "currency",
    "evidence_retention_days",
)


class ParkingError(Exception):
    """Error de negocio con código HTTP sugerido."""

    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return _as_utc(parsed)


def calculate_amount_cents(
    entry_time: datetime,
    exit_time: datetime,
    hourly_rate_cents: int,
    tolerance_minutes: int = 0,
) -> tuple[int, int]:
    """Calcula (monto_en_céntimos, minutos_de_permanencia) por hora o fracción.

    La tolerancia se descuenta del tiempo facturable; cualquier fracción restante
    se cobra como una hora completa.
    """
    entry = _as_utc(entry_time)
    exit_ = _as_utc(exit_time)
    seconds = max(0.0, (exit_ - entry).total_seconds())
    duration_minutes = int(math.ceil(seconds / 60.0)) if seconds > 0 else 0
    billable_seconds = max(0.0, seconds - max(0, tolerance_minutes) * 60.0)
    billable_hours = int(math.ceil(billable_seconds / 3600.0)) if billable_seconds > 0 else 0
    amount_cents = billable_hours * max(0, int(hourly_rate_cents))
    return amount_cents, duration_minutes


def _normalize_plate(plate: str) -> str:
    raw = (plate or "").strip()
    if not raw:
        raise ParkingError("Debes indicar una placa.")
    if len(raw) > 20:
        raise ParkingError("La placa es demasiado larga.")
    result = validate_peru_plate(raw, max_edits=2)
    if not result.is_valid_peru or not result.formatted_plate:
        raise ParkingError(f"Placa inválida o no reconocida como peruana: {raw}")
    return result.formatted_plate


def _day_bounds_utc(day: date_cls) -> tuple[str, str]:
    start = datetime(day.year, day.month, day.day, tzinfo=PERU_TZ)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat()


def _decode_evidence_image(value: str | None) -> bytes | None:
    """Valida una imagen de evidencia (data URI o base64) y la reencoda como JPEG."""
    if not value:
        return None
    payload = value.strip()
    if payload.startswith("data:"):
        _, _, payload = payload.partition(",")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ParkingError("La imagen de evidencia no es base64 válido.") from exc
    if not raw:
        return None
    if len(raw) > settings.max_evidence_bytes:
        limit_mb = settings.max_evidence_bytes // (1024 * 1024)
        raise ParkingError(f"La imagen de evidencia supera el límite de {limit_mb} MB.", 413)
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ParkingError("La evidencia no es una imagen válida.")
    height, width = image.shape[:2]
    if max(height, width) > 12000:
        raise ParkingError("La imagen de evidencia es demasiado grande.")
    ok, encoded = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise ParkingError("No se pudo procesar la imagen de evidencia.")
    return encoded.tobytes()


class ParkingService:
    """Servicio de estacionamiento respaldado por SQLite."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def now(self) -> datetime:
        return _as_utc(self._clock())

    # --- Configuración ---

    def _read_settings(self, conn: sqlite3.Connection) -> dict[str, Any]:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        raw = {row["key"]: row["value"] for row in rows}
        values: dict[str, Any] = {
            "site_name": raw.get("site_name", "Estacionamiento"),
            "currency": raw.get("currency", "PEN"),
            "capacity": settings.default_capacity,
            "hourly_rate_cents": settings.default_hourly_rate_cents,
            "tolerance_minutes": settings.default_tolerance_minutes,
            "evidence_retention_days": settings.default_evidence_retention_days,
            "manual_occupancy_offset": 0,
        }
        for key in _SETTING_INT_KEYS:
            if key in raw:
                try:
                    values[key] = int(raw[key])
                except (TypeError, ValueError):
                    pass
        return values

    @staticmethod
    def _public_settings(cfg: dict[str, Any]) -> dict[str, Any]:
        return {key: cfg[key] for key in _PUBLIC_SETTING_KEYS}

    def get_settings(self) -> dict[str, Any]:
        with db_session() as conn:
            return self._public_settings(self._read_settings(conn))

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, str] = {}
        for key, value in updates.items():
            if value is None:
                continue
            if key == "site_name":
                text = str(value).strip()
                if not 1 <= len(text) <= 80:
                    raise ParkingError("El nombre del estacionamiento debe tener 1 a 80 caracteres.")
                cleaned[key] = text
            elif key == "capacity":
                number = int(value)
                if not 1 <= number <= 10000:
                    raise ParkingError("La capacidad debe estar entre 1 y 10000 espacios.")
                cleaned[key] = str(number)
            elif key == "hourly_rate_cents":
                number = int(value)
                if not 0 <= number <= 100_000_000:
                    raise ParkingError("Tarifa por hora inválida.")
                cleaned[key] = str(number)
            elif key == "tolerance_minutes":
                number = int(value)
                if not 0 <= number <= 1440:
                    raise ParkingError("La tolerancia debe estar entre 0 y 1440 minutos.")
                cleaned[key] = str(number)
            elif key == "evidence_retention_days":
                number = int(value)
                if not 1 <= number <= 3650:
                    raise ParkingError("La retención debe estar entre 1 y 3650 días.")
                cleaned[key] = str(number)
            elif key == "currency":
                text = str(value).strip().upper()
                if len(text) != 3:
                    raise ParkingError("La moneda debe ser un código de 3 letras (ej. PEN).")
                cleaned[key] = text
            else:
                raise ParkingError(f"Configuración desconocida: {key}")
        with db_session() as conn:
            for key, value in cleaned.items():
                conn.execute(
                    "INSERT INTO app_settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
            return self._public_settings(self._read_settings(conn))

    # --- Serialización ---

    @staticmethod
    def _event_dict(row: sqlite3.Row) -> dict[str, Any]:
        has_evidence = bool(row["evidence_path"])
        return {
            "id": int(row["id"]),
            "camera_id": int(row["camera_id"]) if row["camera_id"] is not None else None,
            "plate": str(row["plate"]),
            "raw_ocr": row["raw_ocr"],
            "confidence": float(row["confidence"]) if row["confidence"] is not None else None,
            "direction": str(row["direction"]),
            "source": str(row["source"]),
            "has_evidence": has_evidence,
            "evidence_url": (
                f"/api/parking/events/{int(row['id'])}/evidence" if has_evidence else None
            ),
            "notes": row["notes"],
            "created_at": str(row["created_at"]),
        }

    def _session_dict(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        paid = conn.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM payments WHERE session_id = ?",
            (row["id"],),
        ).fetchone()["total"]
        paid_cents = int(paid or 0)
        amount_cents = int(row["amount_cents"] or 0)
        if row["status"] == "open":
            payment_status = "n/a"
        elif paid_cents >= amount_cents:
            payment_status = "paid"
        elif paid_cents > 0:
            payment_status = "partial"
        else:
            payment_status = "pending"
        return {
            "id": int(row["id"]),
            "plate": str(row["plate"]),
            "entry_time": str(row["entry_time"]),
            "exit_time": str(row["exit_time"]) if row["exit_time"] else None,
            "status": str(row["status"]),
            "duration_minutes": int(row["duration_minutes"]) if row["duration_minutes"] is not None else None,
            "amount_cents": amount_cents,
            "paid_cents": paid_cents,
            "payment_status": payment_status,
            "tariff_cents_per_hour": int(row["tariff_cents_per_hour"]),
            "tolerance_minutes": int(row["tolerance_minutes"]),
            "entry_event_id": int(row["entry_event_id"]) if row["entry_event_id"] is not None else None,
            "exit_event_id": int(row["exit_event_id"]) if row["exit_event_id"] is not None else None,
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def _occupancy_dict(self, conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
        open_sessions = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM parking_sessions WHERE status = 'open'"
            ).fetchone()["n"]
        )
        offset = int(cfg.get("manual_occupancy_offset", 0))
        capacity = max(1, int(cfg["capacity"]))
        occupied = max(0, open_sessions + offset)
        return {
            "capacity": capacity,
            "occupied": occupied,
            "available": max(0, capacity - occupied),
            "open_sessions": open_sessions,
            "manual_adjustment": offset,
            "occupancy_rate": round(occupied / capacity, 4),
        }

    # --- Evidencia fotográfica ---

    def _write_evidence(self, image_bytes: bytes, plate: str) -> str:
        folder = evidence_dir() / self.now().astimezone(PERU_TZ).strftime("%Y%m%d")
        folder.mkdir(parents=True, exist_ok=True)
        safe_plate = "".join(ch for ch in plate.upper() if ch.isalnum()) or "PLACA"
        filename = f"{safe_plate}_{uuid.uuid4().hex[:12]}.jpg"
        target = folder / filename
        target.write_bytes(image_bytes)
        return str(target.relative_to(data_dir())).replace("\\", "/")

    def _save_evidence_for_event(
        self, conn: sqlite3.Connection, event_id: int, image_bytes: bytes, plate: str
    ) -> str:
        relative = self._write_evidence(image_bytes, plate)
        conn.execute(
            "UPDATE access_events SET evidence_path = ? WHERE id = ?", (relative, event_id)
        )
        return relative

    def get_event_evidence_path(self, event_id: int) -> Path:
        with db_session() as conn:
            row = conn.execute(
                "SELECT evidence_path FROM access_events WHERE id = ?", (event_id,)
            ).fetchone()
        if row is None:
            raise ParkingError("Evento no encontrado.", 404)
        if not row["evidence_path"]:
            raise ParkingError("El evento no tiene foto de evidencia.", 404)
        base = data_dir().resolve()
        candidate = (base / str(row["evidence_path"])).resolve()
        if not candidate.is_relative_to(base) or not candidate.is_file():
            raise ParkingError("La foto de evidencia ya no está disponible.", 404)
        return candidate

    def purge_old_evidence(self, now: datetime | None = None) -> int:
        """Elimina fotos de evidencia vencidas según la retención configurada."""
        current = _as_utc(now) if now is not None else self.now()
        with db_session() as conn:
            cfg = self._read_settings(conn)
            retention_days = max(1, int(cfg["evidence_retention_days"]))
            cutoff = (current - timedelta(days=retention_days)).isoformat()
            rows = conn.execute(
                "SELECT id, evidence_path FROM access_events "
                "WHERE evidence_path IS NOT NULL AND created_at < ?",
                (cutoff,),
            ).fetchall()
            base = data_dir().resolve()
            purged = 0
            for row in rows:
                candidate = (base / str(row["evidence_path"])).resolve()
                if candidate.is_relative_to(base):
                    try:
                        candidate.unlink(missing_ok=True)
                    except OSError:
                        pass
                conn.execute(
                    "UPDATE access_events SET evidence_path = NULL WHERE id = ?", (row["id"],)
                )
                purged += 1
        return purged

    # --- Consultas ---

    def occupancy(self) -> dict[str, Any]:
        with db_session() as conn:
            return self._occupancy_dict(conn, self._read_settings(conn))

    def set_occupancy_adjustment(self, adjustment: int) -> dict[str, Any]:
        value = int(adjustment)
        if not -10000 <= value <= 10000:
            raise ParkingError("El ajuste de ocupación está fuera de rango.")
        with db_session() as conn:
            conn.execute(
                "INSERT INTO app_settings(key, value) VALUES ('manual_occupancy_offset', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(value),),
            )
            return self._occupancy_dict(conn, self._read_settings(conn))

    def has_open_session(self, plate: str) -> bool:
        try:
            formatted = _normalize_plate(plate)
        except ParkingError:
            return False
        with db_session() as conn:
            row = conn.execute(
                "SELECT 1 FROM parking_sessions WHERE plate = ? AND status = 'open' LIMIT 1",
                (formatted,),
            ).fetchone()
        return row is not None

    def infer_direction(self, plate: str) -> str:
        return "exit" if self.has_open_session(plate) else "entry"

    def list_sessions(
        self,
        status_filter: str | None = None,
        plate: str | None = None,
        day: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(500, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if status_filter:
            if status_filter not in {"open", "closed"}:
                raise ParkingError("Estado inválido: usa 'open' o 'closed'.")
            clauses.append("status = ?")
            params.append(status_filter)
        if plate:
            formatted = _normalize_plate(plate)
            clauses.append("plate = ?")
            params.append(formatted)
        if day:
            start, end = _day_bounds_utc(self._parse_day(day))
            clauses.append("COALESCE(exit_time, entry_time) >= ? AND COALESCE(exit_time, entry_time) < ?")
            params.extend([start, end])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            f"SELECT * FROM parking_sessions {where} "
            "ORDER BY COALESCE(exit_time, entry_time) DESC, id DESC LIMIT ?"
        )
        params.append(limit)
        with db_session() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._session_dict(conn, row) for row in rows]

    def get_session(self, session_id: int) -> dict[str, Any]:
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM parking_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ParkingError("Sesión no encontrada.", 404)
            return self._session_dict(conn, row)

    def list_events(self, limit: int = 50, plate: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(500, int(limit)))
        params: list[Any] = []
        where = ""
        if plate:
            formatted = _normalize_plate(plate)
            where = "WHERE plate = ?"
            params.append(formatted)
        params.append(limit)
        with db_session() as conn:
            rows = conn.execute(
                f"SELECT * FROM access_events {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._event_dict(row) for row in rows]

    def _parse_day(self, value: str | None) -> date_cls:
        if not value:
            return self.now().astimezone(PERU_TZ).date()
        try:
            return date_cls.fromisoformat(value)
        except ValueError as exc:
            raise ParkingError("Fecha inválida. Usa el formato YYYY-MM-DD.") from exc

    # --- Registro de eventos ---

    def register_event(
        self,
        *,
        plate: str,
        direction: str = "auto",
        source: str = "manual",
        camera_id: int | None = None,
        raw_ocr: str | None = None,
        confidence: float | None = None,
        notes: str | None = None,
        evidence_image_base64: str | None = None,
    ) -> dict[str, Any]:
        if source not in EVENT_SOURCES:
            raise ParkingError("Origen de evento inválido.")
        if direction not in EVENT_DIRECTIONS:
            raise ParkingError("Dirección inválida: usa 'entry', 'exit' o 'auto'.")
        if confidence is not None:
            confidence = max(0.0, min(1.0, float(confidence)))
        formatted = _normalize_plate(plate)
        clean_notes = (notes or "").strip()[:300] or None
        clean_raw_ocr = (raw_ocr or "").strip()[:64] or None
        evidence_bytes = _decode_evidence_image(evidence_image_base64)

        current = self.now()
        now_iso = current.isoformat()
        with db_session() as conn:
            cfg = self._read_settings(conn)
            open_row = conn.execute(
                "SELECT * FROM parking_sessions WHERE plate = ? AND status = 'open' "
                "ORDER BY id DESC LIMIT 1",
                (formatted,),
            ).fetchone()
            resolved_direction = direction
            if resolved_direction == "auto":
                resolved_direction = "exit" if open_row is not None else "entry"

            if source == "auto":
                cutoff = (current - timedelta(seconds=settings.auto_dedupe_seconds)).isoformat()
                recent = conn.execute(
                    "SELECT * FROM access_events WHERE plate = ? AND direction = ? "
                    "AND source = 'auto' AND created_at >= ? "
                    "AND (camera_id IS ? OR ? IS NULL) ORDER BY id DESC LIMIT 1",
                    (formatted, resolved_direction, cutoff, camera_id, camera_id),
                ).fetchone()
                if recent is not None:
                    session_row = conn.execute(
                        "SELECT * FROM parking_sessions WHERE entry_event_id = ? OR exit_event_id = ? "
                        "ORDER BY id DESC LIMIT 1",
                        (recent["id"], recent["id"]),
                    ).fetchone()
                    if session_row is None:
                        session_row = open_row
                    return {
                        "event": self._event_dict(recent),
                        "session": self._session_dict(conn, session_row) if session_row else None,
                        "occupancy": self._occupancy_dict(conn, cfg),
                        "duplicate": True,
                    }

            evidence_path: str | None = None
            if resolved_direction == "entry":
                if open_row is not None:
                    raise ParkingError(
                        f"La placa {formatted} ya tiene una sesión abierta desde "
                        f"{open_row['entry_time']}.",
                        409,
                    )
                cur = conn.execute(
                    "INSERT INTO access_events(camera_id, plate, raw_ocr, confidence, direction, "
                    "source, notes, created_at) VALUES (?, ?, ?, ?, 'entry', ?, ?, ?)",
                    (camera_id, formatted, clean_raw_ocr, confidence, source, clean_notes, now_iso),
                )
                event_id = int(cur.lastrowid)
                if evidence_bytes:
                    evidence_path = self._save_evidence_for_event(
                        conn, event_id, evidence_bytes, formatted
                    )
                tariff = int(cfg["hourly_rate_cents"])
                tolerance = int(cfg["tolerance_minutes"])
                cur = conn.execute(
                    "INSERT INTO parking_sessions(plate, entry_time, status, entry_event_id, "
                    "tariff_cents_per_hour, tolerance_minutes, amount_cents, created_at, updated_at) "
                    "VALUES (?, ?, 'open', ?, ?, ?, 0, ?, ?)",
                    (formatted, now_iso, event_id, tariff, tolerance, now_iso, now_iso),
                )
                session_id = int(cur.lastrowid)
            else:
                if open_row is None:
                    raise ParkingError(
                        f"No existe una sesión abierta para la placa {formatted}.",
                        409,
                    )
                cur = conn.execute(
                    "INSERT INTO access_events(camera_id, plate, raw_ocr, confidence, direction, "
                    "source, notes, created_at) VALUES (?, ?, ?, ?, 'exit', ?, ?, ?)",
                    (camera_id, formatted, clean_raw_ocr, confidence, source, clean_notes, now_iso),
                )
                event_id = int(cur.lastrowid)
                if evidence_bytes:
                    evidence_path = self._save_evidence_for_event(
                        conn, event_id, evidence_bytes, formatted
                    )
                entry_dt = _parse_iso(str(open_row["entry_time"]))
                amount_cents, duration_minutes = calculate_amount_cents(
                    entry_dt,
                    current,
                    int(open_row["tariff_cents_per_hour"]),
                    int(open_row["tolerance_minutes"]),
                )
                updated = conn.execute(
                    "UPDATE parking_sessions SET exit_time = ?, status = 'closed', "
                    "exit_event_id = ?, duration_minutes = ?, amount_cents = ?, updated_at = ? "
                    "WHERE id = ? AND status = 'open'",
                    (now_iso, event_id, duration_minutes, amount_cents, now_iso, open_row["id"]),
                )
                if updated.rowcount != 1:
                    raise ParkingError("La sesión cambió de estado; vuelve a intentarlo.", 409)
                session_id = int(open_row["id"])

            event_row = conn.execute(
                "SELECT * FROM access_events WHERE id = ?", (event_id,)
            ).fetchone()
            session_row = conn.execute(
                "SELECT * FROM parking_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return {
                "event": self._event_dict(event_row),
                "session": self._session_dict(conn, session_row),
                "occupancy": self._occupancy_dict(conn, cfg),
                "duplicate": False,
            }

    # --- Pagos y caja ---

    def add_payment(
        self,
        session_id: int,
        method: str,
        amount_cents: int | None = None,
        reference: str | None = None,
        created_by: int | None = None,
    ) -> dict[str, Any]:
        if method not in PAYMENT_METHODS:
            raise ParkingError(f"Método de pago inválido. Usa: {', '.join(PAYMENT_METHODS)}.")
        clean_reference = (reference or "").strip()[:80] or None
        now_iso = self.now().isoformat()
        with db_session() as conn:
            row = conn.execute(
                "SELECT * FROM parking_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ParkingError("Sesión no encontrada.", 404)
            if row["status"] != "closed":
                raise ParkingError(
                    "La sesión sigue abierta; registra primero el egreso del vehículo.", 409
                )
            paid = int(
                conn.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM payments WHERE session_id = ?",
                    (session_id,),
                ).fetchone()["total"]
            )
            amount = int(row["amount_cents"] or 0)
            remaining = max(0, amount - paid)
            if remaining <= 0:
                raise ParkingError("La sesión ya está pagada.", 409)
            charge = remaining if amount_cents is None else int(amount_cents)
            if charge <= 0:
                raise ParkingError("El monto del pago debe ser mayor a cero.")
            if charge > remaining:
                raise ParkingError(
                    f"El monto excede el saldo pendiente ({remaining} céntimos)."
                )
            cur = conn.execute(
                "INSERT INTO payments(session_id, amount_cents, method, reference, created_at, created_by) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, charge, method, clean_reference, now_iso, created_by or None),
            )
            payment_row = conn.execute(
                "SELECT * FROM payments WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            session_row = conn.execute(
                "SELECT * FROM parking_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            payment = {
                "id": int(payment_row["id"]),
                "session_id": int(payment_row["session_id"]),
                "amount_cents": int(payment_row["amount_cents"]),
                "method": str(payment_row["method"]),
                "reference": payment_row["reference"],
                "created_at": str(payment_row["created_at"]),
                "created_by": (
                    int(payment_row["created_by"]) if payment_row["created_by"] is not None else None
                ),
            }
            return {"payment": payment, "session": self._session_dict(conn, session_row)}

    def list_payments(self, session_id: int | None = None, limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(500, int(limit)))
        params: list[Any] = []
        where = ""
        if session_id is not None:
            where = "WHERE session_id = ?"
            params.append(int(session_id))
        params.append(limit)
        with db_session() as conn:
            rows = conn.execute(
                f"SELECT * FROM payments {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "session_id": int(row["session_id"]),
                "amount_cents": int(row["amount_cents"]),
                "method": str(row["method"]),
                "reference": row["reference"],
                "created_at": str(row["created_at"]),
                "created_by": int(row["created_by"]) if row["created_by"] is not None else None,
            }
            for row in rows
        ]

    def cash_summary(self, day: str | None = None) -> dict[str, Any]:
        current = self.now()
        resolved_day = self._parse_day(day) if day else current.astimezone(PERU_TZ).date()
        start, end = _day_bounds_utc(resolved_day)
        with db_session() as conn:
            payment_rows = conn.execute(
                "SELECT method, SUM(amount_cents) AS total, COUNT(*) AS n FROM payments "
                "WHERE created_at >= ? AND created_at < ? GROUP BY method",
                (start, end),
            ).fetchall()
            by_method: dict[str, int] = {}
            payments_total = 0
            payments_count = 0
            for row in payment_rows:
                by_method[str(row["method"])] = int(row["total"] or 0)
                payments_total += int(row["total"] or 0)
                payments_count += int(row["n"] or 0)

            closed_rows = conn.execute(
                "SELECT * FROM parking_sessions WHERE status = 'closed' "
                "AND exit_time >= ? AND exit_time < ? ORDER BY exit_time DESC, id DESC",
                (start, end),
            ).fetchall()
            closed_sessions = [self._session_dict(conn, row) for row in closed_rows]
            open_sessions = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM parking_sessions WHERE status = 'open'"
                ).fetchone()["n"]
            )
        billed = sum(item["amount_cents"] for item in closed_sessions)
        pending = sum(
            max(0, item["amount_cents"] - item["paid_cents"]) for item in closed_sessions
        )
        return {
            "date": resolved_day.isoformat(),
            "payments_total_cents": payments_total,
            "payments_count": payments_count,
            "by_method": by_method,
            "exits_count": len(closed_sessions),
            "exits_billed_cents": billed,
            "pending_cents": pending,
            "open_sessions": open_sessions,
            "closed_sessions": closed_sessions,
        }
