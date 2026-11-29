"""
Database, Officer/Admin Authentication & Query Audit Log System
SQLAlchemy ORM models and SQLite persistence for strict two-role RBAC
(Admin vs Road Safety Officer), officer lifecycle management, and query audits.
"""

import os
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Boolean, inspect, text, func
from sqlalchemy.orm import declarative_base, sessionmaker
from werkzeug.security import generate_password_hash, check_password_hash

Base = declarative_base()

ALLOWED_ROLES = ('admin', 'officer')


class UserAccount(Base):
    """Authenticated Admin or Road Safety Officer account storing hashed credentials."""

    __tablename__ = 'user_accounts'

    id = Column(Integer, primary_key=True, autoincrement=True)
    officer_id = Column(String(60), unique=True, nullable=True, index=True)
    email = Column(String(120), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(32), nullable=False, default='officer')  # admin | officer
    role_title = Column(String(120), nullable=False, default='Road Safety Officer')
    contact_number = Column(String(40), nullable=True, default='')
    department = Column(String(120), nullable=True, default='Highway Safety & Analytics')
    badge = Column(String(80), nullable=True)
    warrant_id = Column(String(60), nullable=True)
    authority = Column(String(150), nullable=True)
    clearance = Column(String(150), nullable=True)
    jurisdiction = Column(String(150), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=True,
    )

    def to_safe_dict(self) -> Dict[str, Any]:
        is_admin = self.role == 'admin'
        is_officer = self.role in ('officer', 'admin')
        return {
            'id': self.id,
            'officer_id': self.officer_id or '',
            'email': self.email,
            'name': self.name,
            'role': self.role,
            'role_title': self.role_title or ('System Administrator' if is_admin else 'Road Safety Officer'),
            'contact_number': self.contact_number or '',
            'department': self.department or 'Highway Safety Division',
            'badge': self.badge or ('Platform Administrator' if is_admin else 'DfT Road Safety Officer'),
            'warrantId': self.warrant_id or self.officer_id or '',
            'authority': self.authority or 'UK Road Safety Authority',
            'clearance': self.clearance or (
                'Full System & Officer Provisioning Control' if is_admin else 'Authorized Road Safety Officer Access'
            ),
            'jurisdiction': self.jurisdiction or 'UK Highway Network (STATS19)',
            'is_active': bool(self.is_active),
            'verified': bool(self.is_active),
            'is_officer': is_officer,
            'is_admin': is_admin,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else '',
            'permissions': {
                'can_evaluate': is_officer,
                'can_view_benchmarks': is_officer,
                'can_view_shortlist': is_officer,
                'can_export_csv': is_officer,
                'can_view_audit_logs': is_officer,
                'can_retrain_models': is_officer,
                'can_manage_officers': is_admin,
            },
        }


class QueryLog(Base):
    """SQL Database table logging every officer query, inputs, predicted severity risk, and evidence."""

    __tablename__ = 'query_logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    road_type = Column(Integer, nullable=False)
    road_type_label = Column(String(100), nullable=True)
    junction_detail = Column(Integer, nullable=False)
    junction_label = Column(String(100), nullable=True)
    weather_conditions = Column(Integer, nullable=False)
    weather_label = Column(String(100), nullable=True)
    light_conditions = Column(Integer, nullable=False)
    light_label = Column(String(100), nullable=True)
    speed_limit = Column(Integer, nullable=False)

    # Model Outputs
    predicted_risk_score = Column(Float, nullable=False)
    predicted_risk_score_percent = Column(Float, nullable=False)
    risk_category = Column(String(50), nullable=False)
    historical_matches = Column(Integer, nullable=False)
    historical_severe_count = Column(Integer, nullable=False)
    historical_severe_rate = Column(Float, nullable=False)
    bayesian_risk_multiplier = Column(Float, nullable=True, default=1.0)
    match_level = Column(String(40), nullable=True, default='exact_5_factor')

    # Software Engineering & Auth Audit Metadata
    client_ip = Column(String(50), default='127.0.0.1')
    serving_model_name = Column(String(100), default='Logistic Regression (Balanced)')
    officer_id = Column(String(60), nullable=True, default='')
    user_email = Column(String(120), nullable=True, default='officer@dft.gov.uk')
    user_role = Column(String(32), nullable=True, default='officer')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'timestamp': self.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'road_type_label': self.road_type_label or f"Code {self.road_type}",
            'junction_label': self.junction_label or f"Code {self.junction_detail}",
            'weather_label': self.weather_label or f"Code {self.weather_conditions}",
            'light_label': self.light_label or f"Code {self.light_conditions}",
            'speed_limit': f"{self.speed_limit} mph",
            'predicted_risk_score_percent': self.predicted_risk_score_percent,
            'risk_category': self.risk_category,
            'historical_matches': self.historical_matches,
            'historical_severe_rate': self.historical_severe_rate,
            'bayesian_risk_multiplier': round(float(self.bayesian_risk_multiplier or 1.0), 2),
            'match_level': self.match_level or 'exact_5_factor',
            'serving_model_name': self.serving_model_name,
            'officer_id': self.officer_id or '',
            'user_email': self.user_email or '',
            'user_role': self.user_role or 'officer',
        }


class DatabaseManager:
    """Manages SQLite database connections, Admin/Officer accounts, and query audit logs."""

    def __init__(self, db_url: str = 'sqlite:///collision_queries.db'):
        self.db_url = db_url
        self.engine = create_engine(db_url, echo=False, connect_args={'check_same_thread': False})
        Base.metadata.create_all(self.engine)
        self._ensure_schema_migrations()
        self.SessionLocal = sessionmaker(bind=self.engine)
        self._bootstrap_initial_accounts()

    def _ensure_schema_migrations(self):
        """Safely adds newly introduced columns to pre-existing SQLite tables."""
        insp = inspect(self.engine)
        tables = insp.get_table_names()

        if 'user_accounts' in tables:
            existing_user_cols = {col['name'] for col in insp.get_columns('user_accounts')}
            user_migrations = {
                'officer_id': "VARCHAR(60)",
                'contact_number': "VARCHAR(40) DEFAULT ''",
                'department': "VARCHAR(120) DEFAULT 'Highway Safety Division'",
                'updated_at': "DATETIME",
            }
            with self.engine.begin() as conn:
                for col_name, col_type in user_migrations.items():
                    if col_name not in existing_user_cols:
                        conn.execute(text(f"ALTER TABLE user_accounts ADD COLUMN {col_name} {col_type}"))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_user_accounts_officer_id ON user_accounts (officer_id)"
                ))

        if 'query_logs' in tables:
            existing_log_cols = {col['name'] for col in insp.get_columns('query_logs')}
            log_migrations = {
                'bayesian_risk_multiplier': "FLOAT DEFAULT 1.0",
                'match_level': "VARCHAR(40) DEFAULT 'exact_5_factor'",
                'officer_id': "VARCHAR(60) DEFAULT ''",
                'user_email': "VARCHAR(120) DEFAULT 'officer@dft.gov.uk'",
                'user_role': "VARCHAR(32) DEFAULT 'officer'",
            }
            with self.engine.begin() as conn:
                for col_name, col_type in log_migrations.items():
                    if col_name not in existing_log_cols:
                        conn.execute(text(f"ALTER TABLE query_logs ADD COLUMN {col_name} {col_type}"))

    def _bootstrap_initial_accounts(self):
        """Removes legacy non-officer accounts and ensures an initial Admin and Officer exist."""
        admin_password = os.environ.get('ADMIN_BOOTSTRAP_PASSWORD', 'Admin@2026')
        admin_email = os.environ.get('ADMIN_BOOTSTRAP_EMAIL', 'admin@roadsafety.gov.uk').strip().lower()
        officer_password = os.environ.get('OFFICER_BOOTSTRAP_PASSWORD', 'safety2026')

        session = self.SessionLocal()
        try:
            # Remove any deprecated public/customer accounts cleanly
            session.query(UserAccount).filter(~UserAccount.role.in_(['admin', 'officer', 'planner', 'scientist'])).delete(
                synchronize_session=False
            )

            # Convert legacy specialist roles to canonical 'officer' role and ensure Officer IDs exist
            legacy_users = session.query(UserAccount).filter(UserAccount.role.in_(['planner', 'scientist'])).all()
            for u in legacy_users:
                u.role = 'officer'
                if not u.officer_id:
                    u.officer_id = (u.warrant_id or f"RSO-{u.id:04d}").strip().upper()
                if not u.department:
                    u.department = 'Transport Safety Directorate'

            # Ensure existing officer accounts without officer_id receive a unique normalized Officer ID
            missing_ids = session.query(UserAccount).filter(
                (UserAccount.officer_id == None) | (UserAccount.officer_id == '')
            ).all()
            for idx, u in enumerate(missing_ids, start=1):
                if u.email == 'officer@dft.gov.uk':
                    candidate = 'RSO-1001'
                elif u.role == 'admin':
                    candidate = 'ADMIN-001'
                else:
                    candidate = (u.warrant_id or f"RSO-10{u.id or idx}").strip().upper()
                conflict = session.query(UserAccount).filter(
                    UserAccount.officer_id == candidate, UserAccount.id != u.id
                ).first()
                u.officer_id = candidate if not conflict else f"RSO-{u.id:04d}"

            # Bootstrap initial System Admin if none exists
            admin_exists = session.query(UserAccount).filter(UserAccount.role == 'admin').first()
            if not admin_exists:
                session.add(UserAccount(
                    officer_id='ADMIN-001',
                    email=admin_email,
                    name='System Administrator',
                    password_hash=generate_password_hash(admin_password),
                    role='admin',
                    role_title='Road Safety System Administrator',
                    contact_number='+44 20 7946 0900',
                    department='Central Road Safety Governance',
                    badge='System Admin',
                    warrant_id='ADMIN-001',
                    authority='UK Department for Transport (DfT)',
                    clearance='Full System & Officer Provisioning Control',
                    jurisdiction='National Road Safety Portal',
                    is_active=True,
                ))

            # Bootstrap initial Road Safety Officer if zero officers exist in database
            officer_exists = session.query(UserAccount).filter(UserAccount.role == 'officer').first()
            if not officer_exists:
                session.add(UserAccount(
                    officer_id='RSO-1001',
                    email='officer@dft.gov.uk',
                    name='Kunche Abhishek',
                    password_hash=generate_password_hash(officer_password),
                    role='officer',
                    role_title='Senior Road Safety Officer',
                    contact_number='+44 20 7946 0112',
                    department='Highway Safety & Analytics',
                    badge='DfT STATS19 Specialist',
                    warrant_id='RSO-1001',
                    authority='UK Department for Transport (DfT)',
                    clearance='Authorized Road Safety Officer Access',
                    jurisdiction='National Highway Network',
                    is_active=True,
                ))

            session.commit()
        finally:
            session.close()

    def authenticate_officer(self, officer_id: str, password: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Authenticates exclusively a Road Safety Officer by Officer ID + password.
        Returns (user_dict, error_reason) where error_reason is None | 'invalid' | 'inactive' | 'forbidden'.
        """
        clean_id = (officer_id or '').strip().upper()
        if not clean_id or not password:
            return None, 'invalid'

        session = self.SessionLocal()
        try:
            user = session.query(UserAccount).filter(
                func.upper(UserAccount.officer_id) == clean_id,
                UserAccount.role.in_(ALLOWED_ROLES),
            ).first()
            if not user or not check_password_hash(user.password_hash, password):
                return None, 'invalid'
            if user.role != 'officer':
                return None, 'forbidden'
            if not user.is_active:
                return None, 'inactive'
            return user.to_safe_dict(), None
        finally:
            session.close()

    def authenticate_admin(self, identifier: str, password: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Authenticates exclusively System Administrators by Email or Admin ID + password.
        Returns (user_dict, error_reason) where error_reason is None | 'invalid' | 'inactive' | 'forbidden'.
        """
        clean_ident = (identifier or '').strip()
        if not clean_ident or not password:
            return None, 'invalid'

        session = self.SessionLocal()
        try:
            user = session.query(UserAccount).filter(
                (func.lower(UserAccount.email) == clean_ident.lower())
                | (func.upper(UserAccount.officer_id) == clean_ident.upper())
            ).first()
            if not user or not check_password_hash(user.password_hash, password):
                return None, 'invalid'
            if user.role != 'admin':
                return None, 'forbidden'
            if not user.is_active:
                return None, 'inactive'
            return user.to_safe_dict(), None
        finally:
            session.close()

    def get_active_user(self, email: Optional[str] = None, officer_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Fetches active officer or admin account strictly verifying role and active flag."""
        session = self.SessionLocal()
        try:
            query = session.query(UserAccount).filter(
                UserAccount.role.in_(ALLOWED_ROLES),
                UserAccount.is_active == True,
            )
            if officer_id:
                user = query.filter(func.upper(UserAccount.officer_id) == officer_id.strip().upper()).first()
            elif email:
                user = query.filter(func.lower(UserAccount.email) == email.strip().lower()).first()
            else:
                return None
            return user.to_safe_dict() if user else None
        finally:
            session.close()

    # ==========================================================================
    # Admin Officer-Management Methods
    # ==========================================================================

    def register_officer(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Creates a new Road Safety Officer account assigned a unique Officer ID and hashed password."""
        clean_officer_id = str(payload.get('officer_id') or '').strip().upper()
        clean_name = str(payload.get('name') or '').strip()
        clean_email = str(payload.get('email') or '').strip().lower()
        clean_contact = str(payload.get('contact_number') or '').strip()
        clean_dept = str(payload.get('department') or '').strip() or 'Highway Safety Division'
        password = str(payload.get('password') or '')

        if not clean_officer_id or len(clean_officer_id) < 3:
            raise ValueError("A unique Officer ID (at least 3 characters) is required.")
        if not clean_name:
            raise ValueError("Officer full name is required.")
        if not clean_email or '@' not in clean_email:
            raise ValueError("A valid official email address is required.")
        if len(password) < 6:
            raise ValueError("Initial password must be at least 6 characters long.")

        session = self.SessionLocal()
        try:
            dup_id = session.query(UserAccount).filter(
                func.upper(UserAccount.officer_id) == clean_officer_id
            ).first()
            if dup_id:
                raise ValueError(f"Officer ID '{clean_officer_id}' is already assigned to another account.")

            dup_email = session.query(UserAccount).filter(
                func.lower(UserAccount.email) == clean_email
            ).first()
            if dup_email:
                raise ValueError(f"Email '{clean_email}' is already registered.")

            new_officer = UserAccount(
                officer_id=clean_officer_id,
                email=clean_email,
                name=clean_name,
                password_hash=generate_password_hash(password),
                role='officer',
                role_title='Road Safety Officer',
                contact_number=clean_contact,
                department=clean_dept,
                badge='Registered Safety Officer',
                warrant_id=clean_officer_id,
                authority='UK Road Safety Authority',
                clearance='Authorized Road Safety Officer Access',
                jurisdiction='UK Highway Network',
                is_active=True,
                updated_at=datetime.now(timezone.utc),
            )
            session.add(new_officer)
            session.commit()
            session.refresh(new_officer)
            return new_officer.to_safe_dict()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def list_officers(self) -> List[Dict[str, Any]]:
        """Returns all registered Road Safety Officers ordered newest-first."""
        session = self.SessionLocal()
        try:
            officers = (
                session.query(UserAccount)
                .filter(UserAccount.role == 'officer')
                .order_by(UserAccount.created_at.desc(), UserAccount.id.desc())
                .all()
            )
            return [o.to_safe_dict() for o in officers]
        finally:
            session.close()

    def update_officer(self, record_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Updates officer metadata while enforcing unique Officer ID and email."""
        session = self.SessionLocal()
        try:
            officer = session.query(UserAccount).filter(
                UserAccount.id == record_id, UserAccount.role == 'officer'
            ).first()
            if not officer:
                raise LookupError(f"Officer record #{record_id} not found.")

            if 'officer_id' in updates and updates['officer_id'] is not None:
                new_id = str(updates['officer_id']).strip().upper()
                if len(new_id) < 3:
                    raise ValueError("Officer ID must be at least 3 characters.")
                conflict = session.query(UserAccount).filter(
                    func.upper(UserAccount.officer_id) == new_id,
                    UserAccount.id != record_id,
                ).first()
                if conflict:
                    raise ValueError(f"Officer ID '{new_id}' is already assigned to another account.")
                officer.officer_id = new_id
                officer.warrant_id = new_id

            if 'email' in updates and updates['email'] is not None:
                new_email = str(updates['email']).strip().lower()
                if not new_email or '@' not in new_email:
                    raise ValueError("Valid email address is required.")
                conflict = session.query(UserAccount).filter(
                    func.lower(UserAccount.email) == new_email,
                    UserAccount.id != record_id,
                ).first()
                if conflict:
                    raise ValueError(f"Email '{new_email}' is already registered.")
                officer.email = new_email

            if 'name' in updates and updates['name'] is not None:
                clean_name = str(updates['name']).strip()
                if not clean_name:
                    raise ValueError("Officer name cannot be empty.")
                officer.name = clean_name

            if 'contact_number' in updates and updates['contact_number'] is not None:
                officer.contact_number = str(updates['contact_number']).strip()

            if 'department' in updates and updates['department'] is not None:
                officer.department = str(updates['department']).strip() or 'Highway Safety Division'

            if 'role_title' in updates and updates['role_title'] is not None:
                clean_title = str(updates['role_title']).strip()
                if clean_title:
                    officer.role_title = clean_title

            officer.updated_at = datetime.now(timezone.utc)
            session.commit()
            session.refresh(officer)
            return officer.to_safe_dict()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def set_officer_status(self, record_id: int, is_active: bool) -> Dict[str, Any]:
        """Activates or deactivates an officer account."""
        session = self.SessionLocal()
        try:
            officer = session.query(UserAccount).filter(
                UserAccount.id == record_id, UserAccount.role == 'officer'
            ).first()
            if not officer:
                raise LookupError(f"Officer record #{record_id} not found.")
            officer.is_active = bool(is_active)
            officer.updated_at = datetime.now(timezone.utc)
            session.commit()
            session.refresh(officer)
            return officer.to_safe_dict()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def reset_officer_password(self, record_id: int, new_password: str) -> Dict[str, Any]:
        """Resets an officer's password to a newly assigned securely hashed passcode."""
        if not new_password or len(new_password) < 6:
            raise ValueError("New password must be at least 6 characters long.")
        session = self.SessionLocal()
        try:
            officer = session.query(UserAccount).filter(
                UserAccount.id == record_id, UserAccount.role == 'officer'
            ).first()
            if not officer:
                raise LookupError(f"Officer record #{record_id} not found.")
            officer.password_hash = generate_password_hash(new_password)
            officer.updated_at = datetime.now(timezone.utc)
            session.commit()
            session.refresh(officer)
            return officer.to_safe_dict()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_admin_stats(self) -> Dict[str, int]:
        """Returns officer and audit telemetry summary counts for the Admin Dashboard."""
        session = self.SessionLocal()
        try:
            total = session.query(UserAccount).filter(UserAccount.role == 'officer').count()
            active = session.query(UserAccount).filter(
                UserAccount.role == 'officer', UserAccount.is_active == True
            ).count()
            logs_count = session.query(QueryLog).count()
            return {
                'total_officers': int(total),
                'active_officers': int(active),
                'inactive_officers': int(total - active),
                'total_queries': int(logs_count),
            }
        finally:
            session.close()

    def health_check(self) -> Dict[str, Any]:
        """Verifies SQLite connectivity and returns record counts."""
        session = self.SessionLocal()
        try:
            session.execute(text("SELECT 1"))
            log_count = session.query(QueryLog).count()
            user_count = session.query(UserAccount).count()
            return {'connected': True, 'query_logs_count': int(log_count), 'users_count': int(user_count)}
        finally:
            session.close()

    def log_query(self, query_data: dict) -> QueryLog:
        """Logs a new risk query transaction to SQLite."""
        session = self.SessionLocal()
        try:
            log_entry = QueryLog(
                road_type=query_data['road_type'],
                road_type_label=query_data.get('road_type_label'),
                junction_detail=query_data['junction_detail'],
                junction_label=query_data.get('junction_label'),
                weather_conditions=query_data['weather_conditions'],
                weather_label=query_data.get('weather_label'),
                light_conditions=query_data['light_conditions'],
                light_label=query_data.get('light_label'),
                speed_limit=query_data['speed_limit'],
                predicted_risk_score=query_data['predicted_risk_score'],
                predicted_risk_score_percent=query_data['predicted_risk_score_percent'],
                risk_category=query_data['risk_category'],
                historical_matches=query_data['historical_matches'],
                historical_severe_count=query_data['historical_severe_count'],
                historical_severe_rate=query_data['historical_severe_rate'],
                bayesian_risk_multiplier=query_data.get('bayesian_risk_multiplier', 1.0),
                match_level=query_data.get('match_level', 'exact_5_factor'),
                client_ip=query_data.get('client_ip', '127.0.0.1'),
                serving_model_name=query_data.get('serving_model_name', 'Logistic Regression (Balanced)'),
                officer_id=query_data.get('officer_id', ''),
                user_email=query_data.get('user_email', 'officer@dft.gov.uk'),
                user_role=query_data.get('user_role', 'officer'),
            )
            session.add(log_entry)
            session.commit()
            session.refresh(log_entry)
            return log_entry
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_recent_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves recent query logs ordered by timestamp descending."""
        session = self.SessionLocal()
        try:
            logs = session.query(QueryLog).order_by(QueryLog.timestamp.desc(), QueryLog.id.desc()).limit(limit).all()
            return [log.to_dict() for log in logs]
        finally:
            session.close()


if __name__ == '__main__':
    db = DatabaseManager('sqlite:///test_queries.db')
    print("Database Manager Initialized.")
