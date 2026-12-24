#!/usr/bin/env bash
systemctl is-active -q sw4n-wifi || exit 0
w=$(iw dev wlan0 info | awk '/channel/{print $2}')
a=$(iw dev ap1 info 2>/dev/null | awk '/channel/{print $2}')
if [ -n "$w" ] && [ "$w" != "$a" ]; then systemctl restart sw4n-wifi; fi
