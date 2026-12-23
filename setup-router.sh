#!/bin/bash
# NanoPi Bypass Router Kit - Zero-Docker Native Installer (Debian 12 Bookworm ARM64)
# Tested on: FriendlyElec NanoPi NEO3 (RK3328 2GB)
# Compatible: NanoPi NEO2 / R2S / R3S / R4S / R5C / R5S / R6C / R6S (single-LAN bypass mode)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${1:-${SCRIPT_DIR}/deploy.env}"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Please run as root (sudo bash setup-router.sh)" >&2
    exit 1
fi

if [ -f "$ENV_FILE" ]; then
    # shellcheck disable=SC1090
    source "$ENV_FILE"
fi

LAN_SUBNET="${LAN_SUBNET:-192.168.1.0/24}"
LAN_IP="${LAN_IP:-192.168.1.2}"
LAN_IFACE="${LAN_IFACE:-eth0}"
EXIT_COUNTRY="${EXIT_COUNTRY:-ALL}"
SUB_UPDATE_TIME="${SUB_UPDATE_TIME:-04:30:00}"
ENABLE_TAILSCALE="${ENABLE_TAILSCALE:-1}"
SUBSCRIPTION_URL="${SUBSCRIPTION_URL:-}"
HOSTNAME_CFG="${HOSTNAME:-$(hostname)}"

echo "========================================================"
echo "  NanoPi Bypass Router Kit (Zero-Docker Native Setup)"
echo "  LAN: ${LAN_IP} (${LAN_SUBNET} on ${LAN_IFACE})"
echo "  Exit Lock: ${EXIT_COUNTRY} | Refresh: ${SUB_UPDATE_TIME}"
echo "========================================================"

# 1. Verify no Docker
if command -v docker >/dev/null 2>&1; then
    echo "WARNING: Docker detected! This kit is designed for zero-Docker hosts to avoid nftables/iptables conflicts."
fi

# 2. Install lightweight native dependencies
echo "[1/6] Installing core native packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends \
    nftables curl jq ca-certificates etherwake gzip unzip dnsutils iproute2 python3 python3-yaml ethtool

# 3. Kernel forwarding & anti-redirect tuning
echo "[2/6] Configuring sysctl IPv4 forwarding..."
cat > /etc/sysctl.d/99-bypass-router.conf <<'EOF'
net.ipv4.ip_forward = 1
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
EOF
sysctl --system >/dev/null 2>&1 || true

# 4. Install Mihomo ARM64 binary + Zashboard UI + Geo data
echo "[3/6] Installing latest Mihomo ARM64 + Zashboard UI..."
mkdir -p /etc/mihomo/ui /var/lib/mihomo
ARCH=$(dpkg --print-architecture)
case "$ARCH" in
    arm64) MH_ARCH="arm64" ;;
    amd64) MH_ARCH="amd64" ;;
    *) echo "Unsupported arch: $ARCH"; exit 1 ;;
esac

if [ ! -x /usr/local/bin/mihomo ]; then
    MH_URL=$(curl -fsSL https://api.github.com/repos/MetaCubeX/mihomo/releases/latest \
        | jq -r ".assets[] | select(.name | test(\"mihomo-linux-${MH_ARCH}-v[0-9.]+\.gz$\")) | .browser_download_url" | head -n 1)
    curl -fsSL "$MH_URL" | gzip -dc > /usr/local/bin/mihomo
    chmod 0755 /usr/local/bin/mihomo
fi
/usr/local/bin/mihomo -v

if [ ! -f /etc/mihomo/ui/index.html ]; then
    ZB_URL=$(curl -fsSL https://api.github.com/repos/Zephyruso/zashboard/releases/latest \
        | jq -r '.assets[] | select(.name == "dist-no-fonts.zip") | .browser_download_url' | head -n 1)
    curl -fsSL -o /tmp/zashboard.zip "$ZB_URL"
    unzip -q -o /tmp/zashboard.zip -d /etc/mihomo/ui
    if [ -d /etc/mihomo/ui/dist ] && [ ! -f /etc/mihomo/ui/index.html ]; then
        mv /etc/mihomo/ui/dist/* /etc/mihomo/ui/
        rmdir /etc/mihomo/ui/dist
    fi
    rm -f /tmp/zashboard.zip
fi

# Download GeoSite/GeoIP data if absent
if [ ! -f /etc/mihomo/geosite.dat ]; then
    curl -fsSL -o /etc/mihomo/geosite.dat "https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geosite.dat"
fi
if [ ! -f /etc/mihomo/geoip.dat ]; then
    curl -fsSL -o /etc/mihomo/geoip.dat "https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geoip.dat"
fi

# 5. Deploy nftables TPROXY + Mihomo config + systemd service
echo "[4/6] Configuring nftables TPROXY & Mihomo service..."
sed -e "s|__LAN_SUBNET__|${LAN_SUBNET}|g" -e "s|__LAN_IFACE__|${LAN_IFACE}|g" \
    "${SCRIPT_DIR}/templates/nftables.conf.tmpl" > /etc/nftables.conf
nft -c -f /etc/nftables.conf

install -m 0755 "${SCRIPT_DIR}/templates/tproxy-route.sh" /usr/local/sbin/tproxy-route.sh
install -m 0644 "${SCRIPT_DIR}/templates/mihomo-config.yaml.tmpl" /etc/mihomo/mihomo-config.yaml.tmpl
if [ ! -f /etc/mihomo/config.yaml ]; then
    sed "s|__LAN_SUBNET__|${LAN_SUBNET}|g" "${SCRIPT_DIR}/templates/mihomo-config.yaml.tmpl" > /etc/mihomo/config.yaml
    chmod 0600 /etc/mihomo/config.yaml
fi
install -m 0644 "${SCRIPT_DIR}/templates/mihomo.service" /etc/systemd/system/mihomo.service

cat > /etc/mihomo/kit.env <<EOF
LAN_SUBNET=${LAN_SUBNET}
LAN_IFACE=${LAN_IFACE}
EXIT_COUNTRY=${EXIT_COUNTRY}
EOF
chmod 0600 /etc/mihomo/kit.env

install -m 0750 "${SCRIPT_DIR}/scripts/update-mihomo-sub.py" /usr/local/sbin/update-mihomo-sub.py
cat > /etc/systemd/system/mihomo-sub-update.service <<'EOF'
[Unit]
Description=Refresh Mihomo Subscription & Apply Country Lock
After=network-online.target mihomo.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/sbin/update-mihomo-sub.py
Nice=10
CPUQuota=50%
TimeoutStartSec=180
EOF

cat > /etc/systemd/system/mihomo-sub-update.timer <<EOF
[Unit]
Description=Daily Mihomo Subscription Refresh (${SUB_UPDATE_TIME})

[Timer]
OnCalendar=*-*-* ${SUB_UPDATE_TIME}
RandomizedDelaySec=120
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now nftables.service mihomo.service

# 6. Optional subscription import & daily timer
if [ -n "$SUBSCRIPTION_URL" ]; then
    echo "[5/6] Saving subscription URL (0600) & running initial refresh..."
    umask 077
    printf '%s\n' "$SUBSCRIPTION_URL" > /etc/mihomo/subscription.url
    chmod 0600 /etc/mihomo/subscription.url
    systemctl enable --now mihomo-sub-update.timer
    sleep 3
    /usr/bin/python3 /usr/local/sbin/update-mihomo-sub.py || echo "WARNING: Initial refresh failed; check journalctl -u mihomo-sub-update"
else
    echo "[5/6] No SUBSCRIPTION_URL set. Later run:"
    echo "      echo '<YOUR_SUB_URL>' | install -m 600 /dev/stdin /etc/mihomo/subscription.url"
    echo "      systemctl enable --now mihomo-sub-update.timer && systemctl start mihomo-sub-update.service"
fi

# 7. Optional Tailscale subnet router
if [ "$ENABLE_TAILSCALE" = "1" ]; then
    echo "[6/6] Installing native Tailscale..."
    if ! command -v tailscale >/dev/null 2>&1; then
        curl -fsSL https://pkgs.tailscale.com/stable/debian/bookworm.noarmor.gpg | tee /usr/share/keyrings/tailscale-archive-keyring.gpg >/dev/null
        curl -fsSL https://pkgs.tailscale.com/stable/debian/bookworm.tailscale-keyring.list | tee /etc/apt/sources.list.d/tailscale.list >/dev/null
        apt-get update -qq
        apt-get install -y --no-install-recommends tailscale
    fi
    ethtool -K "$LAN_IFACE" rx-udp-gro-forwarding on rx-gro-list off 2>/dev/null || true
    cat > /etc/network/if-up.d/99-tailscale-gro <<EOF
#!/bin/sh
[ "\$IFACE" = "${LAN_IFACE}" ] && ethtool -K ${LAN_IFACE} rx-udp-gro-forwarding on rx-gro-list off 2>/dev/null || true
EOF
    chmod 755 /etc/network/if-up.d/99-tailscale-gro
    systemctl enable --now tailscaled
    echo "      Authenticate Tailscale by running:"
    echo "      tailscale up --advertise-routes=${LAN_SUBNET} --accept-dns=false --hostname=${HOSTNAME_CFG,,}"
fi

echo "========================================================"
echo "  DONE! Dashboard: http://${LAN_IP}:9090/ui/"
echo "  Proxy port     : ${LAN_IP}:7890"
echo "  DNS / Ad-block : ${LAN_IP}:53"
echo "  Verify exit    : curl -x http://127.0.0.1:7890 http://ip-api.com/json/"
echo "  (On client devices, set Gateway & DNS to ${LAN_IP})"
echo "========================================================"
