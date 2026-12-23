[中文](README.md) | **English**

# NanoPi-Bypass-Router-Kit

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/MightyNight/NanoPi-Bypass-Router-Kit)](https://github.com/MightyNight/NanoPi-Bypass-Router-Kit/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-NanoPi%20ARMv8%20%7C%20DietPi%20Bookworm-blue)](#supported-boards)

A **lightweight, zero-Docker, beginner-friendly** DietPi flashing and one-command bypass router kit designed for **FriendlyElec NanoPi NEO3 (RK3328 / 2GB RAM)**, with simple ARMv8 board-table support for `NEO2 / R2S / R3S / R4S / R5C / R5S / R6C / R6S`.

---

## 💡 Why This Project

Most homelab bypass-router guides either require heavy OpenWrt firmware images or stack Docker on top of `iptables`, which wastes RAM on 2GB ARM64 boards and frequently conflicts with `nftables` and `Tailscale`.

This kit keeps only the leanest, most reliable native stack:

- **100% Native, Zero Docker**: `mihomo`, `nftables`, `tailscale`, and `etherwake` run directly under `systemd` (~210–260 MB RAM resident) with `RAMlog` + `ZRAM` enabled to protect your TF card.
- **Safety-First Flashing (`flash.py`)**: Official DietPi download + SHA-256 check → zero first/last 16 MiB → streaming decompression write → cold read-back SHA-256 verification → unattended `dietpi.txt` pre-seeding (static IP, DHCP off, OpenSSH pubkey).
- **Real-IP Country Locking**: Probes each subscription node's actual exit country inside an isolated loopback `mihomo` instance (no downtime, works even when node names lack region labels), hot-reloads via API on a daily `systemd timer`, and rolls back automatically on failure.

---

## ✨ Features

- **Cross-Platform Safe Flasher (`flash.py`)**: Windows & Linux; USB-only safety guard with mandatory `YES` confirmation prompt.
- **One-Command Native Installer (`setup-router.sh`)**: Installs latest `mihomo` + `zashboard` UI (`http://<LAN_IP>:9090/ui/`) + `nftables` TPROXY + optional `tailscale` subnet router + `etherwake`.
- **Tailscale-Friendly `nftables`**: Scoped table recreate (no global `flush ruleset`), bypasses LAN, Tailscale (`100.64.0.0/10`), multicast, and `mark 255`, with automatic Tailscale → LAN `masquerade`.
- **DNS + Traffic Ad-Blocking**: `geosite:category-ads-all` in both `fake-ip-filter` and `REJECT` rules, bypassing `*.local`, `*.ts.net`, NTP, and smart-home domains.
- **Automated Subscription Refresh (`scripts/update-mihomo-sub.py`)**: Lock to any ISO country code (`JP`, `US`, `SG`, ...) or `ALL`, with `mihomo -t` validation and safe fallback.

---

## 🖥️ Supported Boards

| Board | `--board` | Status | Notes |
| :--- | :---: | :---: | :--- |
| **NanoPi NEO3** | `neo3` (default) | ✅ **Hardware verified** | RK3328 / 2GB / Single GbE |
| NanoPi NEO2 | `neo2` | ⚙️ Compatible | Single-LAN ARMv8 DietPi Bookworm |
| NanoPi R2S / R3S / R4S / R5C / R5S / R6C / R6S | `r2s`–`r6s` | ⚙️ Bypass mode compatible | Multi-NIC boards default to `LAN_IFACE=eth0` |

---

## 🚀 Quick Start (3 Steps)

### Requirements
- A genuine **16GB–64GB** TF card + USB card reader
- Dedicated **5V / 2A–3A** power supply
- **Python 3.10+** on your workstation (zero external packages needed)
- Optional Clash/Mihomo subscription URL

### 1. Clone & Configure

```bash
git clone https://github.com/MightyNight/NanoPi-Bypass-Router-Kit.git
cd NanoPi-Bypass-Router-Kit
cp deploy.env.example deploy.env
```

Edit `deploy.env` (`deploy.env` is gitignored).

### 2. Flash TF Card Safely

```bash
# List USB disks first
python flash.py --list

# Windows (Run as Administrator)
python flash.py --disk 1

# Linux
sudo python3 flash.py --disk /dev/sdb
```

Eject safely, insert into NanoPi, plug Ethernet directly into your main router LAN port, and power on.

### 3. Deploy Bypass Router

```bash
ssh root@192.168.1.2
git clone https://github.com/MightyNight/NanoPi-Bypass-Router-Kit.git
cd NanoPi-Bypass-Router-Kit
cp deploy.env.example deploy.env
bash setup-router.sh
```

- **Dashboard**: `http://<LAN_IP>:9090/ui/`
- **Mixed Proxy**: `<LAN_IP>:7890`
- **DNS / Ad-Block**: `<LAN_IP>:53`

---

## 📱 Single-Device Bypass Setup

Keep DHCP unchanged on your main router. On any single device you want routed through NanoPi, set static **Gateway** and **DNS** to `<LAN_IP>` (e.g., `192.168.1.2`). Switch back to DHCP anytime to restore direct routing.

---

## 🔄 Update Check

```bash
node scripts/check-update.mjs --force --verbose   # check for updates
node scripts/check-update.mjs --apply             # fast-forward git update
DISABLE_UPDATE_CHECK=1 node scripts/check-update.mjs
```

---

## Troubleshooting

See [docs/troubleshooting.md](docs/troubleshooting.md) for real-world notes (Windows FAT auto-mount during read-back, DietPi first-boot mirror checks, `nftables` + Tailscale coexistence, regionless subscription probing, and USB enclosure UAS quirks).

## License

[MIT License](LICENSE). Bundles no proxy nodes or subscriptions.
