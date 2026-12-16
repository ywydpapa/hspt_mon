import hmac
import logging
import secrets
from typing import Optional

import pymysql
from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.auth import InvalidPasswordHashError, authenticate_user
from app.projects import (
    VALID_MON_PROJECT_STATUSES,
    get_managed_project,
    get_user_summary,
    list_managed_projects,
)
from app.settings import BASE_DIR, GOOGLE_MAPS_API_KEY

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
logger = logging.getLogger(__name__)


def _csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def _render_login(
    request: Request,
    message: Optional[str] = None,
    status_code: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "csrf_token": _csrf_token(request),
            "message": message,
        },
        status_code=status_code,
    )


@router.get("/login", name="login")
def login_page(request: Request) -> Response:
    if request.session.get("user_no") is not None:
        return RedirectResponse("/login/success", status_code=303)
    return _render_login(request)


@router.post("/login")
def login(
    request: Request,
    username_or_email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=250),
    csrf_token: str = Form(...),
) -> Response:
    expected_token = request.session.get("csrf_token")
    if not isinstance(expected_token, str) or not hmac.compare_digest(
        csrf_token, expected_token
    ):
        return _render_login(
            request,
            message="요청이 만료되었습니다. 다시 시도해 주세요.",
            status_code=400,
        )

    try:
        user_no = authenticate_user(username_or_email, password)
    except InvalidPasswordHashError:
        logger.exception("Stored users.hashed_password is not a valid bcrypt hash.")
        return _render_login(
            request,
            message="계정의 비밀번호 형식을 확인할 수 없습니다. 관리자에게 문의해 주세요.",
            status_code=503,
        )
    except pymysql.MySQLError:
        logger.exception("MariaDB authentication query failed.")
        return _render_login(
            request,
            message="로그인 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.",
            status_code=503,
        )

    if user_no is None:
        return _render_login(
            request,
            message="아이디 또는 비밀번호를 확인해 주세요.",
            status_code=401,
        )

    request.session.clear()
    request.session["user_no"] = user_no
    return RedirectResponse("/login/success", status_code=303)


@router.get("/login/success", name="login_success")
def login_success(
    request: Request,
    edit_id: Optional[int] = Query(default=None),
    error: Optional[str] = Query(default=None),
) -> Response:
    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    error_message: Optional[str] = error
    user = None
    projects = []
    editing_project = None
    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        projects = list_managed_projects(user_no)
        if edit_id is not None:
            editing_project = get_managed_project(user_no, edit_id)
    except pymysql.MySQLError:
        logger.exception("Failed to load managed projects for login success page.")
        error_message = "관리 목록을 불러오는 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."

    return templates.TemplateResponse(
        request=request,
        name="login_success.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "projects": projects,
            "editing_project": editing_project,
            "project_statuses": VALID_MON_PROJECT_STATUSES,
            "google_maps_api_key": GOOGLE_MAPS_API_KEY,
            "error_message": error_message,
            "active_menu": "dashboard",
        },
    )


@router.post("/logout")
def logout(request: Request, csrf_token: str = Form(...)) -> Response:
    expected_token = request.session.get("csrf_token")
    if not isinstance(expected_token, str) or not hmac.compare_digest(
        csrf_token, expected_token
    ):
        return RedirectResponse("/login", status_code=303)

    request.session.clear()
    return RedirectResponse("/login", status_code=303)
