import os
from pathlib import Path

import pymysql
from dotenv import load_dotenv
from pymysql.cursors import DictCursor

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def get_db_connection() -> pymysql.Connection:
    required_keys = (
        "MARIADB_HOST",
        "MARIADB_PORT",
        "MARIADB_USER",
        "MARIADB_PASSWORD",
        "MARIADB_DATABASE",
    )
    missing_keys = [key for key in required_keys if not os.getenv(key)]
    if missing_keys:
        raise RuntimeError(
            "Missing MariaDB configuration: " + ", ".join(missing_keys)
        )

    try:
        port = int(os.environ["MARIADB_PORT"])
    except ValueError as exc:
        raise RuntimeError("MARIADB_PORT must be an integer.") from exc

    return pymysql.connect(
        host=os.environ["MARIADB_HOST"],
        port=port,
        user=os.environ["MARIADB_USER"],
        password=os.environ["MARIADB_PASSWORD"],
        database=os.environ["MARIADB_DATABASE"],
        charset="utf8mb4",
        cursorclass=DictCursor,
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )
