**中文** | [English](README.en.md)

# NanoPi-Bypass-Router-Kit

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/MightyNight/NanoPi-Bypass-Router-Kit)](https://github.com/MightyNight/NanoPi-Bypass-Router-Kit/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-NanoPi%20ARMv8%20%7C%20DietPi%20Bookworm-blue)](#支持机型)

专为 **NanoPi NEO3（RK3328 / 2GB RAM）** 打造的**轻量化、零 Docker、小白可用**旁路由刷机与一键部署工具包。同时通过单一机型映射表兼容友善 NanoPi `NEO2 / R2S / R3S / R4S / R5C / R5S / R6C / R6S` 等 ARMv8 兄弟机型。

---

## 💡 项目初衷

市面上的软路由方案大多要么是厚重的 OpenWrt 固件全家桶，要么动辄堆叠 Docker + 多层网桥，在 **2GB 内存的小板子（如 NanoPi NEO3）** 上不仅浪费内存，还极易出现 Docker `iptables` 与 `nftables` / `Tailscale` 规则互相打架的问题。

本项目只保留最核心、最稳、小白也能一次跑通的链路：

- **全原生运行，零 Docker**：`mihomo`、`nftables`、`tailscale`、`etherwake` 全部以原生二进制 + `systemd` 守护运行，内存常驻仅约 `210~260 MB`，保留 `RAMlog` + `ZRAM` 延长 TF 卡寿命。
- **把“刷机防翻车”做成工具**：自动下载官方 DietPi 校验 → 首尾 16MB 清零 → 流式写盘 → 冷回读 SHA-256 逐字节复核 → 自动预埋静态 IP 与 SSH 公钥，开机即上线、免接显示器。
- **解决“节点名没写地区怎么锁区”**：通过独立回环临时实例无感探测每个节点的**真实出口 IP 国家**（例如锁定 `JP`），配合 `systemd timer` 每日定时热重载，失败自动回滚。

---

## ✨ 核心特性

- **安全刷机 (`flash.py`)**：支持 Windows / Linux；严格限定 USB 可移动磁盘并强制输入 `YES` 二次确认，杜绝误抹本机硬盘。
- **一键部署 (`setup-router.sh`)**：单命令安装 `mihomo` + `zashboard` 面板（`http://<LAN_IP>:9090/ui/`）+ `nftables` TPROXY + `tailscale` 子网路由 + `etherwake` WOL。
- **零冲突 `nftables`**：使用局部表重建（不做全局 `flush ruleset`），强制绕过局域网、Tailscale (`100.64.0.0/10`)、组播与 `mark 255`，并为 Tailscale → LAN 自动添加 `masquerade`。
- **DNS + 流量双层去广告**：内置 `geosite:category-ads-all` 至 `fake-ip-filter` 与 `REJECT` 规则，放行 `*.local`、`*.ts.net`、NTP 及常见智能家居域名。
- **真实出口锁区与定时刷新 (`scripts/update-mihomo-sub.py`)**：支持 `EXIT_COUNTRY=JP/US/SG/ALL`，零中断 API 热重载，无匹配节点时自动保留上一版可用配置。

---

## 🖥️ 支持机型

| 机型 | 参数 `--board` | 验证状态 | 说明 |
| :--- | :---: | :---: | :--- |
| **NanoPi NEO3** | `neo3`（默认） | ✅ **实机全流程验证** | RK3328 / 2GB / 单千兆网口 |
| NanoPi NEO2 | `neo2` | ⚙️ 架构兼容 | 同为单网口 ARMv8，共用 DietPi Bookworm 镜像 |
| NanoPi R2S / R3S / R4S / R5C / R5S / R6C / R6S | `r2s` / `r3s` / `r4s` / `r5c` / `r5s` / `r6c` / `r6s` | ⚙️ 旁路由模式兼容 | 多网口机型默认使用 `LAN_IFACE=eth0` |

*(为保持精简与小白友好，本工具包专注「单网口旁路由」模式，不引入复杂的多网口桥接/PPPoE 拨号逻辑。)*

---

## 🚀 小白 3 步部署

### 前置要求
- 一张 **16GB~64GB** 正品 TF 卡（建议 A1 / 高耐久卡）+ 读卡器
- **独立 5V / 2A~3A 稳定电源**（勿长期用电脑 USB 口或劣质充电头）
- 本机电脑已安装 **Python 3.10+**（无需额外 `pip` 包）
- 一个可用的 Clash/Mihomo 订阅链接（可选，部署完再填也可以）

### 第 1 步：克隆仓库并填写参数

```bash
git clone https://github.com/MightyNight/NanoPi-Bypass-Router-Kit.git
cd NanoPi-Bypass-Router-Kit
cp deploy.env.example deploy.env
```

编辑 `deploy.env`，通常只需要改这几项（`deploy.env` 已被 `.gitignore` 屏蔽，不会泄露）：

```ini
BOARD=neo3
LAN_SUBNET=192.168.1.0/24
LAN_IP=192.168.1.2        # 部署前确认未被占用
LAN_GATEWAY=192.168.1.1   # 你的主路由 IP
EXIT_COUNTRY=JP           # 填 ALL 则不限地区；填 JP/US/SG 则锁定该国真实出口
SUB_UPDATE_TIME=04:30:00  # 每天定时刷新订阅时间
```

### 第 2 步：安全烧录 TF 卡

> Windows 请以**管理员身份**打开终端，Linux 请加 `sudo`。

```bash
# 1. 先查看接入的 USB 盘号 / 设备路径
python flash.py --list

# 2. 执行安全烧录（自动下载校验官方 DietPi、首尾清零、冷回读 SHA-256、预配 dietpi.txt）
# Windows 示例：
python flash.py --disk 1
# Linux 示例：
sudo python3 flash.py --disk /dev/sdb
```

烧录完成后安全弹出 TF 卡 → 插入 NanoPi → 网线直连主路由 LAN 口 → 通电开机，等待约 1~3 分钟。

### 第 3 步：一键部署旁路由

```bash
# 将仓库复制到 NanoPi 后执行（或直接在 NanoPi 上 git clone）
ssh root@192.168.1.2
git clone https://github.com/MightyNight/NanoPi-Bypass-Router-Kit.git
cd NanoPi-Bypass-Router-Kit
cp deploy.env.example deploy.env   # 填入你的参数与订阅地址
bash setup-router.sh
```

部署完成后：
- **Zashboard 面板**：`http://<LAN_IP>:9090/ui/`
- **代理测试端口**：`<LAN_IP>:7890`
- **DNS 去广告端口**：`<LAN_IP>:53`
- **Tailscale（如开启）**：按脚本末尾提示执行 `tailscale up --advertise-routes=<LAN_SUBNET> --accept-dns=false`，在管理后台批准子网路由即可。

---

## 📱 单设备切旁路由指南（不影响家里其他设备）

主路由保持 DHCP 不变，只需在**需要代理/去广告的那台设备**上改静态网络参数：
- **IP 地址**：同网段未占用地址
- **子网掩码**：`255.255.255.0`
- **默认网关**：`<LAN_IP>`（如 `192.168.1.2`）
- **DNS 服务器**：`<LAN_IP>`（**必改**，否则 DNS 去广告与 Fake-IP 不生效）
- 随时切回 **DHCP 自动获取** 即可秒级恢复直连主路由。

---

## 🔄 检查与更新

本仓库内置轻量化在线更新检测（默认 `notify` 模式，24 小时缓存、4 秒超时、离线静默跳过）：

```bash
# 手动检查新版本
node scripts/check-update.mjs --force --verbose

# 干净 Git 工作区一键快进更新
node scripts/check-update.mjs --apply

# 关闭更新提醒
DISABLE_UPDATE_CHECK=1 node scripts/check-update.mjs
```

---

## 📁 目录结构

```text
NanoPi-Bypass-Router-Kit/
├── flash.py                     # Windows/Linux 安全烧录与无人值守预配
├── setup-router.sh              # 零 Docker 一键部署脚本
├── deploy.env.example           # 统一参数模板
├── templates/
│   ├── nftables.conf.tmpl       # 无全局 flush 的 TPROXY + Tailscale 共存规则
│   ├── tproxy-route.sh          # 策略路由 table 100 启停脚本
│   ├── mihomo-config.yaml.tmpl  # DNS 去广告 + Fake-IP 分流模板
│   └── mihomo.service           # systemd 守护单元
├── scripts/
│   ├── update-mihomo-sub.py     # 真实出口 IP 探测锁区 + 每日定时刷新
│   └── check-update.mjs         # GitHub Release 在线更新提醒
├── docs/
│   └── troubleshooting.md       # 实战避坑指南
├── CHANGELOG.md
├── SECURITY.md
└── LICENSE
```

---

## ❓ 常见问题与避坑

完整实战排坑见 [docs/troubleshooting.md](docs/troubleshooting.md)，涵盖：
- Windows 烧录完冷回读出现末尾 1~2 块差异的原因
- DietPi 首次开机联网检测卡死处理
- `nftables` 重载导致 Tailscale 掉线问题
- 订阅节点名称不含地区字样时如何精准锁定国家出口
- 后续若外接 USB 移动硬盘的供电与 `RTL9201` UAS 兼容性提示

---

## 开源协议

基于 [MIT License](LICENSE) 开源。仅集成公开开源项目（DietPi、Mihomo、Zashboard、Tailscale、nftables），**不内置、不推荐任何代理订阅或节点信息**。
