"""Unit and live-server tests for porphyrin-bus."""

from __future__ import annotations

import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from porphyrin_bus import __version__
from porphyrin_bus.avahi import parse_avahi_line
import porphyrin_bus.cli as cli_mod
from porphyrin_bus.cli import main as cli_main
from porphyrin_bus.client_js import render_client_js
from porphyrin_bus.server import PorphyrinServer
from porphyrin_bus.state import BusState, is_safe_target_url


def _http_req(url: str, *, method: str = "GET", body: dict | None = None) -> tuple[int, dict[str, str], bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=5.0) as resp:
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()


def test_state_presence_ttl_roles_and_url_safety() -> None:
    assert is_safe_target_url("http://t460s.local:7026/dev")
    assert is_safe_target_url("https://example.org/foo")
    assert is_safe_target_url("/dev/MonitorId")
    assert not is_safe_target_url("javascript:alert(1)")
    assert not is_safe_target_url("data:text/html,hi")
    assert not is_safe_target_url("//evil.example/x")

    st = BusState()
    t0 = 1000.0
    st.upsert_head({"client_id": "tab-1", "label": "Tablet", "role": "controller", "group": "bench", "ttl": 10.0}, now=t0)
    st.upsert_head({"client_id": "tv-1", "label": "Overhead", "role": "solo", "group": "bench", "ttl": 100.0}, now=t0)

    q = st.subscribe()
    assigned = st.assign_head("tv-1", role="display", group="lab", label="Overhead 27")
    assert assigned is not None
    assert assigned.role == "display"
    assert assigned.group == "lab"

    events = []
    while not q.empty():
        events.append(q.get_nowait())
    st.unsubscribe(q)

    assert any(ev == "command" and data["type"] == "role_assign" and data["target_id"] == "tv-1" for ev, data in events)

    # Prune expires tab-1 at t0 + 20s while keeping tv-1
    assert st.prune_expired(now=t0 + 20.0) is True
    snap = st.snapshot()
    assert [h["client_id"] for h in snap["heads"]] == ["tv-1"]

    # Avahi replacement keeps HTTP-registered services untouched
    st.upsert_service({"id": "manual", "title": "Manual", "url": "http://localhost:7027/", "ttl": 0.0}, now=t0)
    st.replace_avahi_services(
        [{"id": "avahi:sim", "title": "SimMap", "url": "http://t460s.local:7027/", "scope": "atlas"}],
        now=t0,
    )
    assert {s["id"] for s in st.snapshot()["services"]} == {"manual", "avahi:sim"}
    st.replace_avahi_services([], now=t0)
    assert [s["id"] for s in st.snapshot()["services"]] == ["manual"]


def test_parse_avahi_browse_line() -> None:
    line = (
        '=;eth0;IPv4;SimMap Atlas;_porphyrin._tcp;local;t460s.local;192.168.1.50;7027;'
        '"id=simmap" "title=SimMap Atlas" "schemas=atlas.todo-txt/v1" "scope=atlas" "path=/"'
    )
    parsed = parse_avahi_line(line)
    assert parsed is not None
    assert parsed["id"] == "simmap"
    assert parsed["title"] == "SimMap Atlas"
    assert parsed["url"] == "http://t460s.local:7027/"
    assert parsed["schemas"] == ["atlas.todo-txt/v1"]
    assert parsed["scope"] == "atlas"
    assert parsed["source"] == "avahi"

    # Non-resolved IPv6 / '+' browse lines are ignored cleanly
    assert parse_avahi_line("+;eth0;IPv6;SimMap;_porphyrin._tcp;local") is None


def test_live_http_sse_server_and_cli(capsys) -> None:
    st = BusState()
    srv = PorphyrinServer(("127.0.0.1", 0), st)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    try:
        # 1. Console HTML & client.js
        code, hdrs, html_bytes = _http_req(f"{base}/")
        assert code == 200
        console_html = html_bytes.decode("utf-8")
        assert "porphyrin-bus" in console_html
        assert "wizard-rail" in console_html
        assert "wizard-art" in console_html
        assert 'id="dither4"' in console_html
        assert "pendingState" in console_html
        assert "focusout" in console_html
        assert hdrs.get("access-control-allow-origin") == "*"

        code, _, js_bytes = _http_req(f"{base}/client.js")
        assert code == 200
        js_src = js_bytes.decode("utf-8")
        assert js_src == render_client_js()
        assert "EventSource" in js_src
        assert "porphyrin:command" in js_src
        for marker in (
            "porphyrin-bus-inbound",
            "ctrl_mode",
            "steer",
            "resolveIncomingUrl",
            "isLanHost",
            "pbusPeersBox",
            "formDirty",
            "new URL(rawHref, window.location.href).href",
        ):
            assert marker in js_src

        # 2. CORS preflight + PNA header
        code, opt_hdrs, _ = _http_req(f"{base}/command", method="OPTIONS")
        assert code == 204
        assert opt_hdrs.get("access-control-allow-private-network") == "true"

        # 3. Connect real SSE stream in background thread
        sse_lines: list[str] = []
        sse_ready = threading.Event()
        got_cmd = threading.Event()

        def _read_sse() -> None:
            with urlopen(f"{base}/events", timeout=5.0) as resp:
                sse_ready.set()
                while True:
                    raw = resp.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    sse_lines.append(line)
                    if '"type": "navigate"' in line:
                        got_cmd.set()
                        break

        sse_thread = threading.Thread(target=_read_sse, daemon=True)
        sse_thread.start()
        assert sse_ready.wait(timeout=2.0)

        # 4. Head announce, role assign, service registration, and CLI commands
        code, _, _ = _http_req(
            f"{base}/announce",
            method="POST",
            body={"client_id": "head-a", "label": "Tablet", "role": "controller", "group": "desk"},
        )
        assert code == 200

        code, _, role_resp = _http_req(
            f"{base}/heads/head-a/role",
            method="POST",
            body={"role": "display", "group": "desk"},
        )
        assert code == 200
        assert json.loads(role_resp.decode("utf-8"))["head"]["role"] == "display"

        assert cli_main(["register", "nice-plan", "http://127.0.0.1:7028/", "--schemas", "atlas.todo-txt/v1", "--bus", base]) == 0
        capsys.readouterr()

        assert cli_main(["status", "--json", "--bus", base]) == 0
        cli_st = json.loads(capsys.readouterr().out)
        assert len(cli_st["heads"]) == 1
        assert cli_st["services"][0]["id"] == "nice-plan"

        # 5. Send live navigate command over CLI and assert SSE stream delivers it
        assert cli_main(["send", "http://t460s.local:7026/dev/TODO.txt", "--group", "desk", "--bus", base]) == 0
        capsys.readouterr()
        assert got_cmd.wait(timeout=2.0)
        assert any("event: state" in ln for ln in sse_lines)
        assert any("event: command" in ln for ln in sse_lines)

        # 6. Reject unsafe URL commands cleanly
        with pytest.raises(HTTPError) as exc_info:
            _http_req(f"{base}/command", method="POST", body={"type": "navigate", "url": "javascript:alert(1)"})
        assert exc_info.value.code == 400

        # 7. Delete service
        code, _, _ = _http_req(f"{base}/services/nice-plan", method="DELETE")
        assert code == 200
        sse_thread.join(timeout=2.0)
    finally:
        srv.shutdown()
        srv.server_close()
        srv_thread.join(timeout=2.0)


def test_cli_version_output(capsys, monkeypatch) -> None:
    with pytest.raises(SystemExit) as exc:
        cli_main(["-V"])
    assert exc.value.code == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith(f"porphyrin-bus {__version__} (v0.1.0")

    monkeypatch.setattr(cli_mod, "__version__", "0.1.1")
    assert cli_mod.format_version() == "0.1.1"
