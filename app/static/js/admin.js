
(function () {
    'use strict';
    function el(id) { return document.getElementById(id); }
    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, function (m) {
            return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m];
        });
    }
    function cell(label, content, className) {
        return '<td data-label="' + escapeHtml(label) + '"' + (className ? ' class="' + className + '"' : '') + '>' + content + '</td>';
    }
    function tableShell(headers, rows, emptyLabel) {
        if (!rows) return '<div class="text-muted small p-3">' + escapeHtml(emptyLabel) + '</div>';
        return '<div class="table-responsive admin-table-wrap"><table class="table table-stack admin-table"><thead><tr>' +
            headers.map(function (header) { return '<th>' + escapeHtml(header) + '</th>'; }).join('') +
            '</tr></thead><tbody>' + rows + '</tbody></table></div>';
    }

    const state = { route: 'overview', stats: {}, users: [], devices: [], audit: [], me: null, charts: {} };
    const ROUTES = {
        overview: ['Admin Overview', 'System operations, accounts, SoilScan device trust, and audit log'],
        users: ['Accounts', 'Enable or disable access. Admin roles are set on the server.'],
        devices: ['SoilScan Devices', 'Fleet hardware, ownership and calibration state'],
        calibration: ['Calibration Wizard', 'Standards, correction commands, CALGET echo and certificate'],
        audit: ['Audit Log', 'Every platform operation, newest first']
    };

    async function me() {
        try {
            const res = await fetch('/api/auth/me');
            return await res.json();
        } catch (e) { return { authenticated: false }; }
    }
    async function refreshAdminVisibility() {
        const data = await me();
        const isAdmin = !!(data.authenticated && data.user && data.user.is_admin);
        document.querySelectorAll('[data-admin-link]').forEach(function (link) {
            link.style.display = isAdmin ? '' : 'none';
        });
        window.AGRILAND_IS_ADMIN = isAdmin;
        window.AGRILAND_USER = data.user || null;
        return isAdmin;
    }
    async function readResponse(res) {
        let data = null;
        try { data = await res.json(); } catch (e) { /* non-JSON error body */ }
        if (!res.ok) {
            throw new Error((data && data.message) || ('Request failed (' + res.status + ')'));
        }
        return data;
    }
    function getJson(url) {
        return fetch(url).then(readResponse);
    }
    function postJson(url, body) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
            .then(readResponse);
    }
    function showError(text) {
        const box = el('admin-error');
        if (box) { box.textContent = text; box.style.display = 'block'; }
    }
    function clearError() {
        const box = el('admin-error');
        if (box) box.style.display = 'none';
    }
    function showKey(device) {
        const box = el('admin-key-alert');
        if (!box) return;
        box.innerHTML = 'Device <b>' + escapeHtml(device.device_code) + '</b> registered. Copy the API key now — it is shown only once: ' +
            '<code class="user-select-all">' + escapeHtml(device.api_key) + '</code>';
        box.style.display = 'block';
    }

    function setRoute(route) {
        if (!ROUTES[route]) route = 'overview';
        state.route = route;
        document.querySelectorAll('.admin-subview').forEach(function (view) {
            view.style.display = view.id === 'admin-view-' + route ? '' : 'none';
        });
        document.querySelectorAll('[data-admin-route]').forEach(function (btn) {
            btn.classList.toggle('active', btn.getAttribute('data-admin-route') === route);
        });
        el('admin-page-title').textContent = ROUTES[route][0];
        el('admin-page-subtitle').textContent = ROUTES[route][1];
        if (route === 'overview') renderCharts();
        if (route === 'calibration' && window.AgrilandCalibration) {
            try { window.AgrilandCalibration.load(); } catch (e) { showError('Could not load the calibration wizard.'); }
        }
    }

    async function loadAdminPanel() {
        const gate = el('admin-gate');
        const content = el('admin-content');
        const isAdmin = await refreshAdminVisibility();
        if (!isAdmin) {
            if (gate) gate.style.display = 'block';
            if (content) content.style.display = 'none';
            return;
        }
        if (gate) gate.style.display = 'none';
        if (content) content.style.display = 'block';
        clearError();
        try {
            const [summary, users, devices, audit, identity] = await Promise.all([
                getJson('/api/admin/summary'),
                getJson('/api/admin/users'),
                getJson('/api/admin/devices'),
                getJson('/api/admin/audit'),
                getJson('/api/auth/me')
            ]);
            state.stats = summary.stats || {};
            state.users = users.users || [];
            state.devices = devices.devices || [];
            state.audit = audit.events || [];
            state.me = identity.user || null;
            renderAll();
        } catch (e) {
            showError('Could not load admin data: ' + (e.message || 'unknown error'));
        }
    }

    function renderAll() {
        const s = state.stats;
        [['adm-users', s.users], ['adm-active', s.active_users], ['adm-disabled', s.disabled_users],
         ['adm-devices', s.devices], ['adm-calibrated', s.calibrated_devices], ['adm-events', s.events_24h]
        ].forEach(function (pair) {
            const node = el(pair[0]);
            if (node) node.textContent = pair[1] == null ? 0 : pair[1];
        });
        const navUsers = el('admin-nav-users'); if (navUsers) navUsers.textContent = state.users.length;
        const navDevices = el('admin-nav-devices'); if (navDevices) navDevices.textContent = state.devices.length;
        const navAudit = el('admin-nav-audit'); if (navAudit) navAudit.textContent = state.audit.length;
        if (state.me) {
            el('admin-identity-name').textContent = state.me.name || '';
            el('admin-identity-email').textContent = state.me.email || '';
        }
        renderOverviewAudit();
        renderUsers();
        renderDevices();
        renderAudit();
        setRoute(state.route);
    }

    function shortTime(value) {
        return value ? String(value).slice(0, 16).replace('T', ' ') : '—';
    }

    function renderOverviewAudit() {
        const rows = state.audit.slice(0, 6).map(function (e) {
            return '<tr>' + cell('Time', escapeHtml(shortTime(e.created_at))) +
                cell('Action', '<b>' + escapeHtml(e.action) + '</b>') +
                cell('Details', escapeHtml(e.detail || '—')) + '</tr>';
        }).join('');
        el('overview-audit').innerHTML = tableShell(['Time', 'Action', 'Details'], rows, 'No audit events yet');
    }

    function renderUsers() {
        const q = (el('user-search').value || '').trim().toLowerCase();
        const st = el('user-status-filter').value;
        const rows = state.users.filter(function (u) {
            const matchesQ = !q || (u.name || '').toLowerCase().includes(q) || (u.email || '').toLowerCase().includes(q) ||
                (u.phone || '').toLowerCase().includes(q);
            const matchesSt = st === 'All' || (u.status || 'Active') === st;
            return matchesQ && matchesSt;
        });
        el('user-showing-count').textContent = rows.length;
        const selfId = state.me ? state.me.id : null;
        const html = rows.map(function (u) {
            const disabled = (u.status || 'Active') === 'Disabled';
            const next = disabled ? 'Active' : 'Disabled';
            const isSelf = u.id === selfId;
            const badge = '<span class="badge ' + (disabled ? 'bg-danger' : 'bg-success') + '">' + escapeHtml(u.status || 'Active') + '</span>';
            let action;
            if (isSelf && !disabled) {
                action = '<button type="button" class="btn btn-sm btn-outline-secondary" disabled title="You cannot disable yourself">Disable</button>';
            } else {
                action = '<button type="button" class="btn btn-sm ' + (disabled ? 'btn-outline-success' : 'btn-outline-danger') +
                    '" data-toggle-user="' + u.id + '" data-next-status="' + next + '">' + (disabled ? 'Enable' : 'Disable') + '</button>';
            }
            const name = '<div class="nm">' + escapeHtml(u.name) +
                (isSelf ? ' <span class="badge bg-dark">YOU</span>' : '') +
                '</div><div class="sz">' + escapeHtml(u.email) + '</div>';
            return '<tr>' + cell('Account', name) + cell('Phone', escapeHtml(u.phone || '—')) +
                cell('Joined', escapeHtml((u.created_at || '').slice(0, 10))) +
                cell('Status', badge) + cell('Action', action, 'actions') + '</tr>';
        }).join('');
        el('users-table').innerHTML = tableShell(['Account', 'Phone', 'Joined', 'Status', 'Action'], html, 'No accounts match your filter.');
    }

    function renderDevices() {
        const q = (el('device-search').value || '').trim().toLowerCase();
        const filter = el('device-state-filter').value;
        const list = state.devices.filter(function (d) {
            const ownerStr = ((d.owner_name || '') + ' ' + (d.owner_email || '')).toLowerCase();
            const liveState = d.in_progress ? 'In progress' : d.state;
            const matchesQ = !q || (d.device_code || '').toLowerCase().includes(q) ||
                (d.label || '').toLowerCase().includes(q) || ownerStr.includes(q);
            const matchesF = filter === 'All' || liveState === filter || (filter === 'Retired' && d.status === 'Retired');
            return matchesQ && matchesF;
        });
        const grid = el('devices-grid');
        if (!list.length) {
            grid.innerHTML = '<div class="admin-card text-muted">No SoilScan devices match your filter.</div>';
            return;
        }
        grid.innerHTML = list.map(function (d) {
            const retired = d.status === 'Retired';
            const inProg = !!d.in_progress;
            const displayState = inProg ? 'In progress' : d.state;
            const badgeCls = displayState === 'Calibrated' ? 'bg-success'
                : displayState === 'Expired' ? 'bg-danger'
                : (displayState === 'In progress' || displayState === 'Expires soon') ? 'bg-warning text-dark' : 'bg-secondary';
            const cert = d.valid_until
                ? escapeHtml(String(d.valid_until).slice(0, 10)) + (d.days_left != null ? ' (' + d.days_left + 'd left)' : '')
                : 'None';
            return '<div class="admin-card admin-device-card' + (retired ? ' retired' : '') + '">' +
                '<div class="d-flex justify-content-between align-items-start gap-2">' +
                    '<div><div class="fw-bold">' + escapeHtml(d.device_code) +
                        ' <span class="badge bg-light text-dark border">v' + escapeHtml(d.firmware_version || '—') + '</span></div>' +
                        '<div class="small text-muted">' + escapeHtml(d.label || '') + '</div></div>' +
                    '<span class="badge ' + badgeCls + '">' + escapeHtml(displayState) + '</span>' +
                '</div>' +
                '<div class="small mt-2 admin-device-meta">' +
                    '<div><span class="text-muted">Owner</span> ' + escapeHtml(d.owner_email || 'Unassigned') + '</div>' +
                    '<div><span class="text-muted">Certificate</span> ' + cert + '</div>' +
                    '<div><span class="text-muted">API key</span> <code>' + escapeHtml(d.key_prefix || '—') + '…</code></div>' +
                    '<div><span class="text-muted">Last seen</span> ' + escapeHtml(shortTime(d.last_seen)) + ' · ' + escapeHtml(d.status) + '</div>' +
                '</div>' +
                '<div class="d-flex gap-2 mt-3">' +
                    '<button type="button" class="btn btn-sm btn-success flex-grow-1" data-start-cal="' + d.id + '">' +
                        '<i class="fa-solid fa-sliders"></i> ' + (inProg ? 'Resume' : 'Calibrate') + '</button>' +
                    '<button type="button" class="btn btn-sm btn-outline-secondary" data-toggle-device="' + d.id +
                        '" data-next-status="' + (retired ? 'Active' : 'Retired') + '">' + (retired ? 'Reactivate' : 'Retire') + '</button>' +
                '</div>' +
            '</div>';
        }).join('');
    }

    function renderAudit() {
        const filter = el('audit-action-filter');
        const actions = Array.from(new Set(state.audit.map(function (e) { return e.action; }))).sort();
        const current = filter.value;
        filter.innerHTML = '<option value="All">All actions</option>' + actions.map(function (a) {
            return '<option value="' + escapeHtml(a) + '">' + escapeHtml(a) + '</option>';
        }).join('');
        filter.value = actions.includes(current) ? current : 'All';
        const q = (el('audit-search').value || '').trim().toLowerCase();
        const act = filter.value;
        const rows = state.audit.filter(function (e) {
            const matchesQ = !q || (e.action || '').toLowerCase().includes(q) || (e.detail || '').toLowerCase().includes(q);
            return matchesQ && (act === 'All' || e.action === act);
        });
        const userById = {};
        state.users.forEach(function (u) { userById[u.id] = u; });
        const html = rows.map(function (e) {
            const actor = userById[e.user_id];
            return '<tr>' + cell('Time', escapeHtml(shortTime(e.created_at))) +
                cell('User', escapeHtml(actor ? actor.email : 'user#' + e.user_id)) +
                cell('Action', '<b>' + escapeHtml(e.action) + '</b>') +
                cell('Details', escapeHtml(e.detail || '—')) + '</tr>';
        }).join('');
        el('audit-table').innerHTML = tableShell(['Time', 'User', 'Action', 'Details'], html, 'No audit events match your filter.');
    }

    function renderCharts() {
        if (!window.Chart) return;
        const canvasAudit = el('chart-audit-activity');
        const canvasDevice = el('chart-device-status');
        if (!canvasAudit || !canvasDevice) return;
        const now = new Date();
        const labels = [];
        const counts = [];
        for (let i = 6; i >= 0; i--) {
            const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
            labels.push(day.toLocaleDateString());
            counts.push(0);
        }
        state.audit.forEach(function (e) {
            if (!e.created_at) return;
            const days = Math.floor((now - new Date(e.created_at)) / 86400000);
            if (days >= 0 && days <= 6) counts[6 - days]++;
        });
        if (state.charts.audit) state.charts.audit.destroy();
        state.charts.audit = new Chart(canvasAudit, {
            type: 'bar',
            data: { labels: labels, datasets: [{ label: 'Audit events', data: counts, backgroundColor: '#2e8b3d', borderRadius: 6, maxBarThickness: 34 }] },
            options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } }
        });
        const trust = { 'Calibrated': 0, 'Expires soon': 0, 'Expired': 0, 'Not calibrated': 0, 'In progress': 0 };
        state.devices.forEach(function (d) {
            const key = d.in_progress ? 'In progress' : d.state;
            trust[key] = (trust[key] || 0) + 1;
        });
        if (state.charts.device) state.charts.device.destroy();
        state.charts.device = new Chart(canvasDevice, {
            type: 'doughnut',
            data: { labels: Object.keys(trust), datasets: [{ data: Object.values(trust),
                backgroundColor: ['#1b7a35', '#f5a524', '#d64545', '#9aa79d', '#2f7df6'], borderWidth: 2, borderColor: '#ffffff' }] },
            options: { responsive: true, maintainAspectRatio: false, cutout: '64%',
                plugins: { legend: { position: 'bottom', labels: { boxWidth: 10, padding: 10, font: { size: 11 } } } } }
        });
    }

    async function toggleUserStatus(btn) {
        const id = btn.getAttribute('data-toggle-user');
        const next = btn.getAttribute('data-next-status');
        if (state.me && String(state.me.id) === String(id) && next === 'Disabled') {
            showError('You cannot disable yourself.');
            return;
        }
        try {
            await postJson('/api/admin/users/' + id + '/status', { status: next });
            await loadAdminPanel();          // reload only on success, so errors stay readable
        } catch (err) {
            showError(err.message || 'The action could not be completed.');
        }
    }

    async function toggleDeviceStatus(btn) {
        const id = btn.getAttribute('data-toggle-device');
        const next = btn.getAttribute('data-next-status');
        try {
            await postJson('/api/admin/devices/' + id + '/status', { status: next });
            await loadAdminPanel();
        } catch (err) {
            showError(err.message || 'The action could not be completed.');
        }
    }

    function openRegisterModal() {
        el('reg-owner').innerHTML = state.users.map(function (u) {
            return '<option value="' + u.id + '">' + escapeHtml(u.name) + ' (' + escapeHtml(u.email) + ')</option>';
        }).join('');
        el('register-modal').style.display = 'flex';
    }
    function closeRegisterModal() {
        el('register-modal').style.display = 'none';
    }

    async function submitRegister(e) {
        e.preventDefault();
        const code = el('reg-code').value.trim().toUpperCase();
        if (!code) return;
        if (state.devices.some(function (d) { return d.device_code === code; })) {
            showError('Device code ' + code + ' already exists.');
            return;
        }
        try {
            const res = await postJson('/api/admin/devices', {
                device_code: code,
                label: el('reg-label').value.trim(),
                owner_id: Number(el('reg-owner').value),
                firmware_version: el('reg-fw').value.trim()
            });
            closeRegisterModal();
            el('register-device-form').reset();
            await loadAdminPanel();
            showKey(res.device);
        } catch (err) {
            showError(err.message || 'Could not register the device.');
        }
    }

    function downloadCsv(filename, headers, rows) {
        const esc = function (v) {
            const s = String(v == null ? '' : v);
            return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
        };
        const lines = [headers.map(esc).join(',')].concat(rows.map(function (r) { return r.map(esc).join(','); }));
        const blob = new Blob([lines.join('\n')], { type: 'text/csv' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = filename;
        a.click();
        URL.revokeObjectURL(a.href);
    }

    window.AgrilandLoadAdmin = loadAdminPanel;
    document.addEventListener('DOMContentLoaded', function () {
        refreshAdminVisibility();
        document.querySelectorAll('[data-admin-route]').forEach(function (btn) {
            btn.addEventListener('click', function () { setRoute(btn.getAttribute('data-admin-route')); });
        });
        el('admin-content').addEventListener('click', function (e) {
            const goto = e.target.closest('[data-admin-goto]');
            if (goto) { setRoute(goto.getAttribute('data-admin-goto')); return; }
            const userBtn = e.target.closest('[data-toggle-user]');
            if (userBtn) { toggleUserStatus(userBtn); return; }
            const deviceBtn = e.target.closest('[data-toggle-device]');
            if (deviceBtn) { toggleDeviceStatus(deviceBtn); return; }
            if (e.target.closest('[data-start-cal]')) setRoute('calibration');
        });
        el('user-search').addEventListener('input', renderUsers);
        el('user-status-filter').addEventListener('change', renderUsers);
        el('device-search').addEventListener('input', renderDevices);
        el('device-state-filter').addEventListener('change', renderDevices);
        el('audit-search').addEventListener('input', renderAudit);
        el('audit-action-filter').addEventListener('change', renderAudit);
        el('btn-export-users').addEventListener('click', function () {
            downloadCsv('agriland-accounts.csv', ['ID', 'Name', 'Email', 'Phone', 'Status', 'Joined'],
                state.users.map(function (u) { return [u.id, u.name, u.email, u.phone || '', u.status || 'Active', u.created_at]; }));
        });
        el('btn-export-audit').addEventListener('click', function () {
            downloadCsv('agriland-audit.csv', ['ID', 'Timestamp', 'User ID', 'Action', 'Details'],
                state.audit.map(function (e) { return [e.id, e.created_at, e.user_id, e.action, e.detail]; }));
        });
        el('btn-quick-register').addEventListener('click', openRegisterModal);
        el('btn-devices-add').addEventListener('click', openRegisterModal);
        el('close-modal-btn').addEventListener('click', closeRegisterModal);
        el('cancel-modal-btn').addEventListener('click', closeRegisterModal);
        el('register-device-form').addEventListener('submit', submitRegister);
    });
})();
