#!/bin/bash
set -e

DATA_DIR="${ALTSERVER_DATA_DIR:-/app/data}"
IPA_DIR="${ALTSERVER_IPA_DIR:-/app/ipa}"
LOG_DIR="${ALTSERVER_LOG_DIR:-/app/log}"
PROXY_PORT="${ANISETTE_PROXY_PORT:-6970}"
AVAHI_HOST="${AVAHI_HOST_NAME:-altserver}"

mkdir -p "$DATA_DIR" "$IPA_DIR" "$LOG_DIR" "$DATA_DIR/anisette" \
         /var/run/dbus /var/run/avahi-daemon /opt/anisette-v3/provisioning

# 清理上次异常退出残留的 pid
rm -f /var/run/dbus/pid /var/run/avahi-daemon/pid 2>/dev/null || true

# ---------------------------------------------------------------- 续期配置示例
if [ ! -f "$DATA_DIR/refresh.json.example" ]; then
    cat > "$DATA_DIR/refresh.json.example" <<'JSON'
{
  "enabled": true,
  "interval_hours": 24,
  "apple_id": "me@example.com",
  "password": "${APPLE_ID_PASSWORD}",
  "targets": [
    { "ipa": "/app/ipa/AltStore.ipa", "udid": "auto" }
  ]
}
JSON
    echo "[entrypoint] 已生成续期配置示例 $DATA_DIR/refresh.json.example"
fi

ldconfig 2>/dev/null || true

# ---------------------------------------------------------------- Avahi 配置
# host 网络下宿主 Unraid 自带 avahi-daemon 也占用 5353；容器内实例使用独立
# host-name 且关闭 workstation 发布，避免与 Tower.local 争抢名字解析，
# 仅用于 AltServer 注册 _altserver._tcp 与浏览 _apple-mobdev2._tcp。
if [ -w /etc/avahi ] || [ "$(id -u)" = "0" ]; then
    cat > /etc/avahi/avahi-daemon.conf <<EOF
[server]
host-name=${AVAHI_HOST}
domain-name=local
use-ipv4=yes
use-ipv6=no
ratelimit-interval-usec=1000000
ratelimit-burst=1000
# 允许 mDNS 在宿主已有 responder 的环境下共存
allow-interfaces=

[wide-area]
enable-wide-area=no

[publish]
publish-addresses=yes
publish-hinfo=no
publish-workstation=no
publish-domain=no
publish-dns-servers=no

[rlimits]
EOF
    echo "[entrypoint] avahi host-name=${AVAHI_HOST}"
fi

# ---------------------------------------------------------------- mDNS 运行模式
# dedicated : 容器内自跑 dbus+avahi（默认，隔离好；host 网络下与宿主 avahi 共享 5353）
# host-dbus : 不启动容器内 dbus/avahi，AltServer 直接走宿主机 avahi（需挂载
#             /var/run/dbus/system_bus_socket，mDNS 只有一份，发现最可靠）
AVAHI_MODE="${AVAHI_MODE:-dedicated}"
mkdir -p /etc/supervisor/conf.d

case "$AVAHI_MODE" in
  host-dbus)
    cat > /etc/supervisor/conf.d/mdns.conf <<'EOF'
# AVAHI_MODE=host-dbus
# 容器内不启动 dbus/avahi，AltServer 通过宿主机 D-Bus 复用宿主 avahi 做 mDNS。
# 要求: -v /var/run/dbus/system_bus_socket:/var/run/dbus/system_bus_socket
EOF
    echo "[entrypoint] mDNS 模式 = host-dbus（复用宿主机 avahi）"
    ;;
  dedicated|*)
    cat > /etc/supervisor/conf.d/mdns.conf <<EOF
[program:dbus]
command=/usr/bin/dbus-daemon --system --nofork --nopidfile
autostart=true
autorestart=true
priority=10
stdout_logfile=${LOG_DIR}/dbus.log
stderr_logfile=${LOG_DIR}/dbus.log

[program:avahi]
command=/usr/sbin/avahi-daemon --no-drop-root --no-chroot
autostart=true
autorestart=true
priority=20
startsecs=2
stdout_logfile=${LOG_DIR}/avahi.log
stderr_logfile=${LOG_DIR}/avahi.log
EOF
    echo "[entrypoint] mDNS 模式 = dedicated（容器内 dbus + avahi）"
    if grep -qi ':14E1 ' /proc/net/udp 2>/dev/null; then
      echo "[entrypoint] 警告: 5353 已被占用（host 网络下多为宿主 avahi）。"
      echo "[entrypoint]       若设备在 WiFi 下搜不到，请改用 AVAHI_MODE=host-dbus"
      echo "[entrypoint]       并挂载 /var/run/dbus/system_bus_socket。"
    fi
    ;;
esac

echo "=============================================="
echo "  AltServer All-in-One"
echo "  - AltServer     : /usr/local/bin/AltServer"
echo "  - Anisette 代理 : 127.0.0.1:${PROXY_PORT}  <- AltServer 实际使用"
echo "                    （自动探测 + 故障转移 + 手动选择）"
echo "  - Anisette 内置 : 127.0.0.1:6969  （兜底候选）"
echo "  - netmuxd       : tcp/27015 (usbmux over TCP)"
echo "  - mDNS          : ${AVAHI_MODE} 模式 (host-name=${AVAHI_HOST})"
echo "----------------------------------------------"
echo "  续期：iOS 设备需与本机同一局域网(WiFi)，无需 USB"
echo "  状态：docker exec -it AltServer alt-anisette"
echo "  切换：docker exec -it AltServer alt-anisette use <名称|auto>"
echo "  安装：docker exec -it AltServer alt-install app.ipa <AppleID> <密码> [UDID]"
echo "  设备：docker exec -it AltServer alt-devices"
echo "  续期：docker exec -it AltServer alt-refresh（或 REFRESH_ENABLED=true 自动循环）"
echo "  WiFi：iOS 端 SideStore 直接填 $(hostname -i 2>/dev/null || echo '<本机IP>'):27015 即可，无需回环 VPN"
echo "  日志：docker exec -it AltServer alt-logs altserver"
echo "=============================================="

# ---------------------------------------------------------------- 自动续期循环
# REFRESH_ENABLED=true 且存在 $DATA_DIR/refresh.json 时，后台按 interval_hours 轮询续期。
# 续期 = 用同一 Apple ID 重新签名安装同一 ipa，把 7 天有效期续满。
export REFRESH_AUTOSTART=false
if [ "${REFRESH_ENABLED:-false}" = "true" ]; then
    if [ -f "$DATA_DIR/refresh.json" ]; then
        export REFRESH_AUTOSTART=true
        echo "[entrypoint] 自动续期交给 supervisord 托管（$DATA_DIR/refresh.json）"
    else
        echo "[entrypoint] REFRESH_ENABLED=true 但缺少 $DATA_DIR/refresh.json，未启动续期"
    fi
fi

# 缺省值（用户未在模板中设置时）
export RUST_LOG="${RUST_LOG:-info}"

if [ "$1" = "supervisord" ]; then
    exec /usr/bin/supervisord -c /etc/supervisor/supervisord.conf
fi

exec "$@"
