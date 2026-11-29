"""
Unit & Integration Tests for Trained STATS19 ML Models (Logistic Regression,
Random Forest, Decision Tree, XGBoost), SHAP ExplainabilityEngine, and
Bayesian ProbabilisticRiskEngine.
"""

import os
import json
import joblib
import pandas as pd
import pytest

from src.decoder import Stats19Decoder
from src.probabilistic_engine import ProbabilisticRiskEngine
from src.explainability import ExplainabilityEngine
from src.model_trainer import AccidentSeverityModelTrainer

MODELS_DIR = "models_saved"
DATA_PATH = "dft-road-casualty-statistics-collision-2025.csv"
FEATURE_COLS = ["road_type", "weather_conditions", "light_conditions", "junction_detail", "speed_limit"]


def test_saved_artifacts_and_all_four_models_predict():
    required_files = [
        "preprocessor.joblib",
        "shap_background.joblib",
        "logistic_regression.joblib",
        "random_forest.joblib",
        "decision_tree.joblib",
        "xgboost.joblib",
    ]
    for fname in required_files:
        assert os.path.exists(os.path.join(MODELS_DIR, fname)), f"Missing model artifact: {fname}"

    preprocessor = joblib.load(os.path.join(MODELS_DIR, "preprocessor.joblib"))
    background = joblib.load(os.path.join(MODELS_DIR, "shap_background.joblib"))
    sample_input = {
        "road_type": 6,
        "weather_conditions": 2,
        "light_conditions": 6,
        "junction_detail": 13,
        "speed_limit": 60,
    }
    x_proc = preprocessor.transform(pd.DataFrame([sample_input])[FEATURE_COLS])

    decoder = Stats19Decoder(DATA_PATH)
    decoded_df = decoder.decode()
    prob_engine = ProbabilisticRiskEngine(decoded_df)
    evidence = prob_engine.get_historical_evidence(sample_input)

    assert "bayesian_breakdown" in evidence
    assert len(evidence["bayesian_breakdown"]["factors"]) == 5

    for model_file in ["logistic_regression.joblib", "random_forest.joblib", "decision_tree.joblib", "xgboost.joblib"]:
        model = joblib.load(os.path.join(MODELS_DIR, model_file))
        prob = float(model.predict_proba(x_proc)[0][1])
        assert 0.0 <= prob <= 1.0

        explainer = ExplainabilityEngine(preprocessor, model, background_data=background)
        factors = explainer.explain_prediction(sample_input, bayesian_evidence=evidence)
        assert len(factors) == 5
        factor_keys = {f["factor_key"] for f in factors}
        assert factor_keys == set(FEATURE_COLS)
        for item in factors:
            assert "explainer_method" in item
            assert "SHAP" in item["explainer_method"]
            assert "bayesian_multiplier" in item
            assert isinstance(item["impact_score"], float)
            assert len(item["explanation"]) > 10

        summary = explainer.build_explanation_summary(
            ml_prob_percent=round(prob * 100, 2),
            evidence=evidence,
            contributions=factors,
            model_name=model_file,
        )
        assert "STATS19" in summary
        assert len(summary) > 40


def test_probabilistic_engine_exact_fallback_and_prior():
    decoder = Stats19Decoder(DATA_PATH)
    decoded_df = decoder.decode()
    engine = ProbabilisticRiskEngine(decoded_df)

    # Known exact 5-factor combination present in 2025 CSV
    exact = engine.get_historical_evidence({
        "road_type": 6,
        "junction_detail": 0,
        "weather_conditions": 1,
        "light_conditions": 1,
        "speed_limit": 30,
    })
    assert exact["match_level"] == "exact_5_factor"
    assert exact["total_historical_collisions"] > 0

    # Rare/absent combination falls back to broad_3_factor or global_prior
    fallback = engine.get_historical_evidence({
        "road_type": 2,
        "junction_detail": 17,
        "weather_conditions": 6,
        "light_conditions": 5,
        "speed_limit": 70,
    })
    assert fallback["match_level"] in ("broad_3_factor", "global_prior")
    assert fallback["risk_multiplier"] > 0

    shortlist = engine.generate_prioritized_shortlist(top_k=10)
    assert len(shortlist) == 10
    assert shortlist[0]["rank"] == 1
    assert shortlist[0]["severe_risk_rate_percent"] >= shortlist[9]["severe_risk_rate_percent"]


def test_benchmark_report_contains_all_models_and_k_tiers():
    assert os.path.exists("reports/model_benchmark.json")
    with open("reports/model_benchmark.json", "r", encoding="utf-8") as f:
        bench = json.load(f)

    expected_models = [
        "Baseline 1: Majority Class",
        "Baseline 2: Group-By Road Type",
        "Logistic Regression",
        "Random Forest",
        "Decision Tree",
        "XGBoost",
    ]
    for name in expected_models:
        assert name in bench, f"Missing benchmark for {name}"
        entry = bench[name]
        assert 0.0 <= entry["roc_auc"] <= 1.0
        for k_key in ("K_20", "K_25", "K_30"):
            assert k_key in entry["metrics_at_k"]
            assert len(entry["metrics_at_k"][k_key]["precision_at_k_ci95"]) == 2
            assert len(entry["metrics_at_k"][k_key]["recall_at_k_ci95"]) == 2
