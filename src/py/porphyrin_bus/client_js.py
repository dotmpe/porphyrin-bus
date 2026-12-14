"""Embeddable vanilla-JS multi-head client script for participating web viewers."""

from __future__ import annotations

_CLIENT_JS = r"""(function () {
  if (window.__PORPHYRIN_BUS_LOADED__) return;
  window.__PORPHYRIN_BUS_LOADED__ = true;

  var scriptEl = document.currentScript || document.querySelector('script[src*="/client.js"]');
  var BUS_ORIGIN = "";
  var APP_NAME = "";
  if (scriptEl && scriptEl.src) {
    try {
      BUS_ORIGIN = new URL(scriptEl.src, window.location.href).origin;
    } catch (_) {}
    APP_NAME = scriptEl.getAttribute("data-app") || "";
  }
  if (!BUS_ORIGIN) BUS_ORIGIN = window.location.origin;

  var STORE_KEY = "porphyrin-bus-head";
  var INBOUND_KEY = "porphyrin-bus-inbound";
  var LAST_SENT_KEY = "porphyrin-bus-last-sent";
  var ROLES = ["solo", "controller", "display", "mirror"];
  var VALID_ROLES = { solo: 1, controller: 1, display: 1, mirror: 1 };
  var CTRL_MODES = ["follow", "steer"];
  var VALID_CTRL_MODES = { follow: 1, steer: 1 };

  function isSafeUrl(u) {
    if (!u || typeof u !== "string") return false;
    var trimmed = u.trim();
    if (!trimmed) return false;
    if (trimmed.charAt(0) === "/" && trimmed.charAt(1) !== "/") return true;
    return /^https?:\/\//i.test(trimmed);
  }

  function isLanHost(h) {
    if (!h) return false;
    var host = String(h).toLowerCase();
    return host === "localhost" ||
      host === "127.0.0.1" ||
      host === "::1" ||
      /\.local$/i.test(host) ||
      /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host);
  }

  function genId() {
    var rnd = Math.floor(Math.random() * 0xffffff).toString(16);
    while (rnd.length < 4) rnd = "0" + rnd;
    return "head-" + rnd;
  }

  function readSession(key) {
    try { return sessionStorage.getItem(key); } catch (_) { return null; }
  }

  function writeSession(key, val) {
    try { sessionStorage.setItem(key, val); } catch (_) {}
  }

  function removeSession(key) {
    try { sessionStorage.removeItem(key); } catch (_) {}
  }

  function loadIdentity() {
    var saved = null;
    try {
      var raw = readSession(STORE_KEY);
      if (raw) saved = JSON.parse(raw);
    } catch (_) {}
    var id = (saved && saved.client_id) ? String(saved.client_id) : genId();
    var role = (saved && VALID_ROLES[saved.role]) ? saved.role : "solo";
    var ctrlMode = (saved && VALID_CTRL_MODES[saved.ctrl_mode]) ? saved.ctrl_mode : "follow";
    var group = (saved && saved.group) ? String(saved.group) : "default";
    var label = (saved && saved.label) ? String(saved.label) : id;

    try {
      var qs = new URLSearchParams(window.location.search);
      var qRole = qs.get("pbus_role");
      var qMode = qs.get("pbus_mode");
      var qGroup = qs.get("pbus_group");
      var qLabel = qs.get("pbus_label");
      if (qRole && VALID_ROLES[qRole]) role = qRole;
      if (qMode && VALID_CTRL_MODES[qMode]) ctrlMode = qMode;
      if (qGroup) group = qGroup;
      if (qLabel) label = qLabel;
    } catch (_) {}

    var ident = { client_id: id, role: role, ctrl_mode: ctrlMode, group: group, label: label };
    saveIdentity(ident);
    return ident;
  }

  function saveIdentity(ident) {
    writeSession(STORE_KEY, JSON.stringify(ident));
  }

  var identity = loadIdentity();
  var busState = { heads: [], services: [], seq: 0 };
  var connected = false;
  var navigating = false;
  var formDirty = false;

  function postJson(path, body) {
    return fetch(BUS_ORIGIN + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      mode: "cors"
    }).then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.json();
    });
  }

  function announce() {
    var touch = ("ontouchstart" in window) || ((navigator.maxTouchPoints || 0) > 0);
    var payload = {
      client_id: identity.client_id,
      label: identity.label,
      role: identity.role,
      group: identity.group,
      app: APP_NAME || document.title || "",
      url: window.location.href,
      title: document.title || "",
      touch: !!touch,
      viewport: window.innerWidth + "x" + window.innerHeight
    };
    return postJson("/announce", payload).catch(function () {});
  }

  function sendCommand(cmd) {
    var full = Object.assign({ origin_id: identity.client_id, group: identity.group }, cmd || {});
    return postJson("/command", full);
  }

  function sendNavigate(url, targetId) {
    if (!isSafeUrl(url)) return Promise.reject(new Error("Unsafe URL"));
    var u = new URL(url, window.location.href);
    var cmd = {
      type: "navigate",
      url: u.href,
      url_host: u.hostname,
      url_port: u.port,
      url_path: u.pathname + u.search + u.hash,
      group: identity.group,
      origin_id: identity.client_id
    };
    if (targetId) cmd.target_id = targetId;
    return postJson("/command", cmd);
  }

  function resolveIncomingUrl(cmd) {
    if (!cmd || !isSafeUrl(cmd.url)) return null;
    try {
      var target = new URL(cmd.url, window.location.href);
      var myHost = window.location.hostname;
      if (myHost && isLanHost(target.hostname) && isLanHost(myHost) && target.hostname !== myHost) {
        target.hostname = myHost;
      }
      return target.href;
    } catch (_) {
      return null;
    }
  }

  function setIdentity(patch) {
    var roleChanged = patch.role && VALID_ROLES[patch.role] && patch.role !== identity.role;
    var modeChanged = patch.ctrl_mode && VALID_CTRL_MODES[patch.ctrl_mode] && patch.ctrl_mode !== identity.ctrl_mode;
    if (patch.role && VALID_ROLES[patch.role]) identity.role = patch.role;
    if (patch.ctrl_mode && VALID_CTRL_MODES[patch.ctrl_mode]) identity.ctrl_mode = patch.ctrl_mode;
    if (typeof patch.group === "string" && patch.group.trim()) identity.group = patch.group.trim();
    if (typeof patch.label === "string" && patch.label.trim()) identity.label = patch.label.trim();
    if (roleChanged || modeChanged) removeSession(LAST_SENT_KEY);
    formDirty = false;
    saveIdentity(identity);
    renderUi();
    return announce();
  }

  function handleCommand(cmd) {
    if (!cmd || !cmd.type) return;
    try {
      window.dispatchEvent(new CustomEvent("porphyrin:command", { detail: cmd }));
    } catch (_) {}

    if (cmd.type === "role_assign" && cmd.target_id === identity.client_id) {
      if (cmd.role && VALID_ROLES[cmd.role]) identity.role = cmd.role;
      if (cmd.group) identity.group = String(cmd.group);
      if (cmd.label) identity.label = String(cmd.label);
      formDirty = false;
      saveIdentity(identity);
      renderUi();
      return;
    }

    var targeted = cmd.target_id && cmd.target_id === identity.client_id;
    var groupMatch = !cmd.target_id &&
      cmd.origin_id !== identity.client_id &&
      (!cmd.group || cmd.group === identity.group) &&
      (identity.role === "display" || identity.role === "mirror");

    if (!targeted && !groupMatch) return;

    if (cmd.type === "navigate") {
      var nextHref = resolveIncomingUrl(cmd);
      if (nextHref && nextHref !== window.location.href && !navigating) {
        navigating = true;
        writeSession(INBOUND_KEY, nextHref);
        window.location.assign(nextHref);
      }
    } else if (cmd.type === "reload") {
      window.location.reload();
    }
  }

  function maybeAutoFollow() {
    var inbound = readSession(INBOUND_KEY);
    removeSession(INBOUND_KEY);
    if (inbound && inbound === window.location.href) return;

    var autoFollow = identity.role === "mirror" ||
      (identity.role === "controller" && identity.ctrl_mode === "follow");
    if (!autoFollow) return;

    var lastSent = readSession(LAST_SENT_KEY);
    if (lastSent === window.location.href) return;
    writeSession(LAST_SENT_KEY, window.location.href);
    sendNavigate(window.location.href).catch(function () {});
  }

  function injectStyles() {
    if (document.getElementById("porphyrinBusCss")) return;
    var style = document.createElement("style");
    style.id = "porphyrinBusCss";
    style.textContent = [
      ".pbus-root { position: fixed; right: 14px; bottom: 14px; z-index: 950; font: 12px/1.45 sans-serif, monospace; color: var(--text, #3b4252); }",
      ".pbus-pill { display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 99px; border: 1px solid var(--border, #c2cbd9); background: var(--paper, #fafbfd); color: var(--text-strong, #2e3440); box-shadow: 0 4px 14px rgba(15, 18, 24, 0.16); cursor: pointer; }",
      ".pbus-pill:hover { border-color: var(--accent, #5e81ac); }",
      ".pbus-dot { width: 8px; height: 8px; border-radius: 50%; background: #bf616a; display: inline-block; }",
      ".pbus-dot.is-on { background: #a3be8c; }",
      ".pbus-panel { position: absolute; right: 0; bottom: 38px; width: 304px; max-height: 70vh; overflow-y: auto; background: var(--paper, #fafbfd); border: 1px solid var(--border-strong, #9aa5b5); border-radius: 8px; padding: 12px 14px; box-shadow: 0 10px 28px rgba(15, 18, 24, 0.24); color: var(--text, #3b4252); }",
      ".pbus-panel[hidden] { display: none; }",
      ".pbus-hdr { display: flex; justify-content: space-between; align-items: center; padding-bottom: 6px; margin-bottom: 8px; border-bottom: 1px solid var(--border, #d8dee9); }",
      ".pbus-hdr strong { color: var(--text-strong, #2e3440); font-size: 12.5px; }",
      ".pbus-sec { margin-top: 10px; }",
      ".pbus-sec h4 { margin: 0 0 5px; font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted, #6c778b); }",
      ".pbus-roles { display: flex; flex-wrap: wrap; gap: 4px; }",
      ".pbus-submodes { display: flex; align-items: center; gap: 4px; margin-top: 6px; }",
      ".pbus-submodes[hidden] { display: none; }",
      ".pbus-btn { padding: 3px 7px; border-radius: 5px; border: 1px solid var(--border, #d8dee9); background: var(--pill-bg, #f2f5f9); color: var(--text, #3b4252); font: inherit; font-size: 11px; cursor: pointer; }",
      ".pbus-btn[aria-pressed='true'] { border-color: var(--accent, #5e81ac); font-weight: 700; color: var(--text-strong, #2e3440); background: var(--hover-tint, rgba(136,192,208,0.2)); }",
      ".pbus-row { display: flex; gap: 6px; margin-top: 6px; }",
      ".pbus-input { flex: 1 1 auto; min-width: 0; padding: 3px 7px; border-radius: 5px; border: 1px solid var(--border, #d8dee9); background: var(--code-bg, #f1f4f8); color: var(--text-strong, #2e3440); font: inherit; font-size: 11.5px; }",
      ".pbus-list { list-style: none; margin: 0; padding: 0; }",
      ".pbus-list li { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 4px 0; border-bottom: 1px dotted var(--border, #d8dee9); }",
      ".pbus-list li:last-child { border-bottom: 0; }",
      ".pbus-meta { font-size: 10.5px; color: var(--muted, #6c778b); }",
      ".pbus-foot { margin-top: 10px; padding-top: 6px; border-top: 1px dotted var(--border, #d8dee9); display: flex; justify-content: space-between; font-size: 11px; }"
    ].join("\n");
    document.head.appendChild(style);
  }

  var rootEl = null;
  var pillEl = null;
  var panelEl = null;
  var idMetaEl = null;
  var roleBtns = {};
  var ctrlModeRowEl = null;
  var ctrlModeBtns = {};
  var labelInputEl = null;
  var groupInputEl = null;
  var peersBoxEl = null;
  var svcsBoxEl = null;

  function el(tag, props, children) {
    var node = document.createElement(tag);
    if (props) {
      for (var k in props) {
        if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
        if (k === "textContent") node.textContent = props[k];
        else if (k === "className") node.className = props[k];
        else if (k === "onclick") node.addEventListener("click", props[k]);
        else node.setAttribute(k, String(props[k]));
      }
    }
    if (children) {
      for (var i = 0; i < children.length; i++) {
        if (children[i]) node.appendChild(children[i]);
      }
    }
    return node;
  }

  function commitInputs() {
    setIdentity({ label: labelInputEl.value, group: groupInputEl.value });
  }

  function buildUi() {
    if (rootEl || !document.body) return;
    injectStyles();
    rootEl = document.createElement("div");
    rootEl.className = "pbus-root";

    pillEl = document.createElement("button");
    pillEl.type = "button";
    pillEl.id = "porphyrinPill";
    pillEl.className = "pbus-pill";

    panelEl = document.createElement("div");
    panelEl.id = "porphyrinPanel";
    panelEl.className = "pbus-panel";
    panelEl.hidden = true;

    idMetaEl = el("span", { className: "pbus-meta", textContent: identity.client_id });
    panelEl.appendChild(el("div", { className: "pbus-hdr" }, [
      el("strong", { textContent: "porphyrin-bus" }),
      idMetaEl
    ]));

    var roleWrap = el("div", { className: "pbus-roles" });
    for (var i = 0; i < ROLES.length; i++) {
      (function (r) {
        var btn = el("button", {
          type: "button",
          className: "pbus-btn",
          textContent: r,
          onclick: function () { setIdentity({ role: r }); }
        });
        roleBtns[r] = btn;
        roleWrap.appendChild(btn);
      })(ROLES[i]);
    }

    ctrlModeRowEl = el("div", { className: "pbus-submodes", hidden: "hidden" }, [
      el("span", { className: "pbus-meta", textContent: "Ctrl mode:" })
    ]);
    for (var m = 0; m < CTRL_MODES.length; m++) {
      (function (mode) {
        var btn = el("button", {
          type: "button",
          className: "pbus-btn",
          textContent: mode === "follow" ? "Follow" : "Steer",
          onclick: function () { setIdentity({ ctrl_mode: mode }); }
        });
        ctrlModeBtns[mode] = btn;
        ctrlModeRowEl.appendChild(btn);
      })(CTRL_MODES[m]);
    }

    labelInputEl = el("input", { type: "text", className: "pbus-input", placeholder: "label", "aria-label": "Head label" });
    labelInputEl.value = identity.label;
    groupInputEl = el("input", { type: "text", className: "pbus-input", placeholder: "group", "aria-label": "Head group" });
    groupInputEl.value = identity.group;

    function onInputDirty() { formDirty = true; }
    function onInputKeydown(e) {
      if (e.key === "Enter") {
        e.preventDefault();
        commitInputs();
      }
    }
    labelInputEl.addEventListener("input", onInputDirty);
    groupInputEl.addEventListener("input", onInputDirty);
    labelInputEl.addEventListener("keydown", onInputKeydown);
    groupInputEl.addEventListener("keydown", onInputKeydown);

    var saveBtn = el("button", {
      type: "button",
      className: "pbus-btn",
      textContent: "Set",
      onclick: commitInputs
    });

    panelEl.appendChild(el("div", { className: "pbus-sec" }, [
      el("h4", { textContent: "This Head" }),
      roleWrap,
      ctrlModeRowEl,
      el("div", { className: "pbus-row" }, [labelInputEl, groupInputEl, saveBtn])
    ]));

    peersBoxEl = el("div", { id: "pbusPeersBox", className: "pbus-sec" });
    svcsBoxEl = el("div", { id: "pbusSvcsBox", className: "pbus-sec" });
    panelEl.appendChild(peersBoxEl);
    panelEl.appendChild(svcsBoxEl);

    var pushGroupBtn = el("button", {
      type: "button",
      className: "pbus-btn",
      textContent: "Push to group",
      onclick: function () { sendNavigate(window.location.href); }
    });
    var consoleLink = el("a", { href: BUS_ORIGIN + "/", target: "_blank", rel: "noopener noreferrer", textContent: "Ring Console ↗" });
    panelEl.appendChild(el("div", { className: "pbus-foot" }, [consoleLink, pushGroupBtn]));

    pillEl.addEventListener("click", function () {
      panelEl.hidden = !panelEl.hidden;
      renderUi();
    });

    rootEl.appendChild(panelEl);
    rootEl.appendChild(pillEl);
    document.body.appendChild(rootEl);
    renderUi();
  }

  function renderUi() {
    if (!pillEl || !panelEl) return;
    var heads = busState.heads || [];
    var roleText = identity.role === "controller" ? ("ctrl:" + identity.ctrl_mode) : identity.role;
    var dot = el("span", { className: "pbus-dot" + (connected ? " is-on" : ""), "aria-hidden": "true" });
    pillEl.textContent = "";
    pillEl.appendChild(dot);
    pillEl.appendChild(document.createTextNode(roleText + " · " + heads.length));
    pillEl.title = identity.label + " (" + identity.client_id + ") · group: " + identity.group;

    idMetaEl.textContent = identity.client_id;
    for (var i = 0; i < ROLES.length; i++) {
      var r = ROLES[i];
      if (roleBtns[r]) roleBtns[r].setAttribute("aria-pressed", identity.role === r ? "true" : "false");
    }
    ctrlModeRowEl.hidden = identity.role !== "controller";
    for (var m = 0; m < CTRL_MODES.length; m++) {
      var cm = CTRL_MODES[m];
      if (ctrlModeBtns[cm]) ctrlModeBtns[cm].setAttribute("aria-pressed", identity.ctrl_mode === cm ? "true" : "false");
    }

    if (!formDirty) {
      if (document.activeElement !== labelInputEl) labelInputEl.value = identity.label;
      if (document.activeElement !== groupInputEl) groupInputEl.value = identity.group;
    }

    if (panelEl.hidden) return;

    var peers = [];
    for (var h = 0; h < heads.length; h++) {
      if (heads[h].client_id !== identity.client_id) peers.push(heads[h]);
    }
    peersBoxEl.textContent = "";
    peersBoxEl.appendChild(el("h4", { textContent: "Other Heads (" + peers.length + ")" }));
    var peerList = el("ul", { className: "pbus-list" });
    if (!peers.length) {
      peerList.appendChild(el("li", null, [el("span", { className: "pbus-meta", textContent: "No other heads online" })]));
    } else {
      for (var p = 0; p < peers.length; p++) {
        (function (peer) {
          var info = el("div", null, [
            el("div", { textContent: peer.label + " (" + peer.role + ")" }),
            el("div", { className: "pbus-meta", textContent: peer.group + (peer.app ? " · " + peer.app : "") })
          ]);
          var pushBtn = el("button", {
            type: "button",
            className: "pbus-btn",
            textContent: "Send →",
            onclick: function () { sendNavigate(window.location.href, peer.client_id); }
          });
          peerList.appendChild(el("li", null, [info, pushBtn]));
        })(peers[p]);
      }
    }
    peersBoxEl.appendChild(peerList);

    var services = busState.services || [];
    svcsBoxEl.textContent = "";
    if (services.length) {
      svcsBoxEl.hidden = false;
      svcsBoxEl.appendChild(el("h4", { textContent: "Discovered Services (" + services.length + ")" }));
      var svcList = el("ul", { className: "pbus-list" });
      for (var s = 0; s < services.length; s++) {
        var svc = services[s];
        var link = el("a", { href: svc.url, target: "_blank", rel: "noopener noreferrer", textContent: svc.title + " ↗" });
        svcList.appendChild(el("li", null, [link, el("span", { className: "pbus-meta", textContent: svc.source })]));
      }
      svcsBoxEl.appendChild(svcList);
    } else {
      svcsBoxEl.hidden = true;
    }
  }

  function startSse() {
    if (!window.EventSource) return;
    var es = new EventSource(BUS_ORIGIN + "/events");
    es.onopen = function () {
      connected = true;
      announce();
      renderUi();
    };
    es.onerror = function () {
      connected = false;
      renderUi();
    };
    es.addEventListener("state", function (ev) {
      try {
        busState = JSON.parse(ev.data);
        connected = true;
        renderUi();
        window.dispatchEvent(new CustomEvent("porphyrin:state", { detail: busState }));
      } catch (_) {}
    });
    es.addEventListener("command", function (ev) {
      try {
        handleCommand(JSON.parse(ev.data));
      } catch (_) {}
    });
  }

  function installSteerListener() {
    document.addEventListener("click", function (e) {
      if (identity.role !== "controller" || identity.ctrl_mode !== "steer") return;
      if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      var tgt = e.target && e.target.nodeType === 1 ? e.target : (e.target && e.target.parentElement);
      if (!tgt || !tgt.closest) return;
      if (rootEl && tgt.closest(".pbus-root")) return;
      var anchor = tgt.closest("a");
      if (!anchor) return;
      if (anchor.getAttribute("target") === "_blank" || anchor.hasAttribute("download")) return;
      var rawHref = anchor.getAttribute("href")
        || (anchor.getAttributeNS ? anchor.getAttributeNS("http://www.w3.org/1999/xlink", "href") : "")
        || "";
      if (!rawHref || rawHref.charAt(0) === "#") return;
      var resolvedHref = (typeof anchor.href === "string" && anchor.href) ? anchor.href : "";
      if (!resolvedHref) {
        try {
          resolvedHref = new URL(rawHref, window.location.href).href;
        } catch (_) {
          return;
        }
      }
      if (!isSafeUrl(resolvedHref)) return;
      e.preventDefault();
      sendNavigate(resolvedHref).catch(function () {});
    });
  }

  function boot() {
    buildUi();
    installSteerListener();
    startSse();
    announce();
    maybeAutoFollow();
    setInterval(announce, 15000);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) announce();
    });
    window.addEventListener("pagehide", function () {
      if (navigator.sendBeacon) {
        try {
          var blob = new Blob([JSON.stringify({ client_id: identity.client_id })], { type: "application/json" });
          navigator.sendBeacon(BUS_ORIGIN + "/leave", blob);
        } catch (_) {}
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.PorphyrinBus = {
    origin: BUS_ORIGIN,
    getState: function () { return busState; },
    getIdentity: function () { return Object.assign({}, identity); },
    setRole: function (role, group, label) { return setIdentity({ role: role, group: group, label: label }); },
    setCtrlMode: function (mode) { return setIdentity({ ctrl_mode: mode }); },
    sendNavigate: sendNavigate,
    sendCommand: sendCommand
  };
})();
"""


def render_client_js() -> str:
    """Return the embeddable client.js script for browser heads."""
    return _CLIENT_JS
