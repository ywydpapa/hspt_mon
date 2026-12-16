from typing import Any, Dict

import pymysql
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.api.routes.auth import _csrf_token
from app.projects import get_user_summary
from app.settings import BASE_DIR

router = APIRouter(prefix="/views")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

SECTION_CONFIG: Dict[str, Dict[str, Any]] = {
    "telemetry": {
        "title": "계측 데이터",
        "description": "스마트 수배전반의 3상 전압, 전류, 전력량 및 역률 상태를 모니터링하는 샘플 화면입니다.",
        "cards": [
            {"label": "평균 선간전압", "value": "22.9 kV", "note": "정상 범위 (±2%)"},
            {"label": "부하 전류", "value": "148.2 A", "note": "R/S/T 상 균형 양호"},
            {"label": "현재 유효전력", "value": "5,420 kW", "note": "역률 98.4%"},
        ],
    },
    "sensors": {
        "title": "온도 · 부분방전",
        "description": "부스바 온도, 내부 습도 및 부분방전(PD) 센서 데이터를 확인하는 샘플 화면입니다.",
        "cards": [
            {"label": "모선 최고 온도", "value": "41.5 °C", "note": "경보 기준 70 °C 미만"},
            {"label": "부분방전 (PD)", "value": "12 pC", "note": "안정 상태"},
            {"label": "함체 내부 습도", "value": "44 %", "note": "결로 위험 없음"},
        ],
    },
    "alarms": {
        "title": "이상 감지 · 경보",
        "description": "과전류, 온도 상승, 차단기 트립 등 이상 징후 및 경보 이력을 관리하는 샘플 화면입니다.",
        "cards": [
            {"label": "미확인 경보", "value": "0 건", "note": "전체 정상 가동 중"},
            {"label": "최근 24시간 주의", "value": "1 건", "note": "점검 완료 처리됨"},
            {"label": "연동 REST API", "value": "/api/projects", "note": "수배전반별 경보 연동 대상"},
        ],
    },
    "maintenance": {
        "title": "점검 · 이력",
        "description": "정기 예방 점검 일정과 차단기·계전기 유지보수 이력을 관리하는 샘플 화면입니다.",
        "cards": [
            {"label": "이번 달 예정 점검", "value": "2 건", "note": "고압반 A-1, 저압반 B-2"},
            {"label": "최근 점검 완료율", "value": "100 %", "note": "기한 내 완료"},
            {"label": "담당자 배정", "value": "project_members", "note": "권한 기반 관리"},
        ],
    },
    "settings": {
        "title": "임계치 · 설정",
        "description": "메뉴 배치(왼쪽/상단) 및 경보 임계치, REST API 연동 옵션을 설정하는 샘플 화면입니다.",
        "cards": [
            {"label": "메뉴 배치 모드", "value": "왼쪽 / 상단", "note": "좌측 하단(또는 상단 우측) 버튼으로 전환"},
            {"label": "온도 경보 임계치", "value": "70 °C", "note": "샘플 기본값"},
            {"label": "API 문서", "value": "/docs", "note": "OpenAPI Swagger 제공"},
        ],
    },
}


@router.get("/{section}")
def view_section(request: Request, section: str) -> Response:
    if section == "maintenance":
        return RedirectResponse("/maintenance", status_code=303)
    if section == "telemetry":
        return RedirectResponse("/telemetry", status_code=303)

    user_no = request.session.get("user_no")
    if not isinstance(user_no, int):
        return RedirectResponse("/login", status_code=303)

    config = SECTION_CONFIG.get(section)
    if config is None:
        raise HTTPException(status_code=404, detail="Section not found.")

    user = None
    try:
        user = get_user_summary(user_no)
        if user is None or not user["is_active"]:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
    except pymysql.MySQLError:
        user = None

    return templates.TemplateResponse(
        request=request,
        name="section_sample.html",
        context={
            "csrf_token": _csrf_token(request),
            "user": user,
            "active_menu": section,
            "section": config,
        },
    )
