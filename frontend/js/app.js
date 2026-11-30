/* ============================================================================
   UK Road Safety Officer Flagger - Dynamic Application Controller
   Connects Evaluator, SHAP/Bayesian Explainability, Shortlist, EDA, Chi-Square,
   Model Benchmarks, CSV Exports, and SQLite Audit Logs to Flask API.
   ============================================================================ */

(() => {
  const THEME_KEY = 'stats19_ui_theme_v2';

  const SCENARIO_PRESETS = {
    rural_wet: {
      road_type: 6,
      junction_detail: 0,
      weather_conditions: 2,
      light_conditions: 6,
      speed_limit: 60
    },
    night_city: {
      road_type: 6,
      junction_detail: 13,
      weather_conditions: 1,
      light_conditions: 4,
      speed_limit: 30
    },
    fog_motorway: {
      road_type: 3,
      junction_detail: 19,
      weather_conditions: 7,
      light_conditions: 6,
      speed_limit: 70
    },
    ice_roundabout: {
      road_type: 1,
      junction_detail: 16,
      weather_conditions: 3,
      light_conditions: 4,
      speed_limit: 20
    },
    clear_dual: {
      road_type: 3,
      junction_detail: 0,
      weather_conditions: 1,
      light_conditions: 1,
      speed_limit: 50
    }
  };

  const state = {
    apiOnline: false,
    lookups: null,
    edaData: null,
    chiData: null,
    modelsData: null,
    shortlistData: null,
    lastRiskResult: null,
    priorRiskScore: null,
    benchmarkK: 25,
    kDebounceTimer: null,
    activeTab: 'risk-evaluator',
    activeModelLabel: 'Benchmark Winner'
  };

  function getBundle() {
    return window.DATASET_BUNDLE || window.STATS19_OFFLINE_BUNDLE || window.OFFLINE_BUNDLE || null;
  }

  function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatNumber(n) {
    const num = Number(n);
    return Number.isFinite(num) ? num.toLocaleString() : '0';
  }

  function getThemePalette() {
    const theme = document.documentElement.getAttribute('data-theme') || 'extej-light';
    const isDark = theme === 'extej-dark' || theme === 'claude-dark' || theme === 'titanium' || theme === 'cyber' || theme === 'emerald';
    const accentMap = {
      'extej-light': '#FF7D1C',
      'extej-dark': '#FF8A2B',
      claude: '#D97757',
      'claude-dark': '#E08261',
      titanium: '#38BDF8',
      cyber: '#06B6D4',
      emerald: '#10B981'
    };
    return {
      theme,
      isDark,
      text: isDark ? '#F3F4F6' : '#111827',
      muted: isDark ? '#9CA3AF' : '#6B7280',
      grid: isDark ? 'rgba(255,255,255,0.08)' : 'rgba(17,24,39,0.07)',
      bg: 'rgba(0,0,0,0)',
      accent: accentMap[theme] || '#FF7D1C',
      danger: '#EC1D7B',
      crimson: '#E03E45',
      warning: '#FF8A2B',
      safe: '#289E6B',
      blue: '#5D8CF0',
      violet: '#B945F7',
      gold: '#F5B400',
      barNeutral: isDark ? '#4B5563' : '#94A3B8'
    };
  }

  function applyTheme(theme) {
    const validThemes = ['extej-light', 'extej-dark', 'claude', 'claude-dark', 'titanium', 'cyber', 'emerald'];
    const selected = validThemes.includes(theme) ? theme : 'extej-light';
    document.documentElement.setAttribute('data-theme', selected);
    localStorage.setItem(THEME_KEY, selected);
    const selector = document.getElementById('theme-selector');
    if (selector && selector.value !== selected) {
      selector.value = selected;
    }
    renderGaugeChart(state.lastRiskResult ? state.lastRiskResult.predicted_risk_score_percent : 0);
    if (state.activeTab === 'eda-gallery' && state.edaData) renderEdaDashboard(state.edaData);
    if (state.activeTab === 'statistical-insights' && state.chiData) renderChiSquareInsights(state.chiData);
    if (state.activeTab === 'model-benchmarks' && state.modelsData) renderModelBenchmarks(state.modelsData);
  }

  async function checkApiHealth() {
    const badge = document.getElementById('api-status-badge');
    const textEl = document.getElementById('api-status-text');
    try {
      const res = await fetch(AuthPortal.buildUrl('/api/health'));
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.apiOnline = data.status === 'ok';
      if (badge) {
        badge.classList.toggle('is-online', state.apiOnline);
        badge.classList.toggle('is-offline', !state.apiOnline);
      }
      if (textEl) {
        const recs = formatNumber(data.dataset_records || 0);
        const modCount = Array.isArray(data.loaded_models) ? data.loaded_models.length : 0;
        const dbFlag = data.database && data.database.connected ? 'SQLite OK' : 'DB Offline';
        textEl.textContent = `API Live • ${recs}`;
        if (badge) {
          badge.title = `API Live • ${recs} Rows • ${modCount} ML • ${dbFlag}`;
        }
      }
      return data;
    } catch {
      state.apiOnline = false;
      if (badge) {
        badge.classList.remove('is-online');
        badge.classList.add('is-offline');
      }
      if (textEl) {
        textEl.textContent = 'Offline Demo Mode (API Unreachable)';
      }
      return null;
    }
  }

  function populateSelect(selectId, items, defaultValue) {
    const el = document.getElementById(selectId);
    if (!el || !Array.isArray(items)) return;
    el.innerHTML = '';
    items.forEach((item) => {
      const opt = document.createElement('option');
      if (typeof item === 'object' && item !== null) {
        opt.value = String(item.code ?? item.id ?? '');
        opt.textContent = item.label ?? item.name ?? opt.value;
      } else {
        opt.value = String(item);
        opt.textContent = `${item} mph`;
      }
      el.appendChild(opt);
    });
    if (defaultValue !== undefined && Array.from(el.options).some((o) => o.value === String(defaultValue))) {
      el.value = String(defaultValue);
    }
  }

  function normalizeLookups(raw) {
    if (!raw) return null;
    if (Array.isArray(raw.road_type)) return raw;
    const toList = (obj) =>
      Object.entries(obj || {})
        .filter(([k]) => String(k) !== '-1')
        .map(([k, v]) => ({ code: Number(k), label: v }));
    return {
      models: raw.models || [
        { id: 'logistic_regression', label: 'Logistic Regression (Balanced)' },
        { id: 'random_forest', label: 'Random Forest (Balanced)' },
        { id: 'decision_tree', label: 'Decision Tree (Depth=8)' },
        { id: 'xgboost', label: 'XGBoost Classifier (Imbalance-Weighted)' }
      ],
      road_type: toList(raw.road_type || raw.road_types),
      junction_detail: toList(raw.junction_detail || raw.junction_details),
      weather: toList(raw.weather || raw.weather_conditions),
      light: toList(raw.light || raw.light_conditions),
      speed_limits: raw.speed_limits || [20, 30, 40, 50, 60, 70]
    };
  }

  function pickBestModelFromBenchmark(benchmark, modelsList) {
    if (!benchmark || typeof benchmark !== 'object') return null;
    const labelMap = {
      'Logistic Regression': 'Logistic Regression (Balanced)',
      'Random Forest': 'Random Forest (Balanced)',
      'Decision Tree': 'Decision Tree (Depth=8)',
      'XGBoost': 'XGBoost Classifier (Imbalance-Weighted)'
    };
    const candidates = Object.values(benchmark).filter(
      (m) => m && m.model_name && !String(m.model_name).toLowerCase().includes('baseline')
    );
    if (candidates.length === 0) return null;
    candidates.sort((a, b) => {
      const pA = Number(a.metrics_at_k?.K_25?.precision_at_k || 0);
      const pB = Number(b.metrics_at_k?.K_25?.precision_at_k || 0);
      if (pB !== pA) return pB - pA;
      const aucDiff = Number(b.roc_auc || 0) - Number(a.roc_auc || 0);
      if (aucDiff !== 0) return aucDiff;
      return Number(b.f1_score || 0) - Number(a.f1_score || 0);
    });
    const bestName = candidates[0].model_name;
    const fromModels = Array.isArray(modelsList)
      ? modelsList.find((m) => String(m.label || '').toLowerCase().includes(String(bestName).toLowerCase()))
      : null;
    return fromModels?.label || labelMap[bestName] || bestName;
  }

  async function loadLookups() {
    if (!AuthPortal.isAuthenticated()) return;
    let data = null;
    try {
      const res = await AuthPortal.apiFetch('/api/collisions/lookups');
      if (res.ok) data = await res.json();
    } catch {
      // Fall back to preloaded lookup table only for authenticated officers if API temporarily offline
    }
    if (!data) {
      const bundle = getBundle();
      data = normalizeLookups(bundle?.lookups);
    }
    if (!data) return;
    state.lookups = data;

    populateSelect('road_type', data.road_type, 6);
    populateSelect('junction_detail', data.junction_detail, 13);
    populateSelect('weather_conditions', data.weather, 1);
    populateSelect('light_conditions', data.light, 1);
    populateSelect('speed_limit', data.speed_limits, 30);

    const autoLabel =
      data.default_model_label ||
      pickBestModelFromBenchmark(getBundle()?.model_benchmark, data.models) ||
      'Random Forest (Balanced)';
    updateConditionsStrip();
    syncActiveModelBadge(autoLabel);
  }

  function syncActiveModelBadge(modelLabel) {
    if (modelLabel) {
      state.activeModelLabel = modelLabel;
    }
    const badge = document.getElementById('active-model-name');
    if (badge) {
      const label = state.activeModelLabel || 'Benchmark Winner';
      badge.textContent = label.startsWith('Auto:') ? label : `Auto: ${label}`;
    }
  }

  function updateConditionsStrip() {
    const getLabel = (id, fallback) => {
      const el = document.getElementById(id);
      return el && el.selectedOptions.length > 0 ? el.selectedOptions[0].textContent : fallback;
    };
    const speedEl = document.getElementById('summary-speed');
    const typeEl = document.getElementById('summary-type');
    const weatherEl = document.getElementById('summary-weather');
    const lightEl = document.getElementById('summary-light');
    const juncEl = document.getElementById('summary-junction');

    const spd = document.getElementById('speed_limit')?.value || '30';
    if (speedEl) speedEl.textContent = `⚡ ${spd} MPH`;
    if (typeEl) typeEl.textContent = `🛣️ ${getLabel('road_type', 'Single carriageway')}`;
    if (weatherEl) weatherEl.textContent = `🌤️ ${getLabel('weather_conditions', 'Fine')}`;
    if (lightEl) lightEl.textContent = `☀️ ${getLabel('light_conditions', 'Daylight')}`;
    if (juncEl) juncEl.textContent = `🛑 ${getLabel('junction_detail', 'Junction')}`;
  }

  function resetEvaluatorToZero() {
    state.lastRiskResult = null;
    state.priorRiskScore = null;
    renderGaugeChart(0);
    const badge = document.getElementById('risk-badge');
    const scoreVal = document.getElementById('risk-score-value');
    const multVal = document.getElementById('risk-multiplier-value');

    if (badge) {
      badge.textContent = 'Zero Risk (0%)';
      badge.style.background = 'rgba(46, 125, 86, 0.15)';
      badge.style.color = '#2E7D56';
      badge.style.border = '1px solid #2E7D56';
    }
    if (scoreVal) {
      scoreVal.textContent = '0.00%';
      scoreVal.style.color = '#2E7D56';
    }
    if (multVal) multVal.textContent = '0.00x';

    const evTotal = document.getElementById('ev-total');
    const evSevere = document.getElementById('ev-severe');
    const evRate = document.getElementById('ev-rate');
    if (evTotal) evTotal.textContent = '0';
    if (evSevere) evSevere.textContent = '0';
    if (evRate) evRate.textContent = '0.00%';
  }

  function renderGaugeChart(percent) {
    const container = document.getElementById('gauge-chart');
    if (!container || typeof Plotly === 'undefined') return;
    const palette = getThemePalette();
    const score = Number(percent) || 0;
    const barColor = score >= 50 ? '#C24134' : score >= 35 ? '#D97724' : score >= 20 ? '#B5742A' : '#2E7D56';

    const trace = [{
      type: 'indicator',
      mode: 'gauge+number',
      value: score,
      number: { suffix: '%', font: { size: 32, color: palette.text, family: 'Outfit, sans-serif' } },
      gauge: {
        axis: { range: [0, 100], tickcolor: palette.muted, tickfont: { color: palette.muted, size: 11 } },
        bar: { color: barColor, thickness: 0.72 },
        bgcolor: palette.isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)',
        borderwidth: 1,
        bordercolor: palette.grid,
        steps: [
          { range: [0, 20], color: 'rgba(46, 125, 86, 0.14)' },
          { range: [20, 35], color: 'rgba(181, 116, 42, 0.14)' },
          { range: [35, 50], color: 'rgba(217, 119, 36, 0.16)' },
          { range: [50, 100], color: 'rgba(194, 65, 52, 0.16)' }
        ]
      }
    }];

    const layout = {
      margin: { t: 18, r: 24, l: 24, b: 12 },
      paper_bgcolor: palette.bg,
      plot_bgcolor: palette.bg,
      font: { color: palette.text, family: 'Plus Jakarta Sans, sans-serif' }
    };
    Plotly.react(container, trace, layout, { displayModeBar: false, responsive: true });
  }

  function renderPrescriptions(interventions) {
    const list = document.getElementById('prescription-items-list');
    const badge = document.getElementById('prescription-badge');
    if (!list || !badge) return;

    const items = Array.isArray(interventions) ? interventions : [];
    const actionable = items.some((it) => it && it.fixPatch);

    if (actionable) {
      badge.textContent = `🚨 ${items.length} Countermeasure${items.length > 1 ? 's' : ''} Recommended`;
      badge.style.background = 'rgba(194, 65, 52, 0.14)';
      badge.style.color = '#C24134';
    } else {
      badge.textContent = '🟢 Baseline Safe Conditions';
      badge.style.background = '#EDF7F1';
      badge.style.color = '#2E7D56';
    }

    list.innerHTML = items
      .map((item) => `
        <div class="prescription-item">
          <div class="prescription-item-top">
            <span class="p-icon">${escapeHtml(item.icon || '🛡️')}</span>
            <strong class="p-hazard">${escapeHtml(item.hazard || '')}</strong>
            <span class="p-drop-badge">${escapeHtml(item.expectedDrop || '')}</span>
          </div>
          <p class="p-action">${escapeHtml(item.action || '')}</p>
        </div>
      `)
      .join('');
  }

  async function evaluateRisk() {
    if (!AuthPortal.isAuthenticated()) {
      AuthPortal.openLoginModal('Sign in with your Officer ID and password to run ML collision risk evaluation.');
      return null;
    }

    const payload = {
      model_id: 'auto',
      road_type: Number(document.getElementById('road_type')?.value),
      junction_detail: Number(document.getElementById('junction_detail')?.value),
      weather_conditions: Number(document.getElementById('weather_conditions')?.value),
      light_conditions: Number(document.getElementById('light_conditions')?.value),
      speed_limit: Number(document.getElementById('speed_limit')?.value)
    };

    const btn = document.getElementById('evaluate-btn');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ Evaluating Risk...';
    }

    try {
      const res = await AuthPortal.apiFetch('/api/collisions/risk', {
        method: 'POST',
        body: payload
      });
      const data = await res.json().catch(() => ({}));

      if (res.status === 401 || res.status === 403) {
        AuthPortal.openLoginModal('Session expired or officer account deactivated. Please sign in.');
        return null;
      }

      if (!res.ok) {
        alert(data.error || `Prediction error (HTTP ${res.status})`);
        return null;
      }

      state.lastRiskResult = data;
      updateConditionsStrip();
      syncActiveModelBadge(data.serving_model_name);

      const riskPct = Number(data.predicted_risk_score_percent || 0);
      renderGaugeChart(riskPct);

      const badge = document.getElementById('risk-badge');
      const scoreVal = document.getElementById('risk-score-value');
      const multVal = document.getElementById('risk-multiplier-value');

      if (badge) {
        badge.textContent = data.risk_category || 'Evaluated';
        badge.style.color = data.risk_color || '#2E7D56';
        badge.style.border = `1px solid ${data.risk_color || '#2E7D56'}`;
        badge.style.background = `${data.risk_color || '#2E7D56'}1F`;
      }
      if (scoreVal) {
        scoreVal.textContent = `${riskPct.toFixed(2)}%`;
        scoreVal.style.color = data.risk_color || '#2E7D56';
      }
      if (multVal) {
        multVal.textContent = `${Number(data.risk_multiplier || 0).toFixed(2)}x`;
      }

      const ev = data.historical_evidence || {};
      const evTotal = document.getElementById('ev-total');
      const evSevere = document.getElementById('ev-severe');
      const evRate = document.getElementById('ev-rate');

      if (evTotal) evTotal.textContent = formatNumber(ev.total_historical_collisions || 0);
      if (evSevere) evSevere.textContent = formatNumber(ev.severe_collisions_count || 0);
      if (evRate) evRate.textContent = `${Number(ev.historical_p_severe_percent || 0).toFixed(2)}%`;

      renderPrescriptions(data.council_interventions);

      if (window.SoundFX) window.SoundFX.playSuccess?.();
      checkApiHealth();
      if (AuthPortal.isOfficer()) {
        loadAuditLogs();
      }
      return data;
    } catch (err) {
      console.error('Evaluation error:', err);
      const endpoint = AuthPortal.getApiBase() || window.location.origin;
      alert(`Backend API unreachable (${endpoint}). Check your Hugging Face Space / Docker backend or configure API URL via Ctrl+K.`);
      return null;
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ Evaluate Collision Risk';
      }
    }
  }

  function applyPreset(presetKey) {
    const preset = SCENARIO_PRESETS[presetKey];
    if (!preset) return;

    document.querySelectorAll('.preset-chip').forEach((chip) => {
      chip.classList.toggle('active', chip.getAttribute('data-preset') === presetKey);
    });

    Object.entries(preset).forEach(([id, val]) => {
      const el = document.getElementById(id);
      if (el && Array.from(el.options).some((o) => o.value === String(val))) {
        el.value = String(val);
      }
    });

    updateConditionsStrip();
    if (window.SoundFX) window.SoundFX.playClick?.();

    if (AuthPortal.isAuthenticated()) {
      evaluateRisk();
    } else {
      AuthPortal.openLoginModal('Sign in with your Officer ID and password to evaluate scenario presets.');
    }
  }

  async function loadShortlist(kVal) {
    const k = Number(kVal) || Number(document.getElementById('k-slider')?.value || 25);
    const kLabel = document.getElementById('k-value');
    if (kLabel) kLabel.textContent = String(k);

    const tbody = document.querySelector('#shortlist-table tbody');
    if (!tbody) return;

    if (!AuthPortal.isAuthenticated()) {
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; padding: 1.5rem;">Officer authentication required.</td></tr>';
      return;
    }

    let rows = null;
    try {
      const res = await AuthPortal.apiFetch(`/api/collisions/shortlist?k=${k}`);
      if (res.ok) {
        const data = await res.json();
        rows = data.prioritized_shortlist || [];
        state.shortlistData = rows;
      }
    } catch {
      // Fallback only if authenticated officer encounters transient disconnect
    }

    if (!rows) {
      const bundle = getBundle();
      if (bundle && Array.isArray(bundle.shortlist_50)) {
        rows = bundle.shortlist_50.slice(0, k);
      }
    }

    if (!Array.isArray(rows) || rows.length === 0) {
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; padding: 1.5rem;">No prioritized shortlist rows available.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map((item) => {
        const mult = Number(item.risk_multiplier || 0);
        const rate = Number(item.severe_risk_rate_percent || 0);
        return `
          <tr>
            <td><strong>#${escapeHtml(item.rank)}</strong></td>
            <td>${escapeHtml(item.road_type)}</td>
            <td>${escapeHtml(item.weather_condition)}</td>
            <td>${escapeHtml(item.light_condition)}</td>
            <td><span class="badge badge-speed">${escapeHtml(item.speed_limit)}</span></td>
            <td>${formatNumber(item.total_collisions)}</td>
            <td><strong>${formatNumber(item.severe_collisions)}</strong></td>
            <td><span style="color:${rate >= 40 ? '#C24134' : '#B5742A'}; font-weight:700;">${rate.toFixed(2)}%</span></td>
            <td><span class="badge badge-multiplier">${mult.toFixed(2)}x</span></td>
          </tr>
        `;
      })
      .join('');
  }

  async function downloadCsv(urlPath, defaultFilename) {
    if (!AuthPortal.isAuthenticated()) {
      AuthPortal.openLoginModal('Officer sign in required to export CSV reports.');
      return;
    }

    try {
      const res = await AuthPortal.apiFetch(urlPath);
      if (res.status === 401) {
        AuthPortal.openLoginModal('Session expired. Please sign in with your Officer ID.');
        return;
      }
      if (res.status === 403) {
        const err = await res.json().catch(() => ({}));
        alert(err.error || 'Authorized active Road Safety Officer role required to export CSV reports.');
        return;
      }
      if (!res.ok) {
        alert(`CSV Export failed (HTTP ${res.status}).`);
        return;
      }
      const blob = await res.blob();
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = defaultFilename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(blobUrl);
      if (window.SoundFX) window.SoundFX.playSuccess?.();
    } catch (err) {
      console.error('CSV export error:', err);
      alert('Failed to download CSV from backend server.');
    }
  }

  function buildInsightHtml(heading, bullets) {
    return `
      <div class="eda-insight-heading">💡 ${escapeHtml(heading)}</div>
      <ul class="eda-insight-list">
        ${bullets.map((b) => `<li>${b}</li>`).join('')}
      </ul>
    `;
  }

  function resizeVisiblePlotlyCharts() {
    if (typeof Plotly === 'undefined') return;
    [
      'gauge-chart',
      'eda-severity-chart',
      'eda-heatmap-chart',
      'eda-speed-chart',
      'eda-roadtype-chart',
      'weather-chart',
      'light-chart',
      'road-type-chart',
      'junction-chart',
      'benchmark-chart'
    ].forEach((id) => {
      const el = document.getElementById(id);
      if (el && el.offsetParent !== null && el.data) {
        Plotly.Plots.resize(el);
      }
    });
  }

  function renderEdaDashboard(data) {
    if (!data) return;
    const palette = getThemePalette();
    const cardsEl = document.getElementById('eda-summary-cards');
    const subEl = document.getElementById('eda-subtitle');

    if (subEl) {
      subEl.textContent = `Interactive distributions aggregated live across ${formatNumber(data.total_records)} verified UK DfT STATS19 collision records.`;
    }

    if (cardsEl) {
      cardsEl.innerHTML = `
        <div class="stat-card">
          <div class="stat-card-title">Total Collisions Analyzed</div>
          <div class="stat-card-value">${formatNumber(data.total_records)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-card-title">Severe Casualties (Fatal + Serious)</div>
          <div class="stat-card-value" style="color: #C24134;">${formatNumber(data.severe_count)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-card-title">Slight Casualties</div>
          <div class="stat-card-value" style="color: #2E7D56;">${formatNumber(data.slight_count)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-card-title">National Severe Proportion</div>
          <div class="stat-card-value">${Number(data.severe_rate_percent || 0).toFixed(2)}%</div>
        </div>
      `;
    }

    if (typeof Plotly === 'undefined') {
      document.querySelectorAll('.eda-static-fallback').forEach((img) => { img.style.display = 'block'; });
      return;
    }

    const edaTab = document.getElementById('eda-gallery');
    if (edaTab && !edaTab.classList.contains('active')) {
      return;
    }

    const classes = data.severity_classes || [];
    const sevEl = document.getElementById('eda-severity-chart');
    if (sevEl && classes.length > 0) {
      const maxCount = Math.max(...classes.map((c) => Number(c.count) || 0), 100);
      const colors = classes.map((c) => (c.label === 'Fatal' ? '#EC1D7B' : c.label === 'Serious' ? '#FF8A2B' : '#289E6B'));
      Plotly.react(sevEl, [{
        type: 'bar',
        x: classes.map((c) => c.label),
        y: classes.map((c) => c.count),
        text: classes.map((c) => `${formatNumber(c.count)} (${c.percent}%)`),
        textposition: 'outside',
        cliponaxis: false,
        marker: { color: colors }
      }], {
        height: 390,
        autosize: true,
        margin: { t: 36, r: 30, b: 48, l: 68 },
        paper_bgcolor: palette.bg,
        plot_bgcolor: palette.bg,
        font: { color: palette.text, size: 12 },
        yaxis: { title: 'Collisions Count', range: [0, maxCount * 1.18], gridcolor: palette.grid },
        xaxis: { title: 'STATS19 Severity Class' }
      }, { displayModeBar: false, responsive: true });

      const sevCap = document.getElementById('eda-caption-severity');
      if (sevCap) {
        const slightCls = classes.find((c) => c.label === 'Slight');
        const seriousCls = classes.find((c) => c.label === 'Serious');
        const fatalCls = classes.find((c) => c.label === 'Fatal');
        const ratio = data.severe_count ? (Number(data.slight_count) / Number(data.severe_count)).toFixed(1) : '0';
        sevCap.innerHTML = buildInsightHtml('Key Insights — Casualty Severity Split', [
          `<strong>Binary Severe Target:</strong> High-severity collisions (Fatal + Serious) account for <strong>${Number(data.severe_rate_percent || 0).toFixed(2)}%</strong> (${formatNumber(data.severe_count)} cases) across ${formatNumber(data.total_records)} records.`,
          `<strong>Detailed 3-Class Breakdown:</strong> Slight <strong>${slightCls ? `${slightCls.percent}%` : '—'}</strong> (${formatNumber(slightCls?.count || 0)}), Serious <strong>${seriousCls ? `${seriousCls.percent}%` : '—'}</strong> (${formatNumber(seriousCls?.count || 0)}), Fatal <strong>${fatalCls ? `${fatalCls.percent}%` : '—'}</strong> (${formatNumber(fatalCls?.count || 0)}).`,
          `<strong>Class Imbalance Ratio:</strong> <strong>${ratio}:1</strong> (Slight to Severe), motivating balanced class weighting and Top-K safety triage.`
        ]);
      }
    }

    const hm = data.weather_light_heatmap;
    const hmEl = document.getElementById('eda-heatmap-chart');
    if (hmEl && hm && Array.isArray(hm.z_rates)) {
      Plotly.react(hmEl, [{
        type: 'heatmap',
        z: hm.z_rates,
        x: hm.light_labels,
        y: hm.weather_labels,
        xgap: 2,
        ygap: 2,
        colorscale: 'YlOrRd',
        hovertemplate: '<b>Weather:</b> %{y}<br><b>Light:</b> %{x}<br><b>Severe Rate:</b> %{z:.2f}%<extra></extra>',
        colorbar: {
          title: 'Severe %',
          tickfont: { color: palette.text },
          titlefont: { color: palette.text }
        }
      }], {
        height: 450,
        autosize: true,
        margin: { t: 24, r: 90, b: 112, l: 175 },
        paper_bgcolor: palette.bg,
        plot_bgcolor: palette.bg,
        font: { color: palette.text, size: 11 },
        xaxis: { tickangle: -22, automargin: true },
        yaxis: { automargin: true }
      }, { displayModeBar: false, responsive: true });

      const hmCap = document.getElementById('eda-caption-heatmap');
      if (hmCap) {
        let bestCell = { w: 'Snowing / Fog', l: 'Darkness', r: 0 };
        let fineDayRate = null;
        let fineUnlitRate = null;
        hm.weather_labels.forEach((wLabel, wi) => {
          hm.light_labels.forEach((lLabel, li) => {
            const val = hm.z_rates[wi]?.[li];
            if (val === null || val === undefined) return;
            if (wLabel === 'Fine no high winds' && lLabel === 'Daylight') fineDayRate = val;
            if (wLabel === 'Fine no high winds' && lLabel === 'Darkness - no lighting') fineUnlitRate = val;
            if (!lLabel.toLowerCase().includes('missing') && wLabel !== 'Unknown' && val > bestCell.r) {
              bestCell = { w: wLabel, l: lLabel, r: val };
            }
          });
        });
        const darkNote = fineDayRate !== null && fineUnlitRate !== null
          ? `Even in clear weather, <strong>Darkness — no lighting (${fineUnlitRate.toFixed(1)}%)</strong> significantly exceeds <strong>Daylight (${fineDayRate.toFixed(1)}%)</strong>.`
          : 'Unlit rural roads elevate casualty risk well above daylight levels.';
        hmCap.innerHTML = buildInsightHtml('Key Insights — Weather & Lighting Matrix', [
          `<strong>Highest Risk Cell (Known Conditions):</strong> <strong>${escapeHtml(bestCell.w)}</strong> + <strong>${escapeHtml(bestCell.l)}</strong> peaks at <strong>${Number(bestCell.r).toFixed(1)}%</strong> severe casualty rate.`,
          `<strong>Streetlighting Effect:</strong> ${darkNote}`,
          `<strong>Data Note:</strong> White tiles mark zero historical occurrences; rare missing-field cells with tiny denominators can display extreme percentages.`
        ]);
      }
    }

    const spd = data.speed_limit_curve || [];
    const spdEl = document.getElementById('eda-speed-chart');
    if (spdEl && spd.length > 0) {
      const maxVol = Math.max(...spd.map((s) => Number(s.total_collisions) || 0), 100);
      const rates = spd.map((s) => Number(s.severe_rate_percent) || 0);
      const minSpdRate = Math.min(...rates);
      const maxSpdRate = Math.max(...rates);

      Plotly.react(spdEl, [
        {
          type: 'bar',
          name: 'Total Collisions',
          x: spd.map((s) => s.label),
          y: spd.map((s) => s.total_collisions),
          marker: { color: '#5D8CF0', opacity: 0.78 }
        },
        {
          type: 'scatter',
          mode: 'lines+markers',
          name: 'Severe Rate (%)',
          yaxis: 'y2',
          fill: 'tozeroy',
          fillcolor: palette.isDark ? 'rgba(255, 138, 43, 0.22)' : 'rgba(255, 138, 43, 0.16)',
          x: spd.map((s) => s.label),
          y: spd.map((s) => s.severe_rate_percent),
          line: { color: '#FF8A2B', width: 3, shape: 'spline' },
          marker: { size: 8, color: '#FF8A2B', line: { color: '#FFFFFF', width: 1.5 } }
        }
      ], {
        height: 390,
        autosize: true,
        margin: { t: 48, r: 68, b: 50, l: 68 },
        paper_bgcolor: palette.bg,
        plot_bgcolor: palette.bg,
        font: { color: palette.text, size: 12 },
        legend: { orientation: 'h', x: 0, y: 1.14 },
        yaxis: { title: 'Total Collisions', range: [0, maxVol * 1.15], gridcolor: palette.grid },
        yaxis2: {
          title: 'Severe Rate (%)',
          overlaying: 'y',
          side: 'right',
          showgrid: false,
          range: [Math.max(0, minSpdRate - 3), maxSpdRate + 4]
        }
      }, { displayModeBar: false, responsive: true });

      const spdCap = document.getElementById('eda-caption-speed');
      if (spdCap) {
        const peakVol = [...spd].sort((a, b) => b.total_collisions - a.total_collisions)[0];
        const peakRate = [...spd].sort((a, b) => b.severe_rate_percent - a.severe_rate_percent)[0];
        const lowRate = [...spd].sort((a, b) => a.severe_rate_percent - b.severe_rate_percent)[0];
        spdCap.innerHTML = buildInsightHtml('Key Insights — Speed Volume vs. Lethality', [
          `<strong>Highest Incident Volume:</strong> <strong>${escapeHtml(peakVol.label)}</strong> urban roads account for the largest volume (<strong>${formatNumber(peakVol.total_collisions)}</strong> incidents; ${peakVol.severe_rate_percent}% severe).`,
          `<strong>Highest Severity Rate:</strong> <strong>${escapeHtml(peakRate.label)}</strong> carriageways carry the steepest lethality at <strong>${peakRate.severe_rate_percent}%</strong> severe (${formatNumber(peakRate.severe_collisions)} serious/fatal).`,
          `<strong>Lowest Severity Zone:</strong> <strong>${escapeHtml(lowRate.label)}</strong> zones see the lowest severe share (<strong>${lowRate.severe_rate_percent}%</strong>) — supporting targeted speed-calming.`
        ]);
      }
    }

    const rds = [...(data.road_type_breakdown || [])].sort((a, b) => b.severe_rate_percent - a.severe_rate_percent);
    const rdEl = document.getElementById('eda-roadtype-chart');
    if (rdEl && rds.length > 0) {
      const maxRdRate = Math.max(...rds.map((r) => Number(r.severe_rate_percent) || 0), 30);
      Plotly.react(rdEl, [{
        type: 'bar',
        orientation: 'h',
        y: rds.map((r) => r.road_type).reverse(),
        x: rds.map((r) => r.severe_rate_percent).reverse(),
        text: rds.map((r) => `${r.severe_rate_percent.toFixed(2)}% (${formatNumber(r.total_collisions)})`).reverse(),
        textposition: 'outside',
        cliponaxis: false,
        marker: {
          color: rds.map((r) => (r.severe_rate_percent >= 27 ? '#EC1D7B' : r.severe_rate_percent >= 24 ? '#FF8A2B' : '#5D8CF0')).reverse()
        }
      }], {
        height: 390,
        autosize: true,
        margin: { t: 22, r: 135, b: 50, l: 155 },
        paper_bgcolor: palette.bg,
        plot_bgcolor: palette.bg,
        font: { color: palette.text, size: 12 },
        xaxis: { title: 'Severe Collision Rate (%)', range: [0, maxRdRate * 1.32], gridcolor: palette.grid },
        yaxis: { automargin: true }
      }, { displayModeBar: false, responsive: true });

      const rdCap = document.getElementById('eda-caption-roadtype');
      if (rdCap) {
        const topRd = rds[0];
        const knownRds = rds.filter((r) => r.road_type.toLowerCase() !== 'unknown');
        const safestRd = knownRds.length > 0 ? knownRds[knownRds.length - 1] : rds[rds.length - 1];
        const sharePct = data.total_records ? ((topRd.total_collisions / data.total_records) * 100).toFixed(1) : '0';
        rdCap.innerHTML = buildInsightHtml('Key Insights — Highway Geometry & Risk', [
          `<strong>Highest Risk Classification:</strong> <strong>${escapeHtml(topRd.road_type)}</strong> leads at <strong>${topRd.severe_rate_percent.toFixed(2)}%</strong> severe rate and represents <strong>${sharePct}%</strong> of all UK crashes (${formatNumber(topRd.total_collisions)}).`,
          `<strong>Lowest Known Risk Geometry:</strong> <strong>${escapeHtml(safestRd.road_type)}</strong> records <strong>${safestRd.severe_rate_percent.toFixed(2)}%</strong> severe (${formatNumber(safestRd.total_collisions)} crashes), highlighting physical speed-calming benefits.`,
          `<strong>Engineering Priority:</strong> Focusing enforcement and lighting upgrades on undivided single carriageways targets the largest share of severe casualties.`
        ]);
      }
    }
  }

  async function loadEdaAnalytics() {
    if (!AuthPortal.isAuthenticated()) return;
    let data = null;
    try {
      const res = await AuthPortal.apiFetch('/api/collisions/eda');
      if (res.ok) data = await res.json();
    } catch {
      // Fallback below
    }
    if (!data) {
      const bundle = getBundle();
      data = bundle?.eda || null;
    }
    if (data) {
      state.edaData = data;
      if (state.activeTab === 'eda-gallery') {
        renderEdaDashboard(data);
      }
    } else {
      document.querySelectorAll('.eda-static-fallback').forEach((img) => { img.style.display = 'block'; });
    }
  }

  function renderChiFactorChart(containerId, testResult, priorPct = 26.24, badgeId = '', footerId = '') {
    const el = document.getElementById(containerId);
    if (!el || !testResult || typeof Plotly === 'undefined') return;
    const palette = getThemePalette();

    const rows = [...(testResult.conditional_probabilities || [])]
      .sort((a, b) => b.P_Severe_Percent - a.P_Severe_Percent);

    if (rows.length === 0) return;

    const badgeEl = badgeId ? document.getElementById(badgeId) : null;
    if (badgeEl) {
      badgeEl.textContent = `Peak: ${rows[0].P_Severe_Percent.toFixed(1)}%`;
    }

    const footerEl = footerId ? document.getElementById(footerId) : null;
    if (footerEl) {
      const topRow = rows[0];
      const knownRows = rows.filter((r) => !/unknown|missing/i.test(r.Category));
      const lowRow = knownRows.length > 0 ? knownRows[knownRows.length - 1] : rows[rows.length - 1];
      const diff = (topRow.P_Severe_Percent - priorPct).toFixed(1);
      const sign = Number(diff) >= 0 ? '+' : '';
      footerEl.innerHTML = `<strong>Highest Risk:</strong> ${escapeHtml(topRow.Category)} (<strong>${topRow.P_Severe_Percent.toFixed(1)}%</strong>, ${sign}${diff}% vs. avg) &nbsp;|&nbsp; <strong>Lowest Known:</strong> ${escapeHtml(lowRow.Category)} (<strong>${lowRow.P_Severe_Percent.toFixed(1)}%</strong>)`;
    }

    const labels = rows.map((r) => r.Category).reverse();
    const values = rows.map((r) => r.P_Severe_Percent).reverse();
    const customData = rows.map((r) => [formatNumber(r.Severe_Collisions), formatNumber(r.Total_Collisions)]).reverse();
    const textVals = rows.map((r) => `${r.P_Severe_Percent.toFixed(1)}% (n=${formatNumber(r.Total_Collisions)})`).reverse();
    const barColors = values.map((v) => {
      if (v >= priorPct + 6) return '#EC1D7B';
      if (v > priorPct) return '#FF8A2B';
      return '#289E6B';
    });

    const maxX = Math.max(...values, priorPct + 5) * 1.32;

    Plotly.react(el, [{
      type: 'bar',
      orientation: 'h',
      y: labels,
      x: values,
      customdata: customData,
      text: textVals,
      textposition: 'outside',
      cliponaxis: false,
      hovertemplate: '<b>%{y}</b><br>Severe Rate: <b>%{x:.2f}%</b><br>Severe: %{customdata[0]} / Total: %{customdata[1]}<extra></extra>',
      marker: {
        color: barColors,
        line: { width: 0 }
      }
    }], {
      height: 380,
      autosize: true,
      bargap: 0.28,
      margin: { t: 28, r: 95, b: 46, l: 150 },
      paper_bgcolor: palette.bg,
      plot_bgcolor: palette.bg,
      font: { color: palette.text, size: 11, family: 'Plus Jakarta Sans, sans-serif' },
      xaxis: {
        title: 'Severe Casualty Rate (%)',
        range: [0, maxX],
        gridcolor: palette.grid,
        zeroline: false
      },
      yaxis: { automargin: true },
      shapes: [{
        type: 'line',
        layer: 'below',
        opacity: 0.35,
        x0: priorPct,
        x1: priorPct,
        y0: -0.5,
        y1: labels.length - 0.5,
        line: { color: palette.muted, width: 1.5, dash: 'dot' }
      }],
      annotations: [{
        x: priorPct,
        y: labels.length - 0.5,
        xref: 'x',
        yref: 'y',
        yshift: 12,
        showarrow: false,
        font: { size: 10, color: palette.muted },
        text: `National Avg (${priorPct.toFixed(1)}%)`
      }]
    }, { displayModeBar: false, responsive: true });
  }

  function renderChiSquareInsights(data) {
    if (!data || !data.tests) return;
    const cardsEl = document.getElementById('chi-summary-cards');
    const tests = data.tests;
    const priorPct = Number(data.prior_probability_severe || 0.2624) * 100;

    if (cardsEl) {
      const factorDefs = [
        { key: 'weather_conditions', title: '1. Weather Conditions vs. Severity' },
        { key: 'light_conditions', title: '2. Lighting Conditions vs. Severity' },
        { key: 'road_type', title: '3. Road Classification vs. Severity' },
        { key: 'junction_detail', title: '4. Junction Geometry vs. Severity' }
      ];

      const sigCount = factorDefs.filter((f) => tests[f.key]?.is_statistically_significant).length;
      const bannerHtml = `
        <div class="chi-baseline-banner">
          <div class="stat-card">
            <div class="stat-card-title">National Baseline Prior</div>
            <div class="stat-card-value" style="color: #C24134;">${priorPct.toFixed(2)}%</div>
          </div>
          <div class="stat-card">
            <div class="stat-card-title">STATS19 Sample Analyzed</div>
            <div class="stat-card-value">${formatNumber(data.overall_sample_size)}</div>
          </div>
          <div class="stat-card">
            <div class="stat-card-title">Independence Hypothesis <span style="text-transform:none;">(&alpha; = 0.05)</span></div>
            <div class="stat-card-value" style="color: #2E7D56;">${sigCount} / ${factorDefs.length} Significant</div>
          </div>
        </div>
      `;

      const factorCardsHtml = factorDefs
        .map(({ key, title }) => {
          const t = tests[key];
          if (!t) return '';
          const sigLabel = t.is_statistically_significant ? `Significant (p ${t.p_value_formatted})` : `p = ${t.p_value_formatted}`;
          return `
            <div class="chi-card">
              <div class="chi-card-top">
                <h4>${escapeHtml(title)}</h4>
                <span class="chi-sig-pill">✓ ${escapeHtml(sigLabel)}</span>
              </div>
              <div class="chi-metrics">
                <div class="chi-metric-box">
                  <span class="chi-val">${Number(t.chi2_statistic).toFixed(1)}</span>
                  <span class="chi-lbl">&chi;&sup2; Statistic</span>
                </div>
                <div class="chi-metric-box">
                  <span class="chi-val">${escapeHtml(t.p_value_formatted)}</span>
                  <span class="chi-lbl">p-Value</span>
                </div>
                <div class="chi-metric-box">
                  <span class="chi-val">${Number(t.cramers_v).toFixed(4)}</span>
                  <span class="chi-lbl">Cram&eacute;r's V</span>
                </div>
                <div class="chi-metric-box">
                  <span class="chi-val">${escapeHtml(t.degrees_of_freedom)}</span>
                  <span class="chi-lbl">Degrees (df)</span>
                </div>
              </div>
              <p class="chi-card-conclusion">${escapeHtml(t.conclusion || '')}</p>
            </div>
          `;
        })
        .join('');

      cardsEl.innerHTML = bannerHtml + factorCardsHtml;
    }

    const chiTab = document.getElementById('statistical-insights');
    if (chiTab && !chiTab.classList.contains('active')) {
      return;
    }

    renderChiFactorChart('weather-chart', tests.weather_conditions, priorPct, 'weather-peak-badge', 'weather-footer');
    renderChiFactorChart('light-chart', tests.light_conditions, priorPct, 'light-peak-badge', 'light-footer');
    renderChiFactorChart('road-type-chart', tests.road_type, priorPct, 'road-type-peak-badge', 'road-type-footer');
    renderChiFactorChart('junction-chart', tests.junction_detail, priorPct, 'junction-peak-badge', 'junction-footer');
  }

  async function loadChiSquare() {
    if (!AuthPortal.isAuthenticated()) return;
    let data = null;
    try {
      const res = await AuthPortal.apiFetch('/api/collisions/chi-square');
      if (res.ok) data = await res.json();
    } catch {
      // Fallback
    }
    if (!data) {
      data = getBundle()?.chi_square_report || null;
    }
    if (data) {
      state.chiData = data;
      if (state.activeTab === 'statistical-insights') {
        renderChiSquareInsights(data);
      }
    }
  }

  function renderModelBenchmarks(data) {
    if (!data || !data.models_evaluations) return;
    const evalsObj = Array.isArray(data.models_evaluations)
      ? (data.models_evaluations[0] || {})
      : data.models_evaluations;
    const entries = Object.values(evalsObj);
    const kKey = `K_${state.benchmarkK}`;

    const pHdr = document.getElementById('benchmark-k-header-p');
    const rHdr = document.getElementById('benchmark-k-header-r');
    if (pHdr) pHdr.textContent = String(state.benchmarkK);
    if (rHdr) rHdr.textContent = String(state.benchmarkK);

    const tbody = document.querySelector('#models-table tbody');
    if (tbody) {
      tbody.innerHTML = entries
        .map((m) => {
          const mk = m.metrics_at_k?.[kKey] || {};
          const pCi = Array.isArray(mk.precision_at_k_ci95)
            ? `[${(mk.precision_at_k_ci95[0] * 100).toFixed(1)}%, ${(mk.precision_at_k_ci95[1] * 100).toFixed(1)}%]`
            : '—';
          const rCi = Array.isArray(mk.recall_at_k_ci95)
            ? `[${(mk.recall_at_k_ci95[0] * 100).toFixed(2)}%, ${(mk.recall_at_k_ci95[1] * 100).toFixed(2)}%]`
            : '—';
          const isBaseline = String(m.model_name).toLowerCase().includes('baseline');
          return `
            <tr style="${isBaseline ? 'opacity:0.85;' : ''}">
              <td><strong>${escapeHtml(m.model_name)}</strong></td>
              <td><strong>${Number(m.roc_auc || 0).toFixed(4)}</strong></td>
              <td>${Number(mk.precision_at_k_percent || 0).toFixed(1)}%</td>
              <td style="font-family:var(--font-mono,monospace); font-size:0.82rem;">${pCi}</td>
              <td>${Number(mk.recall_at_k_percent || 0).toFixed(2)}%</td>
              <td style="font-family:var(--font-mono,monospace); font-size:0.82rem;">${rCi}</td>
              <td>${(Number(m.f1_score || 0) * 100).toFixed(2)}%</td>
              <td>${(Number(m.accuracy || 0) * 100).toFixed(2)}%</td>
            </tr>
          `;
        })
        .join('');
    }

    const benchTab = document.getElementById('model-benchmarks');
    if (benchTab && !benchTab.classList.contains('active')) {
      return;
    }

    const chartEl = document.getElementById('benchmark-chart');
    if (chartEl && typeof Plotly !== 'undefined' && entries.length > 0) {
      const palette = getThemePalette();
      const names = entries.map((m) => m.model_name);
      const aucs = entries.map((m) => Number(m.roc_auc || 0) * 100);
      const precs = entries.map((m) => Number(m.metrics_at_k?.[kKey]?.precision_at_k_percent || 0));
      const f1s = entries.map((m) => Number(m.f1_score || 0) * 100);

      Plotly.react(chartEl, [
        { type: 'bar', name: 'ROC-AUC (%)', x: names, y: aucs, marker: { color: '#B945F7' } },
        { type: 'bar', name: `Precision@${state.benchmarkK} (%)`, x: names, y: precs, marker: { color: '#289E6B' } },
        { type: 'bar', name: 'F1-Score (%)', x: names, y: f1s, marker: { color: '#5D8CF0' } }
      ], {
        height: 360,
        autosize: true,
        barmode: 'group',
        margin: { t: 36, r: 28, b: 90, l: 58 },
        paper_bgcolor: palette.bg,
        plot_bgcolor: palette.bg,
        font: { color: palette.text },
        legend: { orientation: 'h', y: 1.14 },
        yaxis: { title: 'Score (%)', range: [0, 100], gridcolor: palette.grid }
      }, { displayModeBar: false, responsive: true });
    }
  }

  async function loadModelBenchmarks() {
    if (!AuthPortal.isAuthenticated()) return;
    let data = null;
    try {
      const res = await AuthPortal.apiFetch('/api/collisions/models');
      if (res.ok) data = await res.json();
    } catch {
      // Fallback
    }
    if (!data) {
      const b = getBundle()?.model_benchmark || getBundle()?.models;
      if (b) {
        data = b.models_evaluations ? b : { models_evaluations: b };
      }
    }
    if (data) {
      state.modelsData = data;
      if (state.activeTab === 'model-benchmarks') {
        renderModelBenchmarks(data);
      }
    }
  }

  async function retrainAllModels() {
    const btn = document.getElementById('retrain-models-btn');
    const status = document.getElementById('retrain-status-msg');
    if (!AuthPortal.isAuthenticated()) {
      AuthPortal.openLoginModal('Sign in as a Road Safety Officer to retrain ML models.');
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ Training 4 Models on STATS19...';
    }
    if (status) {
      status.style.display = 'block';
      status.style.color = '#B5742A';
      status.textContent = 'Retraining Logistic Regression, Random Forest, Decision Tree, and XGBoost on 101,525 STATS19 records...';
    }

    try {
      const res = await AuthPortal.apiFetch('/api/models/retrain', { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (status) {
          status.style.color = '#C24134';
          status.textContent = data.error || `Retrain failed (HTTP ${res.status}).`;
        }
        return;
      }

      if (status) {
        status.style.color = '#2E7D56';
        status.textContent = data.message || 'All 4 ML models & SHAP explainers retrained successfully.';
      }
      await Promise.all([loadModelBenchmarks(), loadLookups(), checkApiHealth()]);
      if (window.SoundFX) window.SoundFX.playSuccess?.();
    } catch (err) {
      console.error('Retrain error:', err);
      if (status) {
        status.style.color = '#C24134';
        status.textContent = 'Retrain failed: backend server unreachable.';
      }
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '🔄 Retrain All 4 Models';
      }
    }
  }

  async function loadAuditLogs() {
    AuthPortal.updateAuthUI();
    const tbody = document.querySelector('#logs-table tbody');
    if (!tbody) return;

    if (!AuthPortal.isAuthenticated() || !AuthPortal.isOfficer()) {
      tbody.innerHTML = '';
      return;
    }

    try {
      const res = await AuthPortal.apiFetch('/api/collisions/history?limit=100');
      if (res.status === 401 || res.status === 403) {
        AuthPortal.updateAuthUI();
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const logs = data.query_logs || [];

      if (logs.length === 0) {
        tbody.innerHTML = '<tr><td colspan="13" style="text-align:center; padding:1.5rem;">No risk evaluations logged in SQLite yet.</td></tr>';
        return;
      }

      tbody.innerHTML = logs
        .map((row) => {
          const offLabel = row.officer_id ? `<strong>${escapeHtml(row.officer_id)}</strong><br>` : '';
          return `
            <tr>
              <td><strong>#${escapeHtml(row.id)}</strong></td>
              <td style="font-size:0.82rem; white-space:nowrap;">${escapeHtml(row.timestamp)}</td>
              <td style="font-size:0.82rem;">${offLabel}${escapeHtml(row.user_email || 'system')}</td>
              <td style="font-size:0.82rem;">${escapeHtml(row.serving_model_name)}</td>
              <td>${escapeHtml(row.road_type_label)}</td>
              <td>${escapeHtml(row.junction_label)}</td>
              <td>${escapeHtml(row.weather_label)}</td>
              <td>${escapeHtml(row.light_label)}</td>
              <td><span class="badge badge-speed">${escapeHtml(row.speed_limit)}</span></td>
              <td><strong>${Number(row.predicted_risk_score_percent || 0).toFixed(2)}%</strong></td>
              <td><span class="badge badge-multiplier">${Number(row.bayesian_risk_multiplier || 1.0).toFixed(2)}x</span></td>
              <td>${escapeHtml(row.risk_category)}</td>
              <td>${formatNumber(row.historical_matches)}</td>
            </tr>
          `;
        })
        .join('');
    } catch (err) {
      console.error('Audit logs error:', err);
      tbody.innerHTML = '<tr><td colspan="13" style="text-align:center; padding:1.5rem;">Unable to reach backend /api/collisions/history.</td></tr>';
    }
  }

  async function loadAllOfficerDashboardData() {
    if (!AuthPortal.isAuthenticated()) return;
    await loadLookups();
    await Promise.all([
      loadEdaAnalytics(),
      loadChiSquare(),
      loadModelBenchmarks(),
      loadShortlist(),
      loadAuditLogs()
    ]);
  }

  function clearDashboardStateOnLogout() {
    state.lookups = null;
    state.edaData = null;
    state.chiData = null;
    state.modelsData = null;
    state.shortlistData = null;
    state.activeTab = 'risk-evaluator';
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === 'risk-evaluator');
    });
    document.querySelectorAll('.tab-content').forEach((panel) => {
      panel.classList.toggle('active', panel.id === 'risk-evaluator');
    });
    resetEvaluatorToZero();
    const shortlistBody = document.querySelector('#shortlist-table tbody');
    if (shortlistBody) shortlistBody.innerHTML = '';
    const logsBody = document.querySelector('#logs-table tbody');
    if (logsBody) logsBody.innerHTML = '';
    const modelsBody = document.querySelector('#models-table tbody');
    if (modelsBody) modelsBody.innerHTML = '';
  }

  function switchTab(tabId) {
    if (!AuthPortal.isAuthenticated()) {
      AuthPortal.showView('landing');
      return;
    }
    state.activeTab = tabId;
    sessionStorage.setItem('stats19_active_tab', tabId);
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === tabId);
    });
    document.querySelectorAll('.tab-content').forEach((panel) => {
      panel.classList.toggle('active', panel.id === tabId);
    });

    if (window.SoundFX) window.SoundFX.playClick?.();

    requestAnimationFrame(() => {
      if (tabId === 'risk-evaluator') {
        renderGaugeChart(state.lastRiskResult ? state.lastRiskResult.predicted_risk_score_percent : 0);
      } else if (tabId === 'priority-shortlist') {
        loadShortlist();
      } else if (tabId === 'eda-gallery') {
        if (state.edaData) renderEdaDashboard(state.edaData);
        else loadEdaAnalytics();
      } else if (tabId === 'statistical-insights') {
        if (state.chiData) renderChiSquareInsights(state.chiData);
        else loadChiSquare();
      } else if (tabId === 'model-benchmarks') {
        if (state.modelsData) renderModelBenchmarks(state.modelsData);
        else loadModelBenchmarks();
      } else if (tabId === 'audit-logs') {
        loadAuditLogs();
      }
      resizeVisiblePlotlyCharts();
    });
  }

  function openApiConfigModal() {
    const current = AuthPortal.getApiBase() || window.location.origin;
    const entered = window.prompt(
      'Enter Flask Backend API Base URL (leave empty for same-origin):',
      current
    );
    if (entered === null) return;
    const trimmed = entered.trim();
    if (trimmed === window.location.origin) {
      AuthPortal.setApiBase('');
    } else {
      AuthPortal.setApiBase(trimmed);
    }
    checkApiHealth().then(() => {
      if (AuthPortal.isAuthenticated()) {
        loadAllOfficerDashboardData();
      }
    });
  }

  function bindUiEvents() {
    const themeSel = document.getElementById('theme-selector');
    if (themeSel) {
      themeSel.addEventListener('change', (e) => applyTheme(e.target.value));
    }

    document.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const target = btn.getAttribute('data-tab');
        if (target) switchTab(target);
      });
    });

    document.querySelectorAll('.preset-chip').forEach((chip) => {
      chip.addEventListener('click', () => applyPreset(chip.getAttribute('data-preset')));
    });

    ['road_type', 'junction_detail', 'weather_conditions', 'light_conditions', 'speed_limit'].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener('change', () => {
        updateConditionsStrip();
      });
    });

    const kSlider = document.getElementById('k-slider');
    if (kSlider) {
      kSlider.addEventListener('input', (e) => {
        const val = e.target.value;
        const lbl = document.getElementById('k-value');
        if (lbl) lbl.textContent = val;
        clearTimeout(state.kDebounceTimer);
        state.kDebounceTimer = setTimeout(() => loadShortlist(val), 180);
      });
    }

    const exportShortlistBtn = document.getElementById('export-csv-btn');
    if (exportShortlistBtn) {
      exportShortlistBtn.addEventListener('click', () => {
        const k = Number(document.getElementById('k-slider')?.value || 25);
        downloadCsv(`/api/collisions/shortlist/csv?k=${k}`, `council_safety_shortlist_top${k}.csv`);
      });
    }

    const benchmarkKSel = document.getElementById('benchmark-k-select');
    if (benchmarkKSel) {
      benchmarkKSel.addEventListener('change', (e) => {
        state.benchmarkK = Number(e.target.value) || 25;
        if (state.modelsData) renderModelBenchmarks(state.modelsData);
      });
    }

    const retrainBtn = document.getElementById('retrain-models-btn');
    if (retrainBtn) retrainBtn.addEventListener('click', retrainAllModels);

    const refreshLogsBtn = document.getElementById('refresh-logs-btn');
    if (refreshLogsBtn) refreshLogsBtn.addEventListener('click', loadAuditLogs);

    const exportLogsBtn = document.getElementById('export-logs-csv-btn');
    if (exportLogsBtn) {
      exportLogsBtn.addEventListener('click', () => {
        downloadCsv('/api/collisions/history/csv', 'collision_query_audit_logs.csv');
      });
    }

    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(resizeVisiblePlotlyCharts, 140);
    });
  }

  async function initApp() {
    applyTheme(localStorage.getItem(THEME_KEY) || 'extej-light');
    bindUiEvents();
    resetEvaluatorToZero();
    await checkApiHealth();
    if (AuthPortal.isAuthenticated()) {
      await loadAllOfficerDashboardData();
      const savedTab = sessionStorage.getItem('stats19_active_tab');
      if (savedTab && savedTab !== state.activeTab) {
        switchTab(savedTab);
      }
    }
  }

  window.evaluateRisk = evaluateRisk;
  window.applyPreset = applyPreset;
  window.applyScenarioPreset = applyPreset;
  window.switchTab = switchTab;
  window.setAppTheme = applyTheme;
  window.openApiConfigModal = openApiConfigModal;

  window.onDashboardShown = () => {
    AuthPortal.updateAuthUI();
    if (AuthPortal.isAuthenticated() && !state.lookups) {
      loadAllOfficerDashboardData();
    }
    requestAnimationFrame(() => {
      renderGaugeChart(state.lastRiskResult ? state.lastRiskResult.predicted_risk_score_percent : 0);
      if (state.activeTab === 'eda-gallery' && state.edaData) renderEdaDashboard(state.edaData);
      if (state.activeTab === 'statistical-insights' && state.chiData) renderChiSquareInsights(state.chiData);
      if (state.activeTab === 'model-benchmarks' && state.modelsData) renderModelBenchmarks(state.modelsData);
      if (state.activeTab === 'audit-logs') loadAuditLogs();
      resizeVisiblePlotlyCharts();
    });
  };

  window.onAuthStateChanged = (user) => {
    AuthPortal.updateAuthUI();
    if (user) {
      loadAllOfficerDashboardData();
    } else {
      clearDashboardStateOnLogout();
    }
  };

  document.addEventListener('DOMContentLoaded', initApp);
})();
