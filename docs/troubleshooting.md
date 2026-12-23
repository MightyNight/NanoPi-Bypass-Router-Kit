# 实战避坑指南（Troubleshooting）

以下问题均为 **NanoPi NEO3（RK3328 / DietPi Bookworm）** 实机部署过程中的真实踩坑与根治方案：

---

### 1. Windows 烧录完成后，冷回读 SHA-256 提示末尾 1~2 块不匹配

- **原因**：DietPi 镜像尾部自带一个约 1 MB 的 FAT 分区（卷标 `DIETPISETUP`）。当烧录脚本关闭磁盘句柄准备冷回读时，Windows 可能瞬间自动挂载该分区并写入隐藏目录 `System Volume Information`，导致最后 1~2 个 4MB 分块哈希发生变化。
- **判断**：只要前面所有分块（涵盖完整引导区、内核与 `ext4` 根分区）均 100% 匹配，镜像即为完好无损，`flash.py` 会给出 `WARN` 提示而非误报失败。

---

### 2. DietPi 首次开机卡在 `dietpi-update` 联网弹窗

- **原因**：国内网络直连 GitHub 检查 DietPi 更新可能超时，触发 `tty1` 上的 `whiptail` 重试弹窗。
- **已内置根治**：`flash.py` 预配 `dietpi.txt` 时已默认写入：
  - `CONFIG_CHECK_DIETPI_UPDATES=0`
  - `CONFIG_APT_DEBIAN_MIRROR=https://mirrors.tuna.tsinghua.edu.cn/debian`
  - `CONFIG_CHECK_CONNECTION_IP=223.5.5.5`
  确保首启直达 SSH，无需外接显示器。

---

### 3. `nftables` 重载后 Tailscale 子网路由异常

- **原因**：若 `/etc/nftables.conf` 顶部使用 `flush ruleset`，每次重载或重启服务都会清空 Tailscale 创建的 `ip filter/nat/mangle` 规则表。
- **已内置根治**：本仓库模板改用局部表重建：
  ```nft
  table inet mihomo
  delete table inet mihomo
  table inet mihomo { ... }
  ```
  并显式绕过 `iifname "tailscale0"` 与 `100.64.0.0/10`，同时配置 `tailscale0 → eth0` `masquerade`，主路由无需加静态路由即可访问局域网设备。

---

### 4. `fake-ip` 模式下广告域名仍返回 `198.18.x.x`

- **原因**：`enhanced-mode: fake-ip` 默认先分配假 IP，再进入流量层规则 `REJECT`，导致 `dig` 测试看似“没在 DNS 层拦掉”。
- **已内置根治**：在 `dns.fake-ip-filter` 中加入 `"geosite:category-ads-all"`，配合 `nameserver-policy` 返回 `rcode://success`，广告域名在 DNS 层直接返回 **`NOERROR, ANSWER: 0`**。

---

### 5. 订阅节点名不含国家/地区（如 `s3.example.com`），无法按正则锁区

- **已内置根治**：`scripts/update-mihomo-sub.py` 会在临时目录和独立回环端口（`127.0.0.1:17890 / 19090`）启动隔离的 `mihomo` 探测进程，逐个请求真实出口 IP 地理信息，**零中断**筛选出 `EXIT_COUNTRY` 匹配的节点；若当天无可用目标国家节点，则**自动保留上一版配置**；热重载后复核仍不匹配则**自动回滚**。

---

### 6. （可选提醒）若后续给 NanoPi NEO3 外接 USB 移动硬盘

- **供电红线**：即使使用 `5V 3A` 墙插电源，NEO3 板载 USB 3.0 口自身的限流阈值（约 `~0.8~1.0A`）仍可能无法稳定驱动 2.5″ 机械硬盘，表现为 `dmesg` 报 `error -71 (EPROTO)` 与反复启停掉盘。**务必给机械硬盘配独立供电的硬盘盒或有源 USB 3.0 Hub**（或改用低功耗 SSD / U 盘）。
- **Realtek `RTL9201` (`0bda:9201`) 桥接芯片冲突**：在 RK3328 `xhci` 下该芯片开启 UAS 容易触发 `Read Capacity failed` 与 `0B` 容量。可在 `/boot/dietpiEnv.txt` 的 `extraargs=` 中追加 `usb-storage.quirks=0bda:9201:u` 切回 BOT 模式即可根治。
