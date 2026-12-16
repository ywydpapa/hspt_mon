from typing import Optional

import bcrypt

from app.database import get_db_connection


class InvalidPasswordHashError(ValueError):
    pass


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    if stored_hash is None:
        raise InvalidPasswordHashError("Stored password is missing.")
    if len(stored_hash) != 60 or not stored_hash.startswith(
        ("$2a$", "$2b$", "$2y$")
    ):
        raise InvalidPasswordHashError("Stored password is not a bcrypt hash.")

    password_bytes = password.encode("utf-8")[:72]

    try:
        return bcrypt.checkpw(password_bytes, stored_hash.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as exc:
        raise InvalidPasswordHashError("Stored bcrypt hash is invalid.") from exc


def authenticate_user(username_or_email: str, password: str) -> Optional[int]:
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, hashed_password, is_active
                FROM users
                WHERE username = %s OR email = %s
                LIMIT 1
                """,
                (username_or_email, username_or_email),
            )
            row = cursor.fetchone()
    finally:
        connection.close()

    if row is None:
        return None
    if not isinstance(row, dict):
        raise TypeError("Expected a dictionary row from the users query.")

    user_no = row.get("id")
    is_active = row.get("is_active")
    stored_hash = row.get("hashed_password")
    if (
        not isinstance(user_no, int)
        or not isinstance(is_active, (bool, int))
        or (stored_hash is not None and not isinstance(stored_hash, str))
    ):
        raise TypeError("The users record has an unexpected shape.")

    if not is_active:
        return None
    if not verify_password(password, stored_hash):
        return None

    return user_no
