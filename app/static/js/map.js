/**
 * AGRILAND map – Master Package GeoMapper style
 * Tap corners, GPS corner, yellow polygon, Street/Satellite
 */
(function () {
    "use strict";

    var CFG = window.AGRILAND_CONFIG || { lat: 2.7746, lng: 32.299, zoom: 15 };
    var map, street, sat, onSat = true;
    var points = [];
    var markers = [];
    var polygon = null;
    var currentPlotId = null;
    var youDot = null;
    var youAccuracy = null;
    var watchId = null;
    var followYou = true;


    function el(id) { return document.getElementById(id); }

    function showStatus(msg, type) {
        var box = el("save-status");
        if (!box) return;
        box.textContent = msg;
        box.className = "status-message " + (type || "");
    }

    function num(id) {
        var n = el(id);
        if (!n || n.value === "" || n.value == null) return null;
        var v = parseFloat(n.value);
        return isNaN(v) ? null : v;
    }

    function esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, function (m) {
            return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[m];
        });
    }

    function pinIcon(first) {
        return L.divIcon({
            className: "",
            html: '<div class="gm-pin' + (first ? " first" : "") + '"></div>',
            iconSize: [22, 22],
            iconAnchor: [11, 11]
        });
    }

    function metrics(pts) {
        if (pts.length < 3) return { ha: 0, acres: 0, perim: 0 };
        var refLat = pts[0][0], refLng = pts[0][1];
        var xy = pts.map(function (p) {
            return [
                (p[1] - refLng) * 111320 * Math.cos(refLat * Math.PI / 180),
                (p[0] - refLat) * 110540
            ];
        });
        xy.push(xy[0]);
        var a = 0, per = 0;
        for (var i = 0; i < xy.length - 1; i++) {
            a += xy[i][0] * xy[i + 1][1] - xy[i + 1][0] * xy[i][1];
            per += Math.hypot(xy[i + 1][0] - xy[i][0], xy[i + 1][1] - xy[i][1]);
        }
        var m2 = Math.abs(a) / 2;
        return { ha: m2 / 10000, acres: m2 / 4046.8564224, perim: per };
    }

    function refreshUI() {
        var m = metrics(points);
        if (el("area-display")) el("area-display").textContent = m.ha.toFixed(2);
        if (el("statAcres")) el("statAcres").textContent = m.acres.toFixed(2);
        if (el("perimeter-display")) el("perimeter-display").textContent = Math.round(m.perim);
        if (el("statPts")) el("statPts").textContent = String(points.length);
        var pill = el("area-pill");
        if (pill) {
            if (points.length >= 3) pill.classList.add("on");
            else pill.classList.remove("on");
        }
        var saveBtn = el("btn-save-plot");
        if (saveBtn) saveBtn.disabled = points.length < 3;
        if (polygon) polygon.setLatLngs(points);
    }

    function rebuildMarkers() {
        markers.forEach(function (mk) { map.removeLayer(mk); });
        markers = [];
        points.forEach(function (p, idx) {
            var mk = L.marker(p, { draggable: true, icon: pinIcon(idx === 0) }).addTo(map);
            (function (i) {
                mk.on("drag", function () {
                    var ll = mk.getLatLng();
                    points[i] = [ll.lat, ll.lng];
                    if (polygon) polygon.setLatLngs(points);
                    refreshUI();
                });
                mk.on("dragend", function () {
                    var ll = mk.getLatLng();
                    points[i] = [ll.lat, ll.lng];
                    refreshUI();
                });
            })(idx);
            markers.push(mk);
        });
        refreshUI();
    }

    function addPoint(lat, lng) {
        points.push([lat, lng]);
        rebuildMarkers();
    }

    function undoPoint() {
        if (!points.length) return;
        points.pop();
        rebuildMarkers();
    }

    function clearPoints() {
        points = [];
        rebuildMarkers();
        if (el("gpsMsg")) el("gpsMsg").textContent = "";
    }

    function toGeoJSON() {
        if (points.length < 3) return null;
        var ring = points.map(function (p) { return [p[1], p[0]]; });
        ring.push(ring[0]);
        return { type: "Polygon", coordinates: [ring] };
    }


    function showYou(lat, lng, accuracy) {
        if (!map) return;
        if (!youDot) {
            youDot = L.circleMarker([lat, lng], {
                radius: 9,
                color: '#fff',
                weight: 3,
                fillColor: '#2f7df6',
                fillOpacity: 1,
                interactive: false
            }).addTo(map);
        } else {
            youDot.setLatLng([lat, lng]);
        }
        if (accuracy && accuracy > 0) {
            if (!youAccuracy) {
                youAccuracy = L.circle([lat, lng], {
                    radius: accuracy,
                    color: '#2f7df6',
                    weight: 1,
                    fillColor: '#2f7df6',
                    fillOpacity: 0.12,
                    interactive: false
                }).addTo(map);
            } else {
                youAccuracy.setLatLng([lat, lng]);
                youAccuracy.setRadius(accuracy);
            }
        }
    }

    function stopLiveGps() {
        if (watchId != null && navigator.geolocation) {
            navigator.geolocation.clearWatch(watchId);
            watchId = null;
        }
    }

    function startLiveGps() {
        if (!navigator.geolocation) {
            if (el('gpsMsg')) el('gpsMsg').textContent = 'GPS is not available on this device.';
            return;
        }
        stopLiveGps();
        if (el('gpsMsg')) el('gpsMsg').textContent = 'Live GPS on — walking updates your blue dot.';
        watchId = navigator.geolocation.watchPosition(
            function (pos) {
                var lat = pos.coords.latitude;
                var lng = pos.coords.longitude;
                var acc = pos.coords.accuracy || 0;
                showYou(lat, lng, acc);
                if (followYou && map) {
                    map.panTo([lat, lng], { animate: true });
                }
                if (el('gpsMsg')) {
                    el('gpsMsg').textContent = 'Live location · accuracy about ' + Math.round(acc) + ' m' +
                        (followYou ? ' · map following you' : ' · follow off');
                }
            },
            function (err) {
                if (el('gpsMsg')) {
                    el('gpsMsg').textContent = 'GPS error: ' + (err.message || 'unknown') +
                        '. On phones, use HTTPS or localhost.';
                }
            },
            { enableHighAccuracy: true, maximumAge: 1000, timeout: 20000 }
        );
    }

    function locateOnce(onFix) {
        if (!navigator.geolocation) {
            if (el('gpsMsg')) el('gpsMsg').textContent = 'GPS is not available on this device.';
            return;
        }
        if (el('gpsMsg')) el('gpsMsg').textContent = 'Getting your location…';
        navigator.geolocation.getCurrentPosition(function (pos) {
            showYou(pos.coords.latitude, pos.coords.longitude, pos.coords.accuracy);
            if (onFix) onFix(pos);
        }, function (err) {
            if (el('gpsMsg')) el('gpsMsg').textContent = 'Could not get location: ' + err.message +
                '. GPS needs HTTPS or localhost on most phones.';
        }, { enableHighAccuracy: true, timeout: 20000 });
    }

    function initMap() {
        if (map) return;
        map = L.map("map", {
            center: [CFG.lat, CFG.lng],
            zoom: CFG.zoom || 15,
            zoomControl: false,
            tap: true
        });
        window.AGRILAND_MAP = map;

        street = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 19, crossOrigin: true, attribution: "&copy; OpenStreetMap"
        });
        sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
            maxZoom: 19, crossOrigin: true, attribution: "Tiles &copy; Esri"
        });
        sat.addTo(map);
        onSat = true;

        polygon = L.polygon([], {
            color: "#ffd60a",
            fillColor: "#ffd60a",
            fillOpacity: 0.12,
            weight: 3
        }).addTo(map);

        map.on("click", function (e) {
            addPoint(e.latlng.lat, e.latlng.lng);
        });

        if (el("btnLayer")) {
            el("btnLayer").addEventListener("click", function () {
                if (onSat) {
                    map.removeLayer(sat); street.addTo(map);
                    if (el("layerLabel")) el("layerLabel").textContent = "Satellite";
                } else {
                    map.removeLayer(street); sat.addTo(map);
                    if (el("layerLabel")) el("layerLabel").textContent = "Street";
                }
                onSat = !onSat;
            });
        }
        if (el("btnZoomIn")) el("btnZoomIn").addEventListener("click", function () { map.zoomIn(); });
        if (el("btnZoomOut")) el("btnZoomOut").addEventListener("click", function () { map.zoomOut(); });
        if (el("btnLocate")) {
            el("btnLocate").addEventListener("click", function () {
                followYou = true;
                locateOnce(function (pos) {
                    map.setView([pos.coords.latitude, pos.coords.longitude], Math.max(map.getZoom(), 18));
                    if (el("gpsMsg")) el("gpsMsg").textContent =
                        "Centred on you (accuracy about " + Math.round(pos.coords.accuracy) + " m). Live tracking on.";
                    startLiveGps();
                });
            });
        }
        if (el("btnFollow")) {
            el("btnFollow").addEventListener("click", function () {
                followYou = !followYou;
                el("btnFollow").className = followYou ? "btn btn-success flex-grow-1" : "btn btn-outline-secondary flex-grow-1";
                el("btnFollow").innerHTML = followYou
                    ? '<i class="fa-solid fa-satellite-dish me-1"></i> Live GPS on'
                    : '<i class="fa-solid fa-satellite-dish me-1"></i> Live GPS paused';
                if (followYou) startLiveGps();
                else if (el("gpsMsg")) el("gpsMsg").textContent = "Live follow paused — blue dot still updates.";
            });
        }
        if (el("btnGps")) {
            el("btnGps").addEventListener("click", function () {
                locateOnce(function (pos) {
                    addPoint(pos.coords.latitude, pos.coords.longitude);
                    map.setView([pos.coords.latitude, pos.coords.longitude], Math.max(map.getZoom(), 18));
                    if (el("gpsMsg")) el("gpsMsg").textContent =
                        "Corner added (accuracy about " + Math.round(pos.coords.accuracy) + " m).";
                    startLiveGps();
                });
            });
        }
        // Toggle follow when user pans the map manually
        map.on("dragstart", function () { followYou = false; });
        if (el("btnUndo")) el("btnUndo").addEventListener("click", undoPoint);
        if (el("btnClear")) el("btnClear").addEventListener("click", clearPoints);
    }

    function finishOk(id) {
        currentPlotId = id;
        window.AGRILAND_CURRENT_PLOT_ID = id;
        var planBtn = el("btn-plan-sampling");
        if (planBtn) planBtn.disabled = false;
        document.dispatchEvent(new CustomEvent("agriland:plot-changed", { detail: { id: id } }));
    }

    function changed() { document.dispatchEvent(new CustomEvent("agriland:data-changed")); }

    async function savePlot() {
        if (points.length < 3) return alert("Add at least 3 corners");
        var geom = toGeoJSON();
        var m = metrics(points);
        var payload = {
            name: (el("plot-name") && el("plot-name").value) || "Unnamed parcel",
            owner_name: el("owner-name") && el("owner-name").value,
            country: el("country") && el("country").value,
            region: el("region") && el("region").value,
            subregion: el("subregion") && el("subregion").value,
            parish: el("parish") && el("parish").value,
            village: el("village") && el("village").value,
            geometry: geom,
            area_ha: m.ha,
            perimeter_m: m.perim,
            center_lat: points.reduce(function (s, p) { return s + p[0]; }, 0) / points.length,
            center_lng: points.reduce(function (s, p) { return s + p[1]; }, 0) / points.length
        };
        try {
            var res = await fetch("/api/plots", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            var data = await res.json();
            if (data.success) {
                finishOk(data.plot_id);
                var rain = parseFloat((el("climate-rain") || {}).value);
                var temp = parseFloat((el("climate-temp") || {}).value);
                var typed = !isNaN(rain) || !isNaN(temp);
                if (typed) {
                    await fetch("/api/plots/" + data.plot_id + "/climate", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            avg_annual_rainfall_mm: isNaN(rain) ? null : rain,
                            avg_temp_c: isNaN(temp) ? null : temp
                        })
                    });
                }
                var cl = data.climate || {};
                var msg = "Parcel saved. ";
                if (typed) msg += "Climate: your own values are used.";
                else if (data.climate_status === "filled")
                    msg += "Climate filled from the location: " + Number(cl.avg_annual_rainfall_mm).toLocaleString() + " mm/yr, " + cl.avg_temp_c + " °C (regional long-term average).";
                else msg += "Climate is not available right now" + (data.climate_message ? " (" + data.climate_message + ")" : "") +
                    ". Use Fill from location on the Assess tab later, or enter it by hand.";
                showStatus(msg, "success");
                loadClimate();
                changed();
                loadPlotsList();
            } else {
                showStatus(data.message || "Could not save", "error");
            }
        } catch (e) {
            var queued = false;
            if (window.AgrilandOffline) {
                try { queued = await AgrilandOffline.queueRequest("POST", "/api/plots", payload); } catch (err) {}
            }
            showStatus(queued
                ? "No connection. Parcel saved on this device and will upload automatically."
                : "Network error", queued ? "success" : "error");
        }
    }

    var pointMarkers = [];
    var samplingPoints = [];

    function drawSamplingPoints(list) {
        samplingPoints = list || [];
        pointMarkers.forEach(function (m) { map.removeLayer(m); });
        pointMarkers = samplingPoints.map(function (pt) {
            var done = pt.status === "Sampled";
            return L.circleMarker([pt.lat, pt.lng], {
                radius: 7, color: done ? "#1b7f3b" : "#f5a524", fillColor: done ? "#52b788" : "#ffd60a", fillOpacity: 0.9
            }).bindPopup(esc(pt.point_code) + (done ? " (sampled)" : "")).addTo(map);
        });
        var sel = el("soil-point");
        if (sel) {
            var keep = sel.value;
            sel.textContent = "";
            var none = document.createElement("option");
            none.value = ""; none.textContent = "No specific point";
            sel.appendChild(none);
            samplingPoints.forEach(function (pt) {
                var o = document.createElement("option");
                o.value = String(pt.id);
                o.textContent = pt.point_code + (pt.readings ? " (" + pt.readings + " reading" + (pt.readings > 1 ? "s" : "") + ")" : " (no reading yet)");
                sel.appendChild(o);
            });
            if (keep && samplingPoints.some(function (p) { return String(p.id) === keep; })) sel.value = keep;
        }
    }

    async function loadSamplingPoints() {
        if (!currentPlotId) return drawSamplingPoints([]);
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/sampling-points");
            var data = await res.json();
            drawSamplingPoints(data.success ? data.points : []);
        } catch (e) {}
    }

    async function planSamplingPoints() {
        if (!currentPlotId) return alert("Save a parcel first");
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/sampling-points/plan", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ count: 5 })
            });
            var data = await res.json();
            if (!data.success) return showStatus(data.message || "Could not plan points", "error");
            await loadSamplingPoints();
            changed();
            showStatus("Sampling points planned (" + (data.points || []).length + "). Visit each one with your SoilScan.", "success");
        } catch (e) {
            showStatus("Sampling plan failed", "error");
        }
    }

    async function loadPlotsList() {
        try {
            var res = await fetch("/api/plots");
            if (res.status === 401) return;
            var plots = await res.json();
            if (!Array.isArray(plots)) plots = plots.plots || [];
            var totalHa = plots.reduce(function (s, p) { return s + (p.area_ha || 0); }, 0);
            if (el("stat-parcels")) el("stat-parcels").textContent = plots.length;
            if (el("stat-area")) el("stat-area").textContent = totalHa.toFixed(2);
            if (el("stat-readings")) el("stat-readings").textContent = plots.length;
            var box = el("farms-list");
            if (!box) return;
            if (!plots.length) {
                box.innerHTML = '<div class="card card-custom p-4 text-center"><div class="text-muted mb-3">You have not mapped a farm yet.</div><a href="#" class="btn btn-custom-green" data-view="map"><i class="fa-solid fa-location-dot me-1"></i> Map your first parcel</a></div>';
                return;
            }
            box.innerHTML = plots.map(function (p) {
                return '<a class="farm-item" href="#" data-id="' + parseInt(p.id, 10) + '">' +
                    '<div class="farm-thumb"></div><div class="min-w-0">' +
                    '<div class="nm text-break">' + esc(p.name) + "</div>" +
                    '<div class="sz">' + (p.area_ha ? p.area_ha.toFixed(2) : "—") + " ha · " +
                    esc(p.region || p.country || "—") + "</div></div>" +
                    '<i class="fa-solid fa-chevron-right chev"></i></a>';
            }).join("");
            box.querySelectorAll(".farm-item").forEach(function (c) {
                c.addEventListener("click", function (e) {
                    e.preventDefault();
                    loadPlot(c.getAttribute("data-id"));
                    if (window.AgrilandShowView) window.AgrilandShowView("map");
                });
            });
        } catch (e) {}
    }

    async function loadPlot(id) {
        try {
            var res = await fetch("/api/plots/" + id);
            var data = await res.json();
            var plot = data.plot || data;
            currentPlotId = plot.id;
            window.AGRILAND_CURRENT_PLOT_ID = plot.id;
            if (el("plot-name")) el("plot-name").value = plot.name || "";
            if (el("owner-name")) el("owner-name").value = plot.owner_name || "";
            if (el("country")) el("country").value = plot.country || "";
            if (el("region")) el("region").value = plot.region || "";
            if (el("subregion")) el("subregion").value = plot.subregion || "";
            if (el("parish")) el("parish").value = plot.parish || "";
            if (el("village")) el("village").value = plot.village || "";
            document.dispatchEvent(new CustomEvent("agriland:plot-changed", { detail: { id: plot.id } }));
            var geom = plot.geometry;
            if (typeof geom === "string") {
                try { geom = JSON.parse(geom); } catch (e) { geom = null; }
            }
            if (geom && geom.coordinates && geom.coordinates[0]) {
                points = geom.coordinates[0].slice(0, -1).map(function (c) {
                    return [c[1], c[0]];
                });
                rebuildMarkers();
                if (points.length) map.fitBounds(L.latLngBounds(points), { padding: [30, 30] });
            }
            finishOk(plot.id);
            if (typeof loadSoilReadings === "function") loadSoilReadings();
            loadSamplingPoints();
            loadClimate();
        } catch (e) {}
    }

    function soilStatus(msg, type) {
        var n = el("soil-save-status");
        if (!n) return showStatus(msg, type);
        n.textContent = msg;
        n.className = "small mt-2 " + (type === "success" ? "text-success" : (type === "warning" ? "text-warning" : "text-danger"));
    }

    async function saveSoil() {
        if (!currentPlotId) return alert("Save a parcel on the Map tab first");
        var payload = {
            ph: num("soil-ph"),
            moisture: num("soil-moisture"),
            nitrogen: num("soil-n"),
            phosphorus: num("soil-p"),
            potassium: num("soil-k"),
            ec_ds_m: num("soil-ec"),
            temperature_c: num("soil-temp"),
            soil_depth_cm: num("soil-depth"),
            point_id: (el("soil-point") || {}).value || null,
            texture: el("soil-texture") && el("soil-texture").value,
            drainage: el("soil-drainage") && el("soil-drainage").value,
            measurement_mode: (el("soil-mode") || {}).value || "Manual",
            connection_source: (el("soil-connection") || {}).value || "Manual",
            device_id: window.AGRILAND_DEVICE_CODE || null,
            gps_lat: window.AGRILAND_SOIL_GPS && window.AGRILAND_SOIL_GPS.lat,
            gps_lng: window.AGRILAND_SOIL_GPS && window.AGRILAND_SOIL_GPS.lng,
            gps_accuracy_m: window.AGRILAND_SOIL_GPS && window.AGRILAND_SOIL_GPS.acc,
            source: "SoilScan Mini"
        };
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/soil", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            var data = await res.json();
            if (data.success) {
                soilStatus("Reading saved: " + (data.quality_status || "OK") + (data.notes ? ". " + data.notes : ""),
                    data.quality_status === "Validated" ? "success" : "warning");
                loadSoilReadings();
                loadSamplingPoints();
                changed();
            } else soilStatus(data.message || "Could not save soil", "error");
        } catch (e) {
            soilStatus("Could not save soil", "error");
        }
    }

    function attachSoilGps() {
        if (!navigator.geolocation) return alert("GPS not available");
        var line = el("soil-gps-line");
        if (line) line.textContent = "GPS: fixing…";
        navigator.geolocation.getCurrentPosition(function (pos) {
            window.AGRILAND_SOIL_GPS = {
                lat: pos.coords.latitude,
                lng: pos.coords.longitude,
                acc: pos.coords.accuracy
            };
            if (line) line.textContent = "GPS: " + pos.coords.latitude.toFixed(5) + ", " + pos.coords.longitude.toFixed(5);
        }, function () {
            if (line) line.textContent = "GPS: failed";
        }, { enableHighAccuracy: true, timeout: 12000 });
    }

    async function loadSoilReadings() {
        var box = el("soil-readings-list");
        if (!box || !currentPlotId) return;
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/soil");
            var data = await res.json();
            var rows = data.readings || [];
            if (!rows.length) {
                box.innerHTML = '<div class="text-muted small">No readings yet for this parcel.</div>';
                return;
            }
            box.textContent = "";
            rows.forEach(function (r) {
                var q = r.quality_status || "";
                var badge = q === "Validated" ? "bg-success" : (q === "Provisional" ? "bg-warning text-dark" : "bg-danger");
                var item = document.createElement("div");
                item.className = "farm-item flex-column align-items-stretch";
                var top = document.createElement("div");
                top.className = "d-flex align-items-center gap-2";
                var nm = document.createElement("div");
                nm.className = "nm flex-grow-1";
                nm.textContent = (r.point_code ? r.point_code + " · " : "") + (r.measurement_mode || "Reading");
                var b = document.createElement("span");
                b.className = "badge " + badge;
                b.textContent = q === "Validated" ? "Verified" : (q === "Provisional" ? "Not verified" : q);
                top.appendChild(nm); top.appendChild(b);
                var sz = document.createElement("div");
                sz.className = "sz";
                var f = function (x) { return x != null ? x : "—"; };
                sz.textContent = "pH " + f(r.ph) + " · moisture " + f(r.moisture) + " · NPK " +
                    [r.nitrogen, r.phosphorus, r.potassium].map(f).join("/") + " · " + (r.connection_source || "") +
                    (r.distance_to_point_m != null ? " · " + Math.round(r.distance_to_point_m) + " m from point" : "");
                item.appendChild(top); item.appendChild(sz);
                if (r.verification_notes) {
                    var note = document.createElement("div");
                    note.className = "small text-muted mt-1";
                    note.textContent = r.verification_notes;
                    item.appendChild(note);
                }
                box.appendChild(item);
            });
            window.AGRILAND_LAST_READING_ID = rows.length ? rows[0].id : 0;
        } catch (e) {}
    }

    // ---------------------------------------------------------------- climate of the selected parcel
    function climateStatus(msg, kind) {
        var n = el("climate-status");
        if (!n) return;
        n.textContent = msg || "";
        n.className = "small mt-2 " + (kind === "error" ? "text-danger" : (kind === "ok" ? "text-success" : "text-muted"));
    }

    function renderClimate(c) {
        var line = el("climate-line"), detail = el("climate-detail");
        if (!line || !detail) return;
        if (!c || (c.avg_annual_rainfall_mm == null && c.avg_temp_c == null)) {
            line.textContent = "Not available";
            detail.textContent = "Tap Fill from location to get the long-term climate of this area, or enter your own values.";
            return;
        }
        var parts = [];
        parts.push("Rainfall " + (c.avg_annual_rainfall_mm != null ? Number(c.avg_annual_rainfall_mm).toLocaleString() + " mm/yr" : "not available"));
        parts.push("Avg temperature " + (c.avg_temp_c != null ? c.avg_temp_c + " °C" : "not available"));
        line.textContent = parts.join(" · ");
        var d = [];
        d.push("Source: " + (c.source || "Not available") + (c.fetched_at ? " (" + c.fetched_at.slice(0, 10) + ")" : ""));
        if (c.avg_min_temp_c != null && c.avg_max_temp_c != null) d.push("Typical range " + c.avg_min_temp_c + " to " + c.avg_max_temp_c + " °C");
        if (c.rainy_season_months) d.push("Rainy months (50 mm or more): " + c.rainy_season_months);
        if (c.dry_season_months != null && c.rainy_season_months) d.push("Longest dry spell: " + c.dry_season_months + " month" + (c.dry_season_months === 1 ? "" : "s"));
        if (c.automatic) d.push("This is a regional average for a grid of about 55 km, not measured on your parcel. Enter your own rainfall if you know it.");
        detail.textContent = d.map(function (x) { return x.replace(/\.$/, ""); }).join(". ") + ".";
    }

    async function loadClimate() {
        var edit = el("climate-edit");
        if (edit) edit.style.display = "none";
        if (!currentPlotId) {
            renderClimate(null);
            if (el("climate-line")) el("climate-line").textContent = "Select a parcel to see its climate.";
            if (el("climate-detail")) el("climate-detail").textContent = "";
            return;
        }
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/climate");
            var data = await res.json();
            renderClimate(data.success ? data.climate : null);
        } catch (e) {}
    }

    async function autoClimate(overwrite) {
        if (!currentPlotId) return climateStatus("Select or save a parcel first.", "error");
        climateStatus("Looking up the climate for this location…");
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/climate/auto", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ overwrite: !!overwrite })
            });
            var data = await res.json();
            if (res.status === 409 && !overwrite) {
                if (confirm("You entered climate values for this parcel. Replace them with the long-term average for the location?")) return autoClimate(true);
                return climateStatus("Your own values were kept.", "ok");
            }
            if (data.climate) renderClimate(data.climate);
            if (data.success) { climateStatus("Climate filled from the parcel location.", "ok"); changed(); }
            else climateStatus((data.message || "Could not get the climate.") + " Nothing was guessed: enter it by hand if you know it.", "error");
        } catch (e) { climateStatus("Network error. Try again.", "error"); }
    }

    async function saveClimate() {
        if (!currentPlotId) return climateStatus("Select or save a parcel first.", "error");
        var rain = el("assess-rain").value, temp = el("assess-temp").value;
        if (rain === "" && temp === "") return climateStatus("Enter the annual rainfall and/or the average temperature.", "error");
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/climate", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ avg_annual_rainfall_mm: rain === "" ? null : parseFloat(rain),
                                       avg_temp_c: temp === "" ? null : parseFloat(temp) })
            });
            var data = await res.json();
            if (!data.success) return climateStatus(data.message || "Could not save.", "error");
            renderClimate(data.climate);
            el("climate-edit").style.display = "none";
            el("assess-rain").value = ""; el("assess-temp").value = "";
            climateStatus("Saved. Your values are used instead of the regional average.", "ok");
            changed();
        } catch (e) { climateStatus("Network error. Try again.", "error"); }
    }

    var armTimer = null;

    function armStatus(msg, kind) {
        var n = el("arm-status");
        if (!n) return;
        n.textContent = msg || "";
        n.className = "small mt-2 " + (kind === "error" ? "text-danger" : (kind === "ok" ? "text-success" : "text-muted"));
    }

    function stopArmPolling() {
        if (armTimer) { clearInterval(armTimer); armTimer = null; }
        if (el("btn-disarm-device")) el("btn-disarm-device").style.display = "none";
        if (el("btn-arm-device")) el("btn-arm-device").disabled = false;
    }

    function currentDevice() {
        var code = window.AGRILAND_DEVICE_CODE;
        return (window.AGRILAND_DEVICES || []).filter(function (d) { return d.device_code === code; })[0] || null;
    }

    async function armDevice() {
        if (!currentPlotId) return armStatus("Save a parcel on the Map tab first.", "error");
        var pointId = (el("soil-point") || {}).value;
        if (!pointId) return armStatus("Choose the sampling point you are standing on.", "error");
        var dev = currentDevice();
        if (!dev) return armStatus("Register your SoilScan on the Scan tab first.", "error");
        if (!dev.has_key) return armStatus("This device has no key yet. Create one on the Scan tab.", "error");
        if (!navigator.geolocation) return armStatus("GPS is not available on this phone, so the reading cannot be verified.", "error");
        armStatus("Getting your GPS position…");
        el("btn-arm-device").disabled = true;
        navigator.geolocation.getCurrentPosition(async function (pos) {
            try {
                var res = await fetch("/api/devices/" + dev.id + "/arm", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ point_id: parseInt(pointId, 10), gps_lat: pos.coords.latitude,
                                           gps_lng: pos.coords.longitude, gps_accuracy_m: pos.coords.accuracy })
                });
                var data = await res.json();
                if (!data.success) { el("btn-arm-device").disabled = false; return armStatus(data.message || "Could not connect.", "error"); }
                armStatus(data.message + " (GPS accuracy about " + Math.round(pos.coords.accuracy) + " m)", "ok");
                if (el("btn-disarm-device")) el("btn-disarm-device").style.display = "";
                var since = window.AGRILAND_LAST_READING_ID || 0;
                var deadline = Date.now() + (data.expires_minutes || 15) * 60000;
                if (armTimer) clearInterval(armTimer);
                armTimer = setInterval(async function () {
                    if (Date.now() > deadline) { stopArmPolling(); return armStatus("Timed out. Tap Connect SoilScan to try again.", "error"); }
                    try {
                        var r = await fetch("/api/plots/" + currentPlotId + "/soil");
                        var d = await r.json();
                        var fresh = (d.readings || []).filter(function (x) { return x.id > since && x.device_id; })[0];
                        if (fresh) {
                            stopArmPolling();
                            await loadSoilReadings(); await loadSamplingPoints();
                            armStatus("Reading received at " + (fresh.point_code || "the point") + ": " +
                                (fresh.quality_status === "Validated" ? "verified. " : fresh.quality_status + ". ") +
                                (fresh.verification_notes || ""), fresh.quality_status === "Validated" ? "ok" : "error");
                        }
                    } catch (e) {}
                }, 4000);
            } catch (e) { el("btn-arm-device").disabled = false; armStatus("Network error.", "error"); }
        }, function () {
            el("btn-arm-device").disabled = false;
            armStatus("Could not get your GPS position. Allow location access and try outdoors.", "error");
        }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    }

    async function disarmDevice() {
        var dev = currentDevice();
        stopArmPolling();
        armStatus("");
        if (dev) { try { await fetch("/api/devices/" + dev.id + "/disarm", { method: "POST" }); } catch (e) {} }
    }

    async function runAssessment() {
        if (!currentPlotId) return alert("Save a parcel first");
        var crop = (el("crop-select") && el("crop-select").value) || "Maize";
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/assess", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ crop: crop })
            });
            var data = await res.json();
            if (!data.success) return alert(data.message || "Assessment failed");
            var suit = data.suitability || {};
            var box = el("assessment-result");
            if (box) box.style.display = "block";
            if (el("suit-badge")) el("suit-badge").textContent = suit.suitability_class || "—";
            if (el("res-score")) el("res-score").textContent = suit.score != null ? suit.score : "—";
            if (el("res-limit")) el("res-limit").textContent = suit.most_limiting || "—";
            if (el("res-recs")) el("res-recs").textContent = suit.recommendations || "";
            if (el("res-plain")) el("res-plain").textContent = suit.limiting_plain || "";
            if (el("res-trust")) el("res-trust").textContent = [suit.soil_trust_note,
                suit.points_planned ? "Sampled " + suit.points_used + " of " + suit.points_planned + " planned points." : "",
                suit.coverage, suit.range_note, suit.climate_note].filter(Boolean).join(" ");
            changed();
        } catch (e) {
            alert("Assessment failed");
        }
    }

    // ---------------------------------------------------------------- investment (step 6 of the flow)
    function money(v) { return v == null ? "—" : Number(v).toLocaleString() + " UGX"; }

    function invStatus(msg, kind) {
        var n = el("inv-status");
        if (!n) return;
        n.textContent = msg || "";
        n.className = "small mt-2 " + (kind === "error" ? "text-danger" : "text-muted");
    }

    async function loadAssessedCrops() {
        var sel = el("inv-crop");
        if (!sel) return;
        sel.textContent = "";
        function opt(value, text) { var o = document.createElement("option"); o.value = value; o.textContent = text; sel.appendChild(o); }
        if (!currentPlotId) { opt("", "Select a parcel on the Map tab"); return; }
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/assessments");
            var data = await res.json();
            var list = data.success ? data.assessments : [];
            if (!list.length) { opt("", "Run the suitability step first"); return; }
            list.forEach(function (a) { opt(a.crop, a.crop + " (class " + a.suitability_class + ")"); });
        } catch (e) { opt("", "Could not load crops"); }
    }

    function renderInvestment(inv) {
        var box = el("investment-result");
        if (!box || !inv) return;
        box.style.display = "block";
        var reco = el("inv-reco");
        reco.textContent = inv.recommendation || "—";
        reco.className = "badge fs-6 " + (inv.level === "good" ? "bg-success" : (inv.level === "warn" ? "bg-warning text-dark" : "bg-danger"));
        el("inv-crop-label").textContent = inv.crop + (inv.suitability_class ? " · land class " + inv.suitability_class : "");
        el("inv-total").textContent = money(inv.total_investment);
        el("inv-revenue").textContent = money(inv.projected_revenue);
        el("inv-profit").textContent = money(inv.net_profit);
        el("inv-roi").textContent = inv.roi_percent != null ? inv.roi_percent + "%" : "—";
        el("inv-payback").textContent = inv.payback_years != null ? inv.payback_years + " years" : "not reached";
        el("inv-yield").textContent = inv.expected_yield_t != null ? inv.expected_yield_t + " t" : "—";
        el("inv-breakdown").textContent = inv.land_prep_cost != null
            ? "Cost: land preparation " + money(inv.land_prep_cost) + " · inputs " + money(inv.inputs_cost) +
              " · labour " + money(inv.labour_cost) + " · equipment " + money(inv.equipment_cost) : "";
        el("inv-rule").textContent = inv.rule || "";
        el("inv-disclaimer").textContent = inv.disclaimer || "";
    }

    async function loadLatestInvestment() {
        var box = el("investment-result");
        if (box) box.style.display = "none";
        if (!currentPlotId) return;
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/investment");
            var data = await res.json();
            var crop = (el("inv-crop") || {}).value;
            var rows = data.success ? data.investments : [];
            var mine = rows.filter(function (r) { return !crop || r.crop === crop; })[0] || rows[0];
            if (mine) renderInvestment(mine);
        } catch (e) {}
    }

    async function runInvestment() {
        if (!currentPlotId) return invStatus("Select or save a parcel first.", "error");
        var crop = (el("inv-crop") || {}).value;
        if (!crop) return invStatus("Run the suitability step first: it decides which crops can be costed.", "error");
        invStatus("Calculating…");
        try {
            var res = await fetch("/api/plots/" + currentPlotId + "/investment", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ crop: crop })
            });
            var data = await res.json();
            if (!data.success) return invStatus(data.message || "Could not calculate.", "error");
            invStatus("");
            renderInvestment(data.investment);
            changed();
        } catch (e) { invStatus("Network error. Try again.", "error"); }
    }

    window._agrilandLoadInvestment = async function () { await loadAssessedCrops(); await loadLatestInvestment(); };
    window._agrilandLoadClimate = loadClimate;
    window.AgrilandSelectPlot = function (id) { return loadPlot(id); };

    document.addEventListener("agriland:synced", function () { loadPlotsList(); });
    document.addEventListener("agriland:plot-changed", function () {
        if (window._agrilandLoadInvestment) window._agrilandLoadInvestment();
        var res = el("assessment-result"), inv = el("investment-result");
        if (res) res.style.display = "none";
        if (inv) inv.style.display = "none";
    });

    document.addEventListener("DOMContentLoaded", function () {
        if (!el("map")) return;
        initMap();
        if (el("btn-save-plot")) el("btn-save-plot").addEventListener("click", savePlot);
        var planBtn = el("btn-plan-sampling");
        if (planBtn) planBtn.addEventListener("click", planSamplingPoints);
        if (el("btn-save-soil")) el("btn-save-soil").addEventListener("click", saveSoil);
        if (el("btn-climate-auto")) el("btn-climate-auto").addEventListener("click", function () { autoClimate(false); });
        if (el("btn-climate-save")) el("btn-climate-save").addEventListener("click", saveClimate);
        if (el("btn-climate-edit")) el("btn-climate-edit").addEventListener("click", function () {
            var box = el("climate-edit");
            box.style.display = box.style.display === "none" ? "" : "none";
        });
        if (el("btn-arm-device")) el("btn-arm-device").addEventListener("click", armDevice);
        if (el("btn-disarm-device")) el("btn-disarm-device").addEventListener("click", disarmDevice);
        var gpsb = el("btn-soil-gps");
        if (gpsb) gpsb.addEventListener("click", attachSoilGps);
        if (el("btn-assess")) el("btn-assess").addEventListener("click", runAssessment);
        if (el("btn-invest")) el("btn-invest").addEventListener("click", runInvestment);
        if (el("inv-crop")) el("inv-crop").addEventListener("change", loadLatestInvestment);
        loadPlotsList();
        refreshUI();
    });
})();
