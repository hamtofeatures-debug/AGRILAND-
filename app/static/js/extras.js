
(function () {
  // Progress follows the Master Package order:
  // Map -> Sampling plan -> Soil -> Suitability -> Enterprise -> Investment -> Passport
  window.AgrilandUpdateStepper = async function () {
    var steps = { map: false, sampling: false, soil: false, assess: false, enterprise: false, investment: false, passport: false };
    async function json(url) {
      try {
        var r = await fetch(url);
        return r.ok ? await r.json() : null;
      } catch (err) { return null; }
    }
    var plots = await json('/api/plots');
    if (plots && !Array.isArray(plots)) plots = plots.plots || [];
    steps.map = !!(plots && plots.length);
    if (steps.map) {
      var id = window.AGRILAND_CURRENT_PLOT_ID || plots[0].id;
      var results = await Promise.all([
        json('/api/plots/' + id + '/sampling-points'),
        json('/api/plots/' + id + '/soil'),
        json('/api/plots/' + id + '/assessments'),
        json('/api/plots/' + id + '/enterprise')
      ]);
      var pts = results[0] && results[0].points || [];
      var readings = results[1] && results[1].readings || [];
      var assessments = results[2] && results[2].assessments || [];
      steps.sampling = pts.length > 0;
      steps.soil = readings.length > 0;
      steps.assess = assessments.length > 0;
      steps.enterprise = !!(results[3] && results[3].enterprise);
      steps.investment = assessments.some(function (a) { return a.finance && a.finance.total_investment != null; });
      steps.passport = steps.assess;      // the passport exists as soon as there is an assessment to put in it
    }
    document.querySelectorAll('#stepper-steps [data-step]').forEach(function (b) {
      var done = !!steps[b.getAttribute('data-step')];
      b.classList.toggle('bg-success', done);
      b.classList.toggle('bg-secondary', !done);
    });
    var hint = document.getElementById('stepper-hint');
    if (hint) {
      if (!steps.map) hint.textContent = 'Start by mapping a parcel.';
      else if (!steps.sampling) hint.textContent = 'Next: generate the sampling plan for your parcel.';
      else if (!steps.soil) hint.textContent = 'Next: take a SoilScan reading at each point, or enter the soil details by hand.';
      else if (!steps.assess) hint.textContent = 'Next: run the crop suitability.';
      else if (!steps.enterprise) hint.textContent = 'Next: register an enterprise plan.';
      else if (!steps.investment) hint.textContent = 'Next: calculate the investment.';
      else hint.textContent = 'Your Land Passport is ready: open Passport or Reports.';
    }
  };

  function el(id) { return document.getElementById(id); }

  window._agrilandLoadReports = async function loadReports() {
    const box = el('reports-list');
    if (!box) return;
    try {
      const res = await fetch('/api/reports');
      const data = await res.json();
      const rows = data.reports || [];
      if (!rows.length) {
        box.innerHTML = '<div class="card card-custom p-3 text-muted">No assessments yet. Run Assess on a parcel first.</div>';
        return;
      }
      box.innerHTML = rows.map(function (r) {
        return '<a class="farm-item" href="/api/plots/' + parseInt(r.plot_id, 10) + '/passport.pdf">' +
          '<div class="min-w-0"><div class="nm">' + AgrilandEscape(r.plot_name || 'Parcel') + ' · ' + AgrilandEscape(r.crop || '') + '</div>' +
          '<div class="sz">Class ' + AgrilandEscape(r.suitability_class || '—') + ' · score ' + AgrilandEscape(r.score != null ? r.score : '—') +
          ' · ROI ' + (r.roi_percent != null ? AgrilandEscape(r.roi_percent) + '%' : '—') + '</div></div>' +
          '<i class="fa-solid fa-file-pdf chev"></i></a>';
      }).join('');
    } catch (e) {
      box.innerHTML = '<div class="text-muted">Could not load reports.</div>';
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
    document.querySelectorAll('[data-admin-link]').forEach(function (link) {
      link.style.display = u.is_admin ? '' : 'none';
    });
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
      if (window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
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
      // reports / profile / admin are already loaded by nav.js's AgrilandShowView
      if (typeof orig === 'function') orig(name);
      if (name === 'home' && window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
    };
  });
})();
