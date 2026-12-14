"""Thread-safe presence, service discovery, and command pub/sub state."""

from __future__ import annotations

from dataclasses import dataclass, field
import queue
import threading
import time
from typing import Any
from urllib.parse import urlparse

VALID_ROLES = frozenset({"solo", "controller", "display", "mirror"})
VALID_SCOPES = frozenset({"atlas", "resource", "dir", "any"})
DEFAULT_HEAD_TTL = 45.0
DEFAULT_SERVICE_TTL = 90.0


def is_safe_target_url(url: str) -> bool:
    """Allow http://, https://, or root-relative / paths; reject javascript:/data:/file:."""
    raw = str(url or "").strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return False
    if raw.startswith("/") and not raw.startswith("//"):
        return True
    parsed = urlparse(raw)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


@dataclass
class Head:
    """One connected browser tab/window/kiosk head."""

    client_id: str
    label: str
    role: str = "solo"
    group: str = "default"
    app: str = ""
    url: str = ""
    title: str = ""
    touch: bool = False
    viewport: str = ""
    ttl: float = DEFAULT_HEAD_TTL
    last_seen: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_id": self.client_id,
            "label": self.label,
            "role": self.role,
            "group": self.group,
            "app": self.app,
            "url": self.url,
            "title": self.title,
            "touch": self.touch,
            "viewport": self.viewport,
            "ttl": self.ttl,
            "last_seen": self.last_seen,
        }


@dataclass
class Service:
    """One registered or Zeroconf-discovered viewer/service endpoint."""

    id: str
    title: str
    url: str
    description: str = ""
    schemas: tuple[str, ...] = ()
    scope: str = "atlas"
    source: str = "http"
    ttl: float = DEFAULT_SERVICE_TTL
    last_seen: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "url": self.url,
            "description": self.description,
            "schemas": list(self.schemas),
            "scope": self.scope,
            "source": self.source,
            "ttl": self.ttl,
            "last_seen": self.last_seen,
        }


def _normalize_schemas(raw: Any) -> tuple[str, ...]:
    if not raw:
        return ()
    if isinstance(raw, str):
        return tuple(s.strip() for s in raw.split(",") if s.strip())
    if isinstance(raw, (list, tuple)):
        return tuple(str(s).strip() for s in raw if str(s).strip())
    raise ValueError("schemas must be a string or list of strings")


class BusState:
    """In-memory state store with bounded per-subscriber SSE queues."""

    def __init__(self, *, max_queue_size: int = 128) -> None:
        self._lock = threading.Lock()
        self._heads: dict[str, Head] = {}
        self._services: dict[str, Service] = {}
        self._subscribers: set[queue.Queue[tuple[str, dict[str, Any]]]] = set()
        self._seq = 0
        self._max_queue_size = max_queue_size

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=self._max_queue_size)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def _broadcast_locked(self, event_name: str, payload: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
            try:
                q.put_nowait((event_name, payload))
            except queue.Full:
                pass

    def _snapshot_locked(self, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        heads = sorted(
            (h.to_dict() for h in self._heads.values()),
            key=lambda h: (str(h["group"]).lower(), str(h["label"]).lower(), str(h["client_id"])),
        )
        services = sorted(
            (s.to_dict() for s in self._services.values()),
            key=lambda s: (str(s["scope"]), str(s["title"]).lower(), str(s["id"])),
        )
        return {
            "heads": heads,
            "services": services,
            "seq": self._seq,
            "ts": ts,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def prune_expired(self, now: float | None = None) -> bool:
        cur = time.time() if now is None else now
        changed = False
        with self._lock:
            dead_heads = [
                cid
                for cid, h in self._heads.items()
                if h.ttl > 0 and (cur - h.last_seen) > h.ttl
            ]
            for cid in dead_heads:
                del self._heads[cid]
                changed = True

            dead_svcs = [
                sid
                for sid, s in self._services.items()
                if s.ttl > 0 and (cur - s.last_seen) > s.ttl
            ]
            for sid in dead_svcs:
                del self._services[sid]
                changed = True

            if changed:
                self._seq += 1
                self._broadcast_locked("state", self._snapshot_locked(cur))
        return changed

    def upsert_head(self, data: dict[str, Any], *, now: float | None = None) -> Head:
        if not isinstance(data, dict):
            raise ValueError("Head payload must be a JSON object")
        cid = str(data.get("client_id") or "").strip()
        if not cid:
            raise ValueError("Head payload is missing 'client_id'")

        raw_role = str(data.get("role") or "solo").strip().lower()
        role = raw_role if raw_role in VALID_ROLES else "solo"
        group = str(data.get("group") or "default").strip() or "default"
        label = str(data.get("label") or cid).strip() or cid
        app = str(data.get("app") or "").strip()
        raw_url = str(data.get("url") or "").strip()
        url = raw_url if is_safe_target_url(raw_url) else ""
        title = str(data.get("title") or "").strip()
        touch = bool(data.get("touch", False))
        viewport = str(data.get("viewport") or "").strip()
        ttl_raw = data.get("ttl", DEFAULT_HEAD_TTL)
        ttl = max(0.0, float(ttl_raw)) if ttl_raw is not None else DEFAULT_HEAD_TTL
        cur = time.time() if now is None else now

        head = Head(
            client_id=cid,
            label=label,
            role=role,
            group=group,
            app=app,
            url=url,
            title=title,
            touch=touch,
            viewport=viewport,
            ttl=ttl,
            last_seen=cur,
        )
        with self._lock:
            self._heads[cid] = head
            self._seq += 1
            self._broadcast_locked("state", self._snapshot_locked(cur))
        return head

    def remove_head(self, client_id: str) -> bool:
        cid = str(client_id or "").strip()
        if not cid:
            return False
        with self._lock:
            if cid not in self._heads:
                return False
            del self._heads[cid]
            self._seq += 1
            self._broadcast_locked("state", self._snapshot_locked())
        return True

    def assign_head(
        self,
        client_id: str,
        *,
        role: str | None = None,
        group: str | None = None,
        label: str | None = None,
    ) -> Head | None:
        cid = str(client_id or "").strip()
        if not cid:
            return None
        with self._lock:
            head = self._heads.get(cid)
            if head is None:
                return None
            if role is not None:
                norm_role = str(role).strip().lower()
                if norm_role not in VALID_ROLES:
                    raise ValueError(f"Invalid role {role!r} (expected one of {sorted(VALID_ROLES)})")
                head.role = norm_role
            if group is not None:
                head.group = str(group).strip() or "default"
            if label is not None:
                head.label = str(label).strip() or head.client_id
            now = time.time()
            head.last_seen = now
            self._seq += 1
            cmd = {
                "type": "role_assign",
                "target_id": cid,
                "role": head.role,
                "group": head.group,
                "label": head.label,
                "seq": self._seq,
                "ts": now,
            }
            self._broadcast_locked("state", self._snapshot_locked(now))
            self._broadcast_locked("command", cmd)
            return Head(**head.to_dict())

    def upsert_service(self, data: dict[str, Any], *, now: float | None = None) -> Service:
        if not isinstance(data, dict):
            raise ValueError("Service payload must be a JSON object")
        sid = str(data.get("id") or "").strip()
        if not sid:
            raise ValueError("Service payload is missing 'id'")
        url = str(data.get("url") or "").strip()
        if not is_safe_target_url(url):
            raise ValueError(f"Service {sid!r} has invalid or unsafe url: {url!r}")
        title = str(data.get("title") or sid).strip() or sid
        description = str(data.get("description") or "").strip()
        schemas = _normalize_schemas(data.get("schemas"))
        scope = str(data.get("scope") or ("resource" if schemas else "atlas")).strip().lower()
        if scope not in VALID_SCOPES:
            raise ValueError(f"Invalid scope {scope!r} (expected one of {sorted(VALID_SCOPES)})")
        source = str(data.get("source") or "http").strip() or "http"
        ttl_raw = data.get("ttl", DEFAULT_SERVICE_TTL)
        ttl = max(0.0, float(ttl_raw)) if ttl_raw is not None else DEFAULT_SERVICE_TTL
        cur = time.time() if now is None else now

        svc = Service(
            id=sid,
            title=title,
            url=url,
            description=description,
            schemas=schemas,
            scope=scope,
            source=source,
            ttl=ttl,
            last_seen=cur,
        )
        with self._lock:
            self._services[sid] = svc
            self._seq += 1
            self._broadcast_locked("state", self._snapshot_locked(cur))
        return svc

    def remove_service(self, service_id: str) -> bool:
        sid = str(service_id or "").strip()
        if not sid:
            return False
        with self._lock:
            if sid not in self._services:
                return False
            del self._services[sid]
            self._seq += 1
            self._broadcast_locked("state", self._snapshot_locked())
        return True

    def replace_avahi_services(self, services: list[dict[str, Any]], *, now: float | None = None) -> None:
        cur = time.time() if now is None else now
        incoming: dict[str, Service] = {}
        for item in services:
            sid = str(item.get("id") or "").strip()
            url = str(item.get("url") or "").strip()
            if not sid or not is_safe_target_url(url):
                continue
            schemas = _normalize_schemas(item.get("schemas"))
            scope = str(item.get("scope") or ("resource" if schemas else "atlas")).strip().lower()
            if scope not in VALID_SCOPES:
                scope = "atlas"
            incoming[sid] = Service(
                id=sid,
                title=str(item.get("title") or sid).strip() or sid,
                url=url,
                description=str(item.get("description") or "").strip(),
                schemas=schemas,
                scope=scope,
                source="avahi",
                ttl=0.0,
                last_seen=cur,
            )

        def _sig(s: Service) -> tuple[Any, ...]:
            return (s.id, s.title, s.url, s.description, s.schemas, s.scope)

        with self._lock:
            old_avahi = {k: _sig(v) for k, v in self._services.items() if v.source == "avahi"}
            new_avahi = {k: _sig(v) for k, v in incoming.items()}
            if old_avahi == new_avahi:
                return
            for k in list(old_avahi):
                del self._services[k]
            self._services.update(incoming)
            self._seq += 1
            self._broadcast_locked("state", self._snapshot_locked(cur))

    def publish_command(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("Command payload must be a JSON object")
        cmd_type = str(data.get("type") or "").strip()
        if not cmd_type:
            raise ValueError("Command payload is missing 'type'")

        url = str(data.get("url") or "").strip()
        if cmd_type == "navigate" and not is_safe_target_url(url):
            raise ValueError(f"Unsafe or missing navigate url: {url!r}")

        cmd = dict(data)
        cmd["type"] = cmd_type
        if url:
            cmd["url"] = url
        now = time.time()
        with self._lock:
            self._seq += 1
            cmd["seq"] = self._seq
            cmd["ts"] = now
            self._broadcast_locked("command", cmd)
        return cmd
