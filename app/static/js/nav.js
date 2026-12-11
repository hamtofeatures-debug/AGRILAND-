/**
 * View switching – Home dashboard tiles drive features
 */
(function () {
    'use strict';

    function showView(name) {
        document.querySelectorAll('.app-view').forEach(function (v) {
            v.style.display = 'none';
        });
        var target = document.getElementById('view-' + name);
        if (target) target.style.display = 'block';

        document.querySelectorAll('.bottom-nav a[data-view]').forEach(function (a) {
            a.classList.toggle('active', a.getAttribute('data-view') === name);
        });

        if (name === 'map' && window.AGRILAND_MAP) {
            setTimeout(function () {
                try { window.AGRILAND_MAP.invalidateSize(); } catch (e) {}
            }, 120);
        }
        window.scrollTo(0, 0);
        document.dispatchEvent(new CustomEvent('agriland:view', { detail: { name: name } }));
    }

    document.addEventListener('DOMContentLoaded', function () {
        document.body.addEventListener('click', function (e) {
            var el = e.target.closest('[data-view]');
            if (!el) return;
            var v = el.getAttribute('data-view');
            if (!v) return;
            e.preventDefault();
            showView(v);
            if (v === 'reports' && window.AgrilandShowView) {
                /* extras may load reports */
            }
            if (v === 'admin' && window.AgrilandLoadAdmin) window.AgrilandLoadAdmin();
            if (v === 'profile' || v === 'reports') {
                // extras.js also hooks AgrilandShowView
            }
            if (typeof window.AgrilandShowView === 'function' && window.AgrilandShowView !== showView) {
                // call chained handlers if present
            }
        });

        window.AgrilandShowView = function (name) {
            showView(name);
            if (name === 'reports' && window._agrilandLoadReports) window._agrilandLoadReports();
            if (name === 'investment' && window._agrilandLoadInvestment) window._agrilandLoadInvestment();
            if (name === 'climate' && window._agrilandLoadClimate) window._agrilandLoadClimate();
            if (name === 'profile' && window._agrilandLoadProfile) window._agrilandLoadProfile();
            if (name === 'admin' && window.AgrilandLoadAdmin) window.AgrilandLoadAdmin();
        };
    });
})();
