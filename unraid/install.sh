#!/bin/bash
# AltServer 容器创建脚本（Unraid）
# 作用：以 dockerMan 托管方式创建容器，补齐 label + 落盘模板，避免 Unraid
#       把容器显示为「第三方部署」（无模板、无图标、不可在 UI 编辑）。
# 用法：bash install.sh [auto|dedicated|host-dbus|off]   （默认 auto）
set -e

APP="altserver"
CONTAINER="AltServer"
IMAGE="ghcr.io/deltrivx/altserver:latest"
APPDIR="/mnt/user/appdata/${APP}"
ICON_DIR="/mnt/user/icons"
TPL_DIR="/boot/config/plugins/dockerMan/templates-user"
TPL_NAME="my-AltServer.xml"
AVAHI_MODE="${1:-auto}"
ANISETTE_MODE="${ANISETTE_MODE:-auto}"
ANISETTE_SELECT="${ANISETTE_SELECT:-}"
ANISETTE_SERVERS="${ANISETTE_SERVERS:-}"
ANISETTE_SERVERS_ONLY="${ANISETTE_SERVERS_ONLY:-false}"
REFRESH_ENABLED="${REFRESH_ENABLED:-false}"
APPLE_ID="${APPLE_ID:-}"
APPLE_ID_PASSWORD="${APPLE_ID_PASSWORD:-}"

case "${AVAHI_MODE}" in
    auto|dedicated|host-dbus|off) ;;
    *) echo "[err] AVAHI_MODE 只能是 auto / dedicated / host-dbus / off"; exit 2 ;;
esac

HERE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "${APPDIR}"/{ipa,data,log,lockdown} "${ICON_DIR}" "${TPL_DIR}"

# ---- 图标 ----
if [ -f "${HERE}/icon.png" ]; then
    cp -f "${HERE}/icon.png" "${ICON_DIR}/AltServer.png"
elif [ ! -f "${ICON_DIR}/AltServer.png" ]; then
    echo "[warn] 未找到 icon.png，容器仍可运行，但 Unraid UI 无图标"
fi

# ---- 模板：Unraid 以此判定「这是被 dockerMan 管理的容器」 ----
if [ -f "${HERE}/${TPL_NAME}" ]; then
    cp -f "${HERE}/${TPL_NAME}" "${TPL_DIR}/${TPL_NAME}"
    echo "[ok] 模板已落盘 ${TPL_DIR}/${TPL_NAME}"
else
    echo "[warn] 未找到 ${HERE}/${TPL_NAME}，Unraid 只会把容器显示为外部容器"
fi

if docker inspect "${CONTAINER}" >/dev/null 2>&1; then
    echo "[info] 容器 ${CONTAINER} 已存在，先移除旧容器（数据目录不受影响）"
    docker rm -f "${CONTAINER}"
fi

# host-dbus 模式：把宿主 D-Bus socket 交给容器，AltServer 复用宿主 avahi
DBUS_MOUNT=()
if [ "${AVAHI_MODE}" = "host-dbus" ]; then
    if [ ! -S /var/run/dbus/system_bus_socket ]; then
        echo "[err] 宿主 /var/run/dbus/system_bus_socket 不存在，host-dbus 模式不可用"
        echo "      请确认 Unraid 的 avahi/dbus 正在运行，或改用 dedicated 模式"
        exit 2
    fi
    DBUS_MOUNT=(-v /var/run/dbus/system_bus_socket:/var/run/dbus/system_bus_socket:ro)
fi

docker run -d \
    --name="${CONTAINER}" \
    --net=host \
    --restart=always \
    --hostname=altserver \
    --label net.unraid.docker.managed=dockerman \
    --label net.unraid.docker.icon=/mnt/user/icons/AltServer.png \
    --label net.unraid.docker.shell=/bin/bash \
    --label net.unraid.docker.webui= \
    --label net.unraid.docker.version="${IMAGE##*:}" \
    --log-driver=json-file \
    --log-opt max-size=20m \
    --log-opt max-file=3 \
    -e TZ=Asia/Shanghai \
    -e ALTSERVER_ANISETTE_SERVER=http://127.0.0.1:6970 \
    -e USBMUXD_SOCKET_ADDRESS=127.0.0.1:27015 \
    -e ANISETTE_PROBE_INTERVAL=120 \
    -e ANISETTE_SERVERS="${ANISETTE_SERVERS}" \
    -e ANISETTE_SERVERS_ONLY="${ANISETTE_SERVERS_ONLY}" \
    -e ANISETTE_MODE="${ANISETTE_MODE}" \
    -e ANISETTE_SELECT="${ANISETTE_SELECT}" \
    -e ANISETTE_PREFER_LOCAL=false \
    -e AVAHI_MODE="${AVAHI_MODE}" \
    -e AVAHI_HOST_NAME=altserver \
    -e RUST_LOG=info \
    -e REFRESH_ENABLED="${REFRESH_ENABLED}" \
    -e APPLE_ID="${APPLE_ID}" \
    -e APPLE_ID_PASSWORD="${APPLE_ID_PASSWORD}" \
    -v "${APPDIR}/ipa:/app/ipa" \
    -v "${APPDIR}/data:/app/data" \
    -v "${APPDIR}/log:/app/log" \
    -v "${APPDIR}/lockdown:/var/lib/lockdown" \
    "${DBUS_MOUNT[@]}" \
    "${IMAGE}"

echo
echo "[ok] 已创建 ${CONTAINER}（dockerMan 托管，mDNS=${AVAHI_MODE}）"
echo "     代理状态：docker exec -it ${CONTAINER} alt-anisette"
echo "     手动切换：docker exec -it ${CONTAINER} alt-anisette use <名称|auto>"
echo "     异常排查：docker exec -it ${CONTAINER} alt-anisette log 50"
echo "     续期（单次）：docker exec -it ${CONTAINER} alt-refresh"
echo "     续期（自动）：REFRESH_ENABLED=true bash install.sh 并在 ${APPDIR}/data/refresh.json 配置目标"
echo
echo "     自定义上游：ANISETTE_SERVERS='名称=URL,...' ANISETTE_SERVERS_ONLY=true bash install.sh"
echo "     指定上游：  ANISETTE_MODE=manual ANISETTE_SELECT=sidestore-new bash install.sh"
echo "     iOS 端 SideStore 连接地址：<本机局域网IP>:27015（无需回环 VPN）"
