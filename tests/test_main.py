import re
from unittest.mock import MagicMock

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app import auth, collector, projects as project_service, users as user_service
from app.api.routes import auth as auth_routes
from app.api.routes import geocode as geocode_routes
from app.api.routes import maintenance as maintenance_routes
from app.api.routes import projects as project_routes
from app.api.routes import switchboards as switchboard_routes
from app.api.routes import telemetry as telemetry_routes
from app.api.routes import users as user_routes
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
    monkeypatch.setattr(
        project_routes,
        "create_mon_project",
        lambda *_, **__: {**_sample_projects()[0], "code": "MON-HSPT-001"},
    )
    monkeypatch.setattr(
        project_routes,
        "update_mon_project",
        lambda *_, **kwargs: {**_sample_projects()[0], "name": kwargs.get("name", "수정된 프로젝트")},
    )
    monkeypatch.setattr(project_routes, "delete_mon_project", lambda *_: True)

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

    create_response = client.post(
        "/api/projects",
        json={"code": "MON-HSPT-001", "name": "효성파워텍 제1공장 수배전반 모니터링"},
    )
    assert create_response.status_code == 201
    assert create_response.json()["code"] == "MON-HSPT-001"

    patch_response = client.patch("/api/projects/2", json={"name": "수정된 프로젝트"})
    assert patch_response.status_code == 200
    assert patch_response.json()["name"] == "수정된 프로젝트"

    delete_response = client.delete("/api/projects/2")
    assert delete_response.status_code == 204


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
    monkeypatch.setattr(project_service, "ensure_mon_project_tables", lambda: None)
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
    assert "/telemetry" in dashboard.text
    assert "/views/alarms" in dashboard.text

    sensors = client.get("/views/sensors")
    assert sensors.status_code == 200
    assert "온도 · 부분방전" in sensors.text
    assert 'class="nav-item is-active" href="/views/sensors"' in sensors.text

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


def _sample_maintenance_record() -> dict:
    return {
        "id": 10,
        "project_id": 2,
        "project_code": "HSPT_AI1",
        "project_name": "효성파워텍 스마트수배전반",
        "title": "고압반 A-1 절연저항 정기점검",
        "maintenance_type": "정기점검",
        "status": "SCHEDULED",
        "scheduled_date": "2026-12-15",
        "completed_date": None,
        "inspector_name": "김동진",
        "notes": "연말 정기 점검",
        "created_by_id": 6,
        "created_at": "2026-12-08T14:20:00",
        "updated_at": "2026-12-08T14:20:00",
    }


def test_maintenance_endpoints_require_authentication(client):
    assert client.get("/api/maintenance").status_code == 401
    assert client.post("/api/maintenance", json={"project_id": 2, "title": "점검"}).status_code == 401
    assert client.get("/maintenance", follow_redirects=False).status_code == 303


def test_maintenance_api_crud_and_page(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=6)
    record = _sample_maintenance_record()

    monkeypatch.setattr(maintenance_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(maintenance_routes, "list_managed_projects", lambda _: _sample_projects())
    monkeypatch.setattr(maintenance_routes, "list_maintenance_records", lambda *_, **__: [record])
    monkeypatch.setattr(maintenance_routes, "create_maintenance_record", lambda *_, **__: record)
    monkeypatch.setattr(
        maintenance_routes,
        "update_maintenance_record",
        lambda *_, **kwargs: {**record, "status": kwargs.get("status", "COMPLETED")},
    )
    monkeypatch.setattr(maintenance_routes, "delete_maintenance_record", lambda *_: True)

    page = client.get("/maintenance")
    assert page.status_code == 200
    assert "유지보수 관리" in page.text
    assert "고압반 A-1 절연저항 정기점검" in page.text

    list_res = client.get("/api/maintenance")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    create_res = client.post(
        "/api/maintenance",
        json={"project_id": 2, "title": "고압반 A-1 절연저항 정기점검"},
    )
    assert create_res.status_code == 201
    assert create_res.json()["id"] == 10

    patch_res = client.patch("/api/maintenance/10", json={"status": "COMPLETED"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "COMPLETED"

    del_res = client.delete("/api/maintenance/10")
    assert del_res.status_code == 204


def _sample_switchboard() -> dict:
    return {
        "id": 100,
        "project_id": 2,
        "project_code": "HSPT_AI1",
        "project_name": "효성파워텍 스마트수배전반",
        "panel_code": "SWB-A1-001",
        "panel_name": "본관 1층 고압배전반 A-1",
        "panel_type": "고압배전반",
        "rated_voltage": "22.9 kV",
        "rated_current": "630 A",
        "location_name": "경기 안양 제1공장 전기실",
        "latitude": 37.3943,
        "longitude": 126.9568,
        "manufacturer": "효성파워텍",
        "installed_date": "2026-10-15",
        "status": "NORMAL",
        "notes": "메인 수배전반",
        "created_by_id": 6,
        "created_at": "2026-12-08T14:55:00",
        "updated_at": "2026-12-08T14:55:00",
    }


def test_switchboards_endpoints_require_authentication(client):
    assert client.get("/api/switchboards").status_code == 401
    assert (
        client.post(
            "/api/switchboards",
            json={"project_id": 2, "panel_code": "SWB-1", "panel_name": "테스트반"},
        ).status_code
        == 401
    )
    assert client.get("/switchboards", follow_redirects=False).status_code == 303


def test_switchboards_api_crud_and_page(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=6)
    item = _sample_switchboard()

    monkeypatch.setattr(switchboard_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(switchboard_routes, "list_managed_projects", lambda _: _sample_projects())
    monkeypatch.setattr(switchboard_routes, "list_switchboards", lambda *_, **__: [item])
    monkeypatch.setattr(switchboard_routes, "get_switchboard", lambda *_: item)
    monkeypatch.setattr(switchboard_routes, "create_switchboard", lambda *_, **__: item)
    monkeypatch.setattr(
        switchboard_routes,
        "update_switchboard",
        lambda *_, **kwargs: {**item, "status": kwargs.get("status", "MAINTENANCE")},
    )
    monkeypatch.setattr(switchboard_routes, "delete_switchboard", lambda *_: True)

    page = client.get("/switchboards")
    assert page.status_code == 200
    assert "스마트 수배전반 등록 · 관리" in page.text
    assert "SWB-A1-001" in page.text
    assert "본관 1층 고압배전반 A-1" in page.text

    edit_page = client.get("/switchboards?edit_id=100")
    assert edit_page.status_code == 200
    assert "수배전반 정보 수정 (SWB-A1-001)" in edit_page.text

    list_res = client.get("/api/switchboards")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    detail_res = client.get("/api/switchboards/100")
    assert detail_res.status_code == 200
    assert detail_res.json()["panel_code"] == "SWB-A1-001"

    create_res = client.post(
        "/api/switchboards",
        json={
            "project_id": 2,
            "panel_code": "SWB-A1-001",
            "panel_name": "본관 1층 고압배전반 A-1",
        },
    )
    assert create_res.status_code == 201
    assert create_res.json()["id"] == 100

    patch_res = client.patch("/api/switchboards/100", json={"status": "MAINTENANCE"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "MAINTENANCE"

    del_res = client.delete("/api/switchboards/100")
    assert del_res.status_code == 204


def _sample_telemetry_item() -> dict:
    return {
        "switchboard_id": 100,
        "project_id": 2,
        "project_code": "HSPT_AI1",
        "project_name": "효성파워텍 스마트수배전반",
        "panel_code": "SWB-A1-001",
        "panel_name": "본관 1층 고압배전반 A-1",
        "voltage": 22900.0,
        "current_amp": 148.5,
        "power_kw": 5420.0,
        "energy_kwh": 12450.75,
        "vibration_value": 0.42,
        "vibration_changed": True,
        "temperature_c": 42.3,
        "status": "WARNING",
        "sample_count": 5,
        "measured_at": "2026-12-09T00:00:00",
        "updated_at": "2026-12-09T00:00:01",
    }


def test_main_app_does_not_expose_raw_ingest_and_requires_auth_for_telemetry(client):
    assert client.post("/ingest", json={}).status_code == 404
    assert client.get("/api/telemetry").status_code == 401
    assert client.get("/api/telemetry/100/history").status_code == 401
    assert client.get("/telemetry", follow_redirects=False).status_code == 303


def test_main_app_telemetry_api_and_page(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=6)
    item = _sample_telemetry_item()
    history_row = {
        "id": 1,
        "switchboard_id": 100,
        "panel_code": "SWB-A1-001",
        "avg_voltage": 22900.0,
        "min_voltage": 22850.0,
        "max_voltage": 22950.0,
        "energy_kwh": 12450.75,
        "max_vibration": 0.42,
        "vibration_changed": True,
        "avg_temperature_c": 42.3,
        "status": "WARNING",
        "sample_count": 5,
        "window_start": "2026-12-09T00:00:00",
        "window_end": "2026-12-09T00:00:10",
    }

    monkeypatch.setattr(telemetry_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(telemetry_routes, "list_managed_projects", lambda _: _sample_projects())
    monkeypatch.setattr(telemetry_routes, "list_latest_telemetry", lambda *_, **__: [item])
    monkeypatch.setattr(telemetry_routes, "list_telemetry_history", lambda *_, **__: [history_row])

    page = client.get("/telemetry")
    assert page.status_code == 200
    assert "계측 데이터 모니터링" in page.text
    assert "진동 변화 감지" in page.text
    assert "12450.75 kWh" in page.text

    api_res = client.get("/api/telemetry")
    assert api_res.status_code == 200
    assert api_res.json()["total"] == 1
    assert api_res.json()["items"][0]["vibration_changed"] is True

    hist_res = client.get("/api/telemetry/100/history")
    assert hist_res.status_code == 200
    assert hist_res.json()["total"] == 1


def test_dedicated_collector_process_ingests_and_detects_vibration_change(monkeypatch):
    monkeypatch.setattr(collector, "ensure_telemetry_tables", lambda: None)
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"id": 100}
    monkeypatch.setattr(collector, "get_db_connection", lambda: connection)

    proc = collector.TelemetryProcessor()
    monkeypatch.setattr(collector, "processor", proc)

    with TestClient(collector.collector_app) as collector_client:
        health = collector_client.get("/health")
        assert health.status_code == 200
        assert health.json()["service"] == "telemetry-collector"

        first = collector_client.post(
            "/ingest",
            json={
                "panel_code": "SWB-A1-001",
                "voltage": 22900.0,
                "energy_kwh": 12000.0,
                "vibration_value": 0.10,
                "temperature_c": 40.0,
            },
        )
        assert first.status_code == 202
        assert first.json()["processed"]["vibration_changed"] is False
        assert first.json()["processed"]["status"] == "NORMAL"

        second = collector_client.post(
            "/ingest",
            json={
                "panel_code": "SWB-A1-001",
                "voltage": 22890.0,
                "energy_kwh": 12005.5,
                "vibration_value": 0.45,
                "temperature_c": 41.0,
            },
        )
        assert second.status_code == 202
        assert second.json()["processed"]["vibration_changed"] is True
        assert second.json()["processed"]["status"] == "WARNING"

        flush_res = collector_client.post("/flush")
        assert flush_res.status_code == 200
        assert flush_res.json()["flushed_windows"] == 1


def _sample_managed_user_record() -> dict:
    return {
        "id": 21,
        "username": "operator01",
        "email": "operator01@example.com",
        "full_name": "홍길동",
        "department": "효성파워텍 운영팀",
        "is_active": True,
        "is_superuser": False,
        "created_at": "2026-12-09T00:08:00",
        "projects": [
            {
                "project_id": 2,
                "project_code": "HSPT_AI1",
                "project_name": "효성파워텍 스마트수배전반",
                "role": "MEMBER",
            }
        ],
    }


def test_user_password_hash_is_compatible_with_auth_verify():
    hashed = user_service.hash_password("secret-pw-123")
    assert auth.verify_password("secret-pw-123", hashed)
    assert not auth.verify_password("wrong-pw", hashed)


def test_users_endpoints_require_authentication(client):
    assert client.get("/api/users").status_code == 401
    assert (
        client.post(
            "/api/users",
            json={
                "username": "op1",
                "email": "op1@example.com",
                "password": "password123",
                "full_name": "운영자",
            },
        ).status_code
        == 401
    )
    assert client.get("/users", follow_redirects=False).status_code == 303


def test_users_api_and_page_register_and_assign_projects(client, monkeypatch):
    _login_session(client, monkeypatch, user_id=1)
    record = _sample_managed_user_record()

    monkeypatch.setattr(user_routes, "get_user_summary", lambda uid: _sample_user(uid, is_superuser=True))
    monkeypatch.setattr(user_routes, "can_manage_users", lambda _: True)
    monkeypatch.setattr(user_routes, "list_users_with_projects", lambda _: [record])
    monkeypatch.setattr(user_routes, "list_assignable_projects", lambda _: _sample_projects())
    monkeypatch.setattr(user_routes, "create_user_account", lambda *_, **__: record)
    monkeypatch.setattr(user_routes, "assign_user_project", lambda *_, **__: True)
    monkeypatch.setattr(user_routes, "remove_user_project", lambda *_, **__: True)
    monkeypatch.setattr(user_routes, "set_user_active_status", lambda *_, **__: True)

    page = client.get("/users")
    assert page.status_code == 200
    assert "사용자 · 프로젝트 할당 관리" in page.text
    assert "operator01" in page.text
    assert "효성파워텍 스마트수배전반" in page.text

    list_res = client.get("/api/users")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    create_res = client.post(
        "/api/users",
        json={
            "username": "operator01",
            "email": "operator01@example.com",
            "password": "password123",
            "full_name": "홍길동",
            "assignments": [{"project_id": 2, "role": "MEMBER"}],
        },
    )
    assert create_res.status_code == 201
    assert create_res.json()["username"] == "operator01"

    assign_res = client.post(
        "/api/users/21/projects",
        json={"project_id": 2, "role": "MANAGER"},
    )
    assert assign_res.status_code == 200
    assert assign_res.json()["role"] == "MANAGER"

    del_assign_res = client.delete("/api/users/21/projects/2")
    assert del_assign_res.status_code == 204

    active_res = client.patch("/api/users/21/active", json={"is_active": False})
    assert active_res.status_code == 200
    assert active_res.json()["is_active"] is False


def test_geocode_endpoint_and_address_search_forms(client, monkeypatch):
    assert client.get("/api/geocode?q=서울").status_code == 401

    _login_session(client, monkeypatch, user_id=6)
    monkeypatch.setattr(
        geocode_routes,
        "search_address_candidates",
        lambda q: {
            "provider": "google",
            "items": [
                {
                    "display_name": "대한민국 경기도 안양시 동안구",
                    "latitude": 37.3943,
                    "longitude": 126.9568,
                }
            ],
        },
    )

    res = client.get("/api/geocode?q=안양시")
    assert res.status_code == 200
    assert res.json()["items"][0]["latitude"] == 37.3943

    monkeypatch.setattr(auth_routes, "get_user_summary", lambda uid: _sample_user(uid))
    monkeypatch.setattr(auth_routes, "list_managed_projects", lambda _: _sample_projects())
    dash = client.get("/login/success")
    assert dash.status_code == 200
    assert "주소 검색" in dash.text
    assert 'id="project-address-search-btn"' in dash.text
    assert "위도 (선택)" not in dash.text
