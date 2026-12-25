#!/usr/bin/env bash
set -e
[ "$EUID" = 0 ] || { echo "Run with: sudo bash install.sh"; exit 1; }
cd "$(dirname "$0")"
read -rsp "Choose an admin password (8+ letters/numbers): " PW; echo
[[ "$PW" =~ ^[A-Za-z0-9]{8,}$ ]] || { echo "Use 8+ letters or numbers only"; exit 1; }

apt-get update
apt-get install -y hostapd dnsmasq iptables iproute2 iw rfkill python3-flask python3-requests

systemctl disable --now sw4n-wifi sw4n-watch.timer sw4n-watch.service 2>/dev/null || true

mkdir -p /opt/sw4n /var/lib/sw4n
cp -r app.py net.sh watch.sh templates /opt/sw4n/
chmod +x /opt/sw4n/net.sh /opt/sw4n/watch.sh

(umask 077; echo "SW4N_PASS=$PW" > /etc/sw4n.env)

cat > /etc/systemd/system/sw4n-wifi.service <<'UNIT'
[Unit]
Description=SW4N WIFI captive portal
After=network-online.target NetworkManager.service

[Service]
EnvironmentFile=/etc/sw4n.env
ExecStartPre=/usr/bin/bash /opt/sw4n/net.sh start
ExecStartPre=/usr/sbin/hostapd -B /run/sw4n/hostapd.conf
ExecStartPre=/usr/sbin/dnsmasq --conf-file=/dev/null --interface=ap1 --bind-interfaces --dhcp-range=10.88.0.10,10.88.0.250,12h --dhcp-leasefile=/run/sw4n/leases --pid-file=/run/sw4n/dnsmasq.pid
ExecStart=/usr/bin/python3 /opt/sw4n/app.py
ExecStopPost=/usr/bin/bash /opt/sw4n/net.sh stop
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/sw4n-watch.service <<'UNIT'
[Unit]
Description=SW4N WIFI channel sync watchdog

[Service]
Type=oneshot
ExecStart=/usr/bin/bash /opt/sw4n/watch.sh
UNIT

cat > /etc/systemd/system/sw4n-watch.timer <<'UNIT'
[Unit]
Description=Run SW4N WIFI channel watchdog every 15 seconds

[Timer]
OnBootSec=15s
OnUnitActiveSec=15s

[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now sw4n-wifi sw4n-watch.timer
sleep 3
systemctl --no-pager status sw4n-wifi
