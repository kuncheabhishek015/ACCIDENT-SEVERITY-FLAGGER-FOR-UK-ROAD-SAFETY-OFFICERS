"""
Comprehensive Flask API, Officer-Only Authentication, Admin Officer Provisioning,
Role-Based Access Control (Admin vs Road Safety Officer), ML Prediction,
SHAP/Bayesian Explainability, Dynamic Analytics, and CSV Export Tests.
"""

import pytest
import backend.app as backend_app
from src.database import DatabaseManager


@pytest.fixture
def api_client(tmp_path):
    """Initializes backend data and swaps db_manager to an isolated temp SQLite DB."""
    backend_app.initialize_app_data(force_retrain=False)
    orig_db = backend_app.db_manager
    backend_app.db_manager = DatabaseManager(db_url=f"sqlite:///{tmp_path / 'api_test.db'}")
    backend_app.app.config["TESTING"] = True
    try:
        with backend_app.app.test_client() as client:
            yield client
    finally:
        backend_app.db_manager = orig_db


def _admin_headers(client):
    resp = client.post("/api/admin/login", json={
        "identifier": "admin@roadsafety.gov.uk",
        "password": "Admin@2026",
    })
    assert resp.status_code == 200, resp.get_json()
    return {"Authorization": f"Bearer {resp.get_json()['token']}"}, resp.get_json()["user"]


def test_ui_pages_and_public_registration_disabled(api_client):
    home = api_client.get("/")
    assert home.status_code == 200
    html = home.get_data(as_text=True)
    assert "Road Safety Officer Sign In" in html
    assert "Officer ID" in html
    assert 'id="model_select"' not in html
    assert "Register Public / Customer" not in html
    assert "PUBLIC / CUSTOMER SIGN UP" not in html
    assert "1-Click Demo Quick-Fill" not in html

    admin_page = api_client.get("/admin")
    assert admin_page.status_code == 200
    admin_html = admin_page.get_data(as_text=True)
    assert "Administrator Sign In" in admin_html
    assert "Register New Road Safety Officer" in admin_html

    # Public/self registration strictly blocked (403)
    reg = api_client.post("/api/auth/register", json={
        "email": "outsider@example.com", "password": "password123", "name": "Outsider"
    })
    assert reg.status_code == 403

    health = api_client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"


def test_unauthenticated_requests_rejected_401(api_client):
    protected_gets = [
        "/api/auth/me",
        "/api/collisions/lookups",
        "/api/collisions/shortlist?k=10",
        "/api/collisions/shortlist/csv?k=10",
        "/api/collisions/eda",
        "/api/collisions/chi-square",
        "/api/collisions/models",
        "/api/collisions/history",
        "/api/collisions/history/csv",
        "/api/admin/me",
        "/api/admin/officers",
    ]
    for path in protected_gets:
        assert api_client.get(path).status_code == 401, f"{path} should return 401 unauthenticated"

    assert api_client.post("/api/collisions/risk", json={
        "road_type": 6, "junction_detail": 13, "weather_conditions": 2, "light_conditions": 6, "speed_limit": 60
    }).status_code == 401
    assert api_client.post("/api/models/retrain").status_code == 401
    assert api_client.post("/api/admin/officers", json={"officer_id": "X"}).status_code == 401


def test_end_to_end_admin_provisions_officer_lifecycle_and_dashboard_workflow(api_client):
    # 1. Non-admin credentials rejected on /api/admin/login (403), invalid rejected (401)
    assert api_client.post("/api/admin/login", json={
        "identifier": "RSO-1001", "password": "safety2026"
    }).status_code == 403
    assert api_client.post("/api/admin/login", json={
        "identifier": "admin@roadsafety.gov.uk", "password": "wrong"
    }).status_code == 401
    assert api_client.post("/api/auth/login", json={
        "officer_id": "ADMIN-001", "password": "Admin@2026"
    }).status_code == 403

    # 2. Admin logs in via /api/admin/login
    adm_hdr, adm_user = _admin_headers(api_client)
    assert adm_user["role"] == "admin"

    # 3. Admin registers a brand new Road Safety Officer
    create_res = api_client.post("/api/admin/officers", headers=adm_hdr, json={
        "officer_id": "RSO-9001",
        "name": "Inspector Hannah Patel",
        "email": "h.patel@dft.gov.uk",
        "contact_number": "+44 20 7946 0888",
        "department": "Southern Motorway Operations",
        "password": "OfficerPass#9",
    })
    assert create_res.status_code == 201, create_res.get_json()
    created_officer = create_res.get_json()["officer"]
    record_id = created_officer["id"]
    assert created_officer["officer_id"] == "RSO-9001"
    assert created_officer["is_active"] is True

    # Duplicate Officer ID blocked (409)
    dup_res = api_client.post("/api/admin/officers", headers=adm_hdr, json={
        "officer_id": "rso-9001",
        "name": "Duplicate Officer",
        "email": "dup@dft.gov.uk",
        "password": "AnotherPass#9",
    })
    assert dup_res.status_code == 409

    # 4. Newly registered Officer immediately logs in using Officer ID & Password
    off_login = api_client.post("/api/auth/login", json={
        "officer_id": "RSO-9001",
        "password": "OfficerPass#9",
    })
    assert off_login.status_code == 200, off_login.get_json()
    off_data = off_login.get_json()
    assert off_data["user"]["officer_id"] == "RSO-9001"
    assert off_data["user"]["role"] == "officer"
    off_hdr = {"Authorization": f"Bearer {off_data['token']}"}

    # 5. Officer CANNOT access any Admin routes (strict 403 RBAC boundary)
    assert api_client.get("/api/admin/me", headers=off_hdr).status_code == 403
    assert api_client.get("/api/admin/officers", headers=off_hdr).status_code == 403
    assert api_client.post("/api/admin/officers", headers=off_hdr, json={}).status_code == 403
    assert api_client.put(f"/api/admin/officers/{record_id}", headers=off_hdr, json={"name": "Hack"}).status_code == 403
    assert api_client.patch(f"/api/admin/officers/{record_id}/status", headers=off_hdr, json={"is_active": False}).status_code == 403
    assert api_client.post(f"/api/admin/officers/{record_id}/reset-password", headers=off_hdr, json={"password": "x"}).status_code == 403

    # 6. Active Officer accesses full Officer Dashboard functionality (lookups, analytics, all 4 ML models + SHAP)
    assert api_client.get("/api/auth/me", headers=off_hdr).status_code == 200
    lookups = api_client.get("/api/collisions/lookups", headers=off_hdr)
    assert lookups.status_code == 200
    assert len(lookups.get_json()["models"]) == 4

    assert api_client.get("/api/collisions/eda", headers=off_hdr).status_code == 200
    assert api_client.get("/api/collisions/chi-square", headers=off_hdr).status_code == 200
    assert api_client.get("/api/collisions/models", headers=off_hdr).status_code == 200
    assert api_client.get("/api/collisions/shortlist?k=10", headers=off_hdr).status_code == 200

    payload_base = {
        "road_type": 6,
        "junction_detail": 13,
        "weather_conditions": 2,
        "light_conditions": 6,
        "speed_limit": 60,
    }
    for model_id in ["logistic_regression", "random_forest", "decision_tree", "xgboost"]:
        res = api_client.post("/api/collisions/risk", headers=off_hdr, json=dict(payload_base, model_id=model_id))
        assert res.status_code == 200, res.get_json()
        rj = res.get_json()
        assert len(rj["risk_explainability_factors"]) == 5
        assert "bayesian_breakdown" in rj["historical_evidence"]
        assert rj["explanation_summary"]

    # Invalid prediction payload rejected with 400 without writing audit logs
    assert api_client.post("/api/collisions/risk", headers=off_hdr, json=dict(payload_base, speed_limit=999)).status_code == 400
    hist = api_client.get("/api/collisions/history", headers=off_hdr)
    assert hist.status_code == 200
    assert hist.get_json()["total_logged_queries"] == 4
    assert hist.get_json()["query_logs"][0]["officer_id"] == "RSO-9001"

    assert "Rank,Road Type" in api_client.get("/api/collisions/shortlist/csv?k=5", headers=off_hdr).get_data(as_text=True)
    assert "RSO-9001" in api_client.get("/api/collisions/history/csv", headers=off_hdr).get_data(as_text=True)

    # 7. Admin edits officer metadata -> verified in directory
    edit_res = api_client.put(f"/api/admin/officers/{record_id}", headers=adm_hdr, json={
        "department": "National Motorway Directorate",
        "contact_number": "+44 20 7946 0999",
    })
    assert edit_res.status_code == 200
    assert edit_res.get_json()["officer"]["department"] == "National Motorway Directorate"

    # 8. Admin deactivates Officer -> officer immediately blocked from both new login AND existing token
    deact = api_client.patch(f"/api/admin/officers/{record_id}/status", headers=adm_hdr, json={"is_active": False})
    assert deact.status_code == 200
    assert deact.get_json()["officer"]["is_active"] is False

    assert api_client.post("/api/auth/login", json={
        "officer_id": "RSO-9001", "password": "OfficerPass#9"
    }).status_code == 403
    assert api_client.get("/api/auth/me", headers=off_hdr).status_code == 401
    assert api_client.get("/api/collisions/shortlist?k=5", headers=off_hdr).status_code == 401

    # 9. Admin resets password & reactivates Officer -> old password fails (401), new password succeeds (200)
    reset_res = api_client.post(f"/api/admin/officers/{record_id}/reset-password", headers=adm_hdr, json={
        "password": "FreshPassword#2026"
    })
    assert reset_res.status_code == 200
    assert api_client.patch(f"/api/admin/officers/{record_id}/status", headers=adm_hdr, json={"is_active": True}).status_code == 200

    assert api_client.post("/api/auth/login", json={
        "officer_id": "RSO-9001", "password": "OfficerPass#9"
    }).status_code == 401
    re_login = api_client.post("/api/auth/login", json={
        "officer_id": "RSO-9001", "password": "FreshPassword#2026"
    })
    assert re_login.status_code == 200
    new_off_hdr = {"Authorization": f"Bearer {re_login.get_json()['token']}"}
    assert api_client.get("/api/collisions/shortlist?k=5", headers=new_off_hdr).status_code == 200


def test_auto_model_selection_picks_benchmark_winner(api_client):
    """When model_id is omitted or 'auto', API automatically picks the Precision@25/ROC-AUC winner."""
    adm_hdr, _ = _admin_headers(api_client)
    create_res = api_client.post("/api/admin/officers", headers=adm_hdr, json={
        "officer_id": "RSO-9002",
        "name": "Officer AutoSelect",
        "email": "autoselect@roadsafety.gov.uk",
        "password": "AutoSelect#9",
    })
    assert create_res.status_code == 201, create_res.get_json()

    login_res = api_client.post("/api/auth/login", json={
        "officer_id": "RSO-9002",
        "password": "AutoSelect#9",
    })
    assert login_res.status_code == 200
    off_hdr = {"Authorization": f"Bearer {login_res.get_json()['token']}"}

    lookups = api_client.get("/api/collisions/lookups", headers=off_hdr)
    assert lookups.status_code == 200
    lk = lookups.get_json()
    expected_best_id = backend_app.select_best_serving_model_id()
    assert lk["selection_mode"] == "auto_benchmark"
    assert lk["default_model_id"] == expected_best_id
    assert expected_best_id == "random_forest"

    payload = {
        "road_type": 6,
        "junction_detail": 13,
        "weather_conditions": 1,
        "light_conditions": 1,
        "speed_limit": 30,
    }
    res_omitted = api_client.post("/api/collisions/risk", headers=off_hdr, json=payload)
    assert res_omitted.status_code == 200, res_omitted.get_json()
    assert res_omitted.get_json()["model_id"] == expected_best_id

    res_auto = api_client.post("/api/collisions/risk", headers=off_hdr, json=dict(payload, model_id="auto"))
    assert res_auto.status_code == 200, res_auto.get_json()
    rj_auto = res_auto.get_json()
    assert rj_auto["model_id"] == expected_best_id
    assert rj_auto["serving_model_name"] == lk["default_model_label"]
    assert rj_auto["predicted_risk_score_percent"] == res_omitted.get_json()["predicted_risk_score_percent"]
    assert len(rj_auto["risk_explainability_factors"]) == 5


def test_resolve_db_url_supports_env_overrides(monkeypatch, tmp_path):
    """Container env vars DATABASE_URL and DATABASE_PATH override the default SQLite path."""
    monkeypatch.setenv("DATABASE_URL", "sqlite:///custom_env.db")
    assert backend_app._resolve_db_url() == "sqlite:///custom_env.db"

    monkeypatch.delenv("DATABASE_URL", raising=False)
    custom_file = tmp_path / "nested" / "hf_space.db"
    monkeypatch.setenv("DATABASE_PATH", str(custom_file))
    resolved = backend_app._resolve_db_url()
    assert resolved == f"sqlite:///{custom_file}"
    assert custom_file.parent.is_dir()
