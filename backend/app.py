"""
Flask REST API Server
Exposes authenticated & RBAC-protected endpoints for accident severity prediction
(Logistic Regression, Random Forest, Decision Tree, XGBoost), SHAP & Bayesian
explainability, dynamic STATS19 EDA/Chi-Square/Benchmark analytics, CSV exports,
model retraining, and SQLite query audit logging.
"""

import csv
import gc
import io
import json
import os
import sys
import tempfile
import threading
from functools import wraps
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd
from flask import Flask, Response, g, jsonify, request, send_from_directory
from flask_cors import CORS
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix

# Add root directory to sys.path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from src.database import DatabaseManager
from src.decoder import (
    JUNCTION_DETAIL_LOOKUP,
    LIGHT_LOOKUP,
    ROAD_TYPE_LOOKUP,
    Stats19Decoder,
    WEATHER_LOOKUP,
)
from src.explainability import ExplainabilityEngine
from src.model_trainer import AccidentSeverityModelTrainer
from src.probabilistic_engine import ProbabilisticRiskEngine
from src.statistical_analysis import run_full_statistical_analysis

app = Flask(__name__, static_folder='../frontend', static_url_path='')
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config['SECRET_KEY'] = os.environ.get(
    'APP_SECRET_KEY', 'stats19-road-safety-dev-secret-key-2026'
)
CORS(app, supports_credentials=True)


@app.after_request
def add_private_network_cors_header(response):
    """Allow HTTPS Firebase Hosting frontend on this host to reach local Flask API."""
    if request.headers.get('Access-Control-Request-Private-Network'):
        response.headers['Access-Control-Allow-Private-Network'] = 'true'
    return response

DATA_PATH = os.path.join(ROOT_DIR, 'dft-road-casualty-statistics-collision-2025.csv')
MODELS_DIR = os.path.join(ROOT_DIR, 'models_saved')
REPORTS_DIR = os.path.join(ROOT_DIR, 'reports')

MODEL_REGISTRY = {
    'logistic_regression': {
        'label': 'Logistic Regression (Balanced)',
        'benchmark_key': 'Logistic Regression',
    },
    'random_forest': {
        'label': 'Random Forest (Balanced)',
        'benchmark_key': 'Random Forest',
    },
    'decision_tree': {
        'label': 'Decision Tree (Depth=8)',
        'benchmark_key': 'Decision Tree',
    },
    'xgboost': {
        'label': 'XGBoost Classifier (Imbalance-Weighted)',
        'benchmark_key': 'XGBoost',
    },
}

VALID_SPEED_LIMITS = {20, 30, 40, 50, 60, 70}
VALID_ROAD_TYPES = {k for k in ROAD_TYPE_LOOKUP if k != -1}
VALID_JUNCTIONS = {k for k in JUNCTION_DETAIL_LOOKUP if k != -1}
VALID_WEATHERS = {k for k in WEATHER_LOOKUP if k != -1}
VALID_LIGHTS = {k for k in LIGHT_LOOKUP if k != -1}

OFFICER_ROLES = ('officer',)
ADMIN_ROLES = ('admin',)

# Runtime state populated by initialize_app_data()
loaded_models: Dict[str, Any] = {}
explainability_engines: Dict[str, ExplainabilityEngine] = {}
decoder: Optional[Stats19Decoder] = None
decoded_df: Optional[pd.DataFrame] = None
clean_df: Optional[pd.DataFrame] = None
prob_engine: Optional[ProbabilisticRiskEngine] = None
db_manager: Optional[DatabaseManager] = None
statistical_report: Optional[Dict[str, Any]] = None
model_benchmark_results: Optional[Dict[str, Any]] = None
preprocessor = None
shap_background = None
serving_model = None
serving_model_id: str = 'logistic_regression'
eda_analytics_cache: Optional[Dict[str, Any]] = None


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(app.config['SECRET_KEY'], salt='road-safety-auth-v2')


def issue_auth_token(user_dict: Dict[str, Any]) -> str:
    return _serializer().dumps({
        'officer_id': user_dict.get('officer_id'),
        'email': user_dict.get('email'),
        'role': user_dict.get('role'),
    })


def verify_auth_token(token: str, max_age: int = 86400) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    try:
        payload = _serializer().loads(token, max_age=max_age)
        officer_id = payload.get('officer_id')
        email = payload.get('email')
        if (not officer_id and not email) or db_manager is None:
            return None
        return db_manager.get_active_user(email=email, officer_id=officer_id)
    except (BadSignature, SignatureExpired):
        return None


def _extract_request_token(prefer_admin_cookie: bool = False) -> Optional[str]:
    auth_header = request.headers.get('Authorization', '')
    if auth_header.lower().startswith('bearer '):
        return auth_header.split(' ', 1)[1].strip()
    cookie_name = 'admin_session_token' if prefer_admin_cookie else 'session_token'
    cookie_token = request.cookies.get(cookie_name)
    if cookie_token:
        return cookie_token
    return request.args.get('token')


def _load_current_user(prefer_admin_cookie: bool = False) -> Optional[Dict[str, Any]]:
    token = _extract_request_token(prefer_admin_cookie=prefer_admin_cookie)
    return verify_auth_token(token) if token else None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        _ensure_initialized()
        user = _load_current_user()
        if not user:
            return jsonify({'error': 'Officer authentication required. Please sign in with your Officer ID.'}), 401
        g.current_user = user
        return fn(*args, **kwargs)
    return wrapper


def require_roles(*allowed_roles: str):
    prefer_admin = allowed_roles == ADMIN_ROLES

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            _ensure_initialized()
            user = _load_current_user(prefer_admin_cookie=prefer_admin)
            if not user:
                return jsonify({'error': 'Authentication required. Please sign in.'}), 401
            if user.get('role') not in allowed_roles:
                role_label = 'Administrator' if allowed_roles == ADMIN_ROLES else 'Road Safety Officer'
                return jsonify({
                    'error': f'Insufficient permissions. {role_label} authorization required.',
                    'required_roles': list(allowed_roles),
                    'current_role': user.get('role'),
                }), 403
            g.current_user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def compute_eda_analytics(df: pd.DataFrame) -> Dict[str, Any]:
    """Computes live STATS19 EDA summary, severity splits, speed curve, and weather/light heatmap."""
    total_records = int(len(df))
    severe_count = int(df['is_severe'].sum())
    slight_count = total_records - severe_count
    severe_rate = round((severe_count / total_records) * 100, 2) if total_records > 0 else 0.0

    sev_counts = df['severity_label'].value_counts().to_dict()
    severity_classes = [
        {
            'label': str(lbl),
            'count': int(cnt),
            'percent': round((int(cnt) / total_records) * 100, 2) if total_records > 0 else 0.0,
        }
        for lbl, cnt in sev_counts.items()
    ]

    # Speed limit volume vs lethality curve
    speed_df = df[df['speed_limit'].isin(sorted(VALID_SPEED_LIMITS))]
    sp_grouped = speed_df.groupby('speed_limit')['is_severe'].agg(['count', 'sum', 'mean']).reset_index()
    sp_grouped = sp_grouped.sort_values('speed_limit')
    speed_limit_curve = [
        {
            'speed_limit': int(r['speed_limit']),
            'label': f"{int(r['speed_limit'])} mph",
            'total_collisions': int(r['count']),
            'severe_collisions': int(r['sum']),
            'severe_rate_percent': round(float(r['mean']) * 100, 2),
        }
        for _, r in sp_grouped.iterrows()
    ]

    # Road type severe rates
    rt_grouped = df.groupby('road_type_label')['is_severe'].agg(['count', 'sum', 'mean']).reset_index()
    rt_grouped = rt_grouped.sort_values('mean', ascending=False)
    road_type_breakdown = [
        {
            'road_type': str(r['road_type_label']),
            'total_collisions': int(r['count']),
            'severe_collisions': int(r['sum']),
            'severe_rate_percent': round(float(r['mean']) * 100, 2),
        }
        for _, r in rt_grouped.iterrows()
    ]

    # Weather x Light heatmap matrix
    pivot = (
        df[df['weather_conditions'] != -1]
        .pivot_table(index='weather_label', columns='light_label', values='is_severe', aggfunc='mean')
        * 100
    ).round(2)
    heatmap = {
        'weather_labels': [str(idx) for idx in pivot.index],
        'light_labels': [str(col) for col in pivot.columns],
        'z_rates': [
            [None if pd.isna(val) else float(val) for val in row]
            for row in pivot.values
        ],
    }

    return {
        'total_records': total_records,
        'severe_count': severe_count,
        'slight_count': slight_count,
        'severe_rate_percent': severe_rate,
        'severity_classes': severity_classes,
        'speed_limit_curve': speed_limit_curve,
        'road_type_breakdown': road_type_breakdown,
        'weather_light_heatmap': heatmap,
    }


def select_best_serving_model_id() -> str:
    """Selects the top-performing available ML model by Precision@25, ROC-AUC, then F1."""
    if not loaded_models:
        return 'logistic_regression'

    benchmark = model_benchmark_results or {}
    best_id = None
    best_score = None

    for m_id in loaded_models:
        meta = MODEL_REGISTRY.get(m_id, {})
        b_key = meta.get('benchmark_key')
        entry = benchmark.get(b_key, {}) if b_key else {}
        if not entry:
            continue
        k25 = (entry.get('metrics_at_k') or {}).get('K_25') or {}
        score = (
            float(k25.get('precision_at_k', 0.0)),
            float(entry.get('roc_auc', 0.0)),
            float(entry.get('f1_score', 0.0)),
        )
        if best_score is None or score > best_score:
            best_score = score
            best_id = m_id

    if best_id and best_id in loaded_models:
        return best_id
    for fallback_id in ('random_forest', 'logistic_regression'):
        if fallback_id in loaded_models:
            return fallback_id
    return next(iter(loaded_models.keys()))


def _load_models_and_explainers():
    """Loads serialized preprocessor, SHAP background, and all ML models into memory."""
    global preprocessor, shap_background, serving_model, serving_model_id
    preproc_path = os.path.join(MODELS_DIR, 'preprocessor.joblib')
    bg_path = os.path.join(MODELS_DIR, 'shap_background.joblib')

    preprocessor = joblib.load(preproc_path)
    shap_background = joblib.load(bg_path) if os.path.exists(bg_path) else None

    loaded_models.clear()
    explainability_engines.clear()

    for m_id in MODEL_REGISTRY:
        m_file = os.path.join(MODELS_DIR, f'{m_id}.joblib')
        if os.path.exists(m_file):
            mdl = joblib.load(m_file)
            loaded_models[m_id] = mdl
            explainability_engines[m_id] = ExplainabilityEngine(preprocessor, mdl, shap_background)

    serving_model_id = select_best_serving_model_id()
    serving_model = loaded_models.get(serving_model_id)


def build_council_prescriptions(input_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Generates highway engineering countermeasures tailored to queried road hazards."""
    prescriptions = []
    light = int(input_dict['light_conditions'])
    weather = int(input_dict['weather_conditions'])
    speed = int(input_dict['speed_limit'])
    road = int(input_dict['road_type'])
    junction = int(input_dict['junction_detail'])

    if light in (5, 6):
        prescriptions.append({
            'type': 'lighting',
            'icon': '💡',
            'hazard': 'Unlit Darkness (Zero Streetlighting)',
            'action': 'Install 4000K High-Mast Solar LED Luminaires & Reflective Road Studs',
            'expectedDrop': '-42% Night Fatality Likelihood',
            'fixPatch': {'light_conditions': 4},
        })
    elif light == 7:
        prescriptions.append({
            'type': 'lighting',
            'icon': '💡',
            'hazard': 'Lighting Inadequate / Unknown',
            'action': 'Conduct Highway Luminaire Audit & Upgrade to Active Solar LED',
            'expectedDrop': '-25% Night Collision Risk',
            'fixPatch': {'light_conditions': 1},
        })

    if weather in (2, 5):
        prescriptions.append({
            'type': 'surface',
            'icon': '🌧️',
            'hazard': 'Wet Asphalt & Water Hydroplaning',
            'action': 'Apply High-Friction Surface Treatment (HFST) Resin + Clear Drainage Gullies',
            'expectedDrop': '-50% Wet Skid Accidents',
            'fixPatch': {'weather_conditions': 1},
        })
    elif weather in (3, 6):
        prescriptions.append({
            'type': 'surface',
            'icon': '❄️',
            'hazard': 'Snow / Ice Friction Loss',
            'action': 'Deploy Automated Roadside De-Icing Brine Sprayers & Salt Bins',
            'expectedDrop': '-65% Winter Loss-of-Control',
            'fixPatch': {'weather_conditions': 1},
        })
    elif weather == 7:
        prescriptions.append({
            'type': 'visibility',
            'icon': '🌫️',
            'hazard': 'Dense Fog Sightline Obscuration',
            'action': 'Install Variable Message Signs (VMS) with Automated Fog Radar Warnings',
            'expectedDrop': '-38% Fog Pileups',
            'fixPatch': {'speed_limit': 40},
        })

    if speed >= 60 and road == 6:
        prescriptions.append({
            'type': 'speed',
            'icon': '⚡',
            'hazard': '60+ mph Speed on Single Carriageway',
            'action': 'Deploy Average Speed Cameras (SPECS) & Enact 40 mph Buffer Advisory',
            'expectedDrop': '-35% Severe Casualties',
            'fixPatch': {'speed_limit': 40},
        })
    elif speed >= 50 and junction in (3, 6, 7):
        prescriptions.append({
            'type': 'speed',
            'icon': '⚡',
            'hazard': 'High Approach Speed to Priority Junction',
            'action': 'Install Transverse Yellow Bar Markings & Vehicle-Activated Warning Signs',
            'expectedDrop': '-28% Junction Overshoots',
            'fixPatch': {'speed_limit': 30},
        })

    if junction in (3, 6, 7, 13, 17, 19):
        prescriptions.append({
            'type': 'junction',
            'icon': '🛑',
            'hazard': 'T-Junction / Multi-Arm Turning Conflict Point',
            'action': 'Convert into Compact Mini-Roundabout & Prune Obscuring Sightline Vegetation',
            'expectedDrop': '-45% Right-Turn T-Bone Impacts',
            'fixPatch': {'junction_detail': 16},
        })

    if not prescriptions:
        prescriptions.append({
            'type': 'optimum',
            'icon': '🛡️',
            'hazard': 'Optimal Baseline Road Conditions',
            'action': 'Maintain Standard Highway Maintenance & High-Visibility Thermal Line Markings',
            'expectedDrop': 'Preserves Safe Council Baseline',
            'fixPatch': None,
        })
    return prescriptions


def _is_sqlite_path_writable(db_path: str) -> bool:
    """Verifies that both the parent directory and any existing SQLite file are writable."""
    abs_path = os.path.abspath(db_path)
    parent = os.path.dirname(abs_path)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        probe = os.path.join(parent, '.sqlite_write_probe')
        with open(probe, 'w', encoding='utf-8') as f:
            f.write('ok')
        os.remove(probe)
        if os.path.exists(abs_path) and not os.access(abs_path, os.W_OK):
            return False
        return True
    except OSError:
        return False


def _resolve_db_url() -> str:
    """Resolves SQLite or SQLAlchemy DB URL for local dev, Docker, Render, and HF Spaces."""
    env_url = os.environ.get('DATABASE_URL', '').strip()
    if env_url:
        return env_url

    candidates = []
    env_path = os.environ.get('DATABASE_PATH', '').strip()
    if env_path:
        candidates.append(env_path)
    if os.path.isdir('/data'):
        candidates.append('/data/collision_queries.db')
    candidates.append(os.path.join(ROOT_DIR, 'collision_queries.db'))
    candidates.append(os.path.join(ROOT_DIR, 'data', 'collision_queries.db'))
    candidates.append(os.path.join(tempfile.gettempdir(), 'collision_queries.db'))

    for candidate in candidates:
        if _is_sqlite_path_writable(candidate):
            return f'sqlite:///{os.path.abspath(candidate)}'

    return f"sqlite:///{os.path.join(tempfile.gettempdir(), 'collision_queries.db')}"


def initialize_app_data(force_retrain: bool = False):
    """Initializes STATS19 dataset, ML models, SHAP explainers, analytics cache, and SQLite DB."""
    global decoder, decoded_df, clean_df, prob_engine, db_manager
    global statistical_report, model_benchmark_results, eda_analytics_cache

    print("Initializing Flask REST Server Data & Pipeline...")

    decoder = Stats19Decoder(
        DATA_PATH,
        usecols=[
            'collision_index',
            'collision_severity',
            'weather_conditions',
            'light_conditions',
            'road_type',
            'junction_detail',
            'speed_limit',
            'number_of_vehicles',
            'number_of_casualties',
        ],
    )
    decoded_df = decoder.decode()
    clean_df = decoder.get_clean_features_df()
    prob_engine = ProbabilisticRiskEngine(decoded_df)
    eda_analytics_cache = compute_eda_analytics(decoded_df)

    db_manager = DatabaseManager(_resolve_db_url())

    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(MODELS_DIR, exist_ok=True)

    chi_path = os.path.join(REPORTS_DIR, 'chi_square_report.json')
    benchmark_path = os.path.join(REPORTS_DIR, 'model_benchmark.json')

    if force_retrain or not os.path.exists(chi_path):
        statistical_report = run_full_statistical_analysis(clean_df)
        try:
            with open(chi_path, 'w', encoding='utf-8') as f:
                json.dump(statistical_report, f, indent=2)
        except OSError:
            pass
    else:
        try:
            with open(chi_path, 'r', encoding='utf-8') as f:
                statistical_report = json.load(f)
        except (OSError, json.JSONDecodeError):
            statistical_report = run_full_statistical_analysis(clean_df)

    all_models_present = all(
        os.path.exists(os.path.join(MODELS_DIR, f'{m_id}.joblib'))
        for m_id in MODEL_REGISTRY
    )
    preproc_exists = os.path.exists(os.path.join(MODELS_DIR, 'preprocessor.joblib'))
    bg_exists = os.path.exists(os.path.join(MODELS_DIR, 'shap_background.joblib'))

    if force_retrain or not (all_models_present and preproc_exists and bg_exists and os.path.exists(benchmark_path)):
        trainer = AccidentSeverityModelTrainer(DATA_PATH)
        model_benchmark_results = trainer.train_and_evaluate_all()
        trainer.save_artifacts(MODELS_DIR)
        with open(benchmark_path, 'w', encoding='utf-8') as f:
            json.dump(model_benchmark_results, f, indent=2)
    else:
        with open(benchmark_path, 'r', encoding='utf-8') as f:
            model_benchmark_results = json.load(f)

    # Ensure benchmark file matches our trained model set
    if not force_retrain and 'Random Forest' not in (model_benchmark_results or {}):
        trainer = AccidentSeverityModelTrainer(DATA_PATH)
        model_benchmark_results = trainer.train_and_evaluate_all()
        trainer.save_artifacts(MODELS_DIR)
        with open(benchmark_path, 'w', encoding='utf-8') as f:
            json.dump(model_benchmark_results, f, indent=2)

    _load_models_and_explainers()
    gc.collect()
    print(f"Flask Server Initialization Complete! Loaded {len(loaded_models)} ML Classifiers & SHAP Explainers.")


_init_lock = threading.Lock()


def _ensure_initialized():
    if decoder is None:
        with _init_lock:
            if decoder is None:
                initialize_app_data()


# ==============================================================================
# Static Pages & Health Check
# ==============================================================================

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/admin')
@app.route('/admin/')
def admin_portal():
    return send_from_directory(app.static_folder, 'admin.html')


@app.route('/reports/visualizations/<path:filename>')
def serve_visualization(filename):
    viz_dir = os.path.join(REPORTS_DIR, 'visualizations')
    return send_from_directory(viz_dir, filename)


@app.route('/api/health', methods=['GET'])
def health():
    _ensure_initialized()
    db_status = db_manager.health_check()
    best_id = select_best_serving_model_id()
    return jsonify({
        'status': 'ok',
        'database': {'connected': db_status.get('connected', True)},
        'dataset_records': int(len(decoded_df)) if decoded_df is not None else 0,
        'loaded_models': list(loaded_models.keys()),
        'shap_explainers_ready': list(explainability_engines.keys()),
        'default_model_id': best_id,
        'default_model_label': MODEL_REGISTRY.get(best_id, {}).get('label', best_id),
    })


# ==============================================================================
# Road Safety Officer Authentication Endpoints (Sign-In Only; No Public Signup)
# ==============================================================================

@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    officer_id = str(data.get('officer_id') or '').strip().upper()
    password = str(data.get('password') or '')

    if not officer_id or not password:
        return jsonify({'error': 'Officer ID and password are required.'}), 400

    user, reason = db_manager.authenticate_officer(officer_id, password)
    if reason == 'forbidden':
        return jsonify({
            'error': 'Officer credentials required. Please sign in through the Admin Portal.'
        }), 403
    if reason == 'inactive':
        return jsonify({
            'error': 'Your officer account is deactivated. Please contact your System Administrator.'
        }), 403
    if not user:
        return jsonify({'error': 'Invalid Officer ID or password.'}), 401

    token = issue_auth_token(user)
    resp = jsonify({'message': 'Authenticated successfully.', 'token': token, 'user': user})
    resp.set_cookie('session_token', token, httponly=True, samesite='Lax', max_age=86400)
    return resp, 200


@app.route('/api/auth/register', methods=['POST'])
def auth_register():
    """Public / customer / self-registration is strictly disabled."""
    return jsonify({
        'error': 'Public registration is disabled. Only an Administrator may register Road Safety Officers.'
    }), 403


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    resp = jsonify({'message': 'Logged out successfully.'})
    resp.delete_cookie('session_token')
    return resp, 200


@app.route('/api/auth/me', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def auth_me():
    _ensure_initialized()
    return jsonify({'authenticated': True, 'user': g.current_user}), 200


# ==============================================================================
# Admin Authentication & Road Safety Officer Provisioning Endpoints
# ==============================================================================

@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    identifier = str(data.get('identifier') or data.get('email') or data.get('officer_id') or '').strip()
    password = str(data.get('password') or '')

    if not identifier or not password:
        return jsonify({'error': 'Admin ID or email and password are required.'}), 400

    user, reason = db_manager.authenticate_admin(identifier, password)
    if reason == 'forbidden':
        return jsonify({'error': 'Administrator role required. Officers cannot access Admin tools.'}), 403
    if reason == 'inactive':
        return jsonify({'error': 'Administrator account is deactivated.'}), 403
    if not user:
        return jsonify({'error': 'Invalid administrator credentials.'}), 401

    token = issue_auth_token(user)
    resp = jsonify({'message': 'Administrator authenticated successfully.', 'token': token, 'user': user})
    resp.set_cookie('admin_session_token', token, httponly=True, samesite='Lax', max_age=86400)
    return resp, 200


@app.route('/api/admin/logout', methods=['POST'])
def admin_logout():
    resp = jsonify({'message': 'Admin logged out successfully.'})
    resp.delete_cookie('admin_session_token')
    return resp, 200


@app.route('/api/admin/me', methods=['GET'])
@require_roles(*ADMIN_ROLES)
def admin_me():
    _ensure_initialized()
    return jsonify({'authenticated': True, 'user': g.current_user}), 200


@app.route('/api/admin/officers', methods=['GET'])
@require_roles(*ADMIN_ROLES)
def admin_list_officers():
    _ensure_initialized()
    return jsonify({
        'officers': db_manager.list_officers(),
        'stats': db_manager.get_admin_stats(),
    }), 200


@app.route('/api/admin/officers', methods=['POST'])
@require_roles(*ADMIN_ROLES)
def admin_create_officer():
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    try:
        officer = db_manager.register_officer(data)
    except ValueError as exc:
        msg = str(exc)
        status = 409 if 'already' in msg.lower() else 400
        return jsonify({'error': msg}), status
    return jsonify({
        'message': f"Road Safety Officer '{officer['officer_id']}' registered successfully.",
        'officer': officer,
    }), 201


@app.route('/api/admin/officers/<int:user_id>', methods=['PUT'])
@require_roles(*ADMIN_ROLES)
def admin_update_officer(user_id: int):
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    try:
        officer = db_manager.update_officer(user_id, data)
    except LookupError as exc:
        return jsonify({'error': str(exc)}), 404
    except ValueError as exc:
        msg = str(exc)
        status = 409 if 'already' in msg.lower() else 400
        return jsonify({'error': msg}), status
    return jsonify({'message': 'Officer details updated.', 'officer': officer}), 200


@app.route('/api/admin/officers/<int:user_id>/status', methods=['PATCH'])
@require_roles(*ADMIN_ROLES)
def admin_toggle_officer_status(user_id: int):
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    if 'is_active' not in data or not isinstance(data['is_active'], bool):
        return jsonify({'error': "Boolean field 'is_active' is required."}), 400
    try:
        officer = db_manager.set_officer_status(user_id, data['is_active'])
    except LookupError as exc:
        return jsonify({'error': str(exc)}), 404
    state_lbl = 'activated' if officer['is_active'] else 'deactivated'
    return jsonify({'message': f"Officer '{officer['officer_id']}' {state_lbl}.", 'officer': officer}), 200


@app.route('/api/admin/officers/<int:user_id>/reset-password', methods=['POST'])
@require_roles(*ADMIN_ROLES)
def admin_reset_officer_password(user_id: int):
    _ensure_initialized()
    data = request.get_json(silent=True) or {}
    new_password = str(data.get('password') or '')
    try:
        officer = db_manager.reset_officer_password(user_id, new_password)
    except LookupError as exc:
        return jsonify({'error': str(exc)}), 404
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify({
        'message': f"Password reset successfully for Officer '{officer['officer_id']}'.",
        'officer': officer,
    }), 200


# ==============================================================================
# Lookups, Risk Evaluator & SHAP/Bayesian Explainability
# ==============================================================================

def _active_lookup_items(lookup_dict: Dict[int, str], column: str):
    active_codes = None
    if clean_df is not None and column in clean_df.columns:
        active_codes = {int(v) for v in clean_df[column].dropna().unique()}
    items = []
    for k, v in lookup_dict.items():
        if k == -1:
            continue
        if active_codes is not None and k not in active_codes:
            continue
        items.append({'code': k, 'label': v})
    return items or [{'code': k, 'label': v} for k, v in lookup_dict.items() if k != -1]


@app.route('/api/collisions/lookups', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_lookups():
    """Returns STATS19 dictionary lookup tables and trained ML models for input forms."""
    _ensure_initialized()
    speed_vals = (
        sorted({int(v) for v in clean_df['speed_limit'].dropna().unique() if int(v) in VALID_SPEED_LIMITS})
        if clean_df is not None else sorted(VALID_SPEED_LIMITS)
    )
    best_id = select_best_serving_model_id()
    return jsonify({
        'weather': _active_lookup_items(WEATHER_LOOKUP, 'weather_conditions'),
        'light': _active_lookup_items(LIGHT_LOOKUP, 'light_conditions'),
        'road_type': _active_lookup_items(ROAD_TYPE_LOOKUP, 'road_type'),
        'junction_detail': _active_lookup_items(JUNCTION_DETAIL_LOOKUP, 'junction_detail'),
        'speed_limits': speed_vals or sorted(VALID_SPEED_LIMITS),
        'models': [{'id': k, 'label': meta['label']} for k, meta in MODEL_REGISTRY.items()],
        'default_model_id': best_id,
        'default_model_label': MODEL_REGISTRY.get(best_id, {}).get('label', best_id),
        'selection_mode': 'auto_benchmark',
    })


def _parse_int_field(data: Dict[str, Any], field: str, valid_set: set, default_val: Optional[int] = None) -> int:
    if field not in data or data[field] is None or data[field] == '':
        if default_val is not None:
            return default_val
        raise ValueError(f"Missing required field '{field}'.")
    raw = data[field]
    try:
        val = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid value '{raw}' for field '{field}': expected integer code.")
    if val not in valid_set:
        raise ValueError(f"Invalid value '{val}' for field '{field}': not in official STATS19 domain {sorted(valid_set)}.")
    return val


@app.route('/api/collisions/risk', methods=['POST'])
@require_roles(*OFFICER_ROLES)
def predict_risk():
    """Evaluates severity risk using trained ML models, real STATS19 evidence, SHAP & Bayes."""
    _ensure_initialized()
    data = request.get_json(silent=True) or {}

    try:
        road_type = _parse_int_field(data, 'road_type', VALID_ROAD_TYPES)
        junction_detail = _parse_int_field(data, 'junction_detail', VALID_JUNCTIONS)
        weather_conditions = _parse_int_field(data, 'weather_conditions', VALID_WEATHERS)
        light_conditions = _parse_int_field(data, 'light_conditions', VALID_LIGHTS)
        speed_limit = _parse_int_field(data, 'speed_limit', VALID_SPEED_LIMITS, default_val=30)
    except ValueError as err:
        return jsonify({'error': str(err)}), 400

    raw_model_id = str(data.get('model_id') or '').strip().lower()
    if not raw_model_id or raw_model_id == 'auto':
        chosen_model_id = select_best_serving_model_id()
    else:
        chosen_model_id = raw_model_id

    if chosen_model_id not in MODEL_REGISTRY:
        return jsonify({
            'error': f"Invalid value '{chosen_model_id}' for field 'model_id'. Choose from {list(MODEL_REGISTRY.keys())} or 'auto'."
        }), 400

    active_model = loaded_models.get(chosen_model_id, serving_model)
    active_model_name = MODEL_REGISTRY[chosen_model_id]['label']

    input_dict = {
        'road_type': road_type,
        'weather_conditions': weather_conditions,
        'light_conditions': light_conditions,
        'junction_detail': junction_detail,
        'speed_limit': speed_limit,
    }

    # 1. Machine Learning Prediction Probability using trained STATS19 artifact
    feature_cols = ['road_type', 'weather_conditions', 'light_conditions', 'junction_detail', 'speed_limit']
    input_df = pd.DataFrame([input_dict])[feature_cols]
    proc_X = preprocessor.transform(input_df)
    ml_prob_severe = float(active_model.predict_proba(proc_X)[0, 1])
    ml_prob_percent = float(round(ml_prob_severe * 100, 2))

    if ml_prob_percent < 22:
        risk_category, color = 'Low Risk', '#2E7D56'
    elif ml_prob_percent < 36:
        risk_category, color = 'Moderate Risk', '#B5742A'
    elif ml_prob_percent < 55:
        risk_category, color = 'High Risk', '#D97757'
    else:
        risk_category, color = 'Critical Risk', '#C24134'

    # 2. Historical STATS19 Evidence & Bayesian Conditional Risk Multipliers
    evidence = prob_engine.get_historical_evidence(input_dict)
    prior_p = evidence.get('overall_prior_p_severe', 0.2624) or 0.2624
    model_risk_multiplier = round(ml_prob_severe / prior_p, 2)

    # 3. Real SHAP + Bayesian Risk Explainability
    explainer = (
        explainability_engines.get(chosen_model_id)
        or explainability_engines.get(serving_model_id)
        or next(iter(explainability_engines.values()), None)
    )
    explain_factors = explainer.explain_prediction(input_dict, bayesian_evidence=evidence)
    explanation_summary = explainer.build_explanation_summary(
        ml_prob_percent, evidence, explain_factors, active_model_name
    )

    # 4. Engineering Safety Prescriptions
    prescriptions = build_council_prescriptions(input_dict)

    road_label = ROAD_TYPE_LOOKUP.get(road_type, f"Code {road_type}")
    junction_label = JUNCTION_DETAIL_LOOKUP.get(junction_detail, f"Code {junction_detail}")
    weather_label = WEATHER_LOOKUP.get(weather_conditions, f"Code {weather_conditions}")
    light_label = LIGHT_LOOKUP.get(light_conditions, f"Code {light_conditions}")

    current_user = getattr(g, 'current_user', {}) or {}
    db_entry = db_manager.log_query({
        'road_type': road_type,
        'road_type_label': road_label,
        'junction_detail': junction_detail,
        'junction_label': junction_label,
        'weather_conditions': weather_conditions,
        'weather_label': weather_label,
        'light_conditions': light_conditions,
        'light_label': light_label,
        'speed_limit': speed_limit,
        'predicted_risk_score': ml_prob_severe,
        'predicted_risk_score_percent': ml_prob_percent,
        'risk_category': risk_category,
        'historical_matches': evidence['total_historical_collisions'],
        'historical_severe_count': evidence['severe_collisions_count'],
        'historical_severe_rate': evidence['historical_p_severe_percent'],
        'bayesian_risk_multiplier': model_risk_multiplier,
        'match_level': evidence['match_level'],
        'serving_model_name': active_model_name,
        'client_ip': request.remote_addr or '127.0.0.1',
        'officer_id': current_user.get('officer_id', ''),
        'user_email': current_user.get('email', 'unknown'),
        'user_role': current_user.get('role', 'officer'),
    })

    return jsonify({
        'query_id': db_entry.id,
        'serving_model_name': active_model_name,
        'model_id': chosen_model_id,
        'predicted_severe_probability': round(ml_prob_severe, 4),
        'predicted_risk_score_percent': ml_prob_percent,
        'risk_multiplier': model_risk_multiplier,
        'risk_category': risk_category,
        'risk_color': color,
        'decoded_conditions': {
            'road_type': road_label,
            'junction_detail': junction_label,
            'weather_condition': weather_label,
            'light_condition': light_label,
            'speed_limit': f"{speed_limit} mph",
        },
        'historical_evidence': evidence,
        'risk_explainability_factors': explain_factors,
        'explanation_summary': explanation_summary,
        'council_interventions': prescriptions,
    }), 200


# ==============================================================================
# Analytics, Shortlist, CSV Exports, Retraining & SQL Audit Logs
# ==============================================================================

@app.route('/api/collisions/shortlist', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_shortlist():
    _ensure_initialized()
    k = max(1, min(50, request.args.get('k', default=25, type=int)))
    shortlist = prob_engine.generate_prioritized_shortlist(top_k=k)
    return jsonify({
        'council_budget_interventions_k': k,
        'prioritized_shortlist': shortlist,
    })


@app.route('/api/collisions/shortlist/csv', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def export_shortlist_csv():
    """Officer-only endpoint exporting Top-K prioritized interventions as downloadable CSV."""
    _ensure_initialized()
    k = max(1, min(50, request.args.get('k', default=25, type=int)))
    shortlist = prob_engine.generate_prioritized_shortlist(top_k=k)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'Rank', 'Road Type', 'Weather Condition', 'Light Condition',
        'Speed Limit', 'Total Historical Collisions', 'Severe Collisions Count',
        'Severe Risk Rate (%)', 'Risk Multiplier'
    ])
    for item in shortlist:
        writer.writerow([
            item['rank'], item['road_type'], item['weather_condition'],
            item['light_condition'], item['speed_limit'], item['total_collisions'],
            item['severe_collisions'], item['severe_risk_rate_percent'], item['risk_multiplier'],
        ])

    return Response(
        buf.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=council_priority_shortlist_K{k}.csv'},
    )


@app.route('/api/collisions/eda', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_eda_analytics():
    _ensure_initialized()
    return jsonify(eda_analytics_cache)


@app.route('/api/collisions/chi-square', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_chi_square():
    _ensure_initialized()
    return jsonify(statistical_report)


@app.route('/api/collisions/models', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_models_benchmark():
    _ensure_initialized()
    return jsonify({
        'models_evaluations': model_benchmark_results,
        'metrics_explained': {
            'precision_at_k': 'Fraction of top-K predicted interventions that are actual severe collisions.',
            'recall_at_k': 'Fraction of total actual severe collisions captured in top-K interventions.',
            'bootstrapped_ci95': '95% Confidence Interval computed via 1,000 bootstrap iterations.',
        },
    })


@app.route('/api/models/retrain', methods=['POST'])
@require_roles(*OFFICER_ROLES)
def retrain_models():
    """Officer/Admin endpoint to retrain LR, RF, DT, and XGBoost on STATS19 records."""
    initialize_app_data(force_retrain=True)
    # Also refresh Matplotlib EDA plots cleanly
    from src.visualization import DataVisualizationEngine
    viz_engine = DataVisualizationEngine(decoded_df)
    viz_engine.generate_all_visualizations()
    return jsonify({
        'message': 'All models retrained on STATS19 records and serialized successfully.',
        'models_evaluations': model_benchmark_results,
    }), 200


@app.route('/api/collisions/history', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def get_query_history():
    """Officer-only endpoint returning real SQLite query audit logs."""
    _ensure_initialized()
    limit = max(1, min(200, request.args.get('limit', default=50, type=int)))
    logs = db_manager.get_recent_logs(limit=limit)
    return jsonify({'total_logged_queries': len(logs), 'query_logs': logs})


@app.route('/api/collisions/history/csv', methods=['GET'])
@require_roles(*OFFICER_ROLES)
def export_query_history_csv():
    """Officer-only endpoint exporting SQLite query audit logs to CSV."""
    _ensure_initialized()
    limit = max(1, min(500, request.args.get('limit', default=200, type=int)))
    logs = db_manager.get_recent_logs(limit=limit)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'ID', 'Timestamp', 'Officer ID', 'User Email', 'User Role', 'Serving Model',
        'Road Type', 'Junction', 'Weather', 'Light', 'Speed Limit',
        'Predicted Risk (%)', 'Bayesian Multiplier', 'Risk Category', 'Historical Matches'
    ])
    for log in logs:
        writer.writerow([
            log['id'], log['timestamp'], log.get('officer_id', ''), log.get('user_email', ''),
            log.get('user_role', ''), log['serving_model_name'], log['road_type_label'],
            log['junction_label'], log['weather_label'], log['light_label'], log['speed_limit'],
            log['predicted_risk_score_percent'], log.get('bayesian_risk_multiplier', 1.0),
            log['risk_category'], log['historical_matches'],
        ])

    return Response(
        buf.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=sql_audit_query_logs.csv'},
    )


if os.environ.get('INIT_ON_IMPORT', '0').strip() == '1':
    initialize_app_data()


if __name__ == '__main__':
    initialize_app_data()
    port = int(os.environ.get('PORT', '5000'))
    print(f"Starting Flask REST Server on http://127.0.0.1:{port} ...")
    app.run(host='0.0.0.0', port=port, debug=False)
