# Changelog

All notable changes to `porphyrin-bus` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-14

First version of codename Porphyrin Bus, a LAN website ring navigation bus.

### Added

- Zero-dependency Python 3.11+ LAN HTTP + Server-Sent Events (SSE) hub (`porphyrin-bus serve`) with in-memory presence, head groups, and `/events`, `/announce`, `/leave`, `/command`, `/heads/<id>/role`, `/services`, `/state`, and `/client.js` endpoints.
- Optional Avahi Zeroconf integration (`--avahi` `_http._tcp` service watcher, `--advertise` mDNS self-advertisement, and static `--service id=url` registrations).
- Embeddable browser client (`/client.js`) with a floating status pill, `sessionStorage`/`localStorage` persistence, URL query bootstrapping (`pbus_role`, `pbus_mode`, `pbus_group`, `pbus_label`), and non-clobbering SSE updates while editing head metadata.
- Multi-head roles: `solo`, `display`, `mirror` (bidirectional auto-follow with inbound loop guard), and `controller` (`Follow` vs `Steer` link interception).
- Host-agnostic LAN URL rewriting so `.local` mDNS heads and IP-addressed Wi-Fi clients interoperate cleanly across `doc-atlas` `bus: ":7025"` configurations.
- Built-in Ring Console (`GET /`) with a classic vertical sidebar SVG illustration, live head/role/group editor, service directory, and URL push controls.
- CLI commands (`serve`, `status`, `send`, `register`) and adaptive light/dark SVG logo ([`assets/porphyrin-bus-logo.svg`](assets/porphyrin-bus-logo.svg)).
