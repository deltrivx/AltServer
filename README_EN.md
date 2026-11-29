<div align="center">

<img src="assets/logo.svg" alt="AltServer Logo" width="128" />

# AltServer

[![Debian](https://img.shields.io/badge/Debian-bookworm-A81D33.svg)](https://www.debian.org/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)
[![GHCR](https://img.shields.io/badge/GHCR-ghcr.io%2Fdeltrivx%2Faltserver-24292F.svg)](https://github.com/deltrivx/AltServer/pkgs/container/altserver)

**All-in-one sideloading container for iOS — AltServer + netmuxd + Anisette v3 + Avahi**

[中文](README.md) | English

</div>

## Overview

AltServer bundles every component required for iOS sideloading / re-signing into a single image:

| Component | Role |
| --- | --- |
| AltServer-Linux | Sideload & refresh core (NyaMisty release binary) |
| netmuxd | usbmux over TCP, replacing USB passthrough |
| Anisette v3 | AOSKit data provider, built in and bound to `127.0.0.1:6969` |
| Avahi + D-Bus | mDNS discovery so devices can find the server |

Images are built in GitHub Actions and pushed to GHCR; nothing is built locally.

## Features

- **No USB passthrough** — no `privileged`, no `/dev/bus/usb` mapping, pure network sideloading
- **Single container** — Anisette v3 runs internally, never exposed publicly
- **Host network ready** — mDNS broadcast and direct device connectivity for NAS/Unraid
- **Strict Unraid template** — `unraid/my-AltServer.xml` is a Container v2 spec template
- **Cloud build** — multi-stage libimobiledevice compilation with layer caching

## Quick start

```bash
docker run -d \
  --name AltServer \
  --network host \
  --restart unless-stopped \
  -e TZ=Asia/Shanghai \
  -v /mnt/user/appdata/altserver/ipa:/app/ipa \
  -v /mnt/user/appdata/altserver/data:/app/data \
  -v /mnt/user/appdata/altserver/log:/app/log \
  ghcr.io/deltrivx/altserver:latest
```

## Usage

```bash
docker exec -it AltServer alt-devices   # discovered devices
docker exec -it AltServer alt-pair      # pairing status
docker exec -it AltServer alt-install AltStore.ipa you@example.com 'password'
docker exec -it AltServer alt-logs altserver
```

## Ports

| Port | Service | Scope |
| --- | --- | --- |
| 27015/tcp | netmuxd (usbmux over TCP) | LAN |
| 6969/tcp | Anisette v3 | localhost only |

## Build pipeline

`.github/workflows/docker.yml` builds on push to `main`, `v*` tags, or manual dispatch; pushes `ghcr.io/deltrivx/altserver` with `gha` cache, provenance and SBOM. The first push requires a `GHCR_TOKEN` secret with `write:packages`.

## Credits

- [NyaMisty/AltServer-Linux](https://github.com/NyaMisty/AltServer-Linux)
- [jkcoxson/netmuxd](https://github.com/jkcoxson/netmuxd)
- [Dadoum/anisette-v3-server](https://github.com/Dadoum/anisette-v3-server)
- [FacuM/altserver-docker](https://github.com/FacuM/altserver-docker)

## License

MIT
