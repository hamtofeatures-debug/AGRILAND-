/**
 * SPORA AI: light home screen (logo, greeting, "Ask Spora AI anything" pill, floating composer,
 * hold-to-talk mic, bottom tabs) that turns into the chat once a message is sent.
 */
(function () {
  "use strict";

  var currentChatId = null;
  var temporaryMode = false;
  var authUser = null;

  function el(id) { return document.getElementById(id); }

  function getContext() {
    var ctx = {};
    if (window.AGRILAND_CURRENT_PLOT_ID) ctx.plot_id = window.AGRILAND_CURRENT_PLOT_ID;
    var cropSel = el("crop-select");
    if (cropSel) ctx.crop = cropSel.value;
    return ctx;
  }

  function mediaGrid(atts) {
    var grid = document.createElement("div");
    grid.className = "spora-media-grid";
    atts.forEach(function (a) {
      var node;
      if (a.kind === "video") {
        node = document.createElement("video");
        node.controls = true;
        node.preload = "metadata";
        node.setAttribute("playsinline", "");
      } else {
        node = document.createElement("img");
        node.alt = "Attached photo";
      }
      node.src = a.url;
      grid.appendChild(node);
    });
    return grid;
  }

  function addBubble(text, who, meta, atts) {
    var box = el("spora-messages");
    if (!box) return;
    var div = document.createElement("div");
    div.className = "spora-bubble " + who;
    if (atts && atts.length) {
      div.className += " has-media";
      div.appendChild(mediaGrid(atts));
      if (text) {
        var t = document.createElement("div");
        t.className = "spora-text";
        t.textContent = text;
        div.appendChild(t);
      }
    } else {
      div.textContent = text;
    }
    box.appendChild(div);
    updateHero();
    if (meta && who === "bot") {
      var m = document.createElement("div");
      m.className = "spora-source";
      m.textContent = "Source: " + meta;
      box.appendChild(m);
    }
    var sc = el("spora-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }

  // The waiting indicator: a few tiny dots in a line that organise themselves into SPORA's globe, join up,
  // then loosen back into a line, until the answer is shown (animation in spora-overlay.css).
  function makeGlobe() {
    var NS = "http://www.w3.org/2000/svg";
    function svg(tag, attrs) {
      var n = document.createElementNS(NS, tag);
      Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      return n;
    }
    var nodes = {}, order = [];
    for (var i = 0; i < 8; i++) {                                   // eight dots on the edge of the globe
      var a = i * Math.PI / 4;
      nodes["r" + i] = { x: 100 + 64 * Math.sin(a), y: 86 - 64 * Math.cos(a), r: i % 2 ? 7 : 8, tone: i % 2 ? "light" : "mid" };
    }
    nodes.hub = { x: 100, y: 86, r: 12, tone: "dark" };
    nodes.i1 = { x: 74, y: 62, r: 8, tone: "mid" };
    nodes.i2 = { x: 128, y: 64, r: 7.5, tone: "light" };
    nodes.i3 = { x: 122, y: 112, r: 8.5, tone: "mid" };
    nodes.i4 = { x: 72, y: 110, r: 7.5, tone: "light" };
    order = Object.keys(nodes);
    var links = [];
    for (var j = 0; j < 8; j++) links.push(["r" + j, "r" + ((j + 1) % 8)]);
    ["i1", "i2", "i3", "i4"].forEach(function (k) { links.push(["hub", k]); });
    links.push(["i1", "r7"], ["i1", "r0"], ["i1", "r6"], ["i2", "r0"], ["i2", "r1"], ["i2", "r2"],
      ["i3", "r2"], ["i3", "r3"], ["i3", "r4"], ["i4", "r4"], ["i4", "r5"], ["i4", "r6"], ["i1", "i2"], ["i3", "i4"]);

    var root = svg("svg", { "class": "spora-globe", viewBox: "26 12 148 148", "aria-hidden": "true" });
    root.appendChild(svg("circle", { "class": "g-ring", cx: 100, cy: 86, r: 64 }));
    links.forEach(function (l) {
      var p = nodes[l[0]], q = nodes[l[1]];
      root.appendChild(svg("line", { "class": "g-link", x1: p.x.toFixed(1), y1: p.y.toFixed(1), x2: q.x.toFixed(1), y2: q.y.toFixed(1) }));
    });
    order.forEach(function (k, idx) {
      var n = nodes[k];
      var lineX = 34 + idx * (132 / (order.length - 1));            // where this dot waits: on a straight line
      // drawn small while waiting in the line, they grow to full size when they take their place on the globe
      var c = svg("circle", { "class": "g-dot " + n.tone, cx: lineX.toFixed(1), cy: 86, r: (n.r * 0.58).toFixed(1) });
      c.style.setProperty("--dx", (n.x - lineX).toFixed(1) + "px");     // how far it travels to take its place on the globe
      c.style.setProperty("--dy", (n.y - 86).toFixed(1) + "px");
      c.style.animationDelay = ((idx % 5) * 0.06).toFixed(2) + "s";    // a gentle ripple, not a march
      root.appendChild(c);
    });
    return root;
  }

  // Buttons under an answer that open the matching AGRILAND screen (parcel stays selected)
  var SPORA_VIEWS = ["home", "parcel", "map", "sampling", "soil", "details", "assess", "enterprise", "investment", "passport", "reports"];
  function addActions(list) {
    if (!list || !list.length) return;
    var box = el("spora-messages");
    var wrap = document.createElement("div");
    wrap.className = "spora-actions";
    list.forEach(function (a) {
      if (SPORA_VIEWS.indexOf(a.view) < 0) return;
      var b = document.createElement("button");
      b.type = "button";
      b.className = "spora-action";
      b.appendChild(document.createTextNode(a.label));
      var arrow = document.createElement("i");
      arrow.className = "fa-solid fa-arrow-right";
      b.appendChild(arrow);
      b.addEventListener("click", function () { goTo(a.view); });
      wrap.appendChild(b);
    });
    if (!wrap.children.length) return;
    box.appendChild(wrap);
    var sc = el("spora-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }

  function addSuggestions(list) {
    if (!list || !list.length) return;
    var box = el("spora-messages");
    var wrap = document.createElement("div");
    wrap.className = "spora-suggestions";
    list.forEach(function (label) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "spora-chip";
      chip.textContent = label;
      chip.addEventListener("click", function () {
        el("spora-input").value = label;
        sendMessage();
      });
      wrap.appendChild(chip);
    });
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    var sc = el("spora-scroll");
    if (sc) sc.scrollTop = sc.scrollHeight;
  }

  function clearMessages() {
    var box = el("spora-messages");
    if (box) box.innerHTML = "";
    updateHero();
  }

  // The welcome block is shown while the conversation is empty.
  function updateHero() {
    var hero = el("spora-hero"), box = el("spora-messages");
    if (hero && box) hero.classList.toggle("hidden", box.children.length > 0);
  }

  function setGreeting() {
    var h = new Date().getHours();
    var part = h < 12 ? "Good morning" : (h < 17 ? "Good afternoon" : "Good evening");
    var hello = el("spora-hello");
    if (!hello) return;
    hello.textContent = part + ",";
    var b = document.createElement("b");
    b.textContent = (authUser && authUser.name) || "farmer";
    hello.appendChild(b);
    var tag = el("spora-tag");
    if (tag) {
      tag.textContent = temporaryMode
        ? "Temporary chat: it is removed when you log out."
        : "Your Agricultural Intelligence Assistant for a Smarter Farming Tomorrow";
    }
  }

  async function checkAuth() {
    try {
      var res = await fetch("/api/auth/me");
      var data = await res.json();
      authUser = data.authenticated ? data.user : null;
      return !!authUser;
    } catch (e) {
      authUser = null;
      return false;
    }
  }

  function showLoginGate() {
    // Sign-in is Google-only and happens on the main screen: send the person back there.
    clearMessages();
    addBubble("Your session ended. Please sign in with Google again to keep chatting.", "bot");
    if (window.AgrilandShowAuth) window.AgrilandShowAuth("Your session ended. Please sign in with Google again.");
  }

  async function loadChatList() {
    var list = el("spora-chat-list");
    if (!list || !authUser) return;
    try {
      var res = await fetch("/api/spora/chats");
      if (res.status === 401) return;
      var data = await res.json();
      list.textContent = "";
      var chats = data.chats || [];
      el("spora-clear-all").style.display = chats.length ? "" : "none";
      if (!chats.length) {
        var empty = document.createElement("div");
        empty.className = "spora-chat-empty";
        empty.textContent = "No chats yet. A chat is saved only after you send a message.";
        list.appendChild(empty);
        return;
      }
      chats.forEach(function (c) {
        var row = document.createElement("div");
        row.className = "spora-chat-row" + (c.id === currentChatId ? " active" : "");
        var b = document.createElement("button");
        b.type = "button";
        b.className = "spora-chat-item";
        b.textContent = (c.is_temporary ? "⏱ " : "") + (c.title || "Chat");
        b.onclick = function () {
          openChat(c.id);
          closeSidebar();
        };
        var del = document.createElement("button");
        del.type = "button";
        del.className = "spora-chat-del";
        del.setAttribute("aria-label", "Delete this chat");
        del.title = "Delete this chat";
        var ic = document.createElement("i");
        ic.className = "fa-regular fa-trash-can";
        del.appendChild(ic);
        del.onclick = function (e) {
          e.stopPropagation();
          deleteChat(c);
        };
        row.appendChild(b);
        row.appendChild(del);
        list.appendChild(row);
      });
    } catch (e) {}
  }

  async function deleteChat(c) {
    if (!window.confirm("Delete this chat" + (c.title ? ' ("' + c.title + '")' : "") + " and any photos or videos in it? This cannot be undone.")) return;
    try {
      var res = await fetch("/api/spora/chats/" + c.id, { method: "DELETE" });
      if (!res.ok) { flash("Could not delete the chat. Try again."); return; }
    } catch (e) { flash("Network problem. The chat was not deleted."); return; }
    if (c.id === currentChatId) await startNewChat(false);
    loadChatList();
  }

  async function deleteAllChats() {
    if (!window.confirm("Delete ALL your SPORA chats, with their photos and videos? This cannot be undone.")) return;
    try {
      var res = await fetch("/api/spora/chats", { method: "DELETE" });
      if (!res.ok) { flash("Could not delete the chats. Try again."); return; }
    } catch (e) { flash("Network problem. Nothing was deleted."); return; }
    await startNewChat(false);
    loadChatList();
  }

  async function openChat(id) {
    currentChatId = id;
    temporaryMode = false;
    clearMessages();
    try {
      var res = await fetch("/api/spora/chats/" + id);
      var data = await res.json();
      if (!data.success) return;
      temporaryMode = !!data.chat.is_temporary;
      (data.chat.messages || []).forEach(function (m) {
        addBubble(m.content, m.role === "user" ? "user" : "bot", null, m.attachments);
      });
      updateToolbar();
      loadChatList();
    } catch (e) {
      addBubble("Could not open this chat.", "bot");
    }
  }

  // Starting a chat only clears the screen: the chat is saved by the server when the first message is sent.
  async function startNewChat(temporary) {
    if (!authUser) {
      showLoginGate();
      return;
    }
    temporaryMode = !!temporary;
    currentChatId = null;
    clearMessages();
    clearPending(true);
    setGreeting();
    updateToolbar();
    loadChatList();
    closeSidebar();
  }

  function updateToolbar() {
    var label = el("spora-mode-label");
    if (!label) return;
    if (!authUser) label.textContent = "Sign in required";
    else if (temporaryMode) label.textContent = "Temporary chat";
    else label.textContent = "";
  }

  async function sendMessage() {
    var input = el("spora-input");
    var text = (input.value || "").trim();
    if (pending.some(function (p) { return p.busy; })) { flash("Wait for the upload to finish."); return; }
    var sent = pending.filter(function (p) { return p.id; });
    if (!text && !sent.length) return;
    if (!authUser) {
      var ok = await checkAuth();
      if (!ok) {
        showLoginGate();
        return;
      }
    }
    input.value = "";
    pending = [];
    renderTray(true);
    syncSendIcon();
    addBubble(text, "user", null, sent.map(function (p) { return { id: p.id, kind: p.kind, url: p.url }; }));
    var sendBtn = el("spora-send");
    sendBtn.disabled = true;
    var thinking = document.createElement("div");
    thinking.className = "spora-bubble bot thinking";
    thinking.setAttribute("role", "status");
    thinking.setAttribute("aria-label", "Spora is thinking");
    thinking.appendChild(makeGlobe());
    el("spora-messages").appendChild(thinking);
    var sc0 = el("spora-scroll");
    if (sc0) sc0.scrollTop = sc0.scrollHeight;
    try {
      var body = {
        message: text,
        context: getContext(),
        plot_id: window.AGRILAND_CURRENT_PLOT_ID || null,
        chat_id: currentChatId,
        temporary: temporaryMode,
        attachment_ids: sent.map(function (p) { return p.id; })
      };
      var res = await fetch("/api/spora", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      var data = await res.json();
      if (thinking.parentNode) thinking.parentNode.removeChild(thinking);
      if (res.status === 401 || data.error === "login_required") {
        authUser = null;
        showLoginGate();
        return;
      }
      if (!res.ok || data.success === false) {
        addBubble(data.message || "SPORA could not answer. Try again.", "bot");
        pending = sent;                       // keep the files so the farmer can try again
        renderTray();
        return;
      }
      if (data.chat_id) currentChatId = data.chat_id;
      if (typeof data.is_temporary === "boolean") temporaryMode = data.is_temporary;
      addBubble(data.reply || "No answer.", "bot", data.source);
      if (data.web_sources && data.web_sources.length) {
        var box = el("spora-messages");
        var w = document.createElement("div");
        w.className = "spora-source";
        w.textContent = "Links: " + data.web_sources.map(function (s) { return s.title; }).slice(0, 3).join(" · ");
        box.appendChild(w);
      }
      addActions(data.actions);
      addSuggestions(data.suggestions);
      loadChatList();
      updateToolbar();
    } catch (err) {
      if (thinking.parentNode) thinking.parentNode.removeChild(thinking);
      addBubble("Network problem. Check connection and try again.", "bot");
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  }

  function syncSendIcon() {
    var ic = el("spora-send-ic"), input = el("spora-input");
    if (!ic || !input) return;
    ic.className = "fa-solid " + (input.value.trim() || hasReady() ? "fa-arrow-up" : "fa-wave-square");
  }

  // ---- attachments: photos and videos (the + button)
  var pending = [];                       // { kind, id, url, busy, preview }
  var MAX_FILES = 4, MAX_VIDEO_MB = 25, MAX_SIDE = 1600;

  function hasReady() { return pending.some(function (p) { return p.id; }); }

  function flash(msg) {
    var label = el("spora-mode-label");
    if (!label) return;
    label.textContent = msg;
    label.style.color = "#c0392b";
    setTimeout(function () { label.style.color = ""; updateToolbar(); }, 5000);
  }

  function renderTray(keepPreviews) {
    var tray = el("spora-tray");
    if (!tray) return;
    tray.textContent = "";
    pending.forEach(function (p) {
      var t = document.createElement("div");
      t.className = "spora-thumb" + (p.busy ? " busy" : "");
      if (p.kind === "image" && p.preview) {
        var img = document.createElement("img");
        img.alt = "Photo to send";
        img.src = p.preview;
        t.appendChild(img);
      } else {
        var i = document.createElement("i");
        i.className = "fa-solid fa-video";
        t.appendChild(i);
      }
      var x = document.createElement("button");
      x.type = "button";
      x.className = "x";
      x.setAttribute("aria-label", "Remove");
      var xi = document.createElement("i");
      xi.className = "fa-solid fa-xmark";
      x.appendChild(xi);
      x.addEventListener("click", function () { removePending(p); });
      t.appendChild(x);
      tray.appendChild(t);
    });
    tray.style.display = pending.length ? "" : "none";
    syncSendIcon();
  }

  async function removePending(p) {
    pending = pending.filter(function (q) { return q !== p; });
    if (p.preview) URL.revokeObjectURL(p.preview);
    renderTray();
    if (p.id) { try { await fetch("/api/spora/attachments/" + p.id, { method: "DELETE" }); } catch (e) {} }
  }

  function clearPending(deleteOnServer) {
    var old = pending;
    pending = [];
    old.forEach(function (p) {
      if (p.preview) URL.revokeObjectURL(p.preview);
      if (deleteOnServer && p.id) { fetch("/api/spora/attachments/" + p.id, { method: "DELETE" }).catch(function () {}); }
    });
    renderTray();
  }

  // Photos are shrunk and re-saved as JPEG before upload: it saves mobile data and drops hidden GPS data.
  async function prepareImage(file) {
    try {
      var bmp;
      try { bmp = await createImageBitmap(file, { imageOrientation: "from-image" }); }
      catch (e) { bmp = await createImageBitmap(file); }
      var scale = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
      var c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(bmp.width * scale));
      c.height = Math.max(1, Math.round(bmp.height * scale));
      c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
      if (bmp.close) bmp.close();
      var blob = await new Promise(function (resolve) { c.toBlob(resolve, "image/jpeg", 0.82); });
      if (blob) return blob;
    } catch (e) {}
    return file;
  }

  async function ensureAuthForAttach() {
    if (authUser) return true;
    var ok = await checkAuth();
    if (!ok) showLoginGate();
    return ok;
  }

  async function addFiles(fileList) {
    if (!(await ensureAuthForAttach())) return;
    var files = Array.prototype.slice.call(fileList || []);
    for (var n = 0; n < files.length; n++) {
      if (pending.length >= MAX_FILES) { flash("You can attach up to " + MAX_FILES + " files."); break; }
      var file = files[n];
      var isVideo = (file.type || "").indexOf("video/") === 0;
      var isImage = (file.type || "").indexOf("image/") === 0;
      if (!isVideo && !isImage) { flash("Only photos and videos can be attached."); continue; }
      if (isVideo && file.size > MAX_VIDEO_MB * 1024 * 1024) {
        flash("That video is too big (limit " + MAX_VIDEO_MB + " MB). Record a shorter clip.");
        continue;
      }
      var item = { kind: isVideo ? "video" : "image", id: null, url: null, busy: true, preview: null };
      pending.push(item);
      renderTray();
      var blob = isVideo ? file : await prepareImage(file);
      if (!isVideo) { item.preview = URL.createObjectURL(blob); renderTray(); }
      var fd = new FormData();
      fd.append("file", blob, isVideo ? (file.name || "video.mp4") : "photo.jpg");
      try {
        var res = await fetch("/api/spora/attachments", { method: "POST", body: fd });
        var data = await res.json();
        if (res.ok && data.success) {
          item.id = data.attachment.id;
          item.url = data.attachment.url;
          item.busy = false;
        } else {
          pending = pending.filter(function (q) { return q !== item; });
          if (item.preview) URL.revokeObjectURL(item.preview);
          flash(data.message || "Could not attach that file.");
        }
      } catch (e) {
        pending = pending.filter(function (q) { return q !== item; });
        flash("Network problem. The file was not attached.");
      }
      renderTray();
    }
  }

  function toggleAttachMenu(force) {
    var m = el("spora-attach-menu");
    if (!m) return;
    var show = typeof force === "boolean" ? force : m.style.display === "none";
    m.style.display = show ? "" : "none";
  }

  // ---- hold-to-talk (browser speech recognition; hidden when the browser has none)
  var recognition = null, listening = false;
  function speechSupported() { return !!(window.SpeechRecognition || window.webkitSpeechRecognition); }

  function startListening() {
    if (!speechSupported() || listening) return;
    var Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    recognition = new Rec();
    recognition.lang = (navigator.language && navigator.language.indexOf("en") === 0) ? navigator.language : "en-UG";
    recognition.interimResults = true;
    recognition.continuous = false;
    var input = el("spora-input");
    var base = input.value ? input.value.trim() + " " : "";
    recognition.onresult = function (ev) {
      var t = "";
      for (var i = 0; i < ev.results.length; i++) t += ev.results[i][0].transcript;
      input.value = base + t;
      syncSendIcon();
    };
    recognition.onend = function () { listening = false; el("spora-mic").classList.remove("listening"); };
    recognition.onerror = function () { listening = false; el("spora-mic").classList.remove("listening"); };
    try {
      recognition.start();
      listening = true;
      el("spora-mic").classList.add("listening");
    } catch (e) { listening = false; }
  }
  function stopListening() {
    if (recognition && listening) { try { recognition.stop(); } catch (e) {} }
  }

  function goTo(view) {
    closePanel();
    if (window.AgrilandShowView) window.AgrilandShowView(view);
  }

  function openSidebar() {
    var panel = el("spora-panel");
    if (panel) panel.classList.add("sidebar-open");
  }
  function closeSidebar() {
    var panel = el("spora-panel");
    if (panel) panel.classList.remove("sidebar-open");
  }
  function toggleSidebar() {
    var panel = el("spora-panel");
    if (!panel) return;
    panel.classList.toggle("sidebar-open");
  }

  async function loadAiNote() {
    var n = el("spora-privacy");
    if (!n) return;
    try {
      var r = await fetch("/api/spora/status");
      var d = await r.json();
      var note = d && d.ai && d.ai.note;
      n.textContent = note || "";
      n.style.display = note ? "" : "none";
    } catch (e) { n.style.display = "none"; }
  }

  async function openPanel() {
    var panel = el("spora-panel");
    panel.classList.add("open");
    closeSidebar();
    loadAiNote();
    var ok = await checkAuth();
    setGreeting();
    updateToolbar();
    if (!ok) {
      showLoginGate();
      return;
    }
    if (el("spora-messages").children.length === 0) {
      await startNewChat(false);
    } else {
      loadChatList();
    }
    setTimeout(function () { el("spora-input").focus(); }, 150);
  }

  function closePanel() {
    el("spora-panel").classList.remove("open");
    toggleAttachMenu(false);
    closeSidebar();
  }

  // Ask SPORA from any screen: opens the panel and sends the question about the open parcel.
  async function askSpora(text) {
    await openPanel();
    if (!authUser) return;
    el("spora-input").value = text;
    syncSendIcon();
    sendMessage();
  }
  window.AgrilandSpora = { ask: askSpora, open: function () { return openPanel(); } };

  document.addEventListener("DOMContentLoaded", function () {
    document.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-spora-ask]") : null;
      if (b) { e.preventDefault(); askSpora(b.getAttribute("data-spora-ask")); }
    });
    var fab = el("spora-fab");
    if (!fab) return;

    fab.addEventListener("click", function () {
      var panel = el("spora-panel");
      if (panel.classList.contains("open")) closePanel();
      else openPanel();
    });
    el("spora-send").addEventListener("click", function () {
      if (el("spora-input").value.trim() || hasReady()) sendMessage();
      else if (speechSupported()) { listening ? stopListening() : startListening(); }
      else el("spora-input").focus();
    });
    el("spora-input").addEventListener("keydown", function (e) {
      if (e.key === "Enter") sendMessage();
    });
    el("spora-input").addEventListener("input", syncSendIcon);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && el("spora-panel").classList.contains("open")) closePanel();
    });
    if (el("spora-clear-all")) el("spora-clear-all").addEventListener("click", deleteAllChats);
    if (el("spora-pill")) el("spora-pill").addEventListener("click", function () { el("spora-input").focus(); });
    if (el("spora-plus")) el("spora-plus").addEventListener("click", function (e) { e.stopPropagation(); toggleAttachMenu(); });
    [["spora-pick-camera", "spora-file-camera"], ["spora-pick-photo", "spora-file-photo"], ["spora-pick-video", "spora-file-video"]].forEach(function (pair) {
      el(pair[0]).addEventListener("click", function () { toggleAttachMenu(false); el(pair[1]).click(); });
      el(pair[1]).addEventListener("change", function (e) {
        var files = e.target.files;
        addFiles(files).then(function () { e.target.value = ""; });
      });
    });
    document.addEventListener("click", function (e) {
      var m = el("spora-attach-menu");
      if (m && m.style.display !== "none" && !m.contains(e.target)) toggleAttachMenu(false);
    });
    if (el("spora-temp-top")) el("spora-temp-top").addEventListener("click", function () { startNewChat(true); });
    var mic = el("spora-mic");
    if (mic) {
      if (!speechSupported()) mic.style.display = "none";
      mic.addEventListener("pointerdown", function (e) { e.preventDefault(); startListening(); });
      ["pointerup", "pointerleave", "pointercancel"].forEach(function (ev) { mic.addEventListener(ev, stopListening); });
    }
    document.querySelectorAll("[data-spora-go]").forEach(function (b) {
      b.addEventListener("click", function () { goTo(b.getAttribute("data-spora-go")); });
    });
    if (el("spora-tab-home")) el("spora-tab-home").addEventListener("click", function () { closeSidebar(); el("spora-input").focus(); });
    setGreeting();
    if (el("spora-menu")) el("spora-menu").addEventListener("click", toggleSidebar);
    if (el("spora-scrim")) el("spora-scrim").addEventListener("click", closeSidebar);
    if (el("spora-sidebar-close")) el("spora-sidebar-close").addEventListener("click", closeSidebar);
    if (el("spora-new")) el("spora-new").addEventListener("click", function () { startNewChat(false); });
    if (el("spora-temp")) el("spora-temp").addEventListener("click", function () { startNewChat(true); });
  });
})();
