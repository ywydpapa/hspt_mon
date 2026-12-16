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
from app.projects import get_user_summary
from app.settings import BASE_DIR
from app.users import (
    VALID_PROJECT_ROLES,
    DuplicateUserError,
    PermissionDeniedError,
    assign_user_project,
    can_manage_users,
    create_user_account,
    list_assignable_projects,
    list_users_with_projects,
    remove_user_project,
    set_user_active_status,
)

router = APIRouter(tags=["users"])
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = logging.getLogger(__name__)


class ProjectAssignmentPayload(BaseModel):
    project_id: int
    role: str = Field(default="MEMBER", max_length=20)


class UserCreatePayload(BaseModel):
    username: str = Field(..., min_length=1, max_length=50)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=4, max_length=250)
    full_name: str = Field(..., min_length=1, max_length=100)
    department: Optional[str] = Field(default=None, max_length=100)
    is_active: bool = True
    is_superuser: bool = False
    assignments: List[ProjectAssignmentPayload] = Field(default_factory=list)


class UserActivePayload(BaseModel):
    is_active: bool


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


@router.get("/api/users")
def api_list_users(request: Request) -> Dict[str, Any]:
    actor_id = _require_api_user_id(request)
    try:
        items = list_users_with_projects(actor_id)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to list users.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return {"items": items, "total": len(items)}


@router.post("/api/users", status_code=status.HTTP_201_CREATED)
def api_create_user(request: Request, payload: UserCreatePayload) -> Dict[str, Any]:
    actor_id = _require_api_user_id(request)
    try:
        created = create_user_account(
            actor_id,
            username=payload.username,
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
            department=payload.department,
            is_active=payload.is_active,
            is_superuser=payload.is_superuser,
            assignments=[a.model_dump() for a in payload.assignments],
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DuplicateUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to create user.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    return created


@router.post("/api/users/{user_id}/projects")
def api_assign_project(
    request: Request,
    user_id: int,
    payload: ProjectAssignmentPayload,
) -> Dict[str, Any]:
    actor_id = _require_api_user_id(request)
    try:
        ok = assign_user_project(
            actor_id,
            user_id=user_id,
            project_id=payload.project_id,
            role=payload.role,
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to assign project to user.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return {"assigned": True, "user_id": user_id, "project_id": payload.project_id, "role": payload.role}


@router.delete("/api/users/{user_id}/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_remove_project(request: Request, user_id: int, project_id: int) -> Response:
    actor_id = _require_api_user_id(request)
    try:
        deleted = remove_user_project(actor_id, user_id=user_id, project_id=project_id)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to remove project assignment.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/api/users/{user_id}/active")
def api_set_user_active(
    request: Request,
    user_id: int,
    payload: UserActivePayload,
) -> Dict[str, Any]:
    actor_id = _require_api_user_id(request)
    try:
        ok = set_user_active_status(actor_id, user_id=user_id, is_active=payload.is_active)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except pymysql.MySQLError as exc:
        logger.exception("Failed to update user active status.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is temporarily unavailable.",
        ) from exc

    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return {"user_id": user_id, "is_active": payload.is_active}


@router.get("/users", name="users_page")
def users_page(
    request: Request,
    error: Optional[str] = Query(default=None),
    notice: Optional[str] = Query(default=None),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    error_message = error
    user = None
    allowed = False
    users_list: List[Dict[str, Any]] = []
    assignable_projects: List[Dict[str, Any]] = []

    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)

        allowed = can_manage_users(user_no)
        if allowed:
            users_list = list_users_with_projects(user_no)
            assignable_projects = list_assignable_projects(user_no)
        else:
            error_message = "사용자 등록 및 프로젝트 할당은 관리자(OWNER / MANAGER)만 사용할 수 있습니다."
    except pymysql.MySQLError:
        logger.exception("Failed to load users management page.")
        error_message = "사용자 목록을 불러오는 중 오류가 발생했습니다."

    summary = {
        "total": len(users_list),
        "active": sum(1 for u in users_list if u["is_active"]),
        "assignable_projects": len(assignable_projects),
    }

    return templates.TemplateResponse(
        request=request,
        name="users.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "active_menu": "users",
            "allowed": allowed,
            "users_list": users_list,
            "assignable_projects": assignable_projects,
            "project_roles": VALID_PROJECT_ROLES,
            "summary": summary,
            "error_message": error_message,
            "notice_message": notice,
        },
    )


@router.post("/users")
def create_user_from_form(
    request: Request,
    username: str = Form(..., min_length=1, max_length=50),
    email: str = Form(..., min_length=3, max_length=255),
    password: str = Form(..., min_length=4, max_length=250),
    full_name: str = Form(..., min_length=1, max_length=100),
    department: str = Form(""),
    project_id: str = Form(""),
    role: str = Form("MEMBER"),
    is_superuser: str = Form(""),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/users", status_code=303)

    assignments = []
    if project_id.strip():
        try:
            assignments.append({"project_id": int(project_id), "role": role})
        except ValueError:
            return RedirectResponse(
                f"/users?error={quote('올바른 프로젝트를 선택해 주세요.')}",
                status_code=303,
            )

    try:
        create_user_account(
            user_no,
            username=username,
            email=email,
            password=password,
            full_name=full_name,
            department=department or None,
            is_active=True,
            is_superuser=is_superuser == "1",
            assignments=assignments,
        )
    except (PermissionDeniedError, DuplicateUserError, ValueError) as exc:
        return RedirectResponse(f"/users?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to create user from form.")
        return RedirectResponse(
            f"/users?error={quote('사용자 등록 중 오류가 발생했습니다.')}",
            status_code=303,
        )

    return RedirectResponse(f"/users?notice={quote('새 사용자가 등록되었습니다.')}", status_code=303)


@router.post("/users/{target_user_id}/projects")
def assign_project_from_form(
    request: Request,
    target_user_id: int,
    project_id: int = Form(...),
    role: str = Form("MEMBER"),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/users", status_code=303)

    try:
        assign_user_project(
            user_no,
            user_id=target_user_id,
            project_id=project_id,
            role=role,
        )
    except (PermissionDeniedError, ValueError) as exc:
        return RedirectResponse(f"/users?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to assign project from form.")
        return RedirectResponse(
            f"/users?error={quote('프로젝트 할당 중 오류가 발생했습니다.')}",
            status_code=303,
        )

    return RedirectResponse(f"/users?notice={quote('프로젝트가 할당되었습니다.')}", status_code=303)


@router.post("/users/{target_user_id}/projects/{project_id}/delete")
def remove_project_from_form(
    request: Request,
    target_user_id: int,
    project_id: int,
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/users", status_code=303)

    try:
        remove_user_project(user_no, user_id=target_user_id, project_id=project_id)
    except PermissionDeniedError as exc:
        return RedirectResponse(f"/users?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to remove project assignment from form.")

    return RedirectResponse("/users", status_code=303)


@router.post("/users/{target_user_id}/active")
def toggle_user_active_from_form(
    request: Request,
    target_user_id: int,
    is_active: str = Form(...),
    csrf_token: str = Form(...),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)
    if not _valid_csrf(request, csrf_token):
        return RedirectResponse("/users", status_code=303)

    try:
        set_user_active_status(
            user_no,
            user_id=target_user_id,
            is_active=is_active == "1",
        )
    except (PermissionDeniedError, ValueError) as exc:
        return RedirectResponse(f"/users?error={quote(str(exc))}", status_code=303)
    except pymysql.MySQLError:
        logger.exception("Failed to toggle user active status.")

    return RedirectResponse("/users", status_code=303)
