import re
from unittest.mock import MagicMock

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app import auth, projects as project_service
from app.api.routes import auth as auth_routes
from app.api.routes import projects as project_routes
from app.api.routes import views as view_routes
from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _csrf_token(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match is not None
    return match.group(1)


def test_root_redirects_to_login(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_page_has_form_and_csrf_token(client):
    response = client.get("/login")

    assert response.status_code == 200
    assert 'name="username_or_email"' in response.text
    assert 'name="password"' in response.text
    assert _csrf_token(response)


def test_login_rejects_invalid_credentials(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "authenticate_user", lambda *_: None)
    token = _csrf_token(client.get("/login"))

    response = client.post(
        "/login",
        data={
            "username_or_email": "unknown",
            "password": "wrong",
            "csrf_token": token,
        },
    )

    assert response.status_code == 401
    assert "아이디 또는 비밀번호를 확인해 주세요." in response.text


def test_login_reports_invalid_stored_hash(client, monkeypatch):
    def reject_invalid_hash(*_):
        raise auth.InvalidPasswordHashError

    monkeypatch.setattr(auth_routes, "authenticate_user", reject_invalid_hash)
    token = _csrf_token(client.get("/login"))

    response = client.post(
        "/login",
        data={
            "username_or_email": "test-user",
            "password": "password",
            "csrf_token": token,
        },
    )

    assert response.status_code == 503
    assert "비밀번호 형식을 확인할 수 없습니다" in response.text


def test_success_page_requires_login(client):
    response = client.get("/login/success", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def _sample_user(user_id: int = 1, is_superuser: bool = False) -> dict:
    return {
        "id": user_id,
        "username": "djkim",
        "email": "djkim@example.com",
        "full_name": "김동진",
        "department": "소프트코어",
        "is_active": True,
        "is_superuser": is_superuser,
    }


def _sample_projects() -> list[dict]:
    return [
        {
            "id": 2,
            "code": "HSPT_AI1",
            "name": "효성파워텍 스마트수배전반",
            "description": "수배전반 상태 모니터링",
            "status": "PLANNING",
            "role": "MANAGER",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "created_at": "2026-01-01T00:00:00",
            "updated_at": "2026-01-02T00:00:00",
            "latitude": 37.3943,
            "longitude": 126.9568,
            "location_name": "경기 안양 (샘플 위치)",
        }
    ]


def test_successful_login_opens_success_page(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "authenticate_user", lambda *_: 1)
    monkeypatch.setattr(auth_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(auth_routes, "list_managed_projects", lambda _: _sample_projects())
    token = _csrf_token(client.get("/login"))

    login_response = client.post(
        "/login",
        data={
            "username_or_email": "test-user",
            "password": "correct",
            "csrf_token": token,
        },
        follow_redirects=False,
    )

    assert login_response.status_code == 303
    assert login_response.headers["location"] == "/login/success"

    response = client.get("/login/success")
    assert response.status_code == 200
    assert "로그인 성공" in response.text
    assert "로그인에 성공했습니다." in response.text
    assert "효성파워텍 스마트수배전반" in response.text
    assert "HSPT_AI1" in response.text
    assert "MANAGER" in response.text


def test_logout_clears_login_session(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "authenticate_user", lambda *_: 1)
    monkeypatch.setattr(auth_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(auth_routes, "list_managed_projects", lambda _: [])
    token = _csrf_token(client.get("/login"))
    client.post(
        "/login",
        data={
            "username_or_email": "test-user",
            "password": "correct",
            "csrf_token": token,
        },
    )
    token = _csrf_token(client.get("/login/success"))

    response = client.post("/logout", data={"csrf_token": token}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert client.get("/login/success", follow_redirects=False).status_code == 303


def test_verify_password_accepts_bcrypt_hash():
    password = b"correct-password"
    stored_hash = bcrypt.hashpw(password, bcrypt.gensalt()).decode("ascii")

    assert auth.verify_password(password.decode("ascii"), stored_hash)
    assert not auth.verify_password("wrong-password", stored_hash)


def test_verify_password_rejects_non_bcrypt_data():
    with pytest.raises(auth.InvalidPasswordHashError):
        auth.verify_password("password", "not-a-bcrypt-hash")


def test_authenticate_user_uses_users_bcrypt_and_active_flag(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    stored_hash = bcrypt.hashpw(b"correct", bcrypt.gensalt()).decode("ascii")
    cursor.fetchone.return_value = {
        "id": 17,
        "hashed_password": stored_hash,
        "is_active": 1,
    }
    monkeypatch.setattr(auth, "get_db_connection", lambda: connection)

    assert auth.authenticate_user("person@example.com", "correct") == 17
    query, parameters = cursor.execute.call_args.args
    assert "FROM users" in query
    assert "username = %s OR email = %s" in query
    assert parameters == ("person@example.com", "person@example.com")
    connection.close.assert_called_once()

    cursor.fetchone.return_value = {
        "id": 17,
        "hashed_password": stored_hash,
        "is_active": 0,
    }
    assert auth.authenticate_user("person@example.com", "correct") is None


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _login_session(client, monkeypatch, user_id: int = 6):
    monkeypatch.setattr(auth_routes, "authenticate_user", lambda *_: user_id)
    token = _csrf_token(client.get("/login"))
    client.post(
        "/login",
        data={
            "username_or_email": "djkim",
            "password": "correct",
            "csrf_token": token,
        },
        follow_redirects=False,
    )


def test_api_endpoints_require_authentication(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects/2").status_code == 401


def test_api_me_and_projects_return_managed_items(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=6)
    monkeypatch.setattr(project_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(project_routes, "list_managed_projects", lambda _: _sample_projects())
    monkeypatch.setattr(
        project_routes,
        "get_managed_project",
        lambda uid, pid: _sample_projects()[0] if pid == 2 else None,
    )

    me_response = client.get("/api/me")
    assert me_response.status_code == 200
    assert me_response.json()["username"] == "djkim"

    list_response = client.get("/api/projects")
    assert list_response.status_code == 200
    assert list_response.json()["total"] == 1
    assert list_response.json()["items"][0]["code"] == "HSPT_AI1"

    detail_response = client.get("/api/projects/2")
    assert detail_response.status_code == 200
    assert detail_response.json()["name"] == "효성파워텍 스마트수배전반"

    missing_response = client.get("/api/projects/999")
    assert missing_response.status_code == 404


def test_list_managed_projects_queries_membership_for_regular_user(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"is_superuser": 0}
    cursor.fetchall.return_value = [
        {
            "id": 2,
            "code": "HSPT_AI1",
            "name": "효성파워텍 스마트수배전반",
            "description": None,
            "status": "PLANNING",
            "role": "MANAGER",
            "start_date": None,
            "end_date": None,
            "created_at": None,
            "updated_at": None,
        }
    ]
    monkeypatch.setattr(project_service, "get_db_connection", lambda: connection)

    result = project_service.list_managed_projects(6)
    assert len(result) == 1
    assert result[0]["code"] == "HSPT_AI1"
    assert result[0]["role"] == "MANAGER"
    assert isinstance(result[0]["latitude"], float)
    assert isinstance(result[0]["longitude"], float)
    assert result[0]["location_name"]
    connection.close.assert_called_once()


def test_menu_layout_switcher_and_sample_views(client, monkeypatch):
    assert client.get("/views/telemetry", follow_redirects=False).status_code == 303

    _login_session(client, monkeypatch, user_id=6)
    monkeypatch.setattr(auth_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(auth_routes, "list_managed_projects", lambda _: _sample_projects())
    monkeypatch.setattr(view_routes, "get_user_summary", lambda uid: _sample_user(uid))

    dashboard = client.get("/login/success")
    assert dashboard.status_code == 200
    assert 'data-set-menu="left"' in dashboard.text
    assert 'data-set-menu="top"' in dashboard.text
    assert "/views/telemetry" in dashboard.text
    assert "/views/alarms" in dashboard.text

    telemetry = client.get("/views/telemetry")
    assert telemetry.status_code == 200
    assert "계측 데이터" in telemetry.text
    assert 'class="nav-item is-active" href="/views/telemetry"' in telemetry.text

    assert client.get("/views/unknown").status_code == 404


def test_dashboard_has_list_and_map_view_toggle(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=6)
    monkeypatch.setattr(auth_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(auth_routes, "list_managed_projects", lambda _: _sample_projects())

    response = client.get("/login/success")
    assert response.status_code == 200
    assert 'data-view-mode="list"' in response.text
    assert 'data-view-mode="map"' in response.text
    assert "목록으로 보기" in response.text
    assert "지도로 보기" in response.text
    assert 'id="projects-list-view"' in response.text
    assert 'id="projects-map-view"' in response.text
    assert 'id="mobile-menu-toggle"' in response.text
    assert 'name="viewport"' in response.text
    assert "경기 안양 (샘플 위치)" in response.text
