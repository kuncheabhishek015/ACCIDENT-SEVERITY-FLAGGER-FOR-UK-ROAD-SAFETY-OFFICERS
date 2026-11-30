/* ============================================================================
   UK Road Safety Officer Flagger - Officer-Only Authentication Portal
   Restricts dashboard access exclusively to active Officers provisioned by Admin.
   ============================================================================ */

const AuthPortal = (() => {
  const TOKEN_KEY = 'stats19_officer_token';
  const USER_KEY = 'stats19_officer_user';
  const API_BASE_KEY = 'stats19_api_base';
  const VIEW_KEY = 'stats19_active_view';

  function getApiBase() {
    const params = new URLSearchParams(window.location.search);
    const apiParam = (params.get('api') || '').trim().replace(/\/+$/, '');
    if (apiParam) {
      localStorage.setItem(API_BASE_KEY, apiParam);
      return apiParam;
    }
    const custom = localStorage.getItem(API_BASE_KEY);
    if (custom) return custom.replace(/\/+$/, '');
    const configured = (window.APP_CONFIG?.API_BASE_URL || '').trim().replace(/\/+$/, '');
    if (configured) return configured;
    const host = (window.location.hostname || '').toLowerCase();
    if (window.location.protocol === 'file:' || host.endsWith('.web.app') || host.endsWith('.firebaseapp.com')) {
      return 'http://127.0.0.1:5000';
    }
    return '';
  }

  function setApiBase(url) {
    const clean = (url || '').trim().replace(/\/+$/, '');
    if (!clean) {
      localStorage.removeItem(API_BASE_KEY);
    } else {
      localStorage.setItem(API_BASE_KEY, clean);
    }
  }

  function buildUrl(path) {
    if (/^https?:\/\//i.test(path)) return path;
    const base = getApiBase();
    const normalized = path.startsWith('/') ? path : `/${path}`;
    return `${base}${normalized}`;
  }

  function getToken() {
    return sessionStorage.getItem(TOKEN_KEY) || '';
  }

  function getUser() {
    try {
      const raw = sessionStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function saveSession(token, user) {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    if (user) sessionStorage.setItem(USER_KEY, JSON.stringify(user));
  }

  function clearSession() {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
    sessionStorage.removeItem(VIEW_KEY);
    sessionStorage.removeItem('stats19_active_tab');
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  function isAuthenticated() {
    const token = getToken();
    const user = getUser();
    return Boolean(token && user && user.is_active !== false && user.role === 'officer');
  }

  function isOfficer() {
    const user = getUser();
    if (!user) return false;
    return Boolean(user.is_active !== false && user.role === 'officer');
  }

  function hasPermission(permission) {
    const user = getUser();
    if (!user || !isOfficer()) return false;
    const perms = user.permissions;
    if (perms && typeof perms === 'object' && permission in perms) {
      return Boolean(perms[permission]);
    }
    return isOfficer();
  }

  async function apiFetch(path, options = {}) {
    const url = buildUrl(path);
    const headers = Object.assign({}, options.headers || {});
    const token = getToken();
    if (token && !headers.Authorization) {
      headers.Authorization = `Bearer ${token}`;
    }

    let body = options.body;
    if (body && typeof body === 'object' && !(body instanceof FormData)) {
      headers['Content-Type'] = headers['Content-Type'] || 'application/json';
      body = JSON.stringify(body);
    }

    const fetchOpts = Object.assign({}, options, {
      headers,
      body,
      credentials: url.startsWith('http') ? 'omit' : 'same-origin'
    });

    const response = await fetch(url, fetchOpts);
    if ((response.status === 401 || response.status === 403) && !path.includes('/api/auth/login')) {
      clearSession();
      updateAuthUI();
      if (document.getElementById('view-dashboard-page')?.style.display !== 'none') {
        showView('landing');
        openLoginModal('Your session has expired or your officer account was deactivated. Please sign in again.');
      }
    }
    return response;
  }

  function setStatusMsg(text, type = 'info') {
    const el = document.getElementById('login-status-msg');
    if (!el) return;
    if (!text) {
      el.textContent = '';
      el.style.color = '';
      return;
    }
    const colors = {
      error: '#C24134',
      success: '#2E7D56',
      info: '#5C544B'
    };
    el.textContent = text;
    el.style.color = colors[type] || colors.info;
    el.style.fontWeight = type === 'error' ? '600' : '500';
  }

  function openLoginModal(optionalNotice = '') {
    const overlay = document.getElementById('login-modal-overlay');
    if (!overlay) return;
    const idInput = document.getElementById('login-officer-id');
    const passInput = document.getElementById('login-password');
    if (passInput) passInput.value = '';
    setStatusMsg(optionalNotice || '', optionalNotice ? 'info' : 'info');
    overlay.style.display = 'flex';
    setTimeout(() => idInput?.focus(), 60);
  }

  function closeLoginModal() {
    const overlay = document.getElementById('login-modal-overlay');
    if (overlay) overlay.style.display = 'none';
    setStatusMsg('');
  }

  function openOrEnter() {
    if (isAuthenticated()) {
      showView('dashboard');
    } else {
      openLoginModal();
    }
  }

  async function handleSubmit(event) {
    if (event) event.preventDefault();
    const officerId = (document.getElementById('login-officer-id')?.value || '').trim().toUpperCase();
    const password = document.getElementById('login-password')?.value || '';
    const submitBtn = document.getElementById('login-submit-btn');

    if (!officerId || !password) {
      setStatusMsg('Officer ID and password are required.', 'error');
      return false;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = 'Verifying Officer Credentials...';
    }
    setStatusMsg('Authenticating Officer ID against database...', 'info');

    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: { officer_id: officerId, password }
      });
      const data = await res.json().catch(() => ({}));

      if (!res.ok) {
        setStatusMsg(data.error || `Sign in failed (HTTP ${res.status}).`, 'error');
        if (window.SoundFX) window.SoundFX.playError?.();
        return false;
      }

      saveSession(data.token, data.user);
      updateAuthUI();
      setStatusMsg(`Signed in as ${data.user.name} (${data.user.officer_id})`, 'success');
      if (window.SoundFX) window.SoundFX.playSuccess?.();

      const passInput = document.getElementById('login-password');
      if (passInput) passInput.value = '';

      setTimeout(() => {
        closeLoginModal();
        showView('dashboard');
        if (typeof window.onAuthStateChanged === 'function') {
          window.onAuthStateChanged(data.user);
        }
      }, 220);
      return true;
    } catch (err) {
      console.error('Officer sign in error:', err);
      const endpoint = getApiBase() || window.location.origin;
      setStatusMsg(`Backend API unreachable (${endpoint}). Ensure the Hugging Face/Docker backend is running.`, 'error');
      if (window.SoundFX) window.SoundFX.playError?.();
      return false;
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = 'Sign In &rarr;';
      }
    }
  }

  async function logout() {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    } catch {
      // Ignore transient network errors on logout
    }
    clearSession();
    updateAuthUI();
    showView('landing');
    if (window.SoundFX) window.SoundFX.playClick?.();
    if (typeof window.onAuthStateChanged === 'function') {
      window.onAuthStateChanged(null);
    }
  }

  async function syncSessionWithBackend() {
    const token = getToken();
    if (!token) {
      clearSession();
      updateAuthUI();
      return null;
    }
    try {
      const res = await apiFetch('/api/auth/me');
      if (res.ok) {
        const data = await res.json();
        if (data.authenticated && data.user && data.user.is_active !== false) {
          saveSession(token, data.user);
          updateAuthUI();
          return data.user;
        }
      }
      if (res.status === 401 || res.status === 403) {
        clearSession();
      }
    } catch {
      // Keep local view clean; API requests will still enforce backend validation
    }
    updateAuthUI();
    return getUser();
  }

  function updateAuthUI() {
    const user = getUser();
    const authed = isAuthenticated();

    const nameEl = document.getElementById('logged-officer-name');
    const avatarEl = document.getElementById('logged-avatar-badge');
    const signinBtn = document.getElementById('auth-signin-btn');
    const logoutBtn = document.getElementById('auth-logout-btn');
    const retrainBtn = document.getElementById('retrain-models-btn');
    const exportShortlistBtn = document.getElementById('export-csv-btn');
    const exportLogsBtn = document.getElementById('export-logs-csv-btn');
    const refreshLogsBtn = document.getElementById('refresh-logs-btn');
    const heroEnterBtn = document.getElementById('hero-enter-btn');

    if (authed && user) {
      if (nameEl) {
        nameEl.textContent = user.name || user.officer_id || 'Officer';
        nameEl.title = user.officer_id ? `${user.name} (${user.officer_id})` : (user.name || '');
      }
      if (avatarEl) avatarEl.textContent = '🛡️';
      if (signinBtn) signinBtn.style.display = 'none';
      if (logoutBtn) logoutBtn.style.display = 'inline-flex';
    } else {
      if (nameEl) nameEl.textContent = 'Officer Sign In';
      if (avatarEl) avatarEl.textContent = '🔒';
      if (signinBtn) signinBtn.style.display = 'inline-flex';
      if (logoutBtn) logoutBtn.style.display = 'none';
    }

    if (heroEnterBtn) {
      heroEnterBtn.innerHTML = '<span>OFFICER SIGN IN →</span>';
    }

    if (retrainBtn) retrainBtn.style.display = authed ? 'inline-flex' : 'none';
    if (exportShortlistBtn) exportShortlistBtn.style.display = authed ? 'inline-flex' : 'none';
    if (exportLogsBtn) exportLogsBtn.style.display = authed ? 'inline-flex' : 'none';
    if (refreshLogsBtn) refreshLogsBtn.style.display = authed ? 'inline-flex' : 'none';
  }

  function showView(viewName) {
    const landing = document.getElementById('view-landing-page');
    const dashboard = document.getElementById('view-dashboard-page');
    if (!landing || !dashboard) return;

    if (viewName === 'dashboard' && !isAuthenticated()) {
      landing.style.display = 'block';
      dashboard.style.display = 'none';
      sessionStorage.setItem(VIEW_KEY, 'landing');
      openLoginModal('Sign in with your assigned Officer ID and password to access the dashboard.');
      return;
    }

    const target = viewName === 'dashboard' ? 'dashboard' : 'landing';
    landing.style.display = target === 'landing' ? 'block' : 'none';
    dashboard.style.display = target === 'dashboard' ? 'block' : 'none';
    sessionStorage.setItem(VIEW_KEY, target);

    if (target === 'dashboard') {
      updateAuthUI();
      if (typeof window.onDashboardShown === 'function') {
        window.onDashboardShown();
      }
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function bindEvents() {
    const form = document.getElementById('officer-login-form');
    if (form) {
      form.addEventListener('submit', handleSubmit);
    }

    const overlay = document.getElementById('login-modal-overlay');
    if (overlay) {
      overlay.addEventListener('click', (e) => {
        if (e.target === overlay) closeLoginModal();
      });
    }
  }

  async function init() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    bindEvents();
    const savedView = sessionStorage.getItem(VIEW_KEY);
    if (savedView === 'dashboard' && isAuthenticated()) {
      showView('dashboard');
    } else {
      showView('landing');
    }
    const verifiedUser = await syncSessionWithBackend();
    updateAuthUI();
    if (sessionStorage.getItem(VIEW_KEY) === 'dashboard' && (!verifiedUser || !isAuthenticated())) {
      clearSession();
      showView('landing');
    }
  }

  return {
    init,
    getApiBase,
    setApiBase,
    buildUrl,
    getToken,
    getUser,
    isAuthenticated,
    isOfficer,
    hasPermission,
    apiFetch,
    openLoginModal,
    closeLoginModal,
    openOrEnter,
    logout,
    syncSessionWithBackend,
    updateAuthUI,
    showView
  };
})();

function showView(viewName) {
  AuthPortal.showView(viewName);
}

window.AuthPortal = AuthPortal;
window.showView = showView;

document.addEventListener('DOMContentLoaded', () => {
  AuthPortal.init();
});
