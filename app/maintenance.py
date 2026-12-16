from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.database import get_db_connection
from app.projects import get_managed_project

VALID_MAINTENANCE_TYPES = ("정기점검", "예방정비", "긴급조치", "부품교체")
VALID_MAINTENANCE_STATUSES = ("SCHEDULED", "IN_PROGRESS", "COMPLETED")

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS maintenance_records (
    id INT AUTO_INCREMENT PRIMARY KEY,
    project_id INT NOT NULL,
    title VARCHAR(200) NOT NULL,
    maintenance_type VARCHAR(30) NOT NULL DEFAULT '정기점검',
    status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED',
    scheduled_date DATE NULL,
    completed_date DATE NULL,
    inspector_name VARCHAR(100) NULL,
    notes TEXT NULL,
    created_by_id INT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_maintenance_project (project_id),
    INDEX idx_maintenance_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def _serialize_temporal(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _format_maintenance_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "project_code": row.get("project_code"),
        "project_name": row.get("project_name"),
        "title": row["title"],
        "maintenance_type": row["maintenance_type"],
        "status": row["status"],
        "scheduled_date": _serialize_temporal(row.get("scheduled_date")),
        "completed_date": _serialize_temporal(row.get("completed_date")),
        "inspector_name": row.get("inspector_name"),
        "notes": row.get("notes"),
        "created_by_id": row.get("created_by_id"),
        "created_at": _serialize_temporal(row.get("created_at")),
        "updated_at": _serialize_temporal(row.get("updated_at")),
    }


def ensure_maintenance_table() -> None:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(_CREATE_TABLE_SQL)
        connection.commit()
    finally:
        connection.close()


def list_maintenance_records(
    user_id: int,
    project_id: Optional[int] = None,
    status_filter: Optional[str] = None,
) -> List[Dict[str, Any]]:
    ensure_maintenance_table()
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
                conditions.append("m.project_id = %s")
                params.append(project_id)

            if status_filter and status_filter in VALID_MAINTENANCE_STATUSES:
                conditions.append("m.status = %s")
                params.append(status_filter)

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
                    m.id,
                    m.project_id,
                    p.code AS project_code,
                    p.name AS project_name,
                    m.title,
                    m.maintenance_type,
                    m.status,
                    m.scheduled_date,
                    m.completed_date,
                    m.inspector_name,
                    m.notes,
                    m.created_by_id,
                    m.created_at,
                    m.updated_at
                FROM maintenance_records m
                INNER JOIN mon_projects p ON p.id = m.project_id
                {join_clause}
                {where_clause}
                ORDER BY
                    CASE m.status
                        WHEN 'IN_PROGRESS' THEN 1
                        WHEN 'SCHEDULED' THEN 2
                        ELSE 3
                    END,
                    COALESCE(m.scheduled_date, DATE(m.created_at)) DESC,
                    m.id DESC
                """,
                tuple(query_params),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    return [_format_maintenance_row(row) for row in rows]


def get_maintenance_record(user_id: int, record_id: int) -> Optional[Dict[str, Any]]:
    ensure_maintenance_table()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    m.id,
                    m.project_id,
                    p.code AS project_code,
                    p.name AS project_name,
                    m.title,
                    m.maintenance_type,
                    m.status,
                    m.scheduled_date,
                    m.completed_date,
                    m.inspector_name,
                    m.notes,
                    m.created_by_id,
                    m.created_at,
                    m.updated_at
                FROM maintenance_records m
                INNER JOIN mon_projects p ON p.id = m.project_id
                WHERE m.id = %s
                LIMIT 1
                """,
                (record_id,),
            )
            row = cursor.fetchone()
    finally:
        connection.close()

    if row is None:
        return None
    if get_managed_project(user_id, row["project_id"]) is None:
        return None
    return _format_maintenance_row(row)


def create_maintenance_record(
    user_id: int,
    *,
    project_id: int,
    title: str,
    maintenance_type: str = "정기점검",
    status: str = "SCHEDULED",
    scheduled_date: Optional[str] = None,
    inspector_name: Optional[str] = None,
    notes: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if get_managed_project(user_id, project_id) is None:
        return None

    clean_type = maintenance_type if maintenance_type in VALID_MAINTENANCE_TYPES else "정기점검"
    clean_status = status if status in VALID_MAINTENANCE_STATUSES else "SCHEDULED"
    clean_date = scheduled_date.strip() if isinstance(scheduled_date, str) and scheduled_date.strip() else None
    completed_date = date.today().isoformat() if clean_status == "COMPLETED" else None

    ensure_maintenance_table()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO maintenance_records (
                    project_id,
                    title,
                    maintenance_type,
                    status,
                    scheduled_date,
                    completed_date,
                    inspector_name,
                    notes,
                    created_by_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    project_id,
                    title.strip(),
                    clean_type,
                    clean_status,
                    clean_date,
                    completed_date,
                    inspector_name.strip() if isinstance(inspector_name, str) and inspector_name.strip() else None,
                    notes.strip() if isinstance(notes, str) and notes.strip() else None,
                    user_id,
                ),
            )
            new_id = cursor.lastrowid
        connection.commit()
    finally:
        connection.close()

    return get_maintenance_record(user_id, int(new_id))


def update_maintenance_record(
    user_id: int,
    record_id: int,
    *,
    status: Optional[str] = None,
    notes: Optional[str] = None,
    completed_date: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    existing = get_maintenance_record(user_id, record_id)
    if existing is None:
        return None

    updates: List[str] = []
    params: List[Any] = []

    if status is not None:
        if status not in VALID_MAINTENANCE_STATUSES:
            raise ValueError("Invalid maintenance status.")
        updates.append("status = %s")
        params.append(status)
        if status == "COMPLETED" and completed_date is None and not existing.get("completed_date"):
            updates.append("completed_date = %s")
            params.append(date.today().isoformat())
        elif status != "COMPLETED" and completed_date is None:
            updates.append("completed_date = NULL")

    if completed_date is not None:
        clean_completed = completed_date.strip() if completed_date.strip() else None
        updates.append("completed_date = %s")
        params.append(clean_completed)

    if notes is not None:
        updates.append("notes = %s")
        params.append(notes.strip() if notes.strip() else None)

    if not updates:
        return existing

    params.append(record_id)
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE maintenance_records SET {', '.join(updates)} WHERE id = %s",
                tuple(params),
            )
        connection.commit()
    finally:
        connection.close()

    return get_maintenance_record(user_id, record_id)


def delete_maintenance_record(user_id: int, record_id: int) -> bool:
    existing = get_maintenance_record(user_id, record_id)
    if existing is None:
        return False

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM maintenance_records WHERE id = %s", (record_id,))
        connection.commit()
    finally:
        connection.close()

    return True
