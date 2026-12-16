from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.database import get_db_connection

_SAMPLE_LOCATIONS_BY_CODE: Dict[str, Dict[str, Any]] = {
    "HSPT_AI1": {
        "latitude": 37.3943,
        "longitude": 126.9568,
        "location_name": "경기 안양 (샘플 위치)",
    },
    "PRJ-2026-TEST": {
        "latitude": 37.5665,
        "longitude": 126.9780,
        "location_name": "서울 중구 (샘플 위치)",
    },
}


def _resolve_location(project_id: int, code: str) -> Dict[str, Any]:
    if code in _SAMPLE_LOCATIONS_BY_CODE:
        return dict(_SAMPLE_LOCATIONS_BY_CODE[code])
    lat = round(35.5 + ((project_id * 37) % 210) / 100.0, 4)
    lng = round(126.8 + ((project_id * 53) % 220) / 100.0, 4)
    return {
        "latitude": lat,
        "longitude": lng,
        "location_name": f"현장 #{project_id} (샘플 위치)",
    }


def _serialize_temporal(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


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
    location = _resolve_location(row["id"], row["code"])
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "status": row["status"],
        "role": row["role"],
        "start_date": _serialize_temporal(row.get("start_date")),
        "end_date": _serialize_temporal(row.get("end_date")),
        "created_at": _serialize_temporal(row.get("created_at")),
        "updated_at": _serialize_temporal(row.get("updated_at")),
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "location_name": location["location_name"],
    }


def list_managed_projects(user_id: int) -> List[Dict[str, Any]]:
    """Return projects the user belongs to or created (all projects for superusers)."""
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
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'ADMIN') AS role
                    FROM projects p
                    LEFT JOIN project_members pm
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
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'OWNER') AS role
                    FROM projects p
                    LEFT JOIN project_members pm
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
    """Return a single project if the user has access to it."""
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
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'ADMIN') AS role
                    FROM projects p
                    LEFT JOIN project_members pm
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
                        p.start_date,
                        p.end_date,
                        p.created_at,
                        p.updated_at,
                        COALESCE(pm.role, 'OWNER') AS role
                    FROM projects p
                    LEFT JOIN project_members pm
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
