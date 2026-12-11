
(function () {
  function el(id) { return document.getElementById(id); }

  window._agrilandLoadReports = async function loadReports() {
    const box = el('reports-list');
    if (!box) return;
    function node(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
    box.textContent = '';
    try {
      const res = await fetch('/api/reports');
      const data = await res.json();
      const rows = data.reports || [];
      if (!rows.length) {
        box.appendChild(node('div', 'card card-custom p-3 text-muted', 'No assessments yet. Work through the steps on a parcel first.'));
        return;
      }
      rows.forEach(function (r) {
        const a = node('a', 'farm-item');
        a.href = '/api/plots/' + parseInt(r.plot_id, 10) + '/passport.pdf';
        const body = node('div', 'min-w-0');
        body.appendChild(node('div', 'nm', (r.plot_name || 'Parcel') + ' · ' + (r.crop || '')));
        body.appendChild(node('div', 'sz', 'Class ' + (r.suitability_class || '—') + ' · score ' + (r.score != null ? r.score : '—') +
          ' · ROI ' + (r.roi_percent != null ? r.roi_percent + '%' : 'not estimated yet') + (r.recommendation ? ' · ' + r.recommendation : '')));
        a.appendChild(body);
        a.appendChild(node('i', 'fa-solid fa-file-pdf chev'));
        box.appendChild(a);
      });
    } catch (e) {
      box.appendChild(node('div', 'text-muted', 'Could not load reports.'));
    }
  };

  function fillProfile(u) {
    if (!u) return;
    const name = u.name || 'Farmer';
    if (el('profile-name')) el('profile-name').textContent = name;
    if (el('profile-email')) el('profile-email').textContent = u.email || '';
    if (el('profile-phone')) {
      var dev = window.AGRILAND_DEVICE_CODE || null;
      el('profile-phone').textContent = (u.phone ? ('Tel: ' + u.phone) : '') + (dev ? ((u.phone ? ' · ' : '') + 'Linked: ' + dev) : '');
    }
    if (el('profile-avatar')) el('profile-avatar').textContent = (name.trim()[0] || '?').toUpperCase();
    const role = el('profile-role');
    if (role) {
      role.textContent = u.role || (u.is_admin ? 'admin' : 'user');
      role.className = 'badge fs-6 ' + (u.is_admin ? 'bg-dark' : 'bg-success');
    }
    const adminLink = el('profile-admin-link');
    if (adminLink) adminLink.style.display = u.is_admin ? '' : 'none';
    if (el('profile-edit-name')) el('profile-edit-name').value = u.name || '';
    if (el('profile-edit-phone')) el('profile-edit-phone').value = u.phone || '';
  }

  window._agrilandLoadProfile = async function loadProfile() {
    const alertsBox = el('alerts-list');
    try {
      let res = await fetch('/api/auth/profile');
      let data = await res.json();
      if (!data.success && res.status === 401) {
        if (el('profile-name')) el('profile-name').textContent = 'Not logged in';
        if (el('profile-email')) el('profile-email').textContent = 'Open login to create an account';
        return;
      }
      const u = data.user || data;
      fillProfile(u);
      window.AGRILAND_USER = u;
      window.AGRILAND_IS_ADMIN = !!u.is_admin;

      const ar = await fetch('/api/alerts');
      const ad = await ar.json();
      if (alertsBox) {
        const list = ad.alerts || [];
        alertsBox.innerHTML = list.length ? list.map(function (a) {
          return '<div class="farm-item"><div class="min-w-0"><div class="nm">' + AgrilandEscape(a.text) + '</div></div></div>';
        }).join('') : '<div class="text-muted small">No alerts.</div>';
      }
    } catch (e) {
      if (alertsBox) alertsBox.innerHTML = '<div class="text-muted small">Could not load profile.</div>';
    }
  };

  async function saveEnterprise() {
    const plotId = window.AGRILAND_CURRENT_PLOT_ID;
    if (!plotId) return alert('Save and select a parcel first (Map tab).');
    const payload = {
      enterprise_type: (el('ent-type') || {}).value || 'Crop Production',
      enterprise_name: (el('ent-name') || {}).value || '',
      production_system: (el('ent-system') || {}).value || 'Commercial Rainfed'
    };
    try {
      const res = await fetch('/api/plots/' + plotId + '/enterprise', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!data.success) return alert(data.message || 'Could not save enterprise');
      const e = data.enterprise;
      document.dispatchEvent(new CustomEvent('agriland:data-changed'));
      const box = el('enterprise-result');
      const body = el('ent-result-body');
      const badge = el('ent-score-badge');
      if (badge) badge.textContent = (e.feasibility_score != null ? e.feasibility_score : '—') + '/100';
      if (body) {
        var esc = window.AgrilandEscape || function (s) { return String(s || ''); };
        body.innerHTML =
          '<div class="fw-semibold mb-1">' + esc(e.enterprise_name) + '</div>' +
          '<div class="text-muted mb-2">' + esc(e.enterprise_type) + ' · ' + esc(e.production_system) + '</div>' +
          '<div><strong>Inputs:</strong> ' + esc(e.input_requirements) + '</div>' +
          '<div><strong>Labour:</strong> ' + esc(e.labour_requirements) + '</div>' +
          '<div><strong>Infrastructure:</strong> ' + esc(e.infrastructure_requirements) + '</div>' +
          '<p class="mt-2 mb-0 text-muted">' + esc(e.notes) + '</p>';
      }
      if (box) box.style.display = 'block';
    } catch (err) {
      alert('Network error saving enterprise');
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    const saveEnt = el('btn-save-enterprise');
    if (saveEnt) saveEnt.addEventListener('click', saveEnterprise);
    const goEnt = el('btn-goto-enterprise');
    if (goEnt) goEnt.addEventListener('click', function () {
      if (window.AgrilandShowView) window.AgrilandShowView('enterprise');
    });

    const logout = el('btn-logout');
    if (logout) logout.addEventListener('click', async function () {
      try { await fetch('/api/auth/logout', { method: 'POST' }); } catch (e) {}
      if (window.AgrilandOffline) { try { await AgrilandOffline.clearAll(); } catch (e) {} }
      location.reload();
    });

    const editLink = el('profile-edit-link');
    const editCard = el('profile-edit-card');
    if (editLink && editCard) {
      editLink.addEventListener('click', function (e) {
        e.preventDefault();
        editCard.style.display = editCard.style.display === 'none' ? 'block' : 'none';
      });
    }
    const saveEdit = el('profile-save-edit');
    if (saveEdit) {
      saveEdit.addEventListener('click', async function () {
        const res = await fetch('/api/auth/profile', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: (el('profile-edit-name') || {}).value,
            phone: (el('profile-edit-phone') || {}).value
          })
        });
        const data = await res.json();
        if (data.success) {
          fillProfile(data.user);
          if (editCard) editCard.style.display = 'none';
        } else alert(data.message || 'Could not save');
      });
    }
    const orig = window.AgrilandShowView;
    window.AgrilandShowView = function (name) {
      if (typeof orig === 'function') orig(name);
      if (name === 'reports') window._agrilandLoadReports && window._agrilandLoadReports();
      if (name === 'profile') window._agrilandLoadProfile && window._agrilandLoadProfile();
      if (name === 'admin' && window.AgrilandLoadAdmin) window.AgrilandLoadAdmin();
    };
  });
})();
