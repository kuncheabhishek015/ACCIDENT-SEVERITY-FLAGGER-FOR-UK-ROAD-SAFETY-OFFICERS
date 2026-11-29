"""
Machine Learning Model Training & Comparison Engine
Trains, tunes, and compares 4 Machine Learning models (Logistic Regression, Random Forest,
Decision Tree, XGBoost) alongside 2 Non-ML baselines using actual DfT STATS19 records,
handling class imbalance and saving serialized artifacts and SHAP backgrounds.
"""

import os
import joblib
import pandas as pd
import numpy as np
from typing import Dict, Any, Tuple

from sklearn.model_selection import train_test_split
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from xgboost import XGBClassifier

from src.decoder import Stats19Decoder
from src.baselines import MajorityClassBaseline, GroupByRoadTypeBaseline
from src.metrics_evaluation import evaluate_model_performance


class AccidentSeverityModelTrainer:
    """Trains and compares classification models for UK road collision severity prediction."""

    def __init__(self, data_path: str):
        self.data_path = data_path
        self.df = None
        self.X_train = None
        self.X_test = None
        self.y_train = None
        self.y_test = None
        self.preprocessor = None
        self.shap_background = None
        self.trained_models = {}
        self.evaluation_results = {}

    def prepare_data(self) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
        """Loads STATS19 data, decodes target, and splits into stratified train/test sets."""
        decoder = Stats19Decoder(self.data_path)
        self.df = decoder.get_clean_features_df()

        feature_cols = ['road_type', 'weather_conditions', 'light_conditions', 'junction_detail', 'speed_limit']
        clean_df = self.df.dropna(subset=feature_cols + ['is_severe']).copy()

        X = clean_df[feature_cols]
        y = clean_df['is_severe']

        self.X_train, self.X_test, self.y_train, self.y_test = train_test_split(
            X, y, test_size=0.20, random_state=42, stratify=y
        )

        categorical_features = ['road_type', 'weather_conditions', 'light_conditions', 'junction_detail']
        numerical_features = ['speed_limit']

        self.preprocessor = ColumnTransformer(
            transformers=[
                ('cat', OneHotEncoder(handle_unknown='ignore', sparse_output=False), categorical_features),
                ('num', StandardScaler(), numerical_features)
            ]
        )

        return self.X_train, self.X_test, self.y_train, self.y_test

    def _fit_and_eval(self, name: str, model, X_train_proc: np.ndarray, X_test_proc: np.ndarray):
        """Fits a model, stores it, and computes evaluation + Precision@K metrics."""
        model.fit(X_train_proc, self.y_train)
        probs = model.predict_proba(X_test_proc)[:, 1]
        preds = (probs >= 0.5).astype(int)
        self.trained_models[name] = model
        self.evaluation_results[name] = evaluate_model_performance(
            name, self.y_test.values, preds, probs
        )

    def train_and_evaluate_all(self) -> Dict[str, Any]:
        """Trains 2 Non-ML Baselines + 4 ML models (LR, RF, DT, XGBoost) and benchmarks them."""
        if self.X_train is None:
            self.prepare_data()

        self.trained_models = {}
        self.evaluation_results = {}

        # 1. Non-ML Baseline 1: Majority Class
        b1 = MajorityClassBaseline()
        b1.fit(self.X_train, self.y_train)
        self.evaluation_results['Baseline 1: Majority Class'] = evaluate_model_performance(
            'Baseline 1: Majority Class',
            self.y_test.values,
            b1.predict(self.X_test),
            b1.predict_proba(self.X_test)[:, 1]
        )

        # 2. Non-ML Baseline 2: Group-By Road Type
        b2 = GroupByRoadTypeBaseline()
        b2.fit(self.X_train, self.y_train)
        self.evaluation_results['Baseline 2: Group-By Road Type'] = evaluate_model_performance(
            'Baseline 2: Group-By Road Type',
            self.y_test.values,
            b2.predict(self.X_test),
            b2.predict_proba(self.X_test)[:, 1]
        )

        # Preprocess features for ML models
        X_train_proc = self.preprocessor.fit_transform(self.X_train)
        X_test_proc = self.preprocessor.transform(self.X_test)

        # Save representative background sample for real-time SHAP explainability
        rng = np.random.default_rng(42)
        bg_size = min(200, len(X_train_proc))
        bg_idx = rng.choice(len(X_train_proc), size=bg_size, replace=False)
        self.shap_background = X_train_proc[bg_idx]

        # Compute exact class imbalance ratio for XGBoost scale_pos_weight
        neg_count = float((self.y_train == 0).sum())
        pos_count = max(float((self.y_train == 1).sum()), 1.0)
        scale_pos_weight = neg_count / pos_count

        # 3. Logistic Regression (Balanced)
        lr = LogisticRegression(class_weight='balanced', max_iter=1000, random_state=42)
        self._fit_and_eval('Logistic Regression', lr, X_train_proc, X_test_proc)

        # 4. Random Forest (Balanced Ensemble)
        rf = RandomForestClassifier(
            n_estimators=120,
            max_depth=12,
            min_samples_leaf=5,
            class_weight='balanced',
            random_state=42,
            n_jobs=1
        )
        self._fit_and_eval('Random Forest', rf, X_train_proc, X_test_proc)

        # 5. Decision Tree (Balanced Depth=8)
        dt = DecisionTreeClassifier(class_weight='balanced', max_depth=8, random_state=42)
        self._fit_and_eval('Decision Tree', dt, X_train_proc, X_test_proc)

        # 6. XGBoost Classifier (Imbalance Weighted)
        xgb = XGBClassifier(
            n_estimators=150,
            max_depth=5,
            learning_rate=0.08,
            subsample=0.85,
            colsample_bytree=0.85,
            scale_pos_weight=scale_pos_weight,
            eval_metric='logloss',
            random_state=42,
            n_jobs=1
        )
        self._fit_and_eval('XGBoost', xgb, X_train_proc, X_test_proc)

        return self.evaluation_results

    def save_artifacts(self, output_dir: str = 'models_saved'):
        """Saves trained preprocessor, SHAP background sample, and all ML models to disk."""
        os.makedirs(output_dir, exist_ok=True)
        joblib.dump(self.preprocessor, os.path.join(output_dir, 'preprocessor.joblib'))
        if self.shap_background is not None:
            joblib.dump(self.shap_background, os.path.join(output_dir, 'shap_background.joblib'))

        for name, model in self.trained_models.items():
            filename = name.lower().replace(' ', '_') + '.joblib'
            joblib.dump(model, os.path.join(output_dir, filename))

        print(f"Saved preprocessor and {len(self.trained_models)} models to {output_dir}/")


if __name__ == '__main__':
    trainer = AccidentSeverityModelTrainer('dft-road-casualty-statistics-collision-2025.csv')
    results = trainer.train_and_evaluate_all()
    trainer.save_artifacts()
    
    print("\n--- MODEL COMPARISON BENCHMARK ---")
    for model_name, res in results.items():
        p25 = res['metrics_at_k']['K_25']['precision_at_k_percent']
        r25 = res['metrics_at_k']['K_25']['recall_at_k_percent']
        print(f"{model_name:<30} | AUC: {res['roc_auc']:.4f} | Precision@25: {p25:.1f}% | Recall@25: {r25:.2f}%")
