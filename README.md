![porphyrin-bus logo](assets/porphyrin-bus-logo.svg)

# porphyrin-bus

Zero-dependency LAN HTTP + SSE pub/sub hub and Avahi Zeroconf bridge connecting multiple browser heads (`solo`, `controller`, `display`, `mirror`) across local viewers (`doc-atlas`, `atlas-simmap`, `nice-plan`, etc.).

## Quick Start

Start the hub (with optional Avahi watching + mDNS self-advertisement):

```bash
PYTHONPATH=src/py python3 -m porphyrin_bus.cli serve --port 7025 --avahi --advertise
```

Open `http://t460s.local:7025/` (or `http://<lan-ip>:7025/`) for the Ring Console, or point kiosk / tablet / desktop browsers with query bootstrapping:

```text
http://t460s.local:7026/?pbus_role=display&pbus_group=bench&pbus_label=Overhead
http://t460s.local:7026/?pbus_role=controller&pbus_mode=steer&pbus_group=bench&pbus_label=Tablet
http://192.168.1.10:7026/?pbus_role=mirror&pbus_group=bench&pbus_label=Chromebook
```

For `Atlasfile.yaml`:

```yaml
bus: ":7025"
```

Using host-relative `":7025"` loads `client.js` from whichever hostname or LAN IP the browser used to reach `doc-atlas`, so non-`.local` clients (such as Wi-Fi Chromebooks or phones) connect automatically. Full URLs such as `"http://t460s.local:7025"` also work.

## Project status and functional description

A deployment has one central memory presence (the *daemon*), that serves a Ring Console interface for administration as well as the `client.js` script that connects and sets it up on the bus.
The bootstrap involves workspacing several same-schema HTTP viewers called "head" (ie. launching same site at each desired node), with an identity, group, and one of the four multihead roles.

Atlas is the only current third-party, but PBus design is intended to be schema agnostic. See TODO.txt on schema adaption.

## Roles

- **`solo`** — ignores inbound bus navigation; never pushes its own navigation.
- **`display`** — passive receiver that opens URLs pushed to its group (or addressed directly to its `client_id`).
- **`mirror`** — bidirectional peer: follows group navigation and broadcasts its own navigation back to the group (with loop prevention).
- **`controller`** — drives group heads: choose `Follow` (navigate locally + broadcast link clicks) or `Steer` (intercept link clicks and send them to the group while keeping the controller page open).

## CLI

- `porphyrin-bus serve [--host 0.0.0.0] [--port 7025] [--avahi] [--advertise] [--service id=url]`
- `porphyrin-bus status [--bus http://127.0.0.1:7025] [--json]`
- `porphyrin-bus send <url> [--group default] [--to <client_id>]`
- `porphyrin-bus register <id> <url> [--scope atlas|resource|dir|any] [--schemas ...] [--ttl 0]`

## Screenshots

Local HTTP/SSE bus in action. Ring Console:
![Porphyrin v0.1.0 Ring Console light/dark](https://github.com/dotmpe/porphyrin-bus/releases/download/v0.1.0/porphyrin-v0_1_0-ring_console_split.png)

- [Porphyrin v0.1.0 Ring Console light](https://github.com/dotmpe/porphyrin-bus/releases/download/v0.1.0/porphyrin-v0_1_0-ring_console_light.png)
- [Porphyrin v0.1.0 Ring Console dark](https://github.com/dotmpe/porphyrin-bus/releases/download/v0.1.0/porphyrin-v0_1_0-ring_console_dark.png)
- [Client example running in Doc-Atlas](https://github.com/dotmpe/porphyrin-bus/releases/download/v0.1.0/porphyrin-v0_1_0-client_dark.png)
