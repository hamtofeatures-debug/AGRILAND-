/**
 * Master Package flow, one screen per step (no inline scripts: strict CSP).
 *
 *   Map parcel -> Sampling plan -> SoilScan reading / Soil details -> Suitability results
 *   -> Enterprise -> Investment -> Land Passport
 *
 * After a parcel is saved the Sampling plan opens by itself (AgrilandFlow.afterSave), exactly like
 * the Master Package, where saving the boundary redirects to the sampling plan page.
 */
(function () {
    'use strict';

    var MAX_DISTANCE_M = 50;                 // same limit the server uses to verify a reading
    var INVEST_MIN_ROI = 25;                 // Master rule: invest when ROI >= 25 % ...
    var INVEST_MAX_PAYBACK = 3;              // ... and payback is within 3 years
    var CLASS_TEXT = { S1: 'Highly suitable', S2: 'Moderately suitable', S3: 'Marginally suitable', N: 'Not suitable' };
    var QUALITY_LABELS = {
        moisture_availability: 'Water in the soil', nutrient_availability: 'Plant nutrients',
        rooting_conditions: 'Rooting conditions', oxygen_availability: 'Drainage / oxygen',
        soil_reaction: 'Soil pH', erosion_hazard: 'Erosion hazard',
        rainfall_adequacy: 'Rainfall', rooting_depth: 'Soil depth'
    };
    var QUALITY_ORDER = ['soil_reaction', 'rooting_depth', 'rainfall_adequacy', 'moisture_availability',
        'nutrient_availability', 'rooting_conditions', 'oxygen_availability', 'erosion_hazard'];

    var plot = null;              // GET /api/plots/<id> of the current parcel
    var points = [];              // sampling points of the current parcel
    var pendingNotice = '';
    var maps = { parcel: null, soil: null };
    var layers = { parcel: null, soil: [] };
    var youDot = null;
    var lastPlotId = null;

    function el(id) { return document.getElementById(id); }
    function currentId() { return window.AGRILAND_CURRENT_PLOT_ID || null; }

    function setText(id, value) {
        var n = el(id);
        if (n) n.textContent = value == null ? '' : String(value);
    }

    function make(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) n.className = cls;
        if (text != null) n.textContent = String(text);
        return n;
    }

    function icon(cls) {
        var i = document.createElement('i');
        i.className = cls;
        return i;
    }

    function clearNode(n) { while (n && n.firstChild) n.removeChild(n.firstChild); }

    function say(id, msg, kind) {
        var n = el(id);
        if (!n) return;
        n.textContent = msg || '';
        n.className = 'small mt-2 ' + (kind === 'error' ? 'text-danger' : (kind === 'ok' ? 'text-success' : (kind === 'warn' ? 'text-warning' : 'text-muted')));
    }

    function num(v) { return v == null || v === '' ? null : Number(v); }
    function fmt(v, unit, digits) {
        if (v == null || isNaN(v)) return 'Not available';
        var s = Number(v).toLocaleString(undefined, { maximumFractionDigits: digits == null ? 2 : digits });
        return unit ? s + ' ' + unit : s;
    }

    function ugx(v) {
        if (v == null || isNaN(v)) return '—';
        return Math.abs(v) >= 1000000 ? (v / 1000000).toFixed(1) + 'M' : Math.round(v).toLocaleString();
    }

    async function getJson(url) {
        try {
            var res = await fetch(url);
            var data = await res.json();
            return { ok: res.ok, status: res.status, data: data };
        } catch (e) {
            return { ok: false, status: 0, data: {} };
        }
    }

    async function postJson(url, body) {
        try {
            var res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
            var data = await res.json();
            return { ok: res.ok, status: res.status, data: data };
        } catch (e) {
            return { ok: false, status: 0, data: { message: 'Network error. Try again.' } };
        }
    }

    function showView(name) {
        if (window.AgrilandShowView) window.AgrilandShowView(name);
    }

    // ---------------------------------------------------------------- distance helpers
    function haversine(lat1, lng1, lat2, lng2) {
        var R = 6371000, rad = Math.PI / 180;
        var dLat = (lat2 - lat1) * rad, dLng = (lng2 - lng1) * rad;
        var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
            Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
        return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    }

    function bearingText(lat1, lng1, lat2, lng2) {
        var rad = Math.PI / 180;
        var y = Math.sin((lng2 - lng1) * rad) * Math.cos(lat2 * rad);
        var x = Math.cos(lat1 * rad) * Math.sin(lat2 * rad) - Math.sin(lat1 * rad) * Math.cos(lat2 * rad) * Math.cos((lng2 - lng1) * rad);
        var deg = (Math.atan2(y, x) / rad + 360) % 360;
        return ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'][Math.round(deg / 45) % 8];
    }

    // ---------------------------------------------------------------- current parcel
    async function ensurePlot() {
        var id = currentId();
        if (id) return id;
        // Like the Master's "Test Soil" tile: with no parcel chosen, use the newest one.
        var r = await getJson('/api/plots');
        var list = Array.isArray(r.data) ? r.data : (r.data.plots || []);
        if (!list.length) return null;
        if (window.AgrilandMap && window.AgrilandMap.loadPlot) await window.AgrilandMap.loadPlot(list[0].id);
        else window.AGRILAND_CURRENT_PLOT_ID = list[0].id;
        return currentId();
    }

    async function refreshPlot() {
        var id = await ensurePlot();
        if (!id) { plot = null; labelParcel(); return null; }
        var r = await getJson('/api/plots/' + id);
        plot = r.ok ? r.data : null;
        lastPlotId = id;
        labelParcel();
        return plot;
    }

    function labelParcel() {
        var name = plot ? plot.name : 'No parcel selected';
        var size = plot && plot.area_ha != null ? '(' + Number(plot.area_ha).toFixed(2) + ' ha)' : '';
        setText('sampling-parcel', name);
        setText('sampling-size', size);
        setText('details-parcel', plot ? plot.name : '');
        setText('assess-parcel', plot ? plot.name : '');
        setText('inv-parcel', plot ? plot.name : '');
    }

    // ---------------------------------------------------------------- Parcel (My Farm)
    function sensorRow(iconCls, tone, label, value) {
        var row = make('div', 'read-btn');
        row.style.cursor = 'default';
        var ic = make('span', 'ic ' + tone);
        ic.appendChild(icon('fa-solid ' + iconCls));
        var val = make('span', 'val', value);
        val.style.color = 'var(--ink)';
        row.appendChild(ic);
        row.appendChild(make('span', 'lbl', label));
        row.appendChild(val);
        return row;
    }

    async function renderParcel() {
        await refreshPlot();
        var id = currentId();
        if (!plot) {
            setText('parcel-name', 'No parcel selected');
            setText('parcel-loc', 'Map a parcel first.');
            return;
        }
        setText('parcel-name', plot.name);
        setText('parcel-loc', [plot.subregion, plot.region, plot.country].filter(Boolean).join(', ') || '—');
        setText('parcel-code', 'P-' + String(plot.id).padStart(4, '0'));
        setText('parcel-ha', Number(plot.area_ha || 0).toFixed(2));
        setText('parcel-acres', Number(plot.area_acres || 0).toFixed(2));
        setText('parcel-perim', Math.round(plot.perimeter_m || 0).toLocaleString());

        var soil = plot.soil || null;
        var climate = await getJson('/api/plots/' + id + '/climate');
        var rain = climate.ok && climate.data.climate ? climate.data.climate.avg_annual_rainfall_mm : null;
        var list = el('parcel-soil-list');
        clearNode(list);
        list.appendChild(sensorRow('fa-droplet', 'ic-ph', 'pH', fmt(soil && soil.ph)));
        list.appendChild(sensorRow('fa-flask', 'ic-npk', 'Nitrogen', fmt(soil && soil.nitrogen, 'ppm')));
        list.appendChild(sensorRow('fa-flask', 'ic-npk', 'Phosphorus', fmt(soil && soil.phosphorus, 'ppm')));
        list.appendChild(sensorRow('fa-flask', 'ic-moist', 'Potassium', fmt(soil && soil.potassium, 'ppm')));
        list.appendChild(sensorRow('fa-water', 'ic-moist', 'Moisture', fmt(soil && soil.moisture, '%')));
        list.appendChild(sensorRow('fa-layer-group', 'ic-ec', 'Soil depth', fmt(soil && soil.soil_depth_cm, 'cm')));
        list.appendChild(sensorRow('fa-cloud-rain', 'ic-moist', 'Rainfall', fmt(rain, 'mm/yr', 0)));

        var badge = el('parcel-soil-badge');
        var hasData = !!soil;
        if (hasData && soil.quality_status === 'Validated') { badge.className = 'badge bg-success'; badge.textContent = 'Verified by the system'; }
        else if (hasData) { badge.className = 'badge bg-warning text-dark'; badge.textContent = 'Not verified'; }
        else { badge.className = 'badge bg-secondary'; badge.textContent = 'No data yet'; }
        setText('parcel-soil-source', soil && soil.source ? soil.source : 'Not available');
        setText('parcel-soil-hint', hasData ? '' : ' · Take a SoilScan reading or add soil details. Empty items are recorded as Not available.');
        drawParcelMap();
    }

    function ensureMap(key, divId) {
        if (maps[key]) return maps[key];
        if (!window.L || !el(divId)) return null;
        var cfg = window.AGRILAND_CONFIG || { lat: 2.77, lng: 32.3, zoom: 15 };
        var m = L.map(divId, { center: [cfg.lat, cfg.lng], zoom: 15, tap: true });
        L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
            { maxZoom: 19, crossOrigin: true, attribution: 'Tiles &copy; Esri' }).addTo(m);
        maps[key] = m;
        return m;
    }

    function ringLatLngs() {
        var g = plot && plot.geometry;
        if (!g || !g.coordinates || !g.coordinates[0]) return [];
        return g.coordinates[0].slice(0, -1).map(function (c) { return [c[1], c[0]]; });
    }

    function drawParcelMap() {
        var m = ensureMap('parcel', 'parcel-map');
        if (!m) return;
        if (layers.parcel) { m.removeLayer(layers.parcel); layers.parcel = null; }
        var ring = ringLatLngs();
        setTimeout(function () {
            m.invalidateSize();
            if (ring.length) {
                layers.parcel = L.polygon(ring, { color: '#ffd60a', weight: 3, fillColor: '#ffd60a', fillOpacity: 0.12 }).addTo(m);
                m.fitBounds(layers.parcel.getBounds(), { padding: [20, 20] });
            }
        }, 150);
    }

    // ---------------------------------------------------------------- Sampling plan
    async function loadSampling() {
        var notice = el('sampling-notice');
        if (pendingNotice) {
            notice.textContent = pendingNotice;
            notice.style.display = '';
            pendingNotice = '';
        } else {
            notice.style.display = 'none';
        }
        var id = await ensurePlot();
        await refreshPlot();
        if (!id) {
            say('sampling-status', 'Map and save a parcel first (Map Parcel on the Home screen).', 'warn');
            renderPoints([]);
            return;
        }
        say('sampling-status', '');
        var r = await getJson('/api/plots/' + id + '/sampling-points');
        points = r.ok && r.data.points ? r.data.points : [];
        renderPoints(points);
    }

    function renderPoints(list) {
        var rows = el('sampling-rows');
        clearNode(rows);
        var has = list.length > 0;
        el('sampling-empty').style.display = has ? 'none' : '';
        el('sampling-table-wrap').style.display = has ? '' : 'none';
        el('nearest-card').style.display = has ? '' : 'none';
        list.forEach(function (pt) {
            var tr = document.createElement('tr');
            var tdCode = make('td'); tdCode.setAttribute('data-label', 'Point');
            tdCode.appendChild(make('code', '', pt.point_code));
            var tdXY = make('td', '', Number(pt.lat).toFixed(4) + ', ' + Number(pt.lng).toFixed(4)); tdXY.setAttribute('data-label', 'Coordinates');
            var tdDone = make('td'); tdDone.setAttribute('data-label', 'Readings');
            if (pt.readings > 0) {
                var done = make('span', 'badge bg-success');
                done.appendChild(icon('fa-solid fa-check me-1'));
                done.appendChild(document.createTextNode('Done (' + pt.readings + ')'));
                tdDone.appendChild(done);
            } else {
                tdDone.appendChild(make('span', 'badge bg-secondary', 'To do'));
            }
            var tdAct = make('td', 'actions');
            var b = make('button', 'btn btn-sm btn-custom-green');
            b.type = 'button';
            b.appendChild(icon('fa-solid fa-vial me-1'));
            b.appendChild(document.createTextNode('Record reading'));
            b.addEventListener('click', function () { openPoint(pt.id); });
            tdAct.appendChild(b);
            tr.appendChild(tdCode); tr.appendChild(tdXY); tr.appendChild(tdDone); tr.appendChild(tdAct);
            rows.appendChild(tr);
        });
    }

    async function generatePlan() {
        var id = await ensurePlot();
        if (!id) return say('sampling-status', 'Map and save a parcel first.', 'error');
        if (points.length && !window.confirm('Generate a new plan? This replaces the current sampling points.')) return;
        say('sampling-status', 'Planning sampling points…');
        var r = await postJson('/api/plots/' + id + '/sampling-points/plan', { count: 5 });
        if (!r.ok || !r.data.success) return say('sampling-status', r.data.message || 'Could not plan the points.', 'error');
        say('sampling-status', 'Sampling plan generated (' + (r.data.points || []).length + ' points). Visit each one with your SoilScan, or enter the soil details by hand.', 'ok');
        if (window.AgrilandMap) await window.AgrilandMap.loadSamplingPoints();
        await loadSampling();
        say('sampling-status', 'Sampling plan generated. Visit each point with your SoilScan, or enter the soil details by hand.', 'ok');
    }

    function findNearest() {
        var out = el('nearest-result');
        clearNode(out);
        if (!window.isSecureContext || !navigator.geolocation) {
            out.appendChild(make('div', 'text-warning', 'GPS needs an HTTPS page. Pick a point from the list instead.'));
            return;
        }
        var btn = el('btn-nearest');
        btn.disabled = true;
        out.appendChild(make('span', 'text-muted', 'Getting your position…'));
        navigator.geolocation.getCurrentPosition(function (pos) {
            btn.disabled = false;
            clearNode(out);
            var best = null;
            points.forEach(function (pt) {
                var d = haversine(pos.coords.latitude, pos.coords.longitude, pt.lat, pt.lng);
                if (!best || d < best.d) best = { d: d, pt: pt };
            });
            if (!best) { out.appendChild(make('div', 'text-warning', 'No sampling points found.')); return; }
            var near = best.d <= MAX_DISTANCE_M;
            var line = make('div', (near ? 'text-success' : 'text-warning') + ' fw-semibold mb-2');
            line.textContent = near
                ? 'You are at ' + best.pt.point_code + ' (' + Math.round(best.d) + ' m away). '
                : 'Nearest point is ' + best.pt.point_code + ', ' + Math.round(best.d) + ' m to the ' +
                bearingText(pos.coords.latitude, pos.coords.longitude, best.pt.lat, best.pt.lng) + '. ';
            line.appendChild(make('span', 'text-muted fw-normal small', 'GPS accuracy about ' + Math.round(pos.coords.accuracy) + ' m'));
            out.appendChild(line);
            var go = make('button', 'btn btn-success');
            go.type = 'button';
            go.appendChild(icon('fa-solid fa-vial me-1'));
            go.appendChild(document.createTextNode('Measure ' + best.pt.point_code));
            go.addEventListener('click', function () { openPoint(best.pt.id); });
            out.appendChild(go);
        }, function (err) {
            btn.disabled = false;
            clearNode(out);
            out.appendChild(make('div', 'text-danger', err.code === 1
                ? 'Location permission was denied. Allow location for this site.'
                : 'Could not get your position. Move to open sky and try again.'));
        }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
    }

    // ---------------------------------------------------------------- Record a reading at one point
    async function openPoint(pointId) {
        if (window.AgrilandMap) await window.AgrilandMap.loadSamplingPoints();
        var sel = el('soil-point');
        if (sel) { sel.value = String(pointId); }
        showView('soil');
        describePoint();
    }

    function selectedPoint() {
        var sel = el('soil-point');
        var id = sel ? sel.value : '';
        return points.filter(function (p) { return String(p.id) === String(id); })[0] || null;
    }

    function describePoint() {
        var pt = selectedPoint();
        var info = el('soil-point-info');
        if (!info) return;
        if (!plot) { info.textContent = 'Choose a sampling point on the Sampling plan screen.'; }
        else if (!pt) { info.textContent = 'Parcel ' + plot.name + ' · no specific point selected.'; }
        else {
            info.textContent = 'Parcel ' + plot.name + ' · point ' + pt.point_code + ' · planned ' +
                Number(pt.lat).toFixed(5) + ', ' + Number(pt.lng).toFixed(5);
        }
        drawLocationMap();
        setText('soil-loc-dist', '');
        setText('soil-loc-line', pt ? 'Tap “Check my position” while you stand at ' + pt.point_code + '.' : 'Choose a sampling point to see where it is.');
    }

    async function prepareSoilView() {
        var id = await ensurePlot();
        if (id && (!plot || plot.id !== id)) await refreshPlot();
        if (id) {
            var r = await getJson('/api/plots/' + id + '/sampling-points');
            points = r.ok && r.data.points ? r.data.points : points;
            if (window.AgrilandMap) await window.AgrilandMap.loadSamplingPoints();
        }
        describePoint();
    }

    function drawLocationMap() {
        var m = ensureMap('soil', 'soil-map');
        if (!m) return;
        layers.soil.forEach(function (l) { m.removeLayer(l); });
        layers.soil = [];
        var ring = ringLatLngs();
        var target = selectedPoint();
        var bounds = [];
        if (ring.length) {
            var poly = L.polygon(ring, { color: '#ffd60a', weight: 3, fillColor: '#ffd60a', fillOpacity: 0.1 }).addTo(m);
            layers.soil.push(poly);
            bounds = bounds.concat(ring);
        }
        points.forEach(function (pt) {
            var isTarget = target && pt.id === target.id;
            var c = L.circleMarker([pt.lat, pt.lng], {
                radius: isTarget ? 9 : 6, color: '#fff', weight: 2,
                fillColor: isTarget ? '#d62828' : '#8a948c', fillOpacity: 1
            }).addTo(m);
            c.bindTooltip(pt.point_code, { permanent: isTarget, direction: 'top' });
            layers.soil.push(c);
            bounds.push([pt.lat, pt.lng]);
        });
        setTimeout(function () {
            m.invalidateSize();
            if (bounds.length) m.fitBounds(L.latLngBounds(bounds), { padding: [24, 24], maxZoom: 19 });
        }, 150);
    }

    function checkMyPosition() {
        var pt = selectedPoint();
        if (!pt) return say('soil-loc-line', 'Choose a sampling point first.', 'warn');
        if (!navigator.geolocation) return say('soil-loc-line', 'GPS is not available on this device.', 'error');
        setText('soil-loc-line', 'Waiting for GPS…');
        navigator.geolocation.getCurrentPosition(function (pos) {
            var lat = pos.coords.latitude, lng = pos.coords.longitude;
            var d = haversine(lat, lng, pt.lat, pt.lng);
            var near = d <= MAX_DISTANCE_M;
            setText('soil-loc-line', 'GPS accuracy about ' + Math.round(pos.coords.accuracy) + ' m');
            var dist = el('soil-loc-dist');
            dist.textContent = near
                ? 'You are at ' + pt.point_code + ' (' + Math.round(d) + ' m). The reading can be verified.'
                : pt.point_code + ' is ' + Math.round(d) + ' m to the ' + bearingText(lat, lng, pt.lat, pt.lng) +
                '. Readings more than ' + MAX_DISTANCE_M + ' m away are not verified.';
            dist.className = 'fw-semibold ' + (near ? 'text-success' : 'text-warning');
            var m = maps.soil;
            if (m) {
                if (youDot) { youDot.setLatLng([lat, lng]); }
                else { youDot = L.circleMarker([lat, lng], { radius: 8, color: '#fff', weight: 3, fillColor: '#2f7df6', fillOpacity: 1 }).addTo(m); }
            }
        }, function () {
            setText('soil-loc-line', 'Could not get your position. Allow location access and try outdoors.');
        }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    }

    // ---------------------------------------------------------------- Soil & site details (by hand)
    function field(id) {
        var n = el(id);
        if (!n || n.value === '' || n.value == null) return null;
        var v = parseFloat(n.value);
        return isNaN(v) ? null : v;
    }

    async function saveDetails() {
        var id = await ensurePlot();
        if (!id) return say('details-status', 'Map and save a parcel first.', 'error');
        var soil = {
            ph: field('det-ph'), moisture: field('det-moisture'), nitrogen: field('det-n'),
            phosphorus: field('det-p'), potassium: field('det-k'), soil_depth_cm: field('det-depth'),
            texture: el('det-texture').value || null, drainage: el('det-drainage').value || null
        };
        var rain = field('det-rain');
        var hasSoil = Object.keys(soil).some(function (k) { return soil[k] != null; });
        if (!hasSoil && rain == null) return say('details-status', 'Nothing was entered, so nothing changed.', 'warn');

        var button = el('btn-save-details');
        button.disabled = true;
        try {
            if (hasSoil) {
                soil.measurement_mode = 'Manual';
                soil.connection_source = 'Manual';
                var r = await postJson('/api/plots/' + id + '/soil', soil);
                if (!r.ok || !r.data.success) return say('details-status', r.data.message || 'Could not save the soil details.', 'error');
            }
            if (rain != null) {
                var c = await postJson('/api/plots/' + id + '/climate', { avg_annual_rainfall_mm: rain });
                if (!c.ok || !c.data.success) return say('details-status', c.data.message || 'Could not save the rainfall.', 'error');
            }
            say('details-status', 'Details saved. Anything left empty stays “Not available”. Typed values are marked not verified.', 'ok');
            ['det-ph', 'det-moisture', 'det-n', 'det-p', 'det-k', 'det-depth', 'det-rain'].forEach(function (k) { el(k).value = ''; });
            el('det-texture').value = ''; el('det-drainage').value = '';
            if (window.AgrilandMap) { window.AgrilandMap.loadSoilReadings(); window.AgrilandMap.loadSamplingPoints(); window.AgrilandMap.loadClimate(); }
        } finally {
            button.disabled = false;
        }
    }

    // ---------------------------------------------------------------- Suitability results
    async function loadAssessments() {
        var id = currentId();
        if (!id) return [];
        var r = await getJson('/api/plots/' + id + '/assessments');
        return r.ok && r.data.assessments ? r.data.assessments : [];
    }

    function qualityRows(a) {
        var rows = [];
        var q = a.qualities || {};
        QUALITY_ORDER.forEach(function (key) {
            var label = QUALITY_LABELS[key] || key;
            if (q[key]) {
                var bad = !!q[key].limiting;
                rows.push({ status: bad ? 'bad' : 'ok', label: label, note: q[key].note || '', shown: 'S' + q[key].rating });
            } else if ((a.missing_factors || []).indexOf(key) >= 0) {
                rows.push({ status: 'na', label: label, note: 'Not available', shown: '' });
            }
        });
        return rows;
    }

    function renderRegional(regional) {
        var hasResult = !!regional;
        var verdict = hasResult ? String(regional.verdict || regional.status || 'unavailable').replace('_', ' ') : 'Not run';
        setText('res-regional-verdict', verdict.charAt(0).toUpperCase() + verdict.slice(1));
        setText('res-regional-summary', hasResult ? regional.summary :
            'Check the parcel profile against a SoilGrids regional estimate.');
        setText('res-regional-note', hasResult ? regional.note :
            'Regional evidence is not SoilScan or laboratory validation.');
    }

    function renderRecommendation(assessment) {
        var recommendation = assessment && assessment.recommendation;
        var body = recommendation ? (recommendation.body || recommendation.recommendations) : assessment && assessment.recommendations;
        setText('res-ai-recommendations', body || 'No recommendations are available yet.');
        var source = el('res-recommendation-source');
        setText('res-recommendation-source', recommendation ? recommendation.ai_label : 'Built-in suitability rules');
        if (source) {
            source.dataset.source = recommendation ? recommendation.source : '';
            source.dataset.cached = recommendation ? 'true' : 'false';
        }
    }

    async function runRegionalCheck() {
        var id = currentId();
        if (!id) return;
        var button = el('btn-regional-check');
        if (button) button.disabled = true;
        say('res-regional-status', 'Checking SoilGrids…');
        try {
            var response = await postJson('/api/plots/' + id + '/regional-check', {});
            if (!response.ok || !response.data.success) throw new Error(response.data.message || 'The regional check failed.');
            renderRegional(response.data.regional_check);
            say('res-regional-status', 'Regional cross-check saved. It is supporting evidence, not parcel validation.', 'ok');
        } catch (e) {
            say('res-regional-status', e.message || 'The regional check failed.', 'error');
        } finally {
            if (button) button.disabled = false;
        }
    }

    async function runAIRecommendations() {
        var id = currentId();
        if (!id) return;
        var button = el('btn-ai-recommendations');
        var source = el('res-recommendation-source');
        var refresh = !!(source && source.dataset.source === 'built-in' && source.dataset.cached === 'true');
        if (button) button.disabled = true;
        say('res-recommendation-status', 'Preparing recommendations…');
        try {
            var response = await postJson('/api/plots/' + id + '/recommendations', { refresh: refresh });
            if (!response.ok || !response.data.success) throw new Error(response.data.message || 'Recommendations failed.');
            renderRecommendation({ recommendation: response.data.recommendation, recommendations: (el('res-recs') || {}).textContent });
            var reason = response.data.fallback_reason;
            if (response.data.recommendation.source === 'ai') say('res-recommendation-status', 'AI recommendations saved.', 'ok');
            else if (reason === 'daily_limit' || reason === 'minute_limit') say('res-recommendation-status', 'AI limit reached; built-in guidance is shown.', 'warn');
            else say('res-recommendation-status', 'AI is unavailable; built-in guidance is shown.', 'warn');
        } catch (e) {
            say('res-recommendation-status', e.message || 'Recommendations failed.', 'error');
        } finally {
            if (button) button.disabled = false;
        }
    }

    function renderResults(history, extra) {
        var box = el('assessment-result');
        if (!history.length) { box.style.display = 'none'; return; }
        var a = history[0];
        box.style.display = '';
        var cls = a.suitability_class;
        var good = cls === 'S1' || cls === 'S2' || cls === 'S3';
        setText('res-crop-title', (good ? 'Suitable Crop: ' : 'Crop assessed: ') + a.crop);
        setText('res-crop-sub', (plot ? plot.name + ' · ' : '') + cls + ' ' + (CLASS_TEXT[cls] || ''));
        el('res-nodata').style.display = 'none';

        var list = el('res-checklist');
        clearNode(list);
        qualityRows(a).forEach(function (r) {
            var li = document.createElement('li');
            var st = make('span', 'st ' + r.status);
            st.appendChild(icon('fa-solid ' + ({ ok: 'fa-check', bad: 'fa-xmark', na: 'fa-minus' })[r.status]));
            var body = make('span', 'flex-grow-1');
            body.appendChild(document.createTextNode(r.label + ': '));
            body.appendChild(make('strong', r.status === 'na' ? 'text-muted fw-normal' : '', r.note));
            li.appendChild(st); li.appendChild(body);
            li.appendChild(make('span', 'text-muted small', r.shown));
            list.appendChild(li);
        });
        setText('res-nutrients', '');

        var score = a.score != null ? Math.round(a.score) : 0;
        setText('res-score', score);
        el('res-score-bar').style.width = Math.max(0, Math.min(100, score)) + '%';
        setText('res-known', a.coverage || '');

        var recoName = a.crop + ' Production';
        var ent = extra && extra.enterprise;
        setText('res-reco-name', ent && ent.enterprise_name ? ent.enterprise_name : recoName);

        var limits = [];
        Object.keys(a.qualities || {}).forEach(function (k) {
            if (a.qualities[k].limiting) limits.push((QUALITY_LABELS[k] || k) + ': ' + (a.qualities[k].note || ''));
        });
        var lb = el('res-limits-box'), ul = el('res-limits');
        clearNode(ul);
        limits.forEach(function (t) { ul.appendChild(make('li', '', t)); });
        lb.style.display = limits.length ? '' : 'none';

        setText('res-plain', a.limiting_plain || '');
        setText('res-recs', a.recommendations || '');
        renderRegional(a.regional_check);
        renderRecommendation(a);
        setText('res-trust', extra && extra.trust ? extra.trust : '');

        var others = history.slice(1, 6);
        var ob = el('res-others-box'), ol = el('res-others');
        clearNode(ol);
        others.forEach(function (o, i) {
            var row = make('div', 'd-flex justify-content-between align-items-center py-2 px-2' + (i < others.length - 1 ? ' border-bottom' : ''));
            row.appendChild(make('span', '', o.crop));
            var right = make('span');
            right.appendChild(make('span', 'badge bg-secondary me-1', o.suitability_class || '—'));
            right.appendChild(make('strong', '', o.score != null ? Math.round(o.score) + '%' : ''));
            row.appendChild(right);
            ol.appendChild(row);
        });
        ob.style.display = others.length ? '' : 'none';
    }

    function assessMessage(text, withLinks) {
        var n = el('assess-status');
        clearNode(n);
        n.className = 'small mt-2 text-danger';
        n.appendChild(document.createTextNode(text));
        if (withLinks) {
            var row = make('div', 'd-flex gap-2 flex-wrap mt-2');
            [['sampling', 'Take a SoilScan reading'], ['details', 'Add soil details']].forEach(function (p) {
                var b = make('button', 'btn btn-sm btn-outline-success', p[1]);
                b.type = 'button';
                b.setAttribute('data-view', p[0]);
                row.appendChild(b);
            });
            n.appendChild(row);
        }
    }

    async function runAssessment(cropValue, statusId) {
        var id = await ensurePlot();
        if (!id) { assessMessage('Map and save a parcel first.', false); return null; }
        var r = await postJson('/api/plots/' + id + '/assess', { crop: cropValue, currency: 'UGX' });
        if (!r.ok || !r.data.success) {
            var msg = r.data.message || 'The assessment failed.';
            if (statusId === 'inv-status') say('inv-status', msg, 'error');
            else assessMessage(msg + (r.status === 422 ? ' Add soil data, then assess again.' : ''), r.status === 422);
            return null;
        }
        var s = r.data.suitability || {};
        var trust = [s.soil_trust_note,
            s.points_planned ? 'Sampled ' + s.points_used + ' of ' + s.points_planned + ' planned points.' : '',
            s.coverage, s.range_note, s.climate_note, s.regional_check && s.regional_check.summary].filter(Boolean).join(' ');
        if (window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
        return { trust: trust };
    }

    async function onAssessClick() {
        var crop = (el('crop-select') || {}).value || 'Maize';
        var btn = el('btn-assess');
        btn.disabled = true;
        say('assess-status', '');
        try {
            var out = await runAssessment(crop, 'assess-status');
            if (!out) return;
            var history = await loadAssessments();
            var e = await getJson('/api/plots/' + currentId() + '/enterprise');
            renderResults(history, { trust: out.trust, enterprise: e.ok ? e.data.enterprise : null });
            say('assess-status', 'FAO suitability generated for ' + crop + '.', 'ok');
        } finally {
            btn.disabled = false;
        }
    }

    async function loadAssessView() {
        await refreshPlot();
        say('assess-status', '');
        var history = await loadAssessments();
        if (history.length) {
            var e = await getJson('/api/plots/' + currentId() + '/enterprise');
            renderResults(history, { enterprise: e.ok ? e.data.enterprise : null });
            var sel = el('crop-select');
            if (sel && Array.prototype.some.call(sel.options, function (o) { return o.value === history[0].crop; })) sel.value = history[0].crop;
        } else {
            renderResults([], null);
        }
    }

    // ---------------------------------------------------------------- Investment
    function svgEl(tag, attrs) {
        var n = document.createElementNS('http://www.w3.org/2000/svg', tag);
        Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
        return n;
    }

    function drawChart(fin) {
        var holder = el('inv-chart');
        clearNode(holder);
        var svg = svgEl('svg', { 'class': 'bar-chart', viewBox: '0 0 320 170', role: 'img', 'aria-label': 'Cost, revenue and profit' });
        var defs = svgEl('defs');
        [['gb', '#4cc15a', '#14602b'], ['gc', '#b9c4bb', '#7d8b80']].forEach(function (g) {
            var lg = svgEl('linearGradient', { id: g[0], x1: 0, y1: 0, x2: 0, y2: 1 });
            lg.appendChild(svgEl('stop', { offset: 0, 'stop-color': g[1] }));
            lg.appendChild(svgEl('stop', { offset: 1, 'stop-color': g[2] }));
            defs.appendChild(lg);
        });
        svg.appendChild(defs);
        svg.appendChild(svgEl('line', { x1: 20, y1: 132, x2: 300, y2: 132, stroke: '#dfe8dd', 'stroke-width': 2 }));
        var cost = fin.total_investment || 0, rev = fin.projected_revenue || 0, profit = Math.max(fin.net_profit || 0, 0);
        var top = Math.max(cost, rev, 1);
        [['Cost', cost, 'url(#gc)'], ['Revenue', rev, 'url(#gb)'], ['Profit', profit, 'url(#gb)']].forEach(function (b, i) {
            var h = Math.round(b[1] / top * 1000) / 10;
            svg.appendChild(svgEl('rect', { x: 38 + i * 90, y: 132 - h, width: 56, height: h, rx: 8, fill: b[2] }));
            var v = svgEl('text', { x: 66 + i * 90, y: 126 - h, 'text-anchor': 'middle', 'font-size': 12, 'font-weight': 700, fill: '#1b2a1e' });
            v.textContent = ugx(b[1]);
            svg.appendChild(v);
            var l = svgEl('text', { x: 66 + i * 90, y: 152, 'text-anchor': 'middle', 'font-size': 12, fill: '#66756a' });
            l.textContent = b[0];
            svg.appendChild(l);
        });
        holder.appendChild(svg);
    }

    function recommendation(roi, payback) {
        if (roi >= INVEST_MIN_ROI && payback > 0 && payback <= INVEST_MAX_PAYBACK) return ['Invest', ''];
        if (roi > 0) return ['Proceed with caution', 'warn'];
        return ['Do not invest', 'bad'];
    }

    function renderInvestment(a) {
        var box = el('investment-result');
        if (!a) { box.style.display = 'none'; return; }
        var fin = a.finance || {};
        var cur = a.currency || 'UGX';
        box.style.display = '';
        setText('inv-title', a.crop + ' · ' + (plot ? plot.name : ''));
        setText('inv-currency', cur);
        drawChart(fin);
        var roi = fin.roi_percent != null ? fin.roi_percent : 0;
        var payback = fin.payback_years != null ? fin.payback_years : 0;
        setText('inv-roi', Math.round(roi) + '%');
        setText('inv-payback', payback > 0 ? payback + ' Years' : '–');
        var rec = recommendation(roi, payback);
        setText('inv-reco-text', rec[0]);
        el('inv-reco').className = 'reco ' + rec[1] + ' mt-3';
        setText('inv-reco-rule', 'Rule used: Invest when ROI is at least ' + INVEST_MIN_ROI + '% and payback is within ' + INVEST_MAX_PAYBACK + ' years.');

        var body = el('inv-breakdown');
        clearNode(body);
        function row(label, value, bold, tone) {
            var tr = document.createElement('tr');
            if (bold) tr.className = 'fw-bold';
            tr.appendChild(make('td', '', label));
            tr.appendChild(make('td', 'text-end' + (tone ? ' ' + tone : ''), value));
            body.appendChild(tr);
        }
        function money(v) { return v == null ? '—' : cur + ' ' + Math.round(v).toLocaleString(); }
        row('Land preparation', money(fin.land_prep));
        row('Inputs (seed, fertiliser)', money(fin.inputs));
        row('Labour', money(fin.labour));
        row('Equipment', money(fin.equipment));
        row('Total investment', money(fin.total_investment), true);
        row('Expected yield', (fin.expected_yield_t != null ? fin.expected_yield_t + ' t' : '—') +
            (fin.price_per_kg != null ? ' at ' + cur + ' ' + Math.round(fin.price_per_kg).toLocaleString() + '/kg' : ''));
        row('Expected revenue', money(fin.projected_revenue));
        row('Net profit', money(fin.net_profit), true, (fin.net_profit || 0) >= 0 ? 'text-success' : 'text-danger');
        setText('inv-note', 'Estimates use benchmark costs and prices per hectare for ' + a.crop +
            ' and the land class ' + (a.suitability_class || '') + '. Treat them as a planning guide, not a guarantee or a loan appraisal.');
    }

    async function loadInvestment() {
        await refreshPlot();
        say('inv-status', '');
        var history = await loadAssessments();
        if (history.length) {
            var sel = el('inv-crop');
            if (sel && Array.prototype.some.call(sel.options, function (o) { return o.value === history[0].crop; })) sel.value = history[0].crop;
            renderInvestment(history[0]);
        } else {
            renderInvestment(null);
            say('inv-status', 'Run the crop suitability first, or choose a crop and calculate.', 'warn');
        }
    }

    async function onInvestClick() {
        var crop = (el('inv-crop') || {}).value || 'Maize';
        var btn = el('btn-run-investment');
        btn.disabled = true;
        say('inv-status', 'Calculating…');
        try {
            var out = await runAssessment(crop, 'inv-status');
            if (!out) return;
            var history = await loadAssessments();
            renderInvestment(history[0] || null);
            say('inv-status', 'Financial scenario calculated for ' + crop + '.', 'ok');
        } finally {
            btn.disabled = false;
        }
    }

    // ---------------------------------------------------------------- Land Passport
    function setStamp(kind) {
        var stamp = el('pp-stamp'), ic = el('pp-stamp-ic');
        if (kind === 'verified') {
            stamp.className = 'stamp-verified'; stamp.style.borderColor = ''; stamp.style.color = '';
            ic.className = 'fa-solid fa-check'; setText('pp-stamp-text', 'VERIFIED');
            setText('pp-stamp-note', 'Verified by the system: calibrated SoilScan, plausible values, taken at the planned point.');
        } else if (kind === 'pending') {
            stamp.className = 'stamp-verified pending'; stamp.style.borderColor = ''; stamp.style.color = '';
            ic.className = 'fa-solid fa-circle-exclamation'; setText('pp-stamp-text', 'NOT VERIFIED');
            setText('pp-stamp-note', 'Some data was typed in by hand or did not pass every automatic check. A calibrated SoilScan reading taken at the planned point verifies it.');
        } else {
            stamp.className = 'stamp-verified pending'; stamp.style.borderColor = '#8a948c'; stamp.style.color = '#66756a';
            ic.className = 'fa-solid fa-minus'; setText('pp-stamp-text', 'NO DATA YET');
            setText('pp-stamp-note', 'No soil data is available for this parcel yet.');
        }
    }

    function drawQr(text) {
        var holder = el('pp-qr');
        clearNode(holder);
        try {
            var qr = window.qrcode(0, 'M');
            qr.addData(text);
            qr.make();
            var img = document.createElement('img');
            img.alt = 'QR code to open the AGRILAND app';
            img.width = 120; img.height = 120;
            img.src = qr.createDataURL(4, 0);
            holder.appendChild(img);
            var link = el('pp-app-link');
            if (link) {
                link.href = text;
                link.textContent = text;
            }
        } catch (e) {
            holder.textContent = 'QR unavailable. Open the AGRILAND app using the link below.';
        }
    }

    function renderPhoto(photo, id) {
        var preview = el('pp-photo-preview');
        var image = el('pp-photo-image');
        var empty = el('pp-photo-empty');
        var remove = el('btn-remove-photo');
        var hasPhoto = !!(photo && id);
        if (preview) preview.style.display = hasPhoto ? '' : 'none';
        if (empty) empty.style.display = hasPhoto ? 'none' : '';
        if (remove) remove.disabled = !hasPhoto;
        if (image) {
            if (hasPhoto) image.src = (photo.url || ('/api/plots/' + id + '/photo')) + '?v=' + Date.now();
            else image.removeAttribute('src');
        }
    }

    async function uploadPhoto(id, file) {
        if (!id || !file) return;
        say('pp-photo-status', 'Uploading photo…');
        var body = new FormData();
        body.append('photo', file);
        try {
            var res = await fetch('/api/plots/' + id + '/photo', { method: 'POST', body: body });
            var data = {};
            try { data = await res.json(); } catch (e) {}
            if (!res.ok) throw new Error(data.message || 'The photo could not be uploaded.');
            say('pp-photo-status', 'Photo uploaded. It will appear in the downloaded passport.', 'ok');
            await loadPassport();
        } catch (e) {
            say('pp-photo-status', e.message || 'The photo could not be uploaded.', 'error');
        } finally {
            var input = el('pp-photo-input');
            if (input) input.value = '';
        }
    }

    async function removePhoto(id) {
        if (!id) return;
        say('pp-photo-status', 'Removing photo…');
        try {
            var res = await fetch('/api/plots/' + id + '/photo', { method: 'DELETE' });
            var data = {};
            try { data = await res.json(); } catch (e) {}
            if (!res.ok) throw new Error(data.message || 'The photo could not be removed.');
            renderPhoto(null, id);
            say('pp-photo-status', 'Photo removed.', 'ok');
        } catch (e) {
            say('pp-photo-status', e.message || 'The photo could not be removed.', 'error');
        }
    }

    function renderPassportInsights(regional, recommendation, assessment) {
        setText('pp-regional-summary', regional ? regional.summary : 'Not run yet. Download the PDF for the regional evidence note.');
        setText('pp-regional-note', regional ? regional.note : 'SoilGrids regional evidence is not parcel validation.');
        var saved = recommendation || (assessment && assessment.recommendation);
        var body = saved ? (saved.body || saved.recommendations) : assessment && assessment.recommendations;
        setText('pp-recommendation-body', body || 'No recommendations are available yet.');
        setText('pp-recommendation-source', saved ? (saved.ai_label || (saved.source === 'ai' ? 'AI recommendation' : 'Built-in agronomy rules')) : 'Built-in suitability rules');
    }

    async function loadPassport() {
        var id = await ensurePlot();
        await refreshPlot();
        if (!id || !plot) {
            setText('pp-farm', 'No parcel selected');
            setText('pp-report-number', '—');
            renderPhoto(null, null);
            renderPassportInsights(null, null, null);
            return;
        }
        var p = await getJson('/api/plots/' + id + '/passport');
        var d = p.ok ? p.data : {};
        var pl = d.plot || {};
        var soil = d.soil || null;
        var reportNumber = d.report_number || d.passport_id || ('ALP-' + String(id).padStart(5, '0'));
        setText('pp-farm', pl.name || plot.name);
        setText('pp-report-number', reportNumber);
        renderPhoto(d.photo, id);
        setText('pp-size', pl.area_ha != null ? Number(pl.area_ha).toFixed(2) + ' ha' : '—');
        setText('pp-location', [pl.subregion, pl.region, pl.country].filter(Boolean).join(', ') || '—');
        setText('pp-ph', fmt(soil && soil.ph));
        var npk = soil ? [soil.nitrogen, soil.phosphorus, soil.potassium] : [null, null, null];
        setText('pp-npk', npk.every(function (v) { return v == null; }) ? 'Not available'
            : npk.map(function (v) { return v == null ? 'n/a' : Number(v).toString(); }).join(' – '));
        setText('pp-moisture', fmt(soil && soil.moisture, '%'));
        setText('pp-source', soil && soil.source ? soil.source : 'Not available');
        setStamp(!soil ? 'none' : (soil.quality_status === 'Validated' ? 'verified' : 'pending'));
        renderPassportInsights(d.regional_check, d.recommendation, d.assessment);

        var pdf = '/api/plots/' + id + '/passport.pdf';
        el('btn-passport-pdf').href = pdf;
        var appUrl = d.app_url || window.location.origin + '/';
        drawQr(appUrl);
        setText('pp-code', 'Report no. ' + reportNumber + ' · Parcel P-' + String(plot.id).padStart(4, '0'));

        var history = await loadAssessments();
        var hist = el('pp-history');
        clearNode(hist);
        if (!history.length) { hist.textContent = 'No assessments yet.'; return; }
        var wrap = make('div', 'table-responsive');
        var table = make('table', 'table align-middle table-stack mb-0');
        var thead = document.createElement('thead');
        var hr = document.createElement('tr');
        ['Crop', 'FAO class', 'Score', 'Date'].forEach(function (h) { hr.appendChild(make('th', '', h)); });
        thead.appendChild(hr);
        table.appendChild(thead);
        var tbody = document.createElement('tbody');
        history.forEach(function (a) {
            var tr = document.createElement('tr');
            var cells = [['Crop', a.crop], ['FAO class', a.suitability_class || '—'],
                ['Score', a.score != null ? Math.round(a.score) + '%' : '—'], ['Date', (a.created_at || '').slice(0, 10) || '-']];
            cells.forEach(function (c) {
                var td = make('td');
                td.setAttribute('data-label', c[0]);
                if (c[0] === 'FAO class') td.appendChild(make('span', 'badge bg-success', c[1]));
                else td.textContent = c[1];
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        wrap.appendChild(table);
        hist.appendChild(wrap);
    }

    async function sharePassport() {
        if (!currentId() || !plot) return;
        var link = el('pp-app-link');
        var url = link && link.href ? link.href : window.location.origin + '/';
        var data = { title: 'AGRILAND', text: 'Open AGRILAND to view your land passport', url: url };
        if (navigator.share) {
            try { await navigator.share(data); } catch (e) {}
        } else if (navigator.clipboard) {
            try { await navigator.clipboard.writeText(url); say('pp-share-status', 'Link copied.', 'ok'); }
            catch (e) { say('pp-share-status', 'Could not copy the link.', 'error'); }
        } else {
            say('pp-share-status', url, 'info');
        }
    }

    // ---------------------------------------------------------------- Reports (one card per parcel)
    var reportsRun = 0;

    async function loadReports() {
        var box = el('reports-list');
        if (!box) return;
        var run = ++reportsRun;
        clearNode(box);
        box.appendChild(make('div', 'text-muted small', 'Loading…'));
        var r = await getJson('/api/plots');
        var plots = Array.isArray(r.data) ? r.data : (r.data.plots || []);
        if (run !== reportsRun) return;
        clearNode(box);
        if (!plots.length) {
            box.appendChild(make('div', 'card card-custom p-4 text-center text-muted', 'No parcels yet. Map your first farm from the Home tab.'));
            return;
        }
        var shown = plots.slice(0, 10);
        var details = await Promise.all(shown.map(function (p) {
            return Promise.all([getJson('/api/plots/' + p.id), getJson('/api/plots/' + p.id + '/assessments')]);
        }));
        if (run !== reportsRun) return;
        shown.forEach(function (p, i) {
            var soil = details[i][0].ok ? details[i][0].data.soil : null;
            var hist = details[i][1].ok && details[i][1].data.assessments ? details[i][1].data.assessments : [];
            var latest = hist[0] || null;
            var card = make('div', 'card card-custom p-3 mb-3');

            var head = make('div', 'd-flex align-items-center gap-3');
            head.appendChild(make('div', 'farm-thumb'));
            var mid = make('div', 'flex-grow-1 min-w-0');
            mid.appendChild(make('div', 'fw-bold text-break', p.name));
            mid.appendChild(make('div', 'small text-muted', Number(p.area_ha || 0).toFixed(2) + ' ha' + (p.owner_name ? ' · owner ' + p.owner_name : '')));
            head.appendChild(mid);
            var tone = soil ? (soil.quality_status === 'Validated' ? 'bg-success' : 'bg-warning text-dark') : 'bg-secondary';
            head.appendChild(make('span', 'badge ' + tone, soil ? (soil.quality_status === 'Validated' ? 'Verified' : 'Not verified') : 'No data yet'));
            card.appendChild(head);

            var metrics = make('div', 'row g-2 mt-2 text-center');
            function metric(label, text, muted) {
                var col = make('div', 'col-6');
                var m = make('div', 'metric py-2');
                m.appendChild(make('div', 'k', label));
                m.appendChild(make('div', 'fw-bold' + (muted ? ' text-muted' : ''), text));
                col.appendChild(m);
                metrics.appendChild(col);
            }
            metric('Crop suitability', latest ? latest.crop + ' · ' + latest.suitability_class + ' (' + Math.round(latest.score || 0) + '%)' : 'not run', !latest);
            metric('Expected ROI', latest && latest.finance && latest.finance.roi_percent != null ? Math.round(latest.finance.roi_percent) + '%' : 'not run', !latest);
            card.appendChild(metrics);

            var actions = make('div', 'action-grid mt-3');
            function act(cls, ic, label, view, href) {
                var b;
                if (href) { b = make('a', cls); b.href = href; }
                else { b = make('button', cls); b.type = 'button'; b.addEventListener('click', function () { openParcelView(p.id, view); }); }
                b.appendChild(icon('fa-solid ' + ic + ' me-1'));
                b.appendChild(document.createTextNode(label));
                actions.appendChild(b);
            }
            act('btn btn-custom-green', 'fa-passport', 'Passport', 'passport');
            act('btn btn-outline-success', 'fa-file-pdf', 'PDF', null, '/api/plots/' + parseInt(p.id, 10) + '/passport.pdf');
            var del = make('button', 'btn btn-outline-danger');
            del.type = 'button';
            del.appendChild(icon('fa-regular fa-trash-can me-1'));
            del.appendChild(document.createTextNode('Delete'));
            del.addEventListener('click', async function () {
                if (await deleteParcel(p.id, p.name)) loadReports();
            });
            actions.appendChild(del);
            if (latest) {
                act('btn btn-outline-success', 'fa-seedling', 'Results', 'assess');
                act('btn btn-outline-success', 'fa-chart-line', 'Returns', 'investment');
            }
            card.appendChild(actions);
            box.appendChild(card);
        });
    }

    // Delete a parcel with everything that belongs to it (asks first; this cannot be undone).
    async function deleteParcel(id, name) {
        var label = name ? '"' + name + '"' : 'this parcel';
        if (!window.confirm('Delete ' + label + ' and ALL its data: sampling plan, soil readings, crop results, enterprise plan and investment? This cannot be undone.')) return false;
        var res;
        try {
            res = await fetch('/api/plots/' + id, { method: 'DELETE' });
        } catch (e) {
            window.alert('Network problem. The parcel was not deleted.');
            return false;
        }
        if (!res.ok) {
            var msg = 'Could not delete the parcel.';
            try { msg = (await res.json()).message || msg; } catch (e) {}
            window.alert(msg);
            return false;
        }
        if (String(currentId()) === String(id)) { plot = null; points = []; window.AGRILAND_CURRENT_PLOT_ID = null; }
        if (window.AgrilandMap) { window.AgrilandMap.forgetPlot(id); window.AgrilandMap.loadPlotsList(); }
        if (window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
        return true;
    }

    async function openParcelView(id, view) {
        if (window.AgrilandMap) await window.AgrilandMap.loadPlot(id);
        else window.AGRILAND_CURRENT_PLOT_ID = id;
        showView(view);
    }

    // ---------------------------------------------------------------- wiring
    function onView(name) {
        switch (name) {
            case 'parcel': renderParcel(); break;
            case 'sampling': loadSampling(); break;
            case 'soil': prepareSoilView(); break;
            case 'details': ensurePlot().then(refreshPlot); break;
            case 'assess': loadAssessView(); break;
            case 'investment': loadInvestment(); break;
            case 'passport': loadPassport(); break;
            case 'enterprise': ensurePlot().then(refreshPlot); break;
            case 'home': break;
            default: break;
        }
    }

    window.AgrilandFlow = {
        /** Called by map.js right after a parcel is saved: open the sampling plan (Master behaviour). */
        afterSave: function (plotId, message) {
            window.AGRILAND_CURRENT_PLOT_ID = plotId;
            plot = null; points = [];
            pendingNotice = (message ? message + ' ' : 'Parcel saved. ') +
                'Next: generate the sampling plan, then take a SoilScan reading at each point, or enter the soil details by hand.';
            showView('sampling');
        },
        describePoint: describePoint
    };
    window._agrilandLoadReports = loadReports;

    document.addEventListener('DOMContentLoaded', function () {
        var orig = window.AgrilandShowView;
        window.AgrilandShowView = function (name) {
            if (typeof orig === 'function') orig(name);
            onView(name);
        };

        if (el('btn-generate-plan')) el('btn-generate-plan').addEventListener('click', generatePlan);
        if (el('btn-nearest')) el('btn-nearest').addEventListener('click', findNearest);
        if (el('soil-loc-retry')) el('soil-loc-retry').addEventListener('click', checkMyPosition);
        if (el('soil-point')) el('soil-point').addEventListener('change', describePoint);
        if (el('btn-save-details')) el('btn-save-details').addEventListener('click', saveDetails);
        if (el('btn-assess')) el('btn-assess').addEventListener('click', onAssessClick);
        if (el('btn-assess-another')) el('btn-assess-another').addEventListener('click', function () {
            var sel = el('crop-select');
            if (sel) { sel.scrollIntoView({ behavior: 'smooth', block: 'center' }); sel.focus(); }
        });
        if (el('btn-run-investment')) el('btn-run-investment').addEventListener('click', onInvestClick);
        if (el('btn-delete-parcel')) el('btn-delete-parcel').addEventListener('click', async function () {
            var id = currentId();
            if (!id) return;
            if (await deleteParcel(id, plot && plot.name)) showView('home');
        });
        if (el('btn-regional-check')) el('btn-regional-check').addEventListener('click', runRegionalCheck);
        if (el('btn-ai-recommendations')) el('btn-ai-recommendations').addEventListener('click', runAIRecommendations);
        if (el('pp-photo-input')) el('pp-photo-input').addEventListener('change', function () {
            uploadPhoto(currentId(), this.files && this.files[0]);
        });
        if (el('btn-remove-photo')) el('btn-remove-photo').addEventListener('click', function () {
            removePhoto(currentId());
        });
        if (el('btn-share-passport')) el('btn-share-passport').addEventListener('click', sharePassport);
    });
})();
