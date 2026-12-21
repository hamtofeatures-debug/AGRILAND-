/**
 * View switching – Home dashboard tiles drive features
 */
(function () {
    'use strict';

    function showView(name) {
        // Farmer areas belong to user accounts: an admin can only ever open the admin dashboard.
        if (window.AGRILAND_IS_ADMIN && name !== 'admin') name = 'admin';
        document.querySelectorAll('.app-view').forEach(function (v) {
            v.style.display = 'none';
        });
        var target = document.getElementById('view-' + name);
        if (target) target.style.display = 'block';

        document.querySelectorAll('.bottom-nav a[data-view], .desk-nav a[data-view]').forEach(function (a) {
            a.classList.toggle('active', a.getAttribute('data-view') === name);
        });

        if (name === 'map' && window.AGRILAND_MAP) {
            setTimeout(function () {
                try { window.AGRILAND_MAP.invalidateSize(); } catch (e) {}
            }, 120);
        }
        window.scrollTo(0, 0);
    }

    document.addEventListener('DOMContentLoaded', function () {
        document.body.addEventListener('click', function (e) {
            var el = e.target.closest('[data-view]');
            if (!el) return;
            var v = el.getAttribute('data-view');
            if (!v) return;
            e.preventDefault();
            // AgrilandShowView is wrapped by extras.js / flow.js so each screen loads its own data
            (window.AgrilandShowView || showView)(v);
        });

        window.AgrilandShowView = function (name) {
            showView(name);
            if (name === 'reports' && window._agrilandLoadReports) window._agrilandLoadReports();
            if (name === 'profile' && window._agrilandLoadProfile) window._agrilandLoadProfile();
            if (name === 'admin' && window.AgrilandLoadAdmin) window.AgrilandLoadAdmin();
        };
    });
})();
