from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.database import get_db_connection
from app.switchboards import get_switchboard

_CREATE_LATEST_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS switchboard_telemetry_latest (
    switchboard_id INT PRIMARY KEY,
    panel_code VARCHAR(50) NOT NULL,
    voltage DECIMAL(10, 2) NOT NULL,
    current_amp DECIMAL(10, 2) NULL,
    power_kw DECIMAL(12, 3) NULL,
    energy_kwh DECIMAL(14, 3) NOT NULL,
    vibration_value DECIMAL(10, 4) NOT NULL DEFAULT 0.0000,
    vibration_changed TINYINT(1) NOT NULL DEFAULT 0,
    temperature_c DECIMAL(6, 2) NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'NORMAL',
    sample_count INT NOT NULL DEFAULT 1,
    measured_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_telemetry_latest_code (panel_code),
    INDEX idx_telemetry_latest_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_CREATE_LOGS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS switchboard_telemetry_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    switchboard_id INT NOT NULL,
    panel_code VARCHAR(50) NOT NULL,
    avg_voltage DECIMAL(10, 2) NOT NULL,
    min_voltage DECIMAL(10, 2) NOT NULL,
    max_voltage DECIMAL(10, 2) NOT NULL,
    energy_kwh DECIMAL(14, 3) NOT NULL,
    max_vibration DECIMAL(10, 4) NOT NULL DEFAULT 0.0000,
    vibration_changed TINYINT(1) NOT NULL DEFAULT 0,
    avg_temperature_c DECIMAL(6, 2) NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'NORMAL',
    sample_count INT NOT NULL DEFAULT 1,
    window_start DATETIME NOT NULL,
    window_end DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_telemetry_logs_swb_time (switchboard_id, window_end)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _to_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def ensure_telemetry_tables() -> None:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(_CREATE_LATEST_TABLE_SQL)
            cursor.execute(_CREATE_LOGS_TABLE_SQL)
        connection.commit()
    finally:
        connection.close()


def _format_latest_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "switchboard_id": row["switchboard_id"],
        "project_id": row.get("project_id"),
        "project_code": row.get("project_code"),
        "project_name": row.get("project_name"),
        "panel_code": row["panel_code"],
        "panel_name": row.get("panel_name"),
        "voltage": _to_float(row["voltage"]),
        "current_amp": _to_float(row.get("current_amp")),
        "power_kw": _to_float(row.get("power_kw")),
        "energy_kwh": _to_float(row["energy_kwh"]),
        "vibration_value": _to_float(row["vibration_value"]),
        "vibration_changed": bool(row["vibration_changed"]),
        "temperature_c": _to_float(row.get("temperature_c")),
        "status": row["status"],
        "sample_count": row["sample_count"],
        "measured_at": _to_iso(row["measured_at"]),
        "updated_at": _to_iso(row.get("updated_at")),
    }


def _format_log_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "switchboard_id": row["switchboard_id"],
        "panel_code": row["panel_code"],
        "avg_voltage": _to_float(row["avg_voltage"]),
        "min_voltage": _to_float(row["min_voltage"]),
        "max_voltage": _to_float(row["max_voltage"]),
        "energy_kwh": _to_float(row["energy_kwh"]),
        "max_vibration": _to_float(row["max_vibration"]),
        "vibration_changed": bool(row["vibration_changed"]),
        "avg_temperature_c": _to_float(row.get("avg_temperature_c")),
        "status": row["status"],
        "sample_count": row["sample_count"],
        "window_start": _to_iso(row["window_start"]),
        "window_end": _to_iso(row["window_end"]),
    }


def list_latest_telemetry(
    user_id: int,
    project_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Read organized latest telemetry for switchboards managed by the user."""
    ensure_telemetry_tables()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT is_superuser FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            )
            user_row = cursor.fetchone()
            if user_row is None:
                return []

            is_superuser = bool(user_row.get("is_superuser"))
            conditions: List[str] = []
            params: List[Any] = []

            if not is_superuser:
                conditions.append("(pm.user_id IS NOT NULL OR p.created_by_id = %s)")
                params.append(user_id)

            if project_id is not None:
                conditions.append("s.project_id = %s")
                params.append(project_id)

            where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            join_clause = (
                ""
                if is_superuser
                else "LEFT JOIN mon_project_members pm ON pm.project_id = p.id AND pm.user_id = %s"
            )
            query_params = ([user_id] if not is_superuser else []) + params

            cursor.execute(
                f"""
                SELECT
                    t.switchboard_id,
                    s.project_id,
                    p.code AS project_code,
                    p.name AS project_name,
                    t.panel_code,
                    s.panel_name,
                    t.voltage,
                    t.current_amp,
                    t.power_kw,
                    t.energy_kwh,
                    t.vibration_value,
                    t.vibration_changed,
                    t.temperature_c,
                    t.status,
                    t.sample_count,
                    t.measured_at,
                    t.updated_at
                FROM switchboard_telemetry_latest t
                INNER JOIN switchboards s ON s.id = t.switchboard_id
                INNER JOIN mon_projects p ON p.id = s.project_id
                {join_clause}
                {where_clause}
                ORDER BY t.vibration_changed DESC, t.measured_at DESC
                """,
                tuple(query_params),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    return [_format_latest_row(row) for row in rows]


def list_telemetry_history(
    user_id: int,
    switchboard_id: int,
    limit: int = 30,
) -> Optional[List[Dict[str, Any]]]:
    if get_switchboard(user_id, switchboard_id) is None:
        return None

    ensure_telemetry_tables()
    safe_limit = max(1, min(limit, 200))
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    switchboard_id,
                    panel_code,
                    avg_voltage,
                    min_voltage,
                    max_voltage,
                    energy_kwh,
                    max_vibration,
                    vibration_changed,
                    avg_temperature_c,
                    status,
                    sample_count,
                    window_start,
                    window_end
                FROM switchboard_telemetry_logs
                WHERE switchboard_id = %s
                ORDER BY window_end DESC, id DESC
                LIMIT %s
                """,
                (switchboard_id, safe_limit),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    return [_format_log_row(row) for row in rows]
