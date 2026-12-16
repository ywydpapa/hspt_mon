from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

import pymysql

from app.database import get_db_connection
from app.projects import get_managed_project

VALID_PANEL_TYPES = ("고압배전반", "저압배전반", "특고압배전반", "분전반", "MCC반")
VALID_SWITCHBOARD_STATUSES = ("NORMAL", "WARNING", "FAULT", "MAINTENANCE", "INACTIVE")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS switchboards (
    id INT AUTO_INCREMENT PRIMARY KEY,
    project_id INT NOT NULL,
    panel_code VARCHAR(50) NOT NULL UNIQUE,
    panel_name VARCHAR(150) NOT NULL,
    panel_type VARCHAR(40) NOT NULL DEFAULT '고압배전반',
    rated_voltage VARCHAR(40) NULL,
    rated_current VARCHAR(40) NULL,
    location_name VARCHAR(150) NULL,
    latitude DECIMAL(9, 6) NULL,
    longitude DECIMAL(9, 6) NULL,
    manufacturer VARCHAR(100) NULL,
    installed_date DATE NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'NORMAL',
    notes TEXT NULL,
    created_by_id INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_switchboards_project (project_id),
    INDEX idx_switchboards_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


class DuplicatePanelCodeError(ValueError):
    pass


def _serialize_temporal(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _serialize_coord(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _clean_optional_str(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _format_switchboard_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "project_code": row.get("project_code"),
        "project_name": row.get("project_name"),
        "panel_code": row["panel_code"],
        "panel_name": row["panel_name"],
        "panel_type": row["panel_type"],
        "rated_voltage": row.get("rated_voltage"),
        "rated_current": row.get("rated_current"),
        "location_name": row.get("location_name"),
        "latitude": _serialize_coord(row.get("latitude")),
        "longitude": _serialize_coord(row.get("longitude")),
        "manufacturer": row.get("manufacturer"),
        "installed_date": _serialize_temporal(row.get("installed_date")),
        "status": row["status"],
        "notes": row.get("notes"),
        "created_by_id": row.get("created_by_id"),
        "created_at": _serialize_temporal(row.get("created_at")),
        "updated_at": _serialize_temporal(row.get("updated_at")),
    }


def ensure_switchboards_table() -> None:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(_CREATE_TABLE_SQL)
        connection.commit()
    finally:
        connection.close()


def list_switchboards(
    user_id: int,
    project_id: Optional[int] = None,
    status_filter: Optional[str] = None,
    keyword: Optional[str] = None,
) -> List[Dict[str, Any]]:
    ensure_switchboards_table()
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

            if status_filter and status_filter in VALID_SWITCHBOARD_STATUSES:
                conditions.append("s.status = %s")
                params.append(status_filter)

            clean_keyword = _clean_optional_str(keyword)
            if clean_keyword:
                like_term = f"%{clean_keyword}%"
                conditions.append(
                    "(s.panel_code LIKE %s OR s.panel_name LIKE %s OR COALESCE(s.location_name, '') LIKE %s)"
                )
                params.extend([like_term, like_term, like_term])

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
                    s.id,
                    s.project_id,
                    p.code AS project_code,
                    p.name AS project_name,
                    s.panel_code,
                    s.panel_name,
                    s.panel_type,
                    s.rated_voltage,
                    s.rated_current,
                    s.location_name,
                    s.latitude,
                    s.longitude,
                    s.manufacturer,
                    s.installed_date,
                    s.status,
                    s.notes,
                    s.created_by_id,
                    s.created_at,
                    s.updated_at
                FROM switchboards s
                INNER JOIN mon_projects p ON p.id = s.project_id
                {join_clause}
                {where_clause}
                ORDER BY s.updated_at DESC, s.id DESC
                """,
                tuple(query_params),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    return [_format_switchboard_row(row) for row in rows]


def get_switchboard(user_id: int, switchboard_id: int) -> Optional[Dict[str, Any]]:
    ensure_switchboards_table()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    s.id,
                    s.project_id,
                    p.code AS project_code,
                    p.name AS project_name,
                    s.panel_code,
                    s.panel_name,
                    s.panel_type,
                    s.rated_voltage,
                    s.rated_current,
                    s.location_name,
                    s.latitude,
                    s.longitude,
                    s.manufacturer,
                    s.installed_date,
                    s.status,
                    s.notes,
                    s.created_by_id,
                    s.created_at,
                    s.updated_at
                FROM switchboards s
                INNER JOIN mon_projects p ON p.id = s.project_id
                WHERE s.id = %s
                LIMIT 1
                """,
                (switchboard_id,),
            )
            row = cursor.fetchone()
    finally:
        connection.close()

    if row is None:
        return None
    if get_managed_project(user_id, row["project_id"]) is None:
        return None
    return _format_switchboard_row(row)


def create_switchboard(
    user_id: int,
    *,
    project_id: int,
    panel_code: str,
    panel_name: str,
    panel_type: str = "고압배전반",
    rated_voltage: Optional[str] = None,
    rated_current: Optional[str] = None,
    location_name: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    manufacturer: Optional[str] = None,
    installed_date: Optional[str] = None,
    status: str = "NORMAL",
    notes: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if get_managed_project(user_id, project_id) is None:
        return None

    clean_code = panel_code.strip()
    clean_name = panel_name.strip()
    if not clean_code or not clean_name:
        raise ValueError("수배전반 코드와 이름은 필수입니다.")

    clean_type = panel_type if panel_type in VALID_PANEL_TYPES else "고압배전반"
    clean_status = status if status in VALID_SWITCHBOARD_STATUSES else "NORMAL"

    ensure_switchboards_table()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            try:
                cursor.execute(
                    """
                    INSERT INTO switchboards (
                        project_id,
                        panel_code,
                        panel_name,
                        panel_type,
                        rated_voltage,
                        rated_current,
                        location_name,
                        latitude,
                        longitude,
                        manufacturer,
                        installed_date,
                        status,
                        notes,
                        created_by_id
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        project_id,
                        clean_code,
                        clean_name,
                        clean_type,
                        _clean_optional_str(rated_voltage),
                        _clean_optional_str(rated_current),
                        _clean_optional_str(location_name),
                        latitude,
                        longitude,
                        _clean_optional_str(manufacturer),
                        _clean_optional_str(installed_date),
                        clean_status,
                        _clean_optional_str(notes),
                        user_id,
                    ),
                )
            except pymysql.IntegrityError as exc:
                raise DuplicatePanelCodeError(
                    f"이미 등록된 수배전반 코드입니다: {clean_code}"
                ) from exc
            new_id = cursor.lastrowid
        connection.commit()
    finally:
        connection.close()

    return get_switchboard(user_id, int(new_id))


def update_switchboard(
    user_id: int,
    switchboard_id: int,
    *,
    panel_name: Optional[str] = None,
    panel_type: Optional[str] = None,
    rated_voltage: Optional[str] = None,
    rated_current: Optional[str] = None,
    location_name: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    manufacturer: Optional[str] = None,
    installed_date: Optional[str] = None,
    status: Optional[str] = None,
    notes: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    existing = get_switchboard(user_id, switchboard_id)
    if existing is None:
        return None

    updates: List[str] = []
    params: List[Any] = []

    if panel_name is not None:
        clean_name = panel_name.strip()
        if not clean_name:
            raise ValueError("수배전반 이름은 비어 있을 수 없습니다.")
        updates.append("panel_name = %s")
        params.append(clean_name)

    if panel_type is not None:
        if panel_type not in VALID_PANEL_TYPES:
            raise ValueError("올바르지 않은 수배전반 유형입니다.")
        updates.append("panel_type = %s")
        params.append(panel_type)

    if status is not None:
        if status not in VALID_SWITCHBOARD_STATUSES:
            raise ValueError("올바르지 않은 상태 값입니다.")
        updates.append("status = %s")
        params.append(status)

    optional_str_fields = {
        "rated_voltage": rated_voltage,
        "rated_current": rated_current,
        "location_name": location_name,
        "manufacturer": manufacturer,
        "installed_date": installed_date,
        "notes": notes,
    }
    for col, val in optional_str_fields.items():
        if val is not None:
            updates.append(f"{col} = %s")
            params.append(_clean_optional_str(val))

    if latitude is not None:
        updates.append("latitude = %s")
        params.append(latitude)

    if longitude is not None:
        updates.append("longitude = %s")
        params.append(longitude)

    if not updates:
        return existing

    params.append(switchboard_id)
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE switchboards SET {', '.join(updates)} WHERE id = %s",
                tuple(params),
            )
        connection.commit()
    finally:
        connection.close()

    return get_switchboard(user_id, switchboard_id)


def delete_switchboard(user_id: int, switchboard_id: int) -> bool:
    existing = get_switchboard(user_id, switchboard_id)
    if existing is None:
        return False

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM switchboards WHERE id = %s", (switchboard_id,))
        connection.commit()
    finally:
        connection.close()

    return True
