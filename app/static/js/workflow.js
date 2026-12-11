/**
 * The chronological workflow (same order as the AGRILAND Master Package):
 *   1 Map boundary  2 Sampling plan  3 Soil survey  4 Soil quality check  5 Climate
 *   6 Suitability  7 Enterprise  8 Investment  9 Passport
 * Status of every step comes from the server (computed from the parcel's real data).
 */
(function () {
  'use strict';

  var SHORT = { boundary: 'Map', sampling: 'Plan', soil: 'Soil', qa: 'Check', climate: 'Climate',
                suitability: 'Suitability', enterprise: 'Enterprise', investment: 'Invest', passport: 'Passport' };
  var ICON = { done: '✓', attention: '!', locked: '🔒' };
  var current = null, plotId = null, timer = null, loading = false;

  function el(id) { return document.getElementById(id); }
  function h(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'class') n.className = attrs[k];
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  function go(view) { if (window.AgrilandShowView) window.AgrilandShowView(view); }

  function placeholderStages() {
    var keys = Object.keys(SHORT);
    return keys.map(function (k, i) {
      return { key: k, number: i + 1, label: SHORT[k], status: i === 0 ? 'active' : 'pending',
               detail: i === 0 ? 'Map your first parcel' : 'Needs an earlier step', view: i === 0 ? 'map' : 'home' };
    });
  }

  function renderStrip(box, stages, next) {
    box.textContent = '';
    var chips = h('div', { class: 'wf-chips', role: 'list' });
    var hint = h('div', { class: 'wf-hint small text-muted' });
    function say(text) { hint.textContent = text; }
    stages.forEach(function (s) {
      var chip = h('button', { type: 'button', class: 'wf-chip wf-' + s.status, role: 'listitem',
        title: s.detail, 'aria-label': s.number + ' ' + s.label + ': ' + s.status + '. ' + s.detail }, [
        h('span', { class: 'wf-n', text: ICON[s.status] || String(s.number) }),
        h('span', { class: 'wf-l', text: SHORT[s.key] || s.label })
      ]);
      chip.addEventListener('click', function () {
        if (s.status === 'locked') return say(s.label + ': ' + s.detail);
        go(s.view);
      });
      chips.appendChild(chip);
    });
    box.appendChild(chips);
    box.appendChild(hint);
    say(next ? 'Next: ' + next.label + '. ' + next.detail : (current ? 'All steps complete.' : 'Map your first parcel to begin.'));
    var active = chips.querySelector('.wf-active');
    if (active && active.scrollIntoView && chips.scrollWidth > chips.clientWidth) {
      chips.scrollLeft = Math.max(0, active.offsetLeft - 40);
    }
  }

  function renderHome(f) {
    var title = el('wf-home-title'), count = el('wf-home-count'), next = el('wf-home-next');
    if (title) title.textContent = f ? f.parcel.name + (f.parcel.parcel_code ? ' · ' + f.parcel.parcel_code : '') : 'Your assessment';
    if (count) count.textContent = f ? f.completed + ' of ' + f.total + ' steps' : '';
    if (!next) return;
    next.textContent = '';
    if (!f) {
      next.setAttribute('data-view', 'map');
      next.appendChild(h('span', { text: 'Map your first parcel' }));
    } else if (f.next) {
      next.setAttribute('data-view', f.next.view);
      next.appendChild(h('span', { text: 'Continue: ' + f.next.number + '. ' + f.next.label }));
    } else {
      next.setAttribute('data-view', 'reports');
      next.appendChild(h('span', { text: 'All done: open the passport' }));
    }
  }

  function renderPassport(f) {
    var title = el('passport-title'), code = el('passport-code'), list = el('passport-checklist'),
        pdf = el('btn-passport-pdf'), note = el('passport-note');
    if (!title) return;
    if (!f) {
      title.textContent = 'Select a parcel on the Map tab';
      if (code) code.textContent = '';
      if (list) list.textContent = '';
      if (pdf) pdf.style.display = 'none';
      if (note) note.textContent = '';
      return;
    }
    title.textContent = f.parcel.name;
    if (code) code.textContent = f.parcel.parcel_code ? 'Parcel code ' + f.parcel.parcel_code : '';
    if (list) {
      list.textContent = '';
      f.stages.forEach(function (s) {
        var ok = s.status === 'done' || s.status === 'attention';
        var cls = ok ? (s.status === 'attention' ? 'text-warning' : 'text-success') : 'text-muted';
        list.appendChild(h('li', { class: 'mb-1' }, [
          h('span', { class: cls + ' me-1', text: ok ? '✓' : '○' }),
          h('b', { text: s.number + '. ' + s.label + ': ' }),
          h('span', { class: 'text-muted', text: s.detail })
        ]));
      });
    }
    if (pdf) { pdf.style.display = 'block'; pdf.href = '/api/plots/' + parseInt(f.parcel.id, 10) + '/passport.pdf'; }
    if (note) note.textContent = f.completed >= f.total
      ? 'Every step is complete.'
      : f.completed + ' of ' + f.total + ' steps are complete. The passport shows what is still missing; its figures are indicative.';
  }

  function render() {
    var stages = current ? current.stages : placeholderStages();
    var next = current ? current.next : stages[0];
    document.querySelectorAll('[data-wf]').forEach(function (box) { renderStrip(box, stages, next); });
    renderHome(current);
    renderPassport(current);
  }

  async function newestPlotId() {
    try {
      var res = await fetch('/api/plots');
      var list = await res.json();
      return Array.isArray(list) && list.length ? list[0].id : null;
    } catch (e) { return null; }
  }

  async function refresh() {
    if (loading) return;
    loading = true;
    try {
      plotId = window.AGRILAND_CURRENT_PLOT_ID || null;
      if (!plotId && window.AGRILAND_USER) {
        var newest = await newestPlotId();
        if (newest && window.AgrilandSelectPlot) { loading = false; return window.AgrilandSelectPlot(newest); }
      }
      if (!plotId) { current = null; return render(); }
      var res = await fetch('/api/plots/' + plotId + '/workflow');
      var data = await res.json();
      current = data.success ? data : null;
      render();
    } catch (e) { render(); }
    finally { loading = false; }
  }

  function later() { clearTimeout(timer); timer = setTimeout(refresh, 200); }

  document.addEventListener('agriland:data-changed', later);
  document.addEventListener('agriland:plot-changed', function () { clearTimeout(timer); refresh(); });
  document.addEventListener('agriland:view', later);
  document.addEventListener('DOMContentLoaded', function () { render(); });

  window.AgrilandWorkflow = { refresh: refresh, current: function () { return current; } };
  window.AgrilandUpdateStepper = refresh;      // older name still used after login
})();
