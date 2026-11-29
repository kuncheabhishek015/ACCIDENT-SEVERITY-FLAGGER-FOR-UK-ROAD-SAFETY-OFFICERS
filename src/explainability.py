"""
Real SHAP & Bayesian Risk Explainability Engine
Computes genuine Shapley Additive exPlanations (LinearExplainer / TreeExplainer)
grouped cleanly by human-readable UK STATS19 conditions, combined with Bayesian
relative risk calculations and natural-language safety rationales.
"""

import numpy as np
import pandas as pd
import shap
from typing import Dict, Any, List, Optional

from src.decoder import (
    WEATHER_LOOKUP,
    LIGHT_LOOKUP,
    ROAD_TYPE_LOOKUP,
    JUNCTION_DETAIL_LOOKUP,
)


class ExplainabilityEngine:
    """Computes authentic local SHAP attributions + Bayesian risk explanations."""

    def __init__(self, preprocessor, model, background_data: Optional[np.ndarray] = None):
        self.preprocessor = preprocessor
        self.model = model
        self.background_data = background_data
        self._explainer = None
        self._explainer_type = "fallback"
        self._init_shap_explainer()

    def _get_feature_names(self) -> List[str]:
        cat_encoder = self.preprocessor.named_transformers_['cat']
        cat_names = list(
            cat_encoder.get_feature_names_out(
                ['road_type', 'weather_conditions', 'light_conditions', 'junction_detail']
            )
        )
        return cat_names + ['speed_limit']

    def _get_background_matrix(self) -> np.ndarray:
        if self.background_data is not None and len(self.background_data) > 0:
            return self.background_data[:100]
        # Representative synthetic baseline row at modal UK collision defaults
        default_df = pd.DataFrame([{
            'road_type': 6,
            'weather_conditions': 1,
            'light_conditions': 1,
            'junction_detail': 0,
            'speed_limit': 30,
        }])
        return self.preprocessor.transform(default_df)

    def _init_shap_explainer(self):
        """Initializes real SHAP LinearExplainer or TreeExplainer based on model family."""
        bg = self._get_background_matrix()
        model_cls = type(self.model).__name__
        try:
            if hasattr(self.model, 'coef_') and 'Logistic' in model_cls:
                self._explainer = shap.LinearExplainer(self.model, bg)
                self._explainer_type = "SHAP LinearExplainer"
            elif any(k in model_cls for k in ('Tree', 'Forest', 'XGB', 'GradientBoosting')):
                # Use model-output log-odds / margin or interventional TreeExplainer
                if 'Forest' in model_cls or 'DecisionTree' in model_cls:
                    self._explainer = shap.TreeExplainer(
                        self.model, data=bg, feature_perturbation="interventional", model_output="probability"
                    )
                else:
                    self._explainer = shap.TreeExplainer(self.model)
                self._explainer_type = f"SHAP TreeExplainer ({model_cls})"
        except Exception:
            self._explainer = None
            self._explainer_type = "Coefficient / Permutation Fallback"

    @staticmethod
    def _extract_positive_class_shap(shap_vals) -> np.ndarray:
        """Normalizes SHAP output shapes across binary classifiers to a 1D vector."""
        if isinstance(shap_vals, list):
            # [class_0_array, class_1_array]
            arr = np.asarray(shap_vals[-1])
            return arr[0] if arr.ndim == 2 else arr.ravel()
        arr = np.asarray(shap_vals)
        if arr.ndim == 3:
            # (samples, features, classes) -> take positive class (index 1)
            return arr[0, :, -1]
        if arr.ndim == 2:
            return arr[0]
        return arr.ravel()

    @staticmethod
    def _group_description(group_key: str, input_dict: Dict[str, Any]) -> str:
        if group_key == 'road_type':
            code = int(input_dict.get('road_type', 6))
            return f"Road Type: {ROAD_TYPE_LOOKUP.get(code, f'Code {code}')}"
        if group_key == 'junction_detail':
            code = int(input_dict.get('junction_detail', 0))
            return f"Junction: {JUNCTION_DETAIL_LOOKUP.get(code, f'Code {code}')}"
        if group_key == 'weather_conditions':
            code = int(input_dict.get('weather_conditions', 1))
            return f"Weather: {WEATHER_LOOKUP.get(code, f'Code {code}')}"
        if group_key == 'light_conditions':
            code = int(input_dict.get('light_conditions', 1))
            return f"Light: {LIGHT_LOOKUP.get(code, f'Code {code}')}"
        if group_key == 'speed_limit':
            return f"Speed Limit: {input_dict.get('speed_limit', 30)} mph"
        return group_key

    def explain_prediction(
        self,
        input_dict: Dict[str, Any],
        bayesian_evidence: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Calculates grouped per-factor local SHAP attributions and combines each factor
        with Bayesian relative-risk multipliers and human-readable reasoning.
        """
        input_df = pd.DataFrame([input_dict])
        proc_features = self.preprocessor.transform(input_df)
        all_feature_names = self._get_feature_names()

        if self._explainer is not None:
            raw_shap = self._explainer.shap_values(proc_features)
            phi_vec = self._extract_positive_class_shap(raw_shap)
            exp_val = self._explainer.expected_value
            if isinstance(exp_val, (list, np.ndarray)):
                base_val = float(np.asarray(exp_val).ravel()[-1])
            else:
                base_val = float(exp_val)
        else:
            base_val = 0.0
            if hasattr(self.model, 'coef_'):
                phi_vec = proc_features[0] * self.model.coef_[0]
            else:
                phi_vec = np.zeros(len(all_feature_names))

        # Group one-hot Shapley contributions into the 5 domain factors (exact additivity)
        grouped_phi: Dict[str, float] = {
            'road_type': 0.0,
            'junction_detail': 0.0,
            'weather_conditions': 0.0,
            'light_conditions': 0.0,
            'speed_limit': 0.0,
        }
        for name, phi in zip(all_feature_names, phi_vec):
            if name.startswith('road_type_'):
                grouped_phi['road_type'] += float(phi)
            elif name.startswith('junction_detail_'):
                grouped_phi['junction_detail'] += float(phi)
            elif name.startswith('weather_conditions_'):
                grouped_phi['weather_conditions'] += float(phi)
            elif name.startswith('light_conditions_'):
                grouped_phi['light_conditions'] += float(phi)
            elif name == 'speed_limit':
                grouped_phi['speed_limit'] += float(phi)

        bayes_factors = (
            (bayesian_evidence or {})
            .get('bayesian_breakdown', {})
            .get('factors', {})
        )

        contributions = []
        for group_key, shap_val in grouped_phi.items():
            bayes_info = bayes_factors.get(group_key, {})
            bayes_mult = bayes_info.get('risk_multiplier', 1.0)
            factor_rate = bayes_info.get('p_severe_percent')
            desc = self._group_description(group_key, input_dict)
            direction = 'Increases Risk' if shap_val >= 0 else 'Reduces Risk'

            rate_note = f"{factor_rate}% severe historically ({bayes_mult}x baseline)" if factor_rate is not None else f"{bayes_mult}x baseline"
            if shap_val > 0.005:
                narrative = f"SHAP raises severity risk ({shap_val:+.3f}); STATS19 empirical rate is {rate_note}."
            elif shap_val < -0.005:
                narrative = f"SHAP lowers severity risk ({shap_val:+.3f}); STATS19 empirical rate is {rate_note}."
            else:
                narrative = f"Minimal SHAP shift ({shap_val:+.3f}); STATS19 empirical rate is {rate_note}."

            contributions.append({
                'factor_key': group_key,
                'feature': desc,
                'raw_feature_key': group_key,
                'impact_score': float(round(shap_val, 4)),
                'bayesian_multiplier': bayes_mult,
                'historical_factor_rate_percent': factor_rate,
                'risk_direction': direction,
                'formatted_impact': f"{'+' if shap_val >= 0 else ''}{shap_val:.3f}",
                'explanation': narrative,
                'explainer_method': self._explainer_type,
                'base_value': float(round(base_val, 4)),
            })

        contributions.sort(key=lambda x: abs(x['impact_score']), reverse=True)
        return contributions

    def build_explanation_summary(
        self,
        ml_prob_percent: float,
        evidence: Dict[str, Any],
        contributions: List[Dict[str, Any]],
        model_name: str,
    ) -> str:
        """Synthesizes a concise human-readable safety explanation combining SHAP and Bayes."""
        top_inc = [c for c in contributions if c['impact_score'] > 0][:2]
        top_dec = [c for c in contributions if c['impact_score'] < 0][:1]
        inc_text = ", ".join(f"{c['feature']} ({c['formatted_impact']})" for c in top_inc) or "none above baseline"
        dec_text = f" Offsetting mitigation: {top_dec[0]['feature']} ({top_dec[0]['formatted_impact']})." if top_dec else ""
        prior_pct = round(evidence.get('overall_prior_p_severe', 0.2624) * 100, 2)
        mult = evidence.get('risk_multiplier', 1.0)
        hist_pct = evidence.get('historical_p_severe_percent', prior_pct)
        n_hist = evidence.get('total_historical_collisions', 0)
        match_desc = "exact 5-factor STATS19 matches" if evidence.get('match_level') == 'exact_5_factor' else "broad 3-factor STATS19 fallback matches"
        return (
            f"{model_name} estimates {ml_prob_percent:.2f}% severe casualty probability (vs. {prior_pct}% national baseline). "
            f"Using {self._explainer_type}, primary risk drivers are {inc_text}.{dec_text} "
            f"Empirical Bayesian evidence across {n_hist:,} {match_desc} shows {hist_pct}% severity ({mult}x baseline)."
        )


if __name__ == '__main__':
    print("SHAP & Bayesian Explainability Engine Loaded.")
