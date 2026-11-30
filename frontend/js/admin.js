/* ============================================================================
   UK Road Safety Authority - Admin Authentication & Officer Management Portal
   ============================================================================ */

const AdminPortal = (() => {
  const ADMIN_TOKEN_KEY = 'stats19_admin_token';
  const ADMIN_USER_KEY = 'stats19_admin_user';
  const THEME_KEY = 'stats19_ui_theme_v2';

  let officersCache = [];

  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function getApiBase() {
    const params = new URLSearchParams(window.location.search);
    const apiParam = (params.get('api') || '').trim().replace(/\/+$/, '');
    if (apiParam) {
      localStorage.setItem('stats19_api_base', apiParam);
      return apiParam;
    }
    const custom = localStorage.getItem('stats19_api_base');
    if (custom) return custom.replace(/\/+$/, '');
    const configured = (window.APP_CONFIG?.API_BASE_URL || '').trim().replace(/\/+$/, '');
    if (configured) return configured;
    const host = (window.location.hostname || '').toLowerCase();
    if (window.location.protocol === 'file:' || host.endsWith('.web.app') || host.endsWith('.firebaseapp.com')) {
      return 'http://127.0.0.1:5000';
    }
    return '';
  }

  function buildUrl(path) {
    if (/^https?:\/\//i.test(path)) return path;
    const normalized = path.startsWith('/') ? path : `/${path}`;
    return `${getApiBase()}${normalized}`;
  }

  function getToken() {
    return sessionStorage.getItem(ADMIN_TOKEN_KEY) || '';
  }

  function getUser() {
    try {
      const raw = sessionStorage.getItem(ADMIN_USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function saveSession(token, user) {
    if (token) sessionStorage.setItem(ADMIN_TOKEN_KEY, token);
    if (user) sessionStorage.setItem(ADMIN_USER_KEY, JSON.stringify(user));
  }

  function clearSession() {
    sessionStorage.removeItem(ADMIN_TOKEN_KEY);
    sessionStorage.removeItem(ADMIN_USER_KEY);
    localStorage.removeItem(ADMIN_TOKEN_KEY);
    localStorage.removeItem(ADMIN_USER_KEY);
  }

  async function adminFetch(path, options = {}) {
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

    const res = await fetch(url, Object.assign({}, options, {
      headers,
      body,
      credentials: url.startsWith('http') ? 'omit' : 'same-origin'
    }));

    if ((res.status === 401 || res.status === 403) && !path.includes('/api/admin/login')) {
      clearSession();
      showLoginView('Administrator session expired or unauthorized. Please sign in.');
    }
    return res;
  }

  function applyTheme(theme) {
    const validThemes = ['extej-light', 'extej-dark', 'claude', 'claude-dark', 'titanium', 'cyber', 'emerald'];
    const selected = validThemes.includes(theme) ? theme : 'extej-light';
    document.documentElement.setAttribute('data-theme', selected);
    localStorage.setItem(THEME_KEY, selected);
    const sel = document.getElementById('admin-theme-selector');
    if (sel && sel.value !== selected) sel.value = selected;
  }

  function setLoginStatus(msg, type = 'info') {
    const el = document.getElementById('admin-login-status');
    if (!el) return;
    if (!msg) {
      el.textContent = '';
      return;
    }
    const colors = { error: '#C24134', success: '#2E7D56', info: '#5C544B' };
    el.textContent = msg;
    el.style.color = colors[type] || colors.info;
    el.style.fontWeight = type === 'error' ? '600' : '500';
  }

  function showBanner(elementId, msg, isError = false) {
    const el = document.getElementById(elementId);
    if (!el) return;
    if (!msg) {
      el.style.display = 'none';
      el.textContent = '';
      return;
    }
    el.style.display = 'block';
    el.className = `admin-feedback-banner ${isError ? 'is-error' : 'is-success'}`;
    el.textContent = msg;
  }

  function showLoginView(notice = '') {
    const loginSec = document.getElementById('admin-login-section');
    const dashSec = document.getElementById('admin-dashboard-section');
    const logoutBtn = document.getElementById('admin-logout-btn');
    if (loginSec) loginSec.style.display = 'flex';
    if (dashSec) dashSec.style.display = 'none';
    if (logoutBtn) logoutBtn.style.display = 'none';
    if (notice) setLoginStatus(notice, 'error');
  }

  function showDashboardView(user) {
    const loginSec = document.getElementById('admin-login-section');
    const dashSec = document.getElementById('admin-dashboard-section');
    const logoutBtn = document.getElementById('admin-logout-btn');

    if (loginSec) loginSec.style.display = 'none';
    if (dashSec) dashSec.style.display = 'block';
    if (logoutBtn) logoutBtn.style.display = 'inline-flex';

    loadOfficers();
  }

  async function handleAdminLogin(e) {
    e.preventDefault();
    const identifier = (document.getElementById('admin-identifier')?.value || '').trim();
    const password = document.getElementById('admin-password')?.value || '';
    const btn = document.getElementById('admin-login-submit-btn');

    if (!identifier || !password) {
      setLoginStatus('Administrator ID/email and password are required.', 'error');
      return;
    }

    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Verifying Administrator...';
    }
    setLoginStatus('Authenticating with backend...', 'info');

    try {
      const res = await adminFetch('/api/admin/login', {
        method: 'POST',
        body: { identifier, password }
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setLoginStatus(data.error || `Sign in failed (HTTP ${res.status}).`, 'error');
        if (window.SoundFX) window.SoundFX.playError?.();
        return;
      }

      saveSession(data.token, data.user);
      const passEl = document.getElementById('admin-password');
      if (passEl) passEl.value = '';
      setLoginStatus('', 'info');
      if (window.SoundFX) window.SoundFX.playSuccess?.();
      showDashboardView(data.user);
    } catch (err) {
      console.error('Admin login error:', err);
      const endpoint = getApiBase() || window.location.origin;
      setLoginStatus(`Backend API unreachable (${endpoint}). Ensure the Hugging Face/Docker backend is running.`, 'error');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = 'Sign In to Admin Dashboard &rarr;';
      }
    }
  }

  async function handleLogout() {
    try {
      await adminFetch('/api/admin/logout', { method: 'POST' });
    } catch {
      // Ignore transient errors
    }
    clearSession();
    if (window.SoundFX) window.SoundFX.playClick?.();
    window.location.href = '/';
  }

  async function loadOfficers() {
    try {
      const res = await adminFetch('/api/admin/officers');
      if (!res.ok) return;
      const data = await res.json();
      officersCache = data.officers || [];
      const stats = data.stats || {};

      const totEl = document.getElementById('stat-total-officers');
      const actEl = document.getElementById('stat-active-officers');
      const inactEl = document.getElementById('stat-inactive-officers');
      const qryEl = document.getElementById('stat-total-queries');

      if (totEl) totEl.textContent = String(stats.total_officers ?? officersCache.length);
      if (actEl) actEl.textContent = String(stats.active_officers ?? officersCache.filter((o) => o.is_active).length);
      if (inactEl) inactEl.textContent = String(stats.inactive_officers ?? officersCache.filter((o) => !o.is_active).length);
      if (qryEl) qryEl.textContent = String(stats.total_queries ?? 0);

      renderOfficersTable();
    } catch (err) {
      console.error('Load officers error:', err);
      showBanner('admin-table-feedback', 'Unable to fetch officers directory from backend.', true);
    }
  }

  function renderOfficersTable() {
    const tbody = document.querySelector('#admin-officers-table tbody');
    if (!tbody) return;

    const search = (document.getElementById('officer-search-input')?.value || '').trim().toLowerCase();
    const filterStatus = document.getElementById('officer-status-filter')?.value || 'all';

    const filtered = officersCache.filter((o) => {
      if (filterStatus === 'active' && !o.is_active) return false;
      if (filterStatus === 'inactive' && o.is_active) return false;
      if (!search) return true;
      const hay = `${o.officer_id} ${o.name} ${o.email} ${o.contact_number} ${o.department}`.toLowerCase();
      return hay.includes(search);
    });

    if (filtered.length === 0) {
      tbody.innerHTML = '<tr><td colspan="8" style="text-align:center; padding:1.5rem;">No Road Safety Officers match the current filter.</td></tr>';
      return;
    }

    tbody.innerHTML = filtered
      .map((o) => {
        const statusBadge = o.is_active
          ? '<span class="status-pill-active">● Active</span>'
          : '<span class="status-pill-inactive">● Deactivated</span>';
        const toggleBtn = o.is_active
          ? `<button type="button" class="btn btn-xs btn-danger-outline" data-action="deactivate" data-id="${o.id}">Deactivate</button>`
          : `<button type="button" class="btn btn-xs btn-success-outline" data-action="activate" data-id="${o.id}">Activate</button>`;

        return `
          <tr>
            <td><strong style="font-family:var(--font-mono,monospace);">${escapeHtml(o.officer_id)}</strong></td>
            <td><strong>${escapeHtml(o.name)}</strong></td>
            <td>${escapeHtml(o.email)}</td>
            <td>${escapeHtml(o.contact_number || '—')}</td>
            <td>${escapeHtml(o.department || 'Highway Safety Division')}</td>
            <td>${statusBadge}</td>
            <td style="font-size:0.82rem; white-space:nowrap;">${escapeHtml(o.created_at || '—')}</td>
            <td>
              <div class="action-btn-group">
                <button type="button" class="btn btn-secondary btn-xs" data-action="edit" data-id="${o.id}">✏️ Edit</button>
                <button type="button" class="btn btn-secondary btn-xs" data-action="reset" data-id="${o.id}">🔑 Reset Password</button>
                ${toggleBtn}
              </div>
            </td>
          </tr>
        `;
      })
      .join('');
  }

  function generateStrongPassword() {
    const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789@#$';
    let pwd = 'RSO@';
    for (let i = 0; i < 8; i += 1) {
      pwd += chars.charAt(Math.floor(Math.random() * chars.length));
    }
    const input = document.getElementById('reg-officer-password');
    if (input) input.value = pwd;
  }

  async function handleRegisterOfficer(e) {
    e.preventDefault();
    showBanner('admin-register-feedback', '');

    const payload = {
      officer_id: (document.getElementById('reg-officer-id')?.value || '').trim().toUpperCase(),
      name: (document.getElementById('reg-officer-name')?.value || '').trim(),
      email: (document.getElementById('reg-officer-email')?.value || '').trim(),
      contact_number: (document.getElementById('reg-officer-contact')?.value || '').trim(),
      department: (document.getElementById('reg-officer-dept')?.value || '').trim(),
      password: document.getElementById('reg-officer-password')?.value || ''
    };

    const btn = document.getElementById('reg-officer-submit-btn');
    if (btn) btn.disabled = true;

    try {
      const res = await adminFetch('/api/admin/officers', { method: 'POST', body: payload });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showBanner('admin-register-feedback', data.error || `Registration failed (HTTP ${res.status}).`, true);
        if (window.SoundFX) window.SoundFX.playError?.();
        return;
      }

      const o = data.officer;
      showBanner(
        'admin-register-feedback',
        `Officer ${o.officer_id} (${o.name}) created cleanly and activated immediately. Provide Officer ID "${o.officer_id}" and assigned password securely to the officer.`,
        false
      );
      if (window.SoundFX) window.SoundFX.playSuccess?.();
      document.getElementById('register-officer-form')?.reset();
      const deptInput = document.getElementById('reg-officer-dept');
      if (deptInput) deptInput.value = 'Highway Safety Division';
      await loadOfficers();
    } catch (err) {
      console.error('Register officer error:', err);
      showBanner('admin-register-feedback', 'Server unreachable while creating officer.', true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function openEditModal(officerIdNum) {
    const officer = officersCache.find((o) => Number(o.id) === Number(officerIdNum));
    if (!officer) return;

    document.getElementById('edit-record-id').value = String(officer.id);
    document.getElementById('edit-officer-id').value = officer.officer_id || '';
    document.getElementById('edit-officer-name').value = officer.name || '';
    document.getElementById('edit-officer-email').value = officer.email || '';
    document.getElementById('edit-officer-contact').value = officer.contact_number || '';
    document.getElementById('edit-officer-dept').value = officer.department || '';
    const status = document.getElementById('edit-modal-status');
    if (status) status.textContent = '';

    document.getElementById('edit-officer-modal').style.display = 'flex';
  }

  function closeEditModal() {
    document.getElementById('edit-officer-modal').style.display = 'none';
  }

  async function handleSaveEdit(e) {
    e.preventDefault();
    const recordId = document.getElementById('edit-record-id').value;
    const statusEl = document.getElementById('edit-modal-status');
    const payload = {
      officer_id: document.getElementById('edit-officer-id').value.trim().toUpperCase(),
      name: document.getElementById('edit-officer-name').value.trim(),
      email: document.getElementById('edit-officer-email').value.trim(),
      contact_number: document.getElementById('edit-officer-contact').value.trim(),
      department: document.getElementById('edit-officer-dept').value.trim()
    };

    try {
      const res = await adminFetch(`/api/admin/officers/${recordId}`, { method: 'PUT', body: payload });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (statusEl) {
          statusEl.textContent = data.error || 'Update failed.';
          statusEl.style.color = '#C24134';
        }
        return;
      }
      closeEditModal();
      showBanner('admin-table-feedback', `Updated details for Officer ${data.officer.officer_id}.`, false);
      if (window.SoundFX) window.SoundFX.playSuccess?.();
      await loadOfficers();
    } catch {
      if (statusEl) {
        statusEl.textContent = 'Backend unreachable.';
        statusEl.style.color = '#C24134';
      }
    }
  }

  function openResetModal(officerIdNum) {
    const officer = officersCache.find((o) => Number(o.id) === Number(officerIdNum));
    if (!officer) return;

    document.getElementById('reset-record-id').value = String(officer.id);
    document.getElementById('reset-new-password').value = '';
    document.getElementById('reset-modal-subtitle').textContent =
      `Assign a new password for ${officer.name} (${officer.officer_id}).`;
    const status = document.getElementById('reset-modal-status');
    if (status) status.textContent = '';

    document.getElementById('reset-password-modal').style.display = 'flex';
  }

  function closeResetModal() {
    document.getElementById('reset-password-modal').style.display = 'none';
  }

  async function handleResetPassword(e) {
    e.preventDefault();
    const recordId = document.getElementById('reset-record-id').value;
    const password = document.getElementById('reset-new-password').value;
    const statusEl = document.getElementById('reset-modal-status');

    try {
      const res = await adminFetch(`/api/admin/officers/${recordId}/reset-password`, {
        method: 'POST',
        body: { password }
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (statusEl) {
          statusEl.textContent = data.error || 'Password reset failed.';
          statusEl.style.color = '#C24134';
        }
        return;
      }
      closeResetModal();
      showBanner('admin-table-feedback', data.message || 'Password updated cleanly.', false);
      if (window.SoundFX) window.SoundFX.playSuccess?.();
    } catch {
      if (statusEl) {
        statusEl.textContent = 'Backend unreachable.';
        statusEl.style.color = '#C24134';
      }
    }
  }

  async function toggleOfficerStatus(recordId, activeState) {
    try {
      const res = await adminFetch(`/api/admin/officers/${recordId}/status`, {
        method: 'PATCH',
        body: { is_active: activeState }
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showBanner('admin-table-feedback', data.error || 'Status update failed.', true);
        return;
      }
      showBanner('admin-table-feedback', data.message, false);
      if (window.SoundFX) window.SoundFX.playClick?.();
      await loadOfficers();
    } catch {
      showBanner('admin-table-feedback', 'Server unreachable while updating officer status.', true);
    }
  }

  function bindEvents() {
    document.getElementById('admin-theme-selector')?.addEventListener('change', (e) => applyTheme(e.target.value));
    document.getElementById('admin-login-form')?.addEventListener('submit', handleAdminLogin);
    document.getElementById('admin-logout-btn')?.addEventListener('click', handleLogout);
    document.getElementById('register-officer-form')?.addEventListener('submit', handleRegisterOfficer);
    document.getElementById('generate-temp-pwd-btn')?.addEventListener('click', generateStrongPassword);
    document.getElementById('refresh-officers-btn')?.addEventListener('click', loadOfficers);
    document.getElementById('officer-search-input')?.addEventListener('input', renderOfficersTable);
    document.getElementById('officer-status-filter')?.addEventListener('change', renderOfficersTable);

    document.getElementById('close-edit-modal-btn')?.addEventListener('click', closeEditModal);
    document.getElementById('edit-officer-form')?.addEventListener('submit', handleSaveEdit);
    document.getElementById('edit-officer-modal')?.addEventListener('click', (e) => {
      if (e.target.id === 'edit-officer-modal') closeEditModal();
    });

    document.getElementById('close-reset-modal-btn')?.addEventListener('click', closeResetModal);
    document.getElementById('reset-password-form')?.addEventListener('submit', handleResetPassword);
    document.getElementById('reset-password-modal')?.addEventListener('click', (e) => {
      if (e.target.id === 'reset-password-modal') closeResetModal();
    });

    document.querySelector('#admin-officers-table tbody')?.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-action]');
      if (!btn) return;
      const action = btn.getAttribute('data-action');
      const id = Number(btn.getAttribute('data-id'));
      if (action === 'edit') openEditModal(id);
      else if (action === 'reset') openResetModal(id);
      else if (action === 'deactivate') toggleOfficerStatus(id, false);
      else if (action === 'activate') toggleOfficerStatus(id, true);
    });
  }

  async function init() {
    localStorage.removeItem(ADMIN_TOKEN_KEY);
    localStorage.removeItem(ADMIN_USER_KEY);
    applyTheme(localStorage.getItem(THEME_KEY) || 'extej-light');
    bindEvents();

    const token = getToken();
    const cachedUser = getUser();
    if (!token) {
      showLoginView('');
      return;
    }

    if (cachedUser && cachedUser.role === 'admin') {
      showDashboardView(cachedUser);
    }

    try {
      const res = await adminFetch('/api/admin/me');
      if (res.ok) {
        const data = await res.json();
        if (data.authenticated && data.user && data.user.role === 'admin') {
          saveSession(token, data.user);
          showDashboardView(data.user);
          return;
        }
      }
    } catch {
      // Fall back to login view if unreachable
    }
    clearSession();
    showLoginView('');
  }

  return { init };
})();

document.addEventListener('DOMContentLoaded', () => {
  AdminPortal.init();
});
