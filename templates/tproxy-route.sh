#!/bin/sh
set -eu
ACTION="${1:-up}"
TABLE=100
MARK=1

if [ "$ACTION" = "up" ]; then
    ip -4 rule del fwmark "$MARK" lookup "$TABLE" 2>/dev/null || true
    ip -4 rule add fwmark "$MARK" lookup "$TABLE" pref 100
    ip -4 route replace local 0.0.0.0/0 dev lo table "$TABLE"
elif [ "$ACTION" = "down" ]; then
    ip -4 rule del fwmark "$MARK" lookup "$TABLE" 2>/dev/null || true
    ip -4 route flush table "$TABLE" 2>/dev/null || true
fi
