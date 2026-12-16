import logging
from typing import Any, Dict, List, Optional

import pymysql
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.api.routes.auth import _csrf_token
from app.projects import get_user_summary, list_managed_projects
from app.settings import BASE_DIR
from app.telemetry import list_latest_telemetry, list_telemetry_history

router = APIRouter(tags=["telemetry"])
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = logging.getLogger(__name__)


def _require_api_user_id(request: Request) -> int:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user_no


@router.get("/api/telemetry")
def api_list_telemetry(
    request: Request,
    project_id: Optional[int] = Query(default=None),
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        items = list_latest_telemetry(user_id, project_id=project_id)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to list telemetry summaries.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.get("/api/telemetry/{switchboard_id}/history")
def api_telemetry_history(
    request: Request,
    switchboard_id: int,
    limit: int = Query(default=30, ge=1, le=200),
) -> Dict[str, Any]:
    user_id = _require_api_user_id(request)
    try:
        items = list_telemetry_history(user_id, switchboard_id, limit=limit)
    except pymysql.MySQLError as exc:
        logger.exception("Failed to fetch telemetry history.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if items is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Switchboard not found.",
        )
    return {"switchboard_id": switchboard_id, "items": items, "total": len(items)}


@router.get("/telemetry", name="telemetry_page")
def telemetry_page(
    request: Request,
    project_id: Optional[int] = Query(default=None),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    error_message: Optional[str] = None
    user = None
    projects: List[Dict[str, Any]] = []
    items: List[Dict[str, Any]] = []

    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        projects = list_managed_projects(user_no)
        items = list_latest_telemetry(user_no, project_id=project_id)
    except pymysql.MySQLError:
        logger.exception("Failed to load telemetry page.")
        error_message = "계측 데이터를 불러오는 중 오류가 발생했습니다."

    summary = {
        "total": len(items),
        "normal": sum(1 for item in items if item["status"] == "NORMAL"),
        "vibration_alerts": sum(1 for item in items if item["vibration_changed"]),
        "total_energy_kwh": round(sum(item["energy_kwh"] for item in items), 3),
    }

    return templates.TemplateResponse(
        request=request,
        name="telemetry.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "active_menu": "telemetry",
            "projects": projects,
            "items": items,
            "summary": summary,
            "selected_project_id": project_id,
            "error_message": error_message,
        },
    )
