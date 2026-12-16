from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import bcrypt
import pymysql

from app.database import get_db_connection
from app.projects import ensure_mon_project_tables

VALID_PROJECT_ROLES = ("OWNER", "MANAGER", "MEMBER")


class DuplicateUserError(ValueError):
    pass


class PermissionDeniedError(PermissionError):
    pass


def hash_password(password: str) -> str:
    password_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("ascii")


def _to_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _clean_optional_str(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _get_actor_flags(cursor: Any, actor_user_id: int) -> Tuple[bool, bool]:
    """Return (is_active, is_superuser) for actor_user_id."""
    cursor.execute(
        "SELECT is_active, is_superuser FROM users WHERE id = %s LIMIT 1",
        (actor_user_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return False, False
    return bool(row["is_active"]), bool(row["is_superuser"])


def can_manage_users(actor_user_id: int) -> bool:
    ensure_mon_project_tables()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            is_active, is_superuser = _get_actor_flags(cursor, actor_user_id)
            if not is_active:
                return False
            if is_superuser:
                return True
            cursor.execute(
                """
                SELECT 1
                FROM mon_project_members pm
                WHERE pm.user_id = %s AND pm.role IN ('OWNER', 'MANAGER')
                LIMIT 1
                """,
                (actor_user_id,),
            )
            if cursor.fetchone() is not None:
                return True
            cursor.execute(
                "SELECT 1 FROM mon_projects WHERE created_by_id = %s LIMIT 1",
                (actor_user_id,),
            )
            return cursor.fetchone() is not None
    finally:
        connection.close()


def list_assignable_projects(actor_user_id: int) -> List[Dict[str, Any]]:
    ensure_mon_project_tables()
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            is_active, is_superuser = _get_actor_flags(cursor, actor_user_id)
            if not is_active:
                return []

            if is_superuser:
                cursor.execute(
                    """
                    SELECT id, code, name, status
                    FROM mon_projects
                    ORDER BY id DESC
                    """
                )
            else:
                cursor.execute(
                    """
                    SELECT DISTINCT p.id, p.code, p.name, p.status
                    FROM mon_projects p
                    LEFT JOIN mon_project_members pm
                        ON pm.project_id = p.id AND pm.user_id = %s
                    WHERE p.created_by_id = %s
                       OR pm.role IN ('OWNER', 'MANAGER')
                    ORDER BY p.id DESC
                    """,
                    (actor_user_id, actor_user_id),
                )
            rows = cursor.fetchall()
    finally:
        connection.close()

    return [
        {
            "id": row["id"],
            "code": row["code"],
            "name": row["name"],
            "status": row["status"],
        }
        for row in rows
    ]


def _can_assign_project(cursor: Any, actor_user_id: int, is_superuser: bool, project_id: int) -> bool:
    if is_superuser:
        cursor.execute("SELECT 1 FROM mon_projects WHERE id = %s LIMIT 1", (project_id,))
        return cursor.fetchone() is not None

    cursor.execute(
        """
        SELECT 1
        FROM mon_projects p
        LEFT JOIN mon_project_members pm
            ON pm.project_id = p.id AND pm.user_id = %s
        WHERE p.id = %s
          AND (p.created_by_id = %s OR pm.role IN ('OWNER', 'MANAGER'))
        LIMIT 1
        """,
        (actor_user_id, project_id, actor_user_id),
    )
    return cursor.fetchone() is not None


def list_users_with_projects(actor_user_id: int) -> List[Dict[str, Any]]:
    if not can_manage_users(actor_user_id):
        raise PermissionDeniedError("사용자 관리 권한이 없습니다.")

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, username, email, full_name, department, is_active, is_superuser, created_at
                FROM users
                ORDER BY id DESC
                """
            )
            user_rows = cursor.fetchall()

            cursor.execute(
                """
                SELECT
                    pm.user_id,
                    pm.project_id,
                    pm.role,
                    p.code AS project_code,
                    p.name AS project_name
                FROM mon_project_members pm
                INNER JOIN mon_projects p ON p.id = pm.project_id
                ORDER BY p.id DESC, pm.id DESC
                """
            )
            member_rows = cursor.fetchall()
    finally:
        connection.close()

    projects_by_user: Dict[int, List[Dict[str, Any]]] = {}
    for m in member_rows:
        projects_by_user.setdefault(m["user_id"], []).append(
            {
                "project_id": m["project_id"],
                "project_code": m["project_code"],
                "project_name": m["project_name"],
                "role": m["role"],
            }
        )

    return [
        {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"],
            "full_name": row["full_name"],
            "department": row["department"],
            "is_active": bool(row["is_active"]),
            "is_superuser": bool(row["is_superuser"]),
            "created_at": _to_iso(row.get("created_at")),
            "projects": projects_by_user.get(row["id"], []),
        }
        for row in user_rows
    ]


def create_user_account(
    actor_user_id: int,
    *,
    username: str,
    email: str,
    password: str,
    full_name: str,
    department: Optional[str] = None,
    is_active: bool = True,
    is_superuser: bool = False,
    assignments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if not can_manage_users(actor_user_id):
        raise PermissionDeniedError("사용자 등록 권한이 없습니다.")

    clean_username = username.strip()
    clean_email = email.strip()
    clean_name = full_name.strip()
    if not clean_username or not clean_email or not clean_name:
        raise ValueError("아이디, 이메일, 이름은 필수입니다.")
    if len(password) < 4:
        raise ValueError("비밀번호는 4자 이상이어야 합니다.")

    pw_hash = hash_password(password)
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            _, actor_is_superuser = _get_actor_flags(cursor, actor_user_id)
            effective_superuser = bool(is_superuser) if actor_is_superuser else False

            try:
                cursor.execute(
                    """
                    INSERT INTO users (
                        email,
                        username,
                        hashed_password,
                        full_name,
                        department,
                        is_active,
                        is_superuser
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        clean_email,
                        clean_username,
                        pw_hash,
                        clean_name,
                        _clean_optional_str(department),
                        int(bool(is_active)),
                        int(effective_superuser),
                    ),
                )
            except pymysql.IntegrityError as exc:
                raise DuplicateUserError(
                    "이미 등록된 아이디 또는 이메일입니다."
                ) from exc

            new_user_id = int(cursor.lastrowid)

            if assignments:
                for item in assignments:
                    pid = int(item["project_id"])
                    role = str(item.get("role", "MEMBER"))
                    if role not in VALID_PROJECT_ROLES:
                        role = "MEMBER"
                    if _can_assign_project(cursor, actor_user_id, actor_is_superuser, pid):
                        cursor.execute(
                            """
                            INSERT INTO mon_project_members (project_id, user_id, role)
                            VALUES (%s, %s, %s)
                            """,
                            (pid, new_user_id, role),
                        )
        connection.commit()
    finally:
        connection.close()

    users = list_users_with_projects(actor_user_id)
    for u in users:
        if u["id"] == new_user_id:
            return u
    raise RuntimeError("Created user could not be loaded.")


def assign_user_project(
    actor_user_id: int,
    *,
    user_id: int,
    project_id: int,
    role: str = "MEMBER",
) -> bool:
    if not can_manage_users(actor_user_id):
        raise PermissionDeniedError("프로젝트 할당 권한이 없습니다.")
    if role not in VALID_PROJECT_ROLES:
        raise ValueError("올바르지 않은 프로젝트 역할입니다.")

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            _, actor_is_superuser = _get_actor_flags(cursor, actor_user_id)
            if not _can_assign_project(cursor, actor_user_id, actor_is_superuser, project_id):
                raise PermissionDeniedError("해당 프로젝트에 대한 할당 권한이 없습니다.")

            cursor.execute("SELECT 1 FROM users WHERE id = %s LIMIT 1", (user_id,))
            if cursor.fetchone() is None:
                return False

            cursor.execute(
                """
                SELECT id
                FROM mon_project_members
                WHERE project_id = %s AND user_id = %s
                LIMIT 1
                """,
                (project_id, user_id),
            )
            existing = cursor.fetchone()
            if existing is not None:
                cursor.execute(
                    "UPDATE mon_project_members SET role = %s WHERE id = %s",
                    (role, existing["id"]),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO mon_project_members (project_id, user_id, role)
                    VALUES (%s, %s, %s)
                    """,
                    (project_id, user_id, role),
                )
        connection.commit()
    finally:
        connection.close()

    return True


def remove_user_project(
    actor_user_id: int,
    *,
    user_id: int,
    project_id: int,
) -> bool:
    if not can_manage_users(actor_user_id):
        raise PermissionDeniedError("프로젝트 할당 해제 권한이 없습니다.")

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            _, actor_is_superuser = _get_actor_flags(cursor, actor_user_id)
            if not _can_assign_project(cursor, actor_user_id, actor_is_superuser, project_id):
                raise PermissionDeniedError("해당 프로젝트에 대한 권한이 없습니다.")

            cursor.execute(
                """
                DELETE FROM mon_project_members
                WHERE project_id = %s AND user_id = %s
                """,
                (project_id, user_id),
            )
            deleted = cursor.rowcount > 0
        connection.commit()
    finally:
        connection.close()

    return deleted


def set_user_active_status(
    actor_user_id: int,
    *,
    user_id: int,
    is_active: bool,
) -> bool:
    if not can_manage_users(actor_user_id):
        raise PermissionDeniedError("사용자 상태 변경 권한이 없습니다.")
    if actor_user_id == user_id and not is_active:
        raise ValueError("현재 로그인한 자신의 계정은 비활성화할 수 없습니다.")

    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE users SET is_active = %s WHERE id = %s",
                (int(bool(is_active)), user_id),
            )
            updated = cursor.rowcount > 0
        connection.commit()
    finally:
        connection.close()

    return updated
