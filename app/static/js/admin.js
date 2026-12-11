
(function () {
    'use strict';
    function el(id) { return document.getElementById(id); }
    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, function (m) {
            return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[m];
        });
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
        const nav = el('nav-admin');
        if (nav) nav.style.display = isAdmin ? '' : 'none';
        const tile = el('tile-admin');
        if (tile) tile.style.display = isAdmin ? '' : 'none';
        window.AGRILAND_IS_ADMIN = isAdmin;
        window.AGRILAND_USER = data.user || null;
        return isAdmin;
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
        if (window.AgrilandCalibration) window.AgrilandCalibration.load();
        try {
            const [sumRes, usersRes, parcelsRes, auditRes] = await Promise.all([
                fetch('/api/admin/summary'),
                fetch('/api/admin/users'),
                fetch('/api/admin/parcels'),
                fetch('/api/admin/audit')
            ]);
            const summary = await sumRes.json();
            const users = await usersRes.json();
            const parcels = await parcelsRes.json();
            const audit = await auditRes.json();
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
                ubox.innerHTML = (users.users || []).map(function (u) {
                    return '<div class="farm-item flex-column align-items-stretch">' +
                        '<div class="d-flex align-items-center gap-2">' +
                        '<div class="min-w-0 flex-grow-1"><div class="nm">' + escapeHtml(u.name) +
                        ' <span class="badge ' + (u.role === 'admin' ? 'bg-dark' : 'bg-secondary') + '">' + escapeHtml(u.role) + '</span> ' +
                        '<span class="badge ' + ((u.status || 'Active') === 'Disabled' ? 'bg-danger' : 'bg-success') + '">' + escapeHtml(u.status || 'Active') + '</span></div>' +
                        '<div class="sz">' + escapeHtml(u.email) + (u.phone ? ' · ' + escapeHtml(u.phone) : '') + '</div></div></div>' +
                        '<div class="d-flex flex-wrap gap-1 mt-2">' +
                        '<button type="button" class="btn btn-sm btn-outline-success" data-act="role" data-id="' + u.id + '" data-role="' + (u.role === 'admin' ? 'user' : 'admin') + '">Make ' + (u.role === 'admin' ? 'user' : 'admin') + '</button>' +
                        '<button type="button" class="btn btn-sm btn-outline-danger" data-act="status" data-id="' + u.id + '" data-status="' + ((u.status || 'Active') === 'Disabled' ? 'Active' : 'Disabled') + '">' + ((u.status || 'Active') === 'Disabled' ? 'Enable' : 'Disable') + '</button>' +
                        '</div></div>';
                }).join('') || '<div class="text-muted small">No users</div>';
                ubox.querySelectorAll('button[data-act]').forEach(function (btn) {
                    btn.addEventListener('click', async function () {
                        const id = btn.getAttribute('data-id');
                        const act = btn.getAttribute('data-act');
                        if (act === 'role') {
                            await fetch('/api/admin/users/' + id + '/role', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ role: btn.getAttribute('data-role') }) });
                        } else if (act === 'status') {
                            await fetch('/api/admin/users/' + id + '/status', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: btn.getAttribute('data-status') }) });
                        }
                        loadAdminPanel();
                    });
                });
            }
            const pbox = el('admin-parcels');
            if (pbox && parcels.success) {
                pbox.innerHTML = (parcels.parcels || []).map(function (p) {
                    return '<div class="farm-item"><div class="farm-thumb"></div><div class="min-w-0">' +
                        '<div class="nm">' + escapeHtml(p.name) + '</div>' +
                        '<div class="sz">' + (p.area_ha != null ? p.area_ha.toFixed(2) + ' ha' : '—') +
                        ' · ' + escapeHtml(p.region || p.country || '') +
                        ' · ' + escapeHtml(p.owner_name || '') + '</div></div></div>';
                }).join('') || '<div class="text-muted small">No parcels</div>';
            }
            const abox = el('admin-audit');
            if (abox && audit.success) {
                abox.innerHTML = (audit.events || []).slice(0, 20).map(function (e) {
                    return '<div class="mb-1">' + escapeHtml(e.created_at || '') + ' · <b>' + escapeHtml(e.action) + '</b> · ' + escapeHtml(e.detail || '') + '</div>';
                }).join('') || '<div class="text-muted">No audit events yet.</div>';
            }
        } catch (e) {
            if (gate) {
                gate.style.display = 'block';
                gate.innerHTML = '<p class="text-danger mb-0">Could not load admin data.</p>';
            }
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
