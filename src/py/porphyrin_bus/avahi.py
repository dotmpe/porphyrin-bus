"""Avahi mDNS / DNS-SD bridge for discovering and advertising viewer services."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import threading
from typing import Any

from .state import BusState


def parse_avahi_txt(raw_txt: str) -> dict[str, str]:
    """Parse quoted Avahi TXT key=value strings into a dict."""
    raw = str(raw_txt or "").strip()
    if not raw:
        return {}
    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    out: dict[str, str] = {}
    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_avahi_line(line: str) -> dict[str, Any] | None:
    """Parse one `avahi-browse -rtpk` resolved line into a service dict."""
    parts = line.rstrip("\r\n").split(";", 9)
    if len(parts) < 9 or parts[0] != "=":
        return None
    if parts[2] != "IPv4":
        return None

    svc_name = parts[3].replace("\\032", " ").strip()
    host = parts[6].strip() or parts[7].strip()
    port = parts[8].strip()
    if not host or not port:
        return None

    txt = parse_avahi_txt(parts[9] if len(parts) > 9 else "")
    explicit_url = txt.get("url", "").strip()
    if explicit_url:
        url = explicit_url
    else:
        scheme = txt.get("scheme", "http").strip() or "http"
        path = txt.get("path", "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        url = f"{scheme}://{host}:{port}{path}"

    sid = txt.get("id") or f"avahi:{svc_name}"
    title = txt.get("title") or svc_name or sid
    description = txt.get("description", "")
    schemas = [s.strip() for s in txt.get("schemas", "").split(",") if s.strip()]
    scope = txt.get("scope") or ("resource" if schemas else "atlas")

    return {
        "id": sid,
        "title": title,
        "url": url,
        "description": description,
        "schemas": schemas,
        "scope": scope,
        "source": "avahi",
        "ttl": 0.0,
    }


def browse_avahi_once(service_type: str = "_porphyrin._tcp", *, timeout: float = 3.0) -> list[dict[str, Any]]:
    """Run `avahi-browse -rtpk <service_type>` once; return [] cleanly if unavailable."""
    exe = shutil.which("avahi-browse")
    if not exe:
        return []
    try:
        proc = subprocess.run(
            [exe, "-rtpk", service_type],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []

    by_id: dict[str, dict[str, Any]] = {}
    for ln in proc.stdout.splitlines():
        parsed = parse_avahi_line(ln)
        if parsed:
            by_id[str(parsed["id"])] = parsed
    return list(by_id.values())


class AvahiWatcher:
    """Background poller syncing `_porphyrin._tcp` Avahi discoveries into BusState."""

    def __init__(
        self,
        state: BusState,
        *,
        service_type: str = "_porphyrin._tcp",
        interval: float = 15.0,
    ) -> None:
        self.state = state
        self.service_type = service_type
        self.interval = max(2.0, float(interval))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="porphyrin-avahi", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            services = browse_avahi_once(self.service_type)
            self.state.replace_avahi_services(services)
            self._stop.wait(self.interval)


class AvahiPublisher:
    """Optional wrapper around `avahi-publish-service` advertising this bus."""

    def __init__(
        self,
        *,
        name: str = "porphyrin-bus",
        service_type: str = "_porphyrin._tcp",
        port: int = 7025,
        txt_records: tuple[str, ...] = (),
    ) -> None:
        self.name = name
        self.service_type = service_type
        self.port = int(port)
        self.txt_records = txt_records
        self._proc: subprocess.Popen[bytes] | None = None

    def start(self) -> bool:
        exe = shutil.which("avahi-publish-service")
        if not exe:
            return False
        cmd = [exe, self.name, self.service_type, str(self.port), *self.txt_records]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except OSError:
            self._proc = None
            return False

    def stop(self) -> None:
        if self._proc is None or self._proc.poll() is not None:
            return
        self._proc.terminate()
        try:
            self._proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
