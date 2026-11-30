---
title: Accident Severity Flagger API
emoji: 🚦
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# Accident Severity Flagger for UK Road Safety Officers
**Academic Project Document — Project-I (Semester 1)**  
**Student Name**: Kunche Abhishek  
**GitHub Repository**: [kuncheabhishek015/ACCIDENT-SEVERITY-FLAGGER-FOR-UK-ROAD-SAFETY-OFFICERS](https://github.com/kuncheabhishek015/ACCIDENT-SEVERITY-FLAGGER-FOR-UK-ROAD-SAFETY-OFFICERS)  
**Live Application (Firebase)**: [https://mark999-143.web.app](https://mark999-143.web.app)  

---

## 📌 Problem Statement & Overview
Local council road safety officers in the UK operate under tight budget constraints, funding roughly **20–30 safety interventions per year** (such as speed cameras, junction redesigns, barriers, or street lighting). Without data-driven predictive tools, officers lack quantitative evidence to determine which specific road, junction, weather, and light conditions are most prone to producing serious or fatal collisions rather than minor ones.

This project delivers an **All-in-One Full-Stack Data Science & Software System** that:
1. Decodes one full year of official **DfT STATS19 collision data (101,525 records)**.
2. Conducts exploratory **Data Visualization** (Matplotlib & Seaborn distribution charts, risk heatmaps, speed limit risk curves).
3. Conducts rigorous **Mathematics of Probability & Statistical Independence Testing** ($\chi^2$, Cramér's V, Bayesian conditional probabilities).
4. Trains and evaluates **4 Machine Learning Classifiers** alongside **2 Non-ML Baselines** using budget-constrained **Precision@K** and **Recall@K** ($K \in \{20, 25, 30\}$) with **Bootstrapped 95% Confidence Intervals**.
5. Provides **SHAP & Bayesian Explainability** via the Flask REST API (`/api/collisions/risk`), alongside historical collision evidence and actionable council engineering prescriptions.
6. Enforces strict **Two-Role Access Control** (**System Administrator** on `/admin` and **Road Safety Officer** on `/`) with Werkzeug password hashing, signed tokens, and SQLite audit logging (`user_accounts` & `query_logs`).
7. Hosts the static UI on **Firebase Hosting (`https://mark999-143.web.app`)** connected to the local **Flask REST API (`http://127.0.0.1:5000`)**.

---

## 🔬 Core Academic Components

### 1. Mathematics of Probability & Statistics
- **Chi-Square Test of Independence ($\chi^2$)**:
  $$\chi^2 = \sum \frac{(O_{ij} - E_{ij})^2}{E_{ij}}$$
  - **Weather vs. Severity**: $\chi^2 = 321.55$, $p < 0.0001$, $df = 8$, Cramér's V = $0.0563$ (Statistically Significant).
  - **Light vs. Severity**: $\chi^2 = 340.38$, $p < 0.0001$, $df = 4$, Cramér's V = $0.0579$ (Statistically Significant).
- **Cramér's V Effect Size**:
  $$V = \sqrt{\frac{\chi^2}{N \cdot \min(r-1, c-1)}}$$
- **Bayesian Risk Multipliers**:
  $$R = \frac{P(\text{Severe} \mid \mathbf{X})}{P(\text{Severe})}$$

---

### 2. Machine Learning & Budget-Constrained Evaluation ($\text{Precision@K}$)
- **Models Implemented**:
  - Non-ML Baseline 1: Predict Majority Class
  - Non-ML Baseline 2: Group-by Road Type Majority Rate
  - Model 1: **Logistic Regression** (Balanced Class Weighting)
  - Model 2: **Random Forest Classifier** (Balanced Subsample Class Weighting)
  - Model 3: **Decision Tree Classifier** (Depth = 8)
  - Model 4: **XGBoost Classifier** (Imbalance-Weighted)
- **Primary Metric**: **Precision@K** where $K$ matches council budget ($K = 25$ interventions):
  $$\text{Precision@K} = \frac{\sum_{i \in \text{Top } K} y_i}{K}$$
- **Bootstrapping**: 1,000 bootstrap resamples on test set metrics establishing 95% Confidence Intervals $[Lower_{95\%}, Upper_{95\%}]$.

#### Model Performance Comparison ($K = 25$ Interventions)

| Model Name | Type | ROC-AUC | Precision@25 (%) | Precision@25 (95% CI) | Recall@25 (%) |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Baseline 1: Majority Class** | Non-ML | 0.5000 | 44.0% | [8.0%, 44.0%] | 0.21% |
| **Baseline 2: Group-By Road Type** | Non-ML | 0.5415 | 32.0% | [12.0%, 48.0%] | 0.15% |
| **Logistic Regression (Balanced)** | ML Model | **0.5881** | 32.0% | [20.0%, 52.1%] | 0.15% |
| **Random Forest (Balanced)** | ML Model | 0.5874 | **40.0%** | **[28.0%, 64.1%]** | **0.19%** |
| **XGBoost Classifier** | ML Model | 0.5864 | 36.0% | [20.0%, 56.1%] | 0.17% |
| **Decision Tree (Depth=8)** | ML Model | 0.5801 | 20.0% | [8.0%, 40.0%] | 0.09% |

---

### 3. Software Engineering (SE) Architecture, RBAC & Audit Logging
- **Clean Separation of Concerns**: Modular packages for decoding, statistical testing, ML modeling, evaluation, explainability, DB access, API serving, and frontend.
- **Role-Based Access Control (Admin vs. Road Safety Officer)**:
  - **Admin Portal (`/admin`)**: System Administrators register Road Safety Officers with unique Officer IDs, edit metadata, activate/deactivate accounts, and reset passwords via `/api/admin/*`.
  - **Officer Portal (`/`)**: Strictly authenticated for active Road Safety Officers only (public/customer self-registration disabled).
- **SQLite Database Persistence**: Accounts (`user_accounts`) and officer prediction queries (`query_logs`) are stored in SQLite via SQLAlchemy ORM (`collision_queries.db`).
- **Automated Unit Testing Suite**: **14 Pytest tests** covering API RBAC workflows, SQLite transactions, decoder lookups, $\chi^2$ calculations, ML models, SHAP explainability, and metrics with 100% pass rate.

---

### 4. Interactive Web Application, Public Guidance & Admin Portal
- **Public Overview & Safety Guidance**: Plain-English UK road safety guide and council improvement matrix on the landing page with **Officer Sign In** and **Admin Portal** entry points.
- **Dynamic Classifier Switcher**: Live dropdown to evaluate and compare risk scores using all 4 trained ML models (Logistic Regression, Random Forest, Decision Tree, XGBoost).
- **Real-Time Risk Gauge & Evidence**: Visual Plotly gauge indicator, Bayesian risk multiplier, historical STATS19 collision counts, and actionable council prescriptions.
- **Council Shortlist, EDA, Chi-Square, Benchmarks & Audit Logs**: Interactive budget slider ($K=5..50$) with CSV exports, Plotly EDA & Chi-Square charts, ML benchmark comparison, and SQLite audit logs with multi-theme support (**Gradient Light**, **Obsidian Dark**, **Claude Warm**, and more).

---

## 📁 Repository Structure

```
Project-I/
├── dft-road-casualty-statistics-collision-2025.csv       # 101,525 DfT STATS19 records
├── Accident_Severity_Flagger_Notebook.ipynb              # Interactive Jupyter Notebook
├── src/
│   ├── __init__.py
│   ├── decoder.py               # STATS19 Categorical Decoder
│   ├── statistical_analysis.py  # Chi-Square Tests & Cramér's V Engine
│   ├── probabilistic_engine.py  # Bayesian Risk Multipliers & Shortlist Generator
│   ├── baselines.py            # Majority Class & Group-by Road Type Baselines
│   ├── model_trainer.py        # ML Training Engine (LR, RF, DT, XGBoost)
│   ├── metrics_evaluation.py   # Precision@K, Recall@K & Bootstrapped 95% CIs
│   ├── explainability.py       # SHAP Feature Attribution
│   ├── visualization.py       # Matplotlib & Seaborn Data Visualization Engine
│   └── database.py             # SQLAlchemy SQLite Audit Logging
├── backend/
│   ├── app.py                  # Flask REST API Server (Dynamic Model Selection)
│   └── requirements.txt        # Backend dependencies
├── frontend/
│   ├── index.html              # Public Landing Page & Officer Dashboard HTML
│   ├── admin.html              # Admin Officer Governance Portal HTML
│   ├── css/style.css           # Responsive Multi-Theme Light & Dark CSS
│   └── js/                     # app.js, auth.js, admin.js, command_palette.js, sound_fx.js, dataset_bundle.js
├── tests/
│   ├── test_api.py             # Pytest for Flask REST API endpoints
│   ├── test_database.py        # Pytest for SQLite ORM & Audit Logging
│   ├── test_decoder.py         # Pytest for decoder
│   ├── test_stats.py           # Pytest for statistical tests
│   └── test_models.py          # Pytest for ML models & metrics
├── models_saved/               # Serialized ML Models & Preprocessor (.joblib)
├── reports/
│   ├── chi_square_report.json  # Chi-square statistical report
│   ├── model_benchmark.json    # Precision@K benchmark results
│   ├── council_summary.csv     # Exportable Top-30 Council Shortlist
│   └── visualizations/         # Saved Matplotlib & Seaborn PNG plots
├── run_all.py                  # Master Pipeline Execution Script
└── README.md                   # Complete Academic Documentation
```

---

## ⚙️ How to Run the Project

### 1. Install Dependencies
```bash
python -m pip install -r backend/requirements.txt
```

### 2. Run Master Execution Pipeline
Executes data decoding, chi-square tests, ML model training, evaluation bootstrapping, report exports, pytest tests, and launches the web application server:

```bash
python run_all.py
```

### 3. Open Web Dashboard
Open your browser and navigate to:
```
http://127.0.0.1:5000
```

### 4. Run Unit Test Suite Individually
```bash
python -m pytest tests/
```

---

## 🎯 College Presentation Checklist & Highlights
- [x] **Problem Statement Realism**: Solves a real UK local council budget allocation problem.
- [x] **Data Size**: 101,525 full DfT STATS19 collision records.
- [x] **Mathematical Rigor**: Chi-square tests of independence, Cramér's V effect size, Bayesian conditional probabilities, 1,000 bootstrap iterations for 95% CIs.
- [x] **Machine Learning Depth**: 4 ML classifiers (Logistic Regression, Random Forest, Decision Tree, XGBoost) compared against 2 non-ML baselines with class imbalance handling.
- [x] **Explainability & Prescriptions**: SHAP & Bayesian explanations via REST API alongside actionable council countermeasures.
- [x] **Software Engineering Quality**: Flask REST API, strict Officer/Admin RBAC authentication, SQLite ORM logging, and 14 passing Pytest tests.
- [x] **Frontend Polish**: Multi-theme Light & Dark portal deployed on Firebase Hosting (`https://mark999-143.web.app`) backed by `python backend/app.py`.

**Student Name**: Kunche Abhishek  
**Course / Level**: Second Year (Semester 1) — Project-I
