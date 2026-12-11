/**
 * SPORA AI – Grok-style full-screen glass chat + slide sidebar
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

  function addBubble(text, who, meta) {
    var box = el("spora-messages");
    if (!box) return;
    var div = document.createElement("div");
    div.className = "spora-bubble " + who;
    div.textContent = text;
    box.appendChild(div);
    if (meta && who === "bot") {
      var m = document.createElement("div");
      m.className = "spora-source";
      m.textContent = "Source: " + meta;
      box.appendChild(m);
    }
    box.scrollTop = box.scrollHeight;
  }

  // 👍 / 👎 under an answer: tells the admin which topics need work (counts only, no text)
  function addFeedback(messageId) {
    var box = el("spora-messages");
    if (!box || !messageId) return;
    var wrap = document.createElement("div");
    wrap.className = "spora-feedback";
    var label = document.createElement("span");
    label.textContent = "Was this helpful?";
    wrap.appendChild(label);
    [["👍", 1, "Helpful"], ["👎", -1, "Not helpful"]].forEach(function (b) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = b[0];
      btn.setAttribute("aria-label", b[2]);
      btn.addEventListener("click", async function () {
        try {
          var res = await fetch("/api/spora/messages/" + parseInt(messageId, 10) + "/feedback", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value: b[1] })
          });
          if (res.ok) wrap.textContent = b[1] === 1 ? "Thank you!" : "Thank you. I will try to do better.";
        } catch (e) {}
      });
      wrap.appendChild(btn);
    });
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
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
  }

  function clearMessages() {
    var box = el("spora-messages");
    if (box) box.innerHTML = "";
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
      list.innerHTML = "";
      (data.chats || []).forEach(function (c) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "spora-chat-item" + (c.id === currentChatId ? " active" : "");
        b.textContent = (c.is_temporary ? "⏱ " : "") + (c.title || "Chat");
        b.onclick = function () {
          openChat(c.id);
          closeSidebar();
        };
        list.appendChild(b);
      });
    } catch (e) {}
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
        addBubble(m.content, m.role === "user" ? "user" : "bot");
      });
      updateToolbar();
      loadChatList();
    } catch (e) {
      addBubble("Could not open this chat.", "bot");
    }
  }

  async function startNewChat(temporary) {
    if (!authUser) {
      showLoginGate();
      return;
    }
    temporaryMode = !!temporary;
    currentChatId = null;
    clearMessages();
    try {
      var res = await fetch("/api/spora/chats", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          temporary: temporaryMode,
          plot_id: window.AGRILAND_CURRENT_PLOT_ID || null
        })
      });
      var data = await res.json();
      if (data.success) {
        currentChatId = data.chat.id;
        temporaryMode = data.chat.is_temporary;
      }
    } catch (e) {}
    addBubble(
      temporaryMode
        ? "Temporary chat — removed when you log out."
        : "New chat. Ask anything about your land.",
      "bot"
    );
    addSuggestions(["Is my soil good?", "What is S1 S2 S3?", "How do I improve my land?"]);
    updateToolbar();
    loadChatList();
    closeSidebar();
  }

  function updateToolbar() {
    var label = el("spora-mode-label");
    if (!label) return;
    if (!authUser) label.textContent = "Sign in required";
    else if (temporaryMode) label.textContent = "Temporary chat";
    else label.textContent = (authUser.name || "You") + " · saved chats";
  }

  async function sendMessage() {
    var input = el("spora-input");
    var text = (input.value || "").trim();
    if (!text) return;
    if (!authUser) {
      var ok = await checkAuth();
      if (!ok) {
        showLoginGate();
        return;
      }
    }
    input.value = "";
    addBubble(text, "user");
    var sendBtn = el("spora-send");
    sendBtn.disabled = true;
    try {
      var body = {
        message: text,
        context: getContext(),
        plot_id: window.AGRILAND_CURRENT_PLOT_ID || null,
        chat_id: currentChatId,
        temporary: temporaryMode
      };
      var res = await fetch("/api/spora", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      var data = await res.json();
      if (res.status === 401 || data.error === "login_required") {
        authUser = null;
        showLoginGate();
        return;
      }
      if (data.chat_id) currentChatId = data.chat_id;
      if (typeof data.is_temporary === "boolean") temporaryMode = data.is_temporary;
      addBubble(data.reply || "No answer.", "bot", data.source);
      addFeedback(data.message_id);
      if (data.web_sources && data.web_sources.length) {
        var box = el("spora-messages");
        var w = document.createElement("div");
        w.className = "spora-source";
        w.textContent = "Links: " + data.web_sources.map(function (s) { return s.title; }).slice(0, 3).join(" · ");
        box.appendChild(w);
      }
      addSuggestions(data.suggestions);
      loadChatList();
      updateToolbar();
    } catch (err) {
      addBubble("Network problem. Check connection and try again.", "bot");
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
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

  async function openPanel() {
    var panel = el("spora-panel");
    panel.classList.add("open");
    closeSidebar();
    var ok = await checkAuth();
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
    closeSidebar();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var fab = el("spora-fab");
    if (!fab) return;

    fab.addEventListener("click", function () {
      var panel = el("spora-panel");
      if (panel.classList.contains("open")) closePanel();
      else openPanel();
    });
    el("spora-close").addEventListener("click", closePanel);
    el("spora-send").addEventListener("click", sendMessage);
    el("spora-input").addEventListener("keydown", function (e) {
      if (e.key === "Enter") sendMessage();
    });
    if (el("spora-menu")) el("spora-menu").addEventListener("click", toggleSidebar);
    if (el("spora-scrim")) el("spora-scrim").addEventListener("click", closeSidebar);
    if (el("spora-sidebar-close")) el("spora-sidebar-close").addEventListener("click", closeSidebar);
    if (el("spora-new")) el("spora-new").addEventListener("click", function () { startNewChat(false); });
    if (el("spora-temp")) el("spora-temp").addEventListener("click", function () { startNewChat(true); });
  });
})();
