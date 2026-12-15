"""Command-line entrypoint for porphyrin-bus."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__
from .avahi import AvahiPublisher, AvahiWatcher
from .server import PorphyrinServer
from .state import BusState


DEFAULT_BUS_URL = "http://127.0.0.1:7025"


def _git_describe() -> str | None:
    """Return `git describe` output for dev builds inside a git checkout."""
    if "dev" not in __version__:
        return None
    pkg_file = Path(__file__).resolve()
    if len(pkg_file.parents) <= 3:
        return None
    repo_root = pkg_file.parents[3]
    if not ((repo_root / ".git").exists() and (repo_root / "pyproject.toml").exists()):
        return None
    try:
        res = subprocess.run(
            ["git", "describe", "--tags", "--dirty", "--always"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() or None


def format_version() -> str:
    """Format the CLI version string, appending git describe on dev checkouts."""
    desc = _git_describe()
    return f"{__version__} ({desc})" if desc else __version__


class _VersionAction(argparse.Action):
    """Argparse action that computes the version string lazily on -V/--version."""

    def __init__(
        self,
        option_strings: list[str],
        dest: str = argparse.SUPPRESS,
        default: str = argparse.SUPPRESS,
        help: str = "show program's version number and exit",
    ) -> None:
        super().__init__(option_strings=option_strings, dest=dest, default=default, nargs=0, help=help)

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        print(f"{parser.prog} {format_version()}")
        parser.exit()


def _http_json(url: str, *, method: str = "GET", body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Failed to connect to {url}: {exc.reason}") from exc


def _cmd_serve(args: argparse.Namespace) -> int:
    state = BusState()
    for spec in args.service:
        if "=" not in spec:
            raise ValueError(f"--service must be ID=URL (got {spec!r})")
        sid, url = spec.split("=", 1)
        state.upsert_service({"id": sid.strip(), "title": sid.strip(), "url": url.strip(), "ttl": 0.0})

    server = PorphyrinServer((args.host, args.port), state)
    actual_host, actual_port = server.server_address[:2]

    stop_reaper = threading.Event()

    def _reaper() -> None:
        while not stop_reaper.wait(10.0):
            state.prune_expired()

    reaper_thread = threading.Thread(target=_reaper, name="porphyrin-reaper", daemon=True)
    reaper_thread.start()

    watcher: AvahiWatcher | None = None
    if args.avahi:
        watcher = AvahiWatcher(state, service_type=args.avahi_type)
        watcher.start()

    publisher: AvahiPublisher | None = None
    if args.advertise:
        publisher = AvahiPublisher(service_type=args.avahi_type, port=actual_port)
        publisher.start()

    print(f"porphyrin-bus listening on http://{actual_host}:{actual_port} (console & /client.js)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_reaper.set()
        if publisher is not None:
            publisher.stop()
        if watcher is not None:
            watcher.stop()
        server.shutdown()
        server.server_close()
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    bus = args.bus.rstrip("/")
    st = _http_json(f"{bus}/state")
    if args.json:
        print(json.dumps(st, indent=2))
        return 0

    heads = st.get("heads", [])
    svcs = st.get("services", [])
    print(f"porphyrin-bus {bus}  seq={st.get('seq', 0)}  heads={len(heads)}  services={len(svcs)}")
    for h in heads:
        print(f"  head  {h['client_id']}  role={h['role']}  group={h['group']}  label={h['label']}  {h.get('url') or ''}")
    for s in svcs:
        print(f"  svc   {s['id']}  scope={s['scope']}  [{s['source']}]  {s['url']}")
    return 0


def _cmd_send(args: argparse.Namespace) -> int:
    bus = args.bus.rstrip("/")
    payload: dict[str, Any] = {"type": "navigate", "url": args.url, "group": args.group}
    if args.to:
        payload["target_id"] = args.to
    res = _http_json(f"{bus}/command", method="POST", body=payload)
    print(json.dumps(res, indent=2))
    return 0


def _cmd_register(args: argparse.Namespace) -> int:
    bus = args.bus.rstrip("/")
    schemas = [s.strip() for s in args.schemas.split(",") if s.strip()] if args.schemas else []
    payload = {
        "id": args.id,
        "title": args.title or args.id,
        "url": args.url,
        "description": args.description,
        "schemas": schemas,
        "scope": args.scope,
        "ttl": args.ttl,
    }
    res = _http_json(f"{bus}/services", method="POST", body=payload)
    print(json.dumps(res, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="porphyrin-bus",
        description="Lightweight LAN HTTP+SSE hub and Zeroconf bridge for multi-head browser viewers",
    )
    parser.add_argument("-V", "--version", action=_VersionAction)

    sub = parser.add_subparsers(dest="command", required=True)

    p_srv = sub.add_parser("serve", help="Run the HTTP+SSE hub and Ring Console")
    p_srv.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    p_srv.add_argument("--port", type=int, default=7025, help="Bind port (default: 7025)")
    p_srv.add_argument("--avahi", action="store_true", help="Poll `avahi-browse` for _porphyrin._tcp services")
    p_srv.add_argument("--avahi-type", default="_porphyrin._tcp", help="DNS-SD service type to watch/advertise")
    p_srv.add_argument("--advertise", action="store_true", help="Publish hub via `avahi-publish-service`")
    p_srv.add_argument("--service", action="append", default=[], help="Pre-seed service as ID=URL (repeatable)")
    p_srv.set_defaults(func=_cmd_serve)

    p_st = sub.add_parser("status", help="Inspect connected heads and registered services")
    p_st.add_argument("--bus", default=DEFAULT_BUS_URL)
    p_st.add_argument("--json", action="store_true")
    p_st.set_defaults(func=_cmd_status)

    p_send = sub.add_parser("send", help="Push a navigate URL command to a head or group")
    p_send.add_argument("url", help="Target URL (http://, https://, or /path)")
    p_send.add_argument("--bus", default=DEFAULT_BUS_URL)
    p_send.add_argument("--to", default=None, help="Target client_id (defaults to matching group)")
    p_send.add_argument("--group", default="default", help="Target group name")
    p_send.set_defaults(func=_cmd_send)

    p_reg = sub.add_parser("register", help="Register a viewer service on the bus")
    p_reg.add_argument("id")
    p_reg.add_argument("url")
    p_reg.add_argument("--title", default=None)
    p_reg.add_argument("--description", default="")
    p_reg.add_argument("--schemas", default="", help="Comma-separated schema IDs")
    p_reg.add_argument("--scope", choices=["atlas", "resource", "dir", "any"], default="atlas")
    p_reg.add_argument("--ttl", type=float, default=0.0, help="TTL in seconds (0 = pinned)")
    p_reg.add_argument("--bus", default=DEFAULT_BUS_URL)
    p_reg.set_defaults(func=_cmd_register)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"porphyrin-bus error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
