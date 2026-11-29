#!/bin/bash
set -e

DATA_DIR="${ALTSERVER_DATA_DIR:-/app/data}"
IPA_DIR="${ALTSERVER_IPA_DIR:-/app/ipa}"
LOG_DIR="${ALTSERVER_LOG_DIR:-/app/log}"

mkdir -p "$DATA_DIR" "$IPA_DIR" "$LOG_DIR" "$DATA_DIR/anisette" \
         /var/run/dbus /var/run/avahi-daemon /opt/anisette-v3/provisioning

# 清理上次异常退出残留的 pid
rm -f /var/run/dbus/pid /var/run/avahi-daemon/pid 2>/dev/null || true

ldconfig 2>/dev/null || true

echo "=============================================="
echo "  AltServer All-in-One"
echo "  - AltServer   : /usr/local/bin/AltServer"
echo "  - netmuxd     : tcp/27015 (usbmux over TCP)"
echo "  - Anisette v3 : 127.0.0.1:6969"
echo "  - Avahi       : mDNS 设备发现"
echo "----------------------------------------------"
echo "  配对：iOS 设备需先与 AltServer 完成无线配对"
echo "  安装：docker exec -it AltServer alt-install app.ipa <AppleID> <密码> [UDID]"
echo "  设备：docker exec -it AltServer alt-devices"
echo "  日志：docker exec -it AltServer alt-logs altserver"
echo "=============================================="

if [ "$1" = "supervisord" ]; then
    exec /usr/bin/supervisord -c /etc/supervisor/conf.d/supervisord.conf
fi

exec "$@"
