import logging
from typing import Any, Dict

import pymysql
from fastapi import APIRouter, HTTPException, Request, status

from app.projects import get_managed_project, get_user_summary, list_managed_projects

router = APIRouter(prefix="/api", tags=["projects"])
logger = logging.getLogger(__name__)


def _require_user_id(request: Request) -> int:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user_no


@router.get("/me")
def read_current_user(request: Request) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        user = get_user_summary(user_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch current user profile.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if user is None or not user["is_active"]:
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


@router.get("/projects")
def read_managed_projects(request: Request) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        items = list_managed_projects(user_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch managed projects.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}")
def read_managed_project(request: Request, project_id: int) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        project = get_managed_project(user_id, project_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch managed project detail.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Managed project not found.",
        )
    return project
