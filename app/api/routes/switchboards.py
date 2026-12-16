import hmac
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import pymysql
from fastapi import APIRouter, Form, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.api.routes.auth import _csrf_token
from app.projects import get_user_summary, list_managed_projects
from app.settings import BASE_DIR, GOOGLE_MAPS_API_KEY
from app.switchboards import (
    VALID_PANEL_TYPES,
    VALID_SWITCHBOARD_STATUSES,
    DuplicatePanelCodeError,
    create_switchboard,
    delete_switchboard,
    get_switchboard,
    list_switchboards,
    update_switchboard,
)

router = APIRouter(tags=["switchboards"])
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = logging.getLogger(__name__)


class SwitchboardCreatePayload(BaseModel):
    project_id: int
    panel_code: str = Field(..., min_length=1, max_length=50)
    panel_name: str = Field(..., min_length=1, max_length=150)
    panel_type: str = Field(default="고압배전반", max_length=40)
    rated_voltage: Optional[str] = Field(default=None, max_length=40)
    rated_current: Optional[str] = Field(default=None, max_length=40)
    location_name: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    manufacturer: Optional[str] = Field(default=None, max_length=100)
    installed_date: Optional[str] = None
    status: str = Field(default="NORMAL", max_length=20)
    notes: Optional[str] = None


class SwitchboardUpdatePayload(BaseModel):
    panel_name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    panel_type: Optional[str] = Field(default=None, max_length=40)
    rated_voltage: Optional[str] = Field(default=None, max_length=40)
    rated_current: Optional[str] = Field(default=None, max_length=40)
    location_name: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    manufacturer: Optional[str] = Field(default=None, max_length=100)
    installed_date: Optional[str] = None
    status: Optional[str] = Field(default=None, max_length=20)
    notes: Optional[str] = None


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


def _parse_optional_float(raw: str) -> Optional[float]:
    stripped = raw.strip()
    if not stripped:
        return None
    return float(stripped)


@router.get("/api/switchboards")
def api_list_switchboards(
    request: Request,
    project_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        items = list_switchboards(
            user_id,
            project_id=project_id,
            status_filter=status_filter,
            keyword=q,
        )
    except pymysql.MySQLError as exc:
        logger.exception("Failed to list switchboards.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.get("/api/switchboards/{switchboard_id}")
def api_get_switchboard(request: Request, switchboard_id: int) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        item = get_switchboard(user_id, switchboard_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch switchboard detail.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Switchboard not found.",
        )
    return item


@router.post("/api/switchboards", status_code=status.HTTP_201_CREATED)
def api_create_switchboard(
    request: Request,
    payload: SwitchboardCreatePayload,
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        created = create_switchboard(
            user_id,
            project_id=payload.project_id,
            panel_code=payload.panel_code,
            panel_name=payload.panel_name,
            panel_type=payload.panel_type,
            rated_voltage=payload.rated_voltage,
            rated_current=payload.rated_current,
            location_name=payload.location_name,
            latitude=payload.latitude,
            longitude=payload.longitude,
            manufacturer=payload.manufacturer,
            installed_date=payload.installed_date,
            status=payload.status,
            notes=payload.notes,
        )
    except DuplicatePanelCodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to create switchboard.")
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


@router.patch("/api/switchboards/{switchboard_id}")
def api_update_switchboard(
    request: Request,
    switchboard_id: int,
    payload: SwitchboardUpdatePayload,
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        updated = update_switchboard(
            user_id,
            switchboard_id,
            panel_name=payload.panel_name,
            panel_type=payload.panel_type,
            rated_voltage=payload.rated_voltage,
            rated_current=payload.rated_current,
            location_name=payload.location_name,
            latitude=payload.latitude,
            longitude=payload.longitude,
            manufacturer=payload.manufacturer,
            installed_date=payload.installed_date,
            status=payload.status,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to update switchboard.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Switchboard not found.",
        )
    return updated


@router.delete("/api/switchboards/{switchboard_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_switchboard(request: Request, switchboard_id: int) -> Response:
    user_id = _require_api_user_id(request)
    try:
        deleted = delete_switchboard(user_id, switchboard_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to delete switchboard.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Switchboard not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/switchboards", name="switchboards_page")
def switchboards_page(
    request: Request,
    project_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    edit_id: Optional[int] = Query(default=None),
    error: Optional[str] = Query(default=None),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    error_message = error
    user = None
    projects: List[Dict[str, Any]] = []
    switchboards: List[Dict[str, Any]] = []
    editing_item: Optional[Dict[str, Any]] = None

    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        projects = list_managed_projects(user_no)
        switchboards = list_switchboards(
            user_no,
            project_id=project_id,
            status_filter=status_filter,
            keyword=q,
        )
        if edit_id is not None:
            editing_item = get_switchboard(user_no, edit_id)
    except pymysql.MySQLError:
        logger.exception("Failed to load switchboards page.")
        error_message = "수배전반 등록정보를 불러오는 중 오류가 발생했습니다."

    summary = {
        "total": len(switchboards),
        "normal": sum(1 for item in switchboards if item["status"] == "NORMAL"),
        "alert": sum(1 for item in switchboards if item["status"] in ("WARNING", "FAULT")),
        "maintenance": sum(1 for item in switchboards if item["status"] == "MAINTENANCE"),
    }

    return templates.TemplateResponse(
        request=request,
        name="switchboards.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "active_menu": "switchboards",
            "projects": projects,
            "switchboards": switchboards,
            "editing_item": editing_item,
            "summary": summary,
            "selected_project_id": project_id,
            "selected_status": status_filter or "",
            "search_query": q or "",
            "panel_types": VALID_PANEL_TYPES,
            "switchboard_statuses": VALID_SWITCHBOARD_STATUSES,
            "google_maps_api_key": GOOGLE_MAPS_API_KEY,
            "error_message": error_message,
        },
    )


@router.post("/switchboards")
def create_switchboard_from_form(
    request: Request,
    project_id: int = Form(...),
    panel_code: str = Form(..., min_length=1, max_length=50),
    panel_name: str = Form(..., min_length=1, max_length=150),
    panel_type: str = Form("고압배전반"),
    rated_voltage: str = Form(""),
    rated_current: str = Form(""),
    location_name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    manufacturer: str = Form(""),
    installed_date: str = Form(""),
    status_value: str = Form("NORMAL", alias="status"),
    notes: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/switchboards", status_code=303)

    try:
        lat_val = _parse_optional_float(latitude)
        lng_val = _parse_optional_float(longitude)
        create_switchboard(
            user_no,
            project_id=project_id,
            panel_code=panel_code,
            panel_name=panel_name,
            panel_type=panel_type,
            rated_voltage=rated_voltage or None,
            rated_current=rated_current or None,
            location_name=location_name or None,
            latitude=lat_val,
            longitude=lng_val,
            manufacturer=manufacturer or None,
            installed_date=installed_date or None,
            status=status_value,
            notes=notes or None,
        )
    except DuplicatePanelCodeError as exc:
        return RedirectResponse(f"/switchboards?error={quote(str(exc))}", status_code=303)
    except ValueError:
        return RedirectResponse(
            f"/switchboards?error={quote('위도/경도 또는 입력 형식을 확인해 주세요.')}",
            status_code=303,
        )
    except pymysql.MySQLError:
        logger.exception("Failed to create switchboard from form.")
        return RedirectResponse(
            f"/switchboards?error={quote('수배전반 등록 중 오류가 발생했습니다.')}",
            status_code=303,
        )

    return RedirectResponse("/switchboards", status_code=303)


@router.post("/switchboards/{switchboard_id}/update")
def update_switchboard_from_form(
    request: Request,
    switchboard_id: int,
    panel_name: str = Form(..., min_length=1, max_length=150),
    panel_type: str = Form("고압배전반"),
    rated_voltage: str = Form(""),
    rated_current: str = Form(""),
    location_name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    manufacturer: str = Form(""),
    installed_date: str = Form(""),
    status_value: str = Form("NORMAL", alias="status"),
    notes: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/switchboards", status_code=303)

    try:
        lat_val = _parse_optional_float(latitude)
        lng_val = _parse_optional_float(longitude)
        update_switchboard(
            user_no,
            switchboard_id,
            panel_name=panel_name,
            panel_type=panel_type,
            rated_voltage=rated_voltage,
            rated_current=rated_current,
            location_name=location_name,
            latitude=lat_val,
            longitude=lng_val,
            manufacturer=manufacturer,
            installed_date=installed_date,
            status=status_value,
            notes=notes,
        )
    except ValueError:
        return RedirectResponse(
            f"/switchboards?edit_id={switchboard_id}&error={quote('입력 값을 확인해 주세요.')}",
            status_code=303,
        )
    except pymysql.MySQLError:
        logger.exception("Failed to update switchboard from form.")

    return RedirectResponse("/switchboards", status_code=303)


@router.post("/switchboards/{switchboard_id}/delete")
def delete_switchboard_from_form(
    request: Request,
    switchboard_id: int,
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/switchboards", status_code=303)

    try:
        delete_switchboard(user_no, switchboard_id)
    except pymysql.MySQLError:
        logger.exception("Failed to delete switchboard from form.")

    return RedirectResponse("/switchboards", status_code=303)
