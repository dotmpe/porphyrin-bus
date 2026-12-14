"""Zero-dependency HTTP, SSE event stream, and Ring Console web UI for porphyrin-bus."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import queue
import threading
from typing import Any
from urllib.parse import unquote, urlparse

from .client_js import render_client_js
from .state import BusState


_CONSOLE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>porphyrin-bus — Ring Console</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #eceff4;
    --panel: #e5e9f0;
    --paper: #fafbfd;
    --border: #d8dee9;
    --border-strong: #c2cbd9;
    --text: #4c566a;
    --text-strong: #2e3440;
    --muted: #6c778b;
    --accent: #5e81ac;
    --ok: #a3be8c;
    --warn: #bf616a;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #2e3440;
      --panel: #272c36;
      --paper: #3b4252;
      --border: #4c566a;
      --border-strong: #5c677d;
      --text: #d8dee9;
      --text-strong: #eceff4;
      --muted: #9aa7bd;
      --accent: #88c0d0;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 13.5px/1.55 sans-serif, monospace; padding: 24px 16px 48px; }
  .sheet {
    max-width: 1040px;
    min-height: 540px;
    margin: 0 auto;
    background: var(--paper);
    border: 1px solid var(--border-strong);
    border-radius: 8px;
    padding: 0;
    overflow: hidden;
    display: grid;
    grid-template-columns: 196px minmax(0, 1fr);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.22), 0 12px 30px rgba(15,18,24,0.18);
  }
  .wizard-rail {
    position: relative;
    background: linear-gradient(175deg, #1b222e 0%, #273447 48%, #354c69 100%);
    border-right: 1px solid var(--border-strong);
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
  }
  .wizard-art {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    display: block;
  }
  .console-main {
    padding: 20px 26px 24px;
    min-width: 0;
  }
  .console-hdr {
    border-bottom: 1px solid var(--border);
    padding-bottom: 12px;
    margin-bottom: 16px;
  }
  h1 { margin: 0 0 4px; font-size: 19px; color: var(--text-strong); }
  h2 { margin: 22px 0 8px; font-size: 13px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); border-bottom: 1px solid var(--border); padding-bottom: 4px; }
  .sub { font-size: 12px; color: var(--muted); }
  .status-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; background: var(--warn); margin-right: 6px; }
  .status-dot.on { background: var(--ok); }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; font-size: 12.5px; }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; }
  input, select, button { font: inherit; font-size: 12px; padding: 4px 8px; border-radius: 5px; border: 1px solid var(--border-strong); background: var(--bg); color: var(--text-strong); }
  button { cursor: pointer; background: var(--panel); }
  button:hover { border-color: var(--accent); }
  .row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; align-items: center; }
  code { font-family: monospace; font-size: 12px; background: var(--panel); padding: 1px 5px; border-radius: 4px; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  @media (max-width: 780px) {
    .sheet { grid-template-columns: 1fr; min-height: 0; }
    .wizard-rail { height: 128px; border-right: 0; border-bottom: 1px solid var(--border-strong); }
    .wizard-art { opacity: 0.92; }
    .console-main { padding: 16px 18px 20px; }
  }
</style>
</head>
<body>
<div class="sheet">
  <aside class="wizard-rail" aria-hidden="true">
    <svg class="wizard-art" viewBox="0 0 196 540" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <linearGradient id="railBg" x1="0" y1="0" x2="0.15" y2="1">
          <stop offset="0%" stop-color="#1a212d"/>
          <stop offset="52%" stop-color="#29384e"/>
          <stop offset="100%" stop-color="#3c5a7a"/>
        </linearGradient>
        <pattern id="dither4" width="4" height="4" patternUnits="userSpaceOnUse">
          <rect x="0" y="0" width="1" height="1" fill="#eceff4" fill-opacity="0.22"/>
          <rect x="2" y="2" width="1" height="1" fill="#88c0d0" fill-opacity="0.26"/>
          <rect x="0" y="2" width="1" height="1" fill="#81a1c1" fill-opacity="0.12"/>
          <rect x="2" y="0" width="1" height="1" fill="#88c0d0" fill-opacity="0.12"/>
        </pattern>
        <linearGradient id="ditherFade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="0.22"/>
          <stop offset="38%" stop-color="#ffffff" stop-opacity="0.95"/>
          <stop offset="78%" stop-color="#ffffff" stop-opacity="0.55"/>
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0.08"/>
        </linearGradient>
        <mask id="ditherMask">
          <rect x="0" y="0" width="196" height="540" fill="url(#ditherFade)"/>
        </mask>
        <linearGradient id="waveGrad" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#88c0d0" stop-opacity="0.90"/>
          <stop offset="62%" stop-color="#81a1c1" stop-opacity="0.72"/>
          <stop offset="100%" stop-color="#5e81ac" stop-opacity="0.16"/>
        </linearGradient>
        <linearGradient id="waveGradWarm" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#8fbcbb" stop-opacity="0.76"/>
          <stop offset="66%" stop-color="#88c0d0" stop-opacity="0.58"/>
          <stop offset="100%" stop-color="#81a1c1" stop-opacity="0.12"/>
        </linearGradient>
        <radialGradient id="screenGlow" cx="50%" cy="45%" r="60%">
          <stop offset="0%" stop-color="#88c0d0" stop-opacity="0.34"/>
          <stop offset="100%" stop-color="#2e3440" stop-opacity="0.06"/>
        </radialGradient>
        <linearGradient id="waveFadeGrad" gradientUnits="userSpaceOnUse" x1="0" y1="185" x2="0" y2="500">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="0.06"/>
          <stop offset="30%" stop-color="#ffffff" stop-opacity="0.32"/>
          <stop offset="65%" stop-color="#ffffff" stop-opacity="0.78"/>
          <stop offset="100%" stop-color="#ffffff" stop-opacity="1.0"/>
        </linearGradient>
        <mask id="waveTopFade">
          <rect x="0" y="0" width="196" height="540" fill="url(#waveFadeGrad)"/>
        </mask>
      </defs>

      <!-- Late-90s watermark ground + 4x4 ordered dither sheen -->
      <rect x="0" y="0" width="196" height="540" fill="url(#railBg)"/>
      <rect x="0" y="0" width="196" height="540" fill="url(#dither4)" mask="url(#ditherMask)"/>

      <!-- Large evenly-spaced horizontal waves filling lower field with vertical fade on top waves -->
      <g class="wizard-waves" mask="url(#waveTopFade)" style="mix-blend-mode: screen;">
        <path fill="url(#waveGrad)" d="M -8,204.5 C 36,180.5 74,226.5 114,204.5 C 142,192.5 162,208 172,211 C 162,213 142,207.5 114,219.5 C 74,241.5 36,195.5 -8,219.5 Z"/>
        <path fill="url(#waveGradWarm)" d="M -8,252.5 C 36,228.5 74,274.5 114,252.5 C 144,240.5 170,256 184,259 C 170,261 144,255.5 114,267.5 C 74,289.5 36,243.5 -8,267.5 Z"/>
        <path fill="url(#waveGrad)" d="M -8,300.5 C 36,276.5 74,322.5 114,300.5 C 142,288.5 166,304 178,307 C 166,309 142,303.5 114,315.5 C 74,337.5 36,291.5 -8,315.5 Z"/>
        <path fill="url(#waveGradWarm)" d="M -8,348.5 C 36,324.5 74,370.5 114,348.5 C 146,336.5 174,352 190,355 C 174,357 146,351.5 114,363.5 C 74,385.5 36,339.5 -8,363.5 Z"/>
        <path fill="url(#waveGrad)" d="M -8,396.5 C 36,372.5 74,418.5 114,396.5 C 144,384.5 168,400 182,403 C 168,405 144,399.5 114,411.5 C 74,433.5 36,387.5 -8,411.5 Z"/>
        <path fill="url(#waveGradWarm)" d="M -8,444.5 C 36,420.5 74,466.5 114,444.5 C 146,432.5 176,448 192,451 C 176,453 146,447.5 114,459.5 C 74,481.5 36,435.5 -8,459.5 Z"/>
        <path fill="url(#waveGrad)" d="M -8,492.5 C 36,468.5 74,514.5 114,492.5 C 142,480.5 164,496 176,499 C 164,501 142,495.5 114,507.5 C 74,529.5 36,483.5 -8,507.5 Z"/>
      </g>

      <!-- Monitor outlines + central bus diamond + reconnected wave points -->
      <g style="mix-blend-mode: screen;">
        <!-- Straight spine from top edge -> primary monitor -> central diamond -> wave drops -->
        <g stroke="#8fbcbb" stroke-width="1.6" fill="none" opacity="0.88">
          <line x1="98" y1="0" x2="98" y2="48"/>
          <line x1="98" y1="143" x2="98" y2="228"/>
          <!-- Secondary monitor drop into diamond east vertex -->
          <polyline points="146,138 146,256 126,256"/>
          <!-- Diamond vertices branching down to lower wave junction points -->
          <polyline points="70,256 46,256 46,353"/>
          <line x1="98" y1="284" x2="98" y2="409"/>
          <line x1="146" y1="256" x2="146" y2="451"/>
        </g>

        <!-- Primary overhead display outline (clean glass + wave trace, no inner diamond) -->
        <rect x="41" y="48" width="114" height="82" rx="7" fill="url(#screenGlow)" stroke="#eceff4" stroke-opacity="0.86" stroke-width="2"/>
        <rect x="49" y="56" width="98" height="62" rx="3" fill="#1b222e" fill-opacity="0.42" stroke="#88c0d0" stroke-opacity="0.72" stroke-width="1.2"/>
        <path d="M 55,87 C 69,75 83,99 98,87 C 113,75 127,97 141,87" fill="none" stroke="#eceff4" stroke-opacity="0.78" stroke-width="1.4"/>

        <!-- Display neck and plinth base -->
        <path d="M 87,130 L 109,130 L 113,142 L 83,142 Z" fill="#88c0d0" fill-opacity="0.34" stroke="#eceff4" stroke-opacity="0.72" stroke-width="1.2"/>
        <line x1="73" y1="143" x2="123" y2="143" stroke="#eceff4" stroke-opacity="0.84" stroke-width="2" stroke-linecap="round"/>

        <!-- Secondary overlapping touch controller outline -->
        <rect x="120" y="98" width="52" height="40" rx="4" fill="#2e3440" fill-opacity="0.64" stroke="#88c0d0" stroke-opacity="0.92" stroke-width="1.5"/>
        <rect x="126" y="104" width="40" height="26" rx="2" fill="#88c0d0" fill-opacity="0.20" stroke="#eceff4" stroke-opacity="0.45" stroke-width="0.9"/>
        <circle cx="146" cy="117" r="2.8" fill="#eceff4" fill-opacity="0.85"/>

        <!-- Porphyrin bus diamond centered in middle of graphic -->
        <polygon points="98,228 126,256 98,284 70,256" fill="#1b222e" fill-opacity="0.48" stroke="#88c0d0" stroke-width="1.9"/>
        <polygon points="98,236 118,256 98,276 78,256" fill="none" stroke="#eceff4" stroke-opacity="0.35" stroke-width="0.9"/>
        <circle cx="98" cy="228" r="3" fill="#88c0d0"/>
        <circle cx="126" cy="256" r="3" fill="#8fbcbb"/>
        <circle cx="98" cy="284" r="3" fill="#88c0d0"/>
        <circle cx="70" cy="256" r="3" fill="#8fbcbb"/>
        <circle cx="98" cy="256" r="2.6" fill="#eceff4" fill-opacity="0.85"/>

        <!-- Connection dots at monitor top and lower wave points -->
        <circle cx="98" cy="48" r="2.6" fill="#88c0d0"/>
        <circle cx="98" cy="143" r="2.4" fill="#8fbcbb"/>
        <circle cx="146" cy="138" r="2.4" fill="#8fbcbb"/>
        <circle cx="46" cy="353" r="3.2" fill="#88c0d0"/>
        <circle cx="98" cy="409" r="3.2" fill="#8fbcbb"/>
        <circle cx="146" cy="451" r="3.2" fill="#88c0d0"/>
      </g>
    </svg>
  </aside>

  <main class="console-main">
    <div class="console-hdr">
      <h1><span id="connDot" class="status-dot"></span>porphyrin-bus — Ring Console</h1>
      <div class="sub">Multi-head browser sync &amp; Zeroconf viewer discovery · Embed <code>&lt;script src="<span id="embedSrc">/client.js</span>" defer&gt;&lt;/script&gt;</code></div>
    </div>

    <h2>Connected Heads (<span id="headCnt">0</span>)</h2>
    <table>
      <thead><tr><th>Client</th><th>Label</th><th>Role</th><th>Group</th><th>Current URL</th><th>Assign</th></tr></thead>
      <tbody id="headsBody"></tbody>
    </table>

    <h2>Navigate / Push URL</h2>
    <form id="pushForm" class="row">
      <input id="pushUrl" type="text" placeholder="http://t460s.local:7026/dev" style="flex: 1 1 280px" required>
      <input id="pushGroup" type="text" value="default" placeholder="group" style="width: 110px">
      <input id="pushTarget" type="text" placeholder="client_id (optional)" style="width: 140px">
      <button type="submit">Send Navigate</button>
    </form>

    <h2>Discovered Services (<span id="svcCnt">0</span>)</h2>
    <table>
      <thead><tr><th>ID</th><th>Title</th><th>Scope / Schemas</th><th>Source</th><th>URL</th><th></th></tr></thead>
      <tbody id="svcsBody"></tbody>
    </table>

    <form id="svcForm" class="row" style="margin-top:12px">
      <input id="svcId" type="text" placeholder="id (e.g. simmap)" style="width: 120px" required>
      <input id="svcTitle" type="text" placeholder="Title" style="width: 140px">
      <input id="svcUrl" type="text" placeholder="http://t460s.local:7027/" style="flex: 1 1 220px" required>
      <select id="svcScope">
        <option value="atlas">atlas</option>
        <option value="resource">resource</option>
        <option value="dir">dir</option>
        <option value="any">any</option>
      </select>
      <button type="submit">Register Service</button>
    </form>
  </main>
</div>
<script>
(function () {
  var origin = window.location.origin;
  document.getElementById("embedSrc").textContent = origin + "/client.js";

  function post(path, body, method) {
    return fetch(path, {
      method: method || "POST",
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) { return r.json(); });
  }

  function renderHeads(heads) {
    var hb = document.getElementById("headsBody");
    hb.textContent = "";
    heads.forEach(function (h) {
      var tr = document.createElement("tr");
      var tdId = document.createElement("td");
      tdId.appendChild(document.createElement("code")).textContent = h.client_id;

      var tdLbl = document.createElement("td");
      var inpLbl = document.createElement("input");
      inpLbl.value = h.label;
      inpLbl.style.width = "120px";
      tdLbl.appendChild(inpLbl);

      var tdRole = document.createElement("td");
      var sel = document.createElement("select");
      ["solo", "controller", "display", "mirror"].forEach(function (r) {
        var opt = document.createElement("option");
        opt.value = r;
        opt.textContent = r;
        if (h.role === r) opt.selected = true;
        sel.appendChild(opt);
      });
      tdRole.appendChild(sel);

      var tdGrp = document.createElement("td");
      var inpGrp = document.createElement("input");
      inpGrp.value = h.group;
      inpGrp.style.width = "90px";
      tdGrp.appendChild(inpGrp);

      var tdUrl = document.createElement("td");
      var codeUrl = document.createElement("code");
      codeUrl.textContent = h.url || "-";
      tdUrl.appendChild(codeUrl);

      var tdAct = document.createElement("td");
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Apply";
      btn.addEventListener("click", function () {
        pendingState = null;
        post("/heads/" + encodeURIComponent(h.client_id) + "/role", {
          role: sel.value,
          group: inpGrp.value,
          label: inpLbl.value
        });
      });
      tdAct.appendChild(btn);

      tr.append(tdId, tdLbl, tdRole, tdGrp, tdUrl, tdAct);
      hb.appendChild(tr);
    });
  }

  var pendingState = null;
  var headsBodyEl = document.getElementById("headsBody");
  headsBodyEl.addEventListener("focusout", function () {
    setTimeout(function () {
      if (!pendingState) return;
      var active = document.activeElement;
      if (active && headsBodyEl.contains(active) && (active.tagName === "INPUT" || active.tagName === "SELECT")) return;
      var flush = pendingState;
      pendingState = null;
      renderHeads(flush.heads || []);
    }, 0);
  });

  function render(st) {
    var heads = st.heads || [];
    var svcs = st.services || [];
    document.getElementById("headCnt").textContent = String(heads.length);
    document.getElementById("svcCnt").textContent = String(svcs.length);

    var active = document.activeElement;
    if (active && headsBodyEl.contains(active) && (active.tagName === "INPUT" || active.tagName === "SELECT")) {
      pendingState = st;
    } else {
      pendingState = null;
      renderHeads(heads);
    }

    var sb = document.getElementById("svcsBody");
    sb.textContent = "";
    svcs.forEach(function (s) {
      var tr = document.createElement("tr");
      var tdId = document.createElement("td");
      tdId.appendChild(document.createElement("code")).textContent = s.id;
      var tdT = document.createElement("td");
      tdT.textContent = s.title;
      var tdSc = document.createElement("td");
      tdSc.textContent = s.scope + (s.schemas && s.schemas.length ? " (" + s.schemas.join(", ") + ")" : "");
      var tdSrc = document.createElement("td");
      tdSrc.textContent = s.source;
      var tdU = document.createElement("td");
      var a = document.createElement("a");
      a.href = s.url;
      a.target = "_blank";
      a.textContent = s.url;
      tdU.appendChild(a);
      var tdRm = document.createElement("td");
      var rm = document.createElement("button");
      rm.type = "button";
      rm.textContent = "Remove";
      rm.addEventListener("click", function () {
        post("/services/" + encodeURIComponent(s.id), null, "DELETE");
      });
      tdRm.appendChild(rm);
      tr.append(tdId, tdT, tdSc, tdSrc, tdU, tdRm);
      sb.appendChild(tr);
    });
  }

  document.getElementById("pushForm").addEventListener("submit", function (e) {
    e.preventDefault();
    var payload = {
      type: "navigate",
      url: document.getElementById("pushUrl").value,
      group: document.getElementById("pushGroup").value || "default"
    };
    var tgt = document.getElementById("pushTarget").value.trim();
    if (tgt) payload.target_id = tgt;
    post("/command", payload);
  });

  document.getElementById("svcForm").addEventListener("submit", function (e) {
    e.preventDefault();
    post("/services", {
      id: document.getElementById("svcId").value,
      title: document.getElementById("svcTitle").value || document.getElementById("svcId").value,
      url: document.getElementById("svcUrl").value,
      scope: document.getElementById("svcScope").value,
      ttl: 0
    }).then(function () {
      document.getElementById("svcId").value = "";
      document.getElementById("svcTitle").value = "";
      document.getElementById("svcUrl").value = "";
    });
  });

  var es = new EventSource("/events");
  es.onopen = function () { document.getElementById("connDot").classList.add("on"); };
  es.onerror = function () { document.getElementById("connDot").classList.remove("on"); };
  es.addEventListener("state", function (ev) {
    try { render(JSON.parse(ev.data)); } catch (_) {}
  });
})();
</script>
</body>
</html>
"""


class PorphyrinServer(ThreadingHTTPServer):
    """Multi-threaded HTTP + SSE hub server holding shared BusState."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], state: BusState) -> None:
        self.state = state
        self.stop_event = threading.Event()
        super().__init__(server_address, PorphyrinHandler)

    def shutdown(self) -> None:
        self.stop_event.set()
        # Wake up any blocked SSE subscriber threads promptly before ThreadingHTTPServer.shutdown()
        self.state.publish_command({"type": "__stop__"})
        super().shutdown()


class PorphyrinHandler(BaseHTTPRequestHandler):
    """HTTP + SSE request handler with LAN CORS headers."""

    protocol_version = "HTTP/1.1"
    server: PorphyrinServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send_bytes(self, body: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON body: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_bytes(_CONSOLE_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/client.js":
            self._send_bytes(
                render_client_js().encode("utf-8"),
                "application/javascript; charset=utf-8",
            )
            return
        if path == "/state":
            self._send_json(self.server.state.snapshot())
            return
        if path == "/events":
            self._serve_sse()
            return
        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        state = self.server.state
        try:
            if path == "/announce":
                head = state.upsert_head(body)
                self._send_json({"ok": True, "head": head.to_dict()})
                return
            if path == "/leave":
                removed = state.remove_head(str(body.get("client_id") or ""))
                self._send_json({"ok": True, "removed": removed})
                return
            if path == "/command":
                cmd = state.publish_command(body)
                self._send_json({"ok": True, "command": cmd})
                return
            if path == "/services":
                svc = state.upsert_service(body)
                self._send_json({"ok": True, "service": svc.to_dict()})
                return
            if path.startswith("/heads/") and path.endswith("/role"):
                cid = unquote(path[len("/heads/") : -len("/role")])
                head = state.assign_head(
                    cid,
                    role=body.get("role"),
                    group=body.get("group"),
                    label=body.get("label"),
                )
                if head is None:
                    self._send_json({"error": f"Unknown client_id: {cid}"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"ok": True, "head": head.to_dict()})
                return
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/services/"):
            sid = unquote(path[len("/services/") :])
            removed = self.server.state.remove_service(sid)
            if not removed:
                self._send_json({"error": f"Unknown service: {sid}"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "removed": True})
            return
        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def _serve_sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q = self.server.state.subscribe()
        try:
            init_data = json.dumps(self.server.state.snapshot(), ensure_ascii=False)
            self.wfile.write(f"event: state\ndata: {init_data}\n\n".encode("utf-8"))
            self.wfile.flush()

            while not self.server.stop_event.is_set():
                try:
                    event_name, payload = q.get(timeout=15.0)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if payload.get("type") == "__stop__":
                    break
                encoded = json.dumps(payload, ensure_ascii=False)
                self.wfile.write(f"event: {event_name}\ndata: {encoded}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.state.unsubscribe(q)
