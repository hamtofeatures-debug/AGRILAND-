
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
    let gateOriginalHtml = null;
    function restoreGate(gate) {
        if (gate && gateOriginalHtml !== null) gate.innerHTML = gateOriginalHtml;
    }
    async function loadAdminPanel() {
        const gate = el('admin-gate');
        const content = el('admin-content');
        if (gate && gateOriginalHtml === null) gateOriginalHtml = gate.innerHTML;
        const isAdmin = await refreshAdminVisibility();
        if (!isAdmin) {
            if (gate) { gate.style.display = 'block'; restoreGate(gate); }
            if (content) content.style.display = 'none';
            return;
        }
        if (gate) { gate.style.display = 'none'; restoreGate(gate); }
        if (content) content.style.display = 'block';
        if (window.AgrilandCalibration) window.AgrilandCalibration.load();
        try {
            const [summary, users, parcels, audit] = await Promise.all([
                getJson('/api/admin/summary'),
                getJson('/api/admin/users'),
                getJson('/api/admin/parcels'),
                getJson('/api/admin/audit')
            ]);
            clearError();
            if (summary.success && summary.stats) {
                const s = summary.stats;
                if (el('adm-users')) el('adm-users').textContent = s.users;
                if (el('adm-parcels')) el('adm-parcels').textContent = s.parcels;
                if (el('adm-assess')) el('adm-assess').textContent = s.assessments;
                if (el('adm-soil')) el('adm-soil').textContent = s.soil_readings;
                if (el('adm-chats')) el('adm-chats').textContent = s.spora_chats;
                if (el('adm-farmers')) el('adm-farmers').textContent = s.farmers;
            }
            const ubox = el('admin-users');
            if (ubox && users.success) {
                const rows = (users.users || []).map(function (u) {
                    const role = u.role || 'user';
                    const status = u.status || 'Active';
                    const nextRole = role === 'admin' ? 'user' : 'admin';
                    const nextStatus = status === 'Disabled' ? 'Active' : 'Disabled';
                    return '<tr>' +
                        cell('User', '<div class="nm">' + escapeHtml(u.name) + '</div><div class="sz">' + escapeHtml(u.email) + (u.phone ? ' · ' + escapeHtml(u.phone) : '') + '</div>') +
                        cell('Role & status', '<span class="badge ' + (role === 'admin' ? 'bg-dark' : 'bg-secondary') + '">' + escapeHtml(role) + '</span> <span class="badge ' + (status === 'Disabled' ? 'bg-danger' : 'bg-success') + '">' + escapeHtml(status) + '</span>') +
                        cell('Actions', '<div class="d-flex flex-wrap gap-1">' +
                            '<button type="button" class="btn btn-sm btn-outline-success" data-act="role" data-id="' + u.id + '" data-role="' + nextRole + '">Make ' + nextRole + '</button>' +
                            '<button type="button" class="btn btn-sm btn-outline-danger" data-act="status" data-id="' + u.id + '" data-status="' + nextStatus + '">' + (nextStatus === 'Active' ? 'Enable' : 'Disable') + '</button></div>', 'actions') +
                        '</tr>';
                }).join('');
                ubox.innerHTML = tableShell(['User', 'Role & status', 'Actions'], rows, 'No users');
                ubox.querySelectorAll('button[data-act]').forEach(function (btn) {
                    btn.addEventListener('click', async function () {
                        const id = btn.getAttribute('data-id');
                        const act = btn.getAttribute('data-act');
                        try {
                            if (act === 'role') {
                                await postJson('/api/admin/users/' + id + '/role', { role: btn.getAttribute('data-role') });
                            } else if (act === 'status') {
                                await postJson('/api/admin/users/' + id + '/status', { status: btn.getAttribute('data-status') });
                            }
                        } catch (err) {
                            showError(err.message || 'The action could not be completed.');
                        }
                        loadAdminPanel();
                    });
                });
            }
            const pbox = el('admin-parcels');
            if (pbox && parcels.success) {
                const rows = (parcels.parcels || []).map(function (p) {
                    return '<tr>' +
                        cell('Parcel', '<div class="nm">' + escapeHtml(p.name) + '</div><div class="sz">' + escapeHtml(p.region || p.country || '') + '</div>') +
                        cell('Owner', escapeHtml(p.owner_name || '—')) +
                        cell('Area', p.area_ha != null ? p.area_ha.toFixed(2) + ' ha' : '—') +
                        '</tr>';
                }).join('');
                pbox.innerHTML = tableShell(['Parcel', 'Owner', 'Area'], rows, 'No parcels');
            }
            const abox = el('admin-audit');
            if (abox && audit.success) {
                const rows = (audit.events || []).slice(0, 20).map(function (e) {
                    return '<tr>' + cell('Time', escapeHtml(e.created_at || '—')) +
                        cell('Action', '<b>' + escapeHtml(e.action) + '</b>') +
                        cell('Details', escapeHtml(e.detail || '—')) + '</tr>';
                }).join('');
                abox.innerHTML = tableShell(['Time', 'Action', 'Details'], rows, 'No audit events yet');
            }
        } catch (e) {
            restoreGate(gate);
            showError('Could not load admin data: ' + (e.message || 'unknown error'));
        }
    }
    window.AgrilandLoadAdmin = loadAdminPanel;
    document.addEventListener('DOMContentLoaded', function () {
        refreshAdminVisibility();
        const orig = window.AgrilandShowView;
        window.AgrilandShowView = function (name) {
            if (typeof orig === 'function') orig(name);
            if (name === 'admin') loadAdminPanel();
        };
    });
})();
