from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

import pymysql

from app.database import get_db_connection

VALID_MON_PROJECT_STATUSES = ("ACTIVE", "PLANNING", "MAINTENANCE", "INACTIVE")

_CREATE_PROJECTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS mon_projects (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(50) NOT NULL UNIQUE,
    name VARCHAR(200) NOT NULL,
    description TEXT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    location_name VARCHAR(150) NULL,
    latitude DECIMAL(9, 6) NULL,
    longitude DECIMAL(9, 6) NULL,
    start_date DATE NULL,
    end_date DATE NULL,
    created_by_id INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_mon_projects_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_CREATE_MEMBERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS mon_project_members (
    id INT AUTO_INCREMENT PRIMARY KEY,
    project_id INT NOT NULL,
    user_id INT NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'MEMBER',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_mon_project_user (project_id, user_id),
    INDEX idx_mon_members_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


class DuplicateProjectCodeError(ValueError):
    pass


def ensure_mon_project_tables() -> None:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(_CREATE_PROJECTS_TABLE_SQL)
            cursor.execute(_CREATE_MEMBERS_TABLE_SQL)
        connection.commit()
    finally:
        connection.close()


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


def _default_coords(project_id: int) -> Dict[str, Any]:
    lat = round(35.5 + ((project_id * 37) % 210) / 100.0, 4)
    lng = round(126.8 + ((project_id * 53) % 220) / 100.0, 4)
    return {
        "latitude": lat,
        "longitude": lng,
        "location_name": f"현장 #{project_id} (위치 미지정)",
    }


def get_user_summary(user_id: int) -> Optional[Dict[str, Any]]:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, username, email, full_name, department, is_active, is_superuser
                FROM users
                WHERE id = %s
                LIMIT 1
                """,
                (user_id,),
            )
            row = cursor.fetchone()
    finally:
        connection.close()

    if row is None:
        return None
    if not isinstance(row, dict):
        raise TypeError("Expected a dictionary row from the users query.")

    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "full_name": row["full_name"],
        "department": row["department"],
        "is_active": bool(row["is_active"]),
        "is_superuser": bool(row["is_superuser"]),
    }


def _format_project_row(row: Dict[str, Any]) -> Dict[str, Any]:
    lat = _serialize_coord(row.get("latitude"))
    lng = _serialize_coord(row.get("longitude"))
    loc_name = row.get("location_name")
    if lat is None or lng is None:
        fallback = _default_coords(row["id"])
        lat = fallback["latitude"] if lat is None else lat
        lng = fallback["longitude"] if lng is None else lng
        if not loc_name:
            loc_name = fallback["location_name"]

    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row.get("description"),
        "status": row["status"],
        "role": row["role"],
        "location_name": loc_name,
        "latitude": lat,
        "longitude": lng,
        "start_date": _serialize_temporal(row.get("start_date")),
        "end_date": _serialize_temporal(row.get("end_date")),
        "created_at": _serialize_temporal(row.get("created_at")),
        "updated_at": _serialize_temporal(row.get("updated_at")),
    }


def list_managed_projects(user_id: int) -> List[Dict[str, Any]]:
    """Return switchboard monitoring projects (mon_projects) the user belongs to or created."""
    ensure_mon_project_tables()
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

            if is_superuser:
                cursor.execute(
                    """
                    SELECT
                        p.id,
                        p.code,
                        p.name,
                        p.description,
                        p.status,
                        p.location_name,
                        p.latitude,
                        p.longitude,
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'ADMIN') AS role
                    FROM mon_projects p
                    LEFT JOIN mon_project_members pm
                        ON pm.project_id = p.id AND pm.user_id = %s
                    ORDER BY p.updated_at DESC, p.id DESC
                    """,
                    (user_id,),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        p.id,
                        p.code,
                        p.name,
                        p.description,
                        p.status,
                        p.location_name,
                        p.latitude,
                        p.longitude,
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'OWNER') AS role
                    FROM mon_projects p
                    LEFT JOIN mon_project_members pm
                        ON pm.project_id = p.id AND pm.user_id = %s
                    WHERE pm.user_id IS NOT NULL OR p.created_by_id = %s
                    ORDER BY p.updated_at DESC, p.id DESC
                    """,
                    (user_id, user_id),
                )

            rows = cursor.fetchall()
    finally:
        connection.close()

    return [_format_project_row(row) for row in rows]


def get_managed_project(user_id: int, project_id: int) -> Optional[Dict[str, Any]]:
    """Return a single switchboard monitoring project if the user has access to it."""
    ensure_mon_project_tables()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT is_superuser FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            )
            user_row = cursor.fetchone()
            if user_row is None:
                return None

            is_superuser = bool(user_row.get("is_superuser"))

            if is_superuser:
                cursor.execute(
                    """
                    SELECT
                        p.id,
                        p.code,
                        p.name,
                        p.description,
                        p.status,
                        p.location_name,
                        p.latitude,
                        p.longitude,
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'ADMIN') AS role
                    FROM mon_projects p
                    LEFT JOIN mon_project_members pm
                        ON pm.project_id = p.id AND pm.user_id = %s
                    WHERE p.id = %s
                    LIMIT 1
                    """,
                    (user_id, project_id),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        p.id,
                        p.code,
                        p.name,
                        p.description,
                        p.status,
                        p.location_name,
                        p.latitude,
                        p.longitude,
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'OWNER') AS role
                    FROM mon_projects p
                    LEFT JOIN mon_project_members pm
                        ON pm.project_id = p.id AND pm.user_id = %s
                    WHERE p.id = %s
                      AND (pm.user_id IS NOT NULL OR p.created_by_id = %s)
                    LIMIT 1
                    """,
                    (user_id, project_id, user_id),
                )

            row = cursor.fetchone()
    finally:
        connection.close()

    if row is None:
        return None
    return _format_project_row(row)


def create_mon_project(
    user_id: int,
    *,
    code: str,
    name: str,
    description: Optional[str] = None,
    status: str = "ACTIVE",
    location_name: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    clean_code = code.strip()
    clean_name = name.strip()
    if not clean_code or not clean_name:
        raise ValueError("프로젝트 코드와 이름은 필수입니다.")

    clean_status = status if status in VALID_MON_PROJECT_STATUSES else "ACTIVE"

    ensure_mon_project_tables()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            try:
                cursor.execute(
                    """
                    INSERT INTO mon_projects (
                        code,
                        name,
                        description,
                        status,
                        location_name,
                        latitude,
                        longitude,
                        start_date,
                        end_date,
                        created_by_id
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        clean_code,
                        clean_name,
                        _clean_optional_str(description),
                        clean_status,
                        _clean_optional_str(location_name),
                        latitude,
                        longitude,
                        _clean_optional_str(start_date),
                        _clean_optional_str(end_date),
                        user_id,
                    ),
                )
            except pymysql.IntegrityError as exc:
                raise DuplicateProjectCodeError(
                    f"이미 등록된 프로젝트 코드입니다: {clean_code}"
                ) from exc

            new_id = int(cursor.lastrowid)
            cursor.execute(
                """
                INSERT INTO mon_project_members (project_id, user_id, role)
                VALUES (%s, %s, 'OWNER')
                """,
                (new_id, user_id),
            )
        connection.commit()
    finally:
        connection.close()

    created = get_managed_project(user_id, new_id)
    if created is None:
        raise RuntimeError("Created monitoring project could not be loaded.")
    return created


def update_mon_project(
    user_id: int,
    project_id: int,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    status: Optional[str] = None,
    location_name: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    existing = get_managed_project(user_id, project_id)
    if existing is None:
        return None
    if existing.get("role") not in ("ADMIN", "OWNER", "MANAGER"):
        raise PermissionError("프로젝트 수정 권한이 없습니다.")

    updates: List[str] = []
    params: List[Any] = []

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("프로젝트 이름은 비어 있을 수 없습니다.")
        updates.append("name = %s")
        params.append(clean_name)

    if status is not None:
        if status not in VALID_MON_PROJECT_STATUSES:
            raise ValueError("올바르지 않은 프로젝트 상태입니다.")
        updates.append("status = %s")
        params.append(status)

    for col, val in (
        ("description", description),
        ("location_name", location_name),
        ("start_date", start_date),
        ("end_date", end_date),
    ):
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

    params.append(project_id)
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE mon_projects SET {', '.join(updates)} WHERE id = %s",
                tuple(params),
            )
        connection.commit()
    finally:
        connection.close()

    return get_managed_project(user_id, project_id)


def delete_mon_project(user_id: int, project_id: int) -> bool:
    existing = get_managed_project(user_id, project_id)
    if existing is None:
        return False
    if existing.get("role") not in ("ADMIN", "OWNER"):
        raise PermissionError("프로젝트 삭제 권한이 없습니다.")

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM mon_project_members WHERE project_id = %s", (project_id,))
            cursor.execute("DELETE FROM mon_projects WHERE id = %s", (project_id,))
        connection.commit()
    finally:
        connection.close()

    return True
