import hmac
import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

import pymysql
from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from app.projects import (
    DuplicateProjectCodeError,
    create_mon_project,
    delete_mon_project,
    get_managed_project,
    get_user_summary,
    list_managed_projects,
    update_mon_project,
)

router = APIRouter(tags=["projects"])
logger = logging.getLogger(__name__)


class MonProjectCreatePayload(BaseModel):
    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    status: str = Field(default="ACTIVE", max_length=20)
    location_name: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class MonProjectUpdatePayload(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    status: Optional[str] = Field(default=None, max_length=20)
    location_name: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None


def _require_user_id(request: Request) -> int:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user_no


def _valid_csrf(request: Request, csrf_token: str) -> bool:
    expected = request.session.get("csrf_token")
    return isinstance(expected, str) and hmac.compare_digest(csrf_token, expected)


def _parse_optional_float(raw: str) -> Optional[float]:
    stripped = raw.strip()
    if not stripped:
        return None
    return float(stripped)


@router.get("/api/me")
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


@router.get("/api/projects")
def read_managed_projects(request: Request) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        items = list_managed_projects(user_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch managed monitoring projects.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.get("/api/projects/{project_id}")
def read_managed_project(request: Request, project_id: int) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        project = get_managed_project(user_id, project_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch managed monitoring project detail.")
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


@router.post("/api/projects", status_code=status.HTTP_201_CREATED)
def api_create_mon_project(
    request: Request,
    payload: MonProjectCreatePayload,
) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        return create_mon_project(
            user_id,
            code=payload.code,
            name=payload.name,
            description=payload.description,
            status=payload.status,
            location_name=payload.location_name,
            latitude=payload.latitude,
            longitude=payload.longitude,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
    except DuplicateProjectCodeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to create monitoring project.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc


@router.patch("/api/projects/{project_id}")
def api_update_mon_project(
    request: Request,
    project_id: int,
    payload: MonProjectUpdatePayload,
) -> Dict[str, Any]:
    user_id = _require_user_id(request)
    try:
        updated = update_mon_project(
            user_id,
            project_id,
            name=payload.name,
            description=payload.description,
            status=payload.status,
            location_name=payload.location_name,
            latitude=payload.latitude,
            longitude=payload.longitude,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to update monitoring project.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Managed project not found.",
        )
    return updated


@router.delete("/api/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_mon_project(request: Request, project_id: int) -> Response:
    user_id = _require_user_id(request)
    try:
        deleted = delete_mon_project(user_id, project_id)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to delete monitoring project.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Managed project not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects")
def create_project_from_form(
    request: Request,
    code: str = Form(..., min_length=1, max_length=50),
    name: str = Form(..., min_length=1, max_length=200),
    description: str = Form(""),
    status_value: str = Form("ACTIVE", alias="status"),
    location_name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/login/success", status_code=303)

    try:
        create_mon_project(
            user_no,
            code=code,
            name=name,
            description=description or None,
            status=status_value,
            location_name=location_name or None,
            latitude=_parse_optional_float(latitude),
            longitude=_parse_optional_float(longitude),
            start_date=start_date or None,
            end_date=end_date or None,
        )
    except (DuplicateProjectCodeError, ValueError) as exc:
        return RedirectResponse(f"/login/success?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to create monitoring project from form.")
        return RedirectResponse(
            f"/login/success?error={quote('모니터링 프로젝트 생성 중 오류가 발생했습니다.')}",
            status_code=303,
        )

    return RedirectResponse("/login/success", status_code=303)


@router.post("/projects/{project_id}/update")
def update_project_from_form(
    request: Request,
    project_id: int,
    name: str = Form(..., min_length=1, max_length=200),
    description: str = Form(""),
    status_value: str = Form("ACTIVE", alias="status"),
    location_name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/login/success", status_code=303)

    try:
        update_mon_project(
            user_no,
            project_id,
            name=name,
            description=description,
            status=status_value,
            location_name=location_name,
            latitude=_parse_optional_float(latitude),
            longitude=_parse_optional_float(longitude),
            start_date=start_date,
            end_date=end_date,
        )
    except (PermissionError, ValueError) as exc:
        return RedirectResponse(
            f"/login/success?edit_id={project_id}&error={quote(str(exc))}",
            status_code=303,
        )
    except pymysql.MySQLError:
        logger.exception("Failed to update monitoring project from form.")

    return RedirectResponse("/login/success", status_code=303)


@router.post("/projects/{project_id}/delete")
def delete_project_from_form(
    request: Request,
    project_id: int,
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/login/success", status_code=303)

    try:
        delete_mon_project(user_no, project_id)
    except PermissionError as exc:
        return RedirectResponse(f"/login/success?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to delete monitoring project from form.")

    return RedirectResponse("/login/success", status_code=303)
