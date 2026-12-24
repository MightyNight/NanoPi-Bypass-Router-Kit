# Changelog

All notable changes to **NanoPi-Bypass-Router-Kit** will be documented in this file.

## v1.0.1 (2026-12-24)

### 维护更新
- **升级 GitHub Actions 至 Node.js 24 原生版本**：将 `.github/workflows/release.yml` 中的 `actions/checkout` 升级至 `@v7`、`actions/setup-node` 升级至 `@v7`（`node-version: '24'`）、`softprops/action-gh-release` 升级至 `@v3`，消除 Node.js 20 弃用警告。

## v1.0.0 (2026-12-24)

### 首次正式发布
- **轻量化安全烧录工具 (`flash.py`)**：支持自动拉取 DietPi 官方最新 ARMv8 Bookworm 镜像与 SHA-256 校验，默认适配 **NanoPi NEO3**，同时兼容友善 **NEO2 / R2S / R3S / R4S / R5C / R5S / R6C / R6S**；执行首尾 16 MB 清零、流式解压直写、冷回读 SHA-256 校验，并自动预配无人值守 `dietpi.txt`（静态 IP、关闭 DHCP、RAMlog、ZRAM、OpenSSH 公钥）。
- **零 Docker 一键旁路由部署 (`setup-router.sh`)**：原生安装 `mihomo` + `zashboard` 面板 + `nftables` TPROXY（强制绕过 LAN / Tailscale / 组播 / `mark 255`，局部表重载不冲刷 Tailscale 规则）+ `tailscale` 子网路由 + `etherwake` WOL 工具。
- **真实出口 IP 探测与定时自动刷新 (`scripts/update-mihomo-sub.py`)**：隔离回环实例无感探测各节点真实出口国家，支持锁定指定国家（如 `JP`、`US`、`SG`）或 `ALL`，配合 `systemd timer` 每日定时热重载并在校验失败或无可用节点时自动保留/回滚。
- **DNS 层 + 流量层双去广告**：默认集成 `geosite:category-ads-all` 至 `fake-ip-filter` 与 `REJECT` 规则，放行局域网、`*.ts.net`、NTP 与常见智能家居域名。
- **实战避坑指南 (`docs/troubleshooting.md`)**：汇总 Windows 自动挂载改写 FAT 分区、DietPi 首启联网卡死、无地区名订阅筛选、`nftables` 与 Tailscale 共存等实测经验。
- **在线更新检测 (`scripts/check-update.mjs`)**：默认 `notify` 模式，24 小时节流缓存与离线静默降级。
