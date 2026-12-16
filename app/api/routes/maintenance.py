import hmac
import logging
from typing import Any, Dict, List, Optional

import pymysql
from fastapi import APIRouter, Form, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.api.routes.auth import _csrf_token
from app.maintenance import (
    VALID_MAINTENANCE_STATUSES,
    VALID_MAINTENANCE_TYPES,
    create_maintenance_record,
    delete_maintenance_record,
    list_maintenance_records,
    update_maintenance_record,
)
from app.projects import get_user_summary, list_managed_projects
from app.settings import BASE_DIR

router = APIRouter(tags=["maintenance"])
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = logging.getLogger(__name__)


class MaintenanceCreatePayload(BaseModel):
    project_id: int
    title: str = Field(..., min_length=1, max_length=200)
    maintenance_type: str = Field(default="정기점검", max_length=30)
    status: str = Field(default="SCHEDULED", max_length=20)
    scheduled_date: Optional[str] = None
    inspector_name: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = None


class MaintenanceUpdatePayload(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    completed_date: Optional[str] = None


def _require_api_user_id(request: Request) -> int:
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


@router.get("/api/maintenance")
def api_list_maintenance(
    request: Request,
    project_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        items = list_maintenance_records(
            user_id,
            project_id=project_id,
            status_filter=status_filter,
        )
    except pymysql.MySQLError as exc:
        logger.exception("Failed to list maintenance records.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.post("/api/maintenance", status_code=status.HTTP_201_CREATED)
def api_create_maintenance(
    request: Request,
    payload: MaintenanceCreatePayload,
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        created = create_maintenance_record(
            user_id,
            project_id=payload.project_id,
            title=payload.title,
            maintenance_type=payload.maintenance_type,
            status=payload.status,
            scheduled_date=payload.scheduled_date,
            inspector_name=payload.inspector_name,
            notes=payload.notes,
        )
    except pymysql.MySQLError as exc:
        logger.exception("Failed to create maintenance record.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if created is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Managed project not found.",
        )
    return created


@router.patch("/api/maintenance/{record_id}")
def api_update_maintenance(
    request: Request,
    record_id: int,
    payload: MaintenanceUpdatePayload,
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        updated = update_maintenance_record(
            user_id,
            record_id,
            status=payload.status,
            notes=payload.notes,
            completed_date=payload.completed_date,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to update maintenance record.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Maintenance record not found.",
        )
    return updated


@router.delete("/api/maintenance/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_maintenance(request: Request, record_id: int) -> Response:
    user_id = _require_api_user_id(request)
    try:
        deleted = delete_maintenance_record(user_id, record_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to delete maintenance record.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Maintenance record not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/maintenance", name="maintenance_page")
def maintenance_page(
    request: Request,
    project_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    error_message: Optional[str] = None
    user = None
    projects: List[Dict[str, Any]] = []
    records: List[Dict[str, Any]] = []

    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        projects = list_managed_projects(user_no)
        records = list_maintenance_records(
            user_no,
            project_id=project_id,
            status_filter=status_filter,
        )
    except pymysql.MySQLError:
        logger.exception("Failed to load maintenance management page.")
        error_message = "유지보수 목록을 불러오는 중 오류가 발생했습니다."

    summary = {
        "total": len(records),
        "scheduled": sum(1 for r in records if r["status"] == "SCHEDULED"),
        "in_progress": sum(1 for r in records if r["status"] == "IN_PROGRESS"),
        "completed": sum(1 for r in records if r["status"] == "COMPLETED"),
    }

    return templates.TemplateResponse(
        request=request,
        name="maintenance.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "active_menu": "maintenance",
            "projects": projects,
            "records": records,
            "summary": summary,
            "selected_project_id": project_id,
            "selected_status": status_filter or "",
            "maintenance_types": VALID_MAINTENANCE_TYPES,
            "maintenance_statuses": VALID_MAINTENANCE_STATUSES,
            "error_message": error_message,
        },
    )


@router.post("/maintenance")
def create_maintenance_from_form(
    request: Request,
    project_id: int = Form(...),
    title: str = Form(..., min_length=1, max_length=200),
    maintenance_type: str = Form("정기점검"),
    status_value: str = Form("SCHEDULED", alias="status"),
    scheduled_date: str = Form(""),
    inspector_name: str = Form(""),
    notes: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/maintenance", status_code=303)

    try:
        create_maintenance_record(
            user_no,
            project_id=project_id,
            title=title,
            maintenance_type=maintenance_type,
            status=status_value,
            scheduled_date=scheduled_date or None,
            inspector_name=inspector_name or None,
            notes=notes or None,
        )
    except pymysql.MySQLError:
        logger.exception("Failed to create maintenance record from form.")

    return RedirectResponse("/maintenance", status_code=303)


@router.post("/maintenance/{record_id}/status")
def update_maintenance_status_from_form(
    request: Request,
    record_id: int,
    status_value: str = Form(..., alias="status"),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/maintenance", status_code=303)

    try:
        update_maintenance_record(user_no, record_id, status=status_value)
    except (ValueError, pymysql.MySQLError):
        logger.exception("Failed to update maintenance status.")

    return RedirectResponse("/maintenance", status_code=303)


@router.post("/maintenance/{record_id}/delete")
def delete_maintenance_from_form(
    request: Request,
    record_id: int,
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/maintenance", status_code=303)

    try:
        delete_maintenance_record(user_no, record_id)
    except pymysql.MySQLError:
        logger.exception("Failed to delete maintenance record.")

    return RedirectResponse("/maintenance", status_code=303)
