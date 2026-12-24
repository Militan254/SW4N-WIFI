#!/usr/bin/env bash
# usage: net.sh start|stop
WIFI=wlan0
clean() {
  iptables -D INPUT -i ap1 -j SW4N_IN
  iptables -D FORWARD -i ap1 -j SW4N_FWD
  iptables -D FORWARD -o ap1 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  iptables -t nat -D PREROUTING -i ap1 -j SW4N_NAT
  iptables -t nat -D PREROUTING -i ap1 -p tcp --dport 80 -j DNAT --to-destination 10.88.0.1:80
  iptables -t nat -D POSTROUTING -s 10.88.0.0/24 ! -o ap1 -j MASQUERADE
  iptables -D FORWARD -i ap1 -j SW4N_END
  for c in SW4N_IN SW4N_FWD SW4N_END; do iptables -F $c; iptables -X $c; done
  iptables -t nat -F SW4N_NAT; iptables -t nat -X SW4N_NAT
  iw dev ap1 del; ip link del ifb0
} 2>/dev/null
clean
[ "$1" = stop ] && exit 0
set -e
mkdir -p /run/sw4n
rfkill unblock wifi || true
until ip route show default | grep -q .; do sleep 2; done
iw dev $WIFI interface add ap1 type __ap
sleep 1
ip addr add 10.88.0.1/24 dev ap1
ip link set ap1 address 12:02:b5:8c:c9:db
ip link set ap1 up
sysctl -qw net.ipv4.ip_forward=1

CH=$(iw dev $WIFI info | awk '/channel/{print $2; exit}')
CH=${CH:-6}
MODE=g; [ "$CH" -gt 14 ] && MODE=a
printf 'interface=ap1\ndriver=nl80211\nssid=SW4N WIFI\nhw_mode=%s\nchannel=%s\nwmm_enabled=1\nap_isolate=1\n' $MODE $CH > /run/sw4n/hostapd.conf

iptables -N SW4N_IN
iptables -A SW4N_IN -p udp -m multiport --dports 53,67 -j ACCEPT
iptables -A SW4N_IN -p tcp -m multiport --dports 53,80 -j ACCEPT
iptables -A SW4N_IN -j DROP
iptables -I INPUT -i ap1 -j SW4N_IN
iptables -N SW4N_FWD
iptables -I FORWARD -i ap1 -j SW4N_FWD
iptables -N SW4N_END
iptables -A SW4N_END -j DROP
iptables -I FORWARD 2 -i ap1 -j SW4N_END
iptables -I FORWARD -o ap1 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -t nat -N SW4N_NAT
iptables -t nat -A PREROUTING -i ap1 -j SW4N_NAT
iptables -t nat -A PREROUTING -i ap1 -p tcp --dport 80 -j DNAT --to-destination 10.88.0.1:80
iptables -t nat -A POSTROUTING -s 10.88.0.0/24 ! -o ap1 -j MASQUERADE

modprobe ifb numifbs=0
ip link add ifb0 type ifb
ip link set ifb0 up
for d in ap1 ifb0; do
  tc qdisc replace dev $d root handle 1: htb default 9999
  tc class add dev $d parent 1: classid 1:1 htb rate 1000mbit
  tc class add dev $d parent 1:1 classid 1:9999 htb rate 1mbit
done
tc qdisc add dev ap1 handle ffff: ingress
tc filter add dev ap1 parent ffff: protocol ip u32 match u32 0 0 action mirred egress redirect dev ifb0
