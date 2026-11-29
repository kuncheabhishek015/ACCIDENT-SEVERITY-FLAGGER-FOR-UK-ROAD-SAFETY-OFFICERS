"""
Unit & Integration Tests for SQLite DatabaseManager, Two-Role RBAC (Admin vs Road Safety Officer),
Officer Provisioning Lifecycle, Password Hashing, Legacy Migration, and Query Audit Logging.
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash
from src.database import DatabaseManager, UserAccount


@pytest.fixture
def temp_db(tmp_path):
    db_file = tmp_path / "test_officer_governance.db"
    return DatabaseManager(db_url=f"sqlite:///{db_file}")


def test_initial_admin_and_officer_bootstrap(temp_db):
    health = temp_db.health_check()
    assert health["connected"] is True
    assert health["users_count"] >= 2

    admin_user, err = temp_db.authenticate_admin("admin@roadsafety.gov.uk", "Admin@2026")
    assert err is None
    assert admin_user is not None
    assert admin_user["role"] == "admin"
    assert admin_user["permissions"]["can_manage_officers"] is True

    # Officer cannot authenticate through Admin authenticator
    bad_admin, reason = temp_db.authenticate_admin("RSO-1001", "safety2026")
    assert bad_admin is None
    assert reason == "forbidden"

    officer_user, err = temp_db.authenticate_officer("rso-1001", "safety2026")
    assert err is None
    assert officer_user is not None
    assert officer_user["officer_id"] == "RSO-1001"
    assert officer_user["role"] == "officer"
    assert officer_user["permissions"]["can_evaluate"] is True
    assert officer_user["permissions"]["can_manage_officers"] is False

    # Wrong password must be rejected
    bad_off, reason = temp_db.authenticate_officer("RSO-1001", "wrongpass")
    assert bad_off is None
    assert reason == "invalid"

    # Verify hashed password storage
    with Session(temp_db.engine) as session:
        row = session.query(UserAccount).filter(UserAccount.officer_id == "RSO-1001").first()
        assert row is not None
        assert row.password_hash != "safety2026"
        assert len(row.password_hash) > 20


def test_admin_officer_provisioning_edit_deactivate_and_password_reset(temp_db):
    created = temp_db.register_officer({
        "officer_id": "rso-2050",
        "name": "Claire Bennett",
        "email": "c.bennett@dft.gov.uk",
        "contact_number": "+44 20 7946 0421",
        "department": "Midlands Casualty Prevention",
        "password": "InitPassword#1",
    })
    assert created["officer_id"] == "RSO-2050"
    assert created["role"] == "officer"
    assert created["is_active"] is True

    # Immediately authenticates using assigned Officer ID and initial password
    authed, err = temp_db.authenticate_officer("RSO-2050", "InitPassword#1")
    assert err is None
    assert authed["email"] == "c.bennett@dft.gov.uk"

    # Duplicate Officer ID or duplicate email must fail cleanly
    with pytest.raises(ValueError):
        temp_db.register_officer({
            "officer_id": "RSO-2050",
            "name": "Another Officer",
            "email": "other@dft.gov.uk",
            "password": "Password#2",
        })
    with pytest.raises(ValueError):
        temp_db.register_officer({
            "officer_id": "RSO-2051",
            "name": "Another Officer",
            "email": "c.bennett@dft.gov.uk",
            "password": "Password#2",
        })

    # Admin edits officer details
    updated = temp_db.update_officer(created["id"], {
        "department": "Northern Strategic Highways",
        "contact_number": "+44 113 496 0021",
    })
    assert updated["department"] == "Northern Strategic Highways"
    assert updated["contact_number"] == "+44 113 496 0021"

    # Admin deactivates officer -> blocked from authentication and active lookup
    deactivated = temp_db.set_officer_status(created["id"], False)
    assert deactivated["is_active"] is False
    user_after_deact, reason = temp_db.authenticate_officer("RSO-2050", "InitPassword#1")
    assert user_after_deact is None
    assert reason == "inactive"
    assert temp_db.get_active_user(officer_id="RSO-2050") is None

    # Admin resets password and reactivates
    temp_db.reset_officer_password(created["id"], "NewSecurePass#99")
    temp_db.set_officer_status(created["id"], True)

    old_try, reason_old = temp_db.authenticate_officer("RSO-2050", "InitPassword#1")
    assert old_try is None
    assert reason_old == "invalid"

    new_try, err_new = temp_db.authenticate_officer("RSO-2050", "NewSecurePass#99")
    assert err_new is None
    assert new_try["officer_id"] == "RSO-2050"


def test_log_query_records_officer_id_and_metadata(temp_db):
    logged = temp_db.log_query({
        "road_type": 6,
        "road_type_label": "Single carriageway",
        "junction_detail": 13,
        "junction_label": "T or staggered junction",
        "weather_conditions": 2,
        "weather_label": "Raining no high winds",
        "light_conditions": 6,
        "light_label": "Darkness - no lighting",
        "speed_limit": 60,
        "predicted_risk_score": 0.5931,
        "predicted_risk_score_percent": 59.31,
        "risk_category": "Critical Risk",
        "historical_matches": 779,
        "historical_severe_count": 259,
        "historical_severe_rate": 33.25,
        "bayesian_risk_multiplier": 2.26,
        "match_level": "broad_3_factor",
        "client_ip": "127.0.0.1",
        "serving_model_name": "XGBoost Classifier (Imbalance-Weighted)",
        "officer_id": "RSO-2050",
        "user_email": "c.bennett@dft.gov.uk",
        "user_role": "officer",
    })
    assert logged.id is not None

    recent = temp_db.get_recent_logs(limit=5)
    assert len(recent) == 1
    row = recent[0]
    assert row["officer_id"] == "RSO-2050"
    assert row["user_email"] == "c.bennett@dft.gov.uk"
    assert row["bayesian_risk_multiplier"] == 2.26
    assert row["match_level"] == "broad_3_factor"


def test_legacy_schema_auto_migration_and_customer_cleanup(tmp_path):
    legacy_db_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{legacy_db_path}")
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE user_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email VARCHAR(120) UNIQUE NOT NULL,
                name VARCHAR(120) NOT NULL,
                password_hash VARCHAR(256) NOT NULL,
                role VARCHAR(32) NOT NULL,
                role_title VARCHAR(120) NOT NULL,
                badge VARCHAR(80),
                warrant_id VARCHAR(60),
                authority VARCHAR(150),
                clearance VARCHAR(150),
                jurisdiction VARCHAR(150),
                is_active BOOLEAN NOT NULL,
                created_at DATETIME NOT NULL
            )
        """))
        conn.execute(text(
            "INSERT INTO user_accounts (email, name, password_hash, role, role_title, warrant_id, is_active, created_at) "
            "VALUES (:e1, 'Planner', :p, 'planner', 'Planner', 'PLN-1', 1, '2026-01-01'), "
            "(:e2, 'Customer', :p, 'customer', 'Customer', 'CUST-1', 1, '2026-01-01')"
        ), {"e1": "planner@council.gov.uk", "e2": "customer@roadsafety.org", "p": generate_password_hash("abc123")})
        conn.execute(text("""
            CREATE TABLE query_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp DATETIME,
                road_type INTEGER,
                road_type_label VARCHAR(100),
                junction_detail INTEGER,
                junction_label VARCHAR(120),
                weather_conditions INTEGER,
                weather_label VARCHAR(100),
                light_conditions INTEGER,
                light_label VARCHAR(100),
                speed_limit INTEGER,
                predicted_risk_score FLOAT,
                predicted_risk_score_percent FLOAT,
                risk_category VARCHAR(50),
                historical_matches INTEGER,
                historical_severe_count INTEGER,
                historical_severe_rate FLOAT,
                client_ip VARCHAR(50),
                serving_model_name VARCHAR(80)
            )
        """))

    migrated = DatabaseManager(db_url=f"sqlite:///{legacy_db_path}")
    officers = migrated.list_officers()
    emails = {o["email"] for o in officers}
    assert "planner@council.gov.uk" in emails
    assert "customer@roadsafety.org" not in emails
    assert all(o["role"] == "officer" and o["officer_id"] for o in officers)

    with migrated.engine.connect() as conn:
        q_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(query_logs)")).fetchall()}
        u_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(user_accounts)")).fetchall()}
    assert {"officer_id", "bayesian_risk_multiplier", "match_level", "user_email", "user_role"}.issubset(q_cols)
    assert {"officer_id", "contact_number", "department", "updated_at"}.issubset(u_cols)
