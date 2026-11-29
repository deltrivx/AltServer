# syntax=docker/dockerfile:1.7
# AltServer All-in-One Image
# 包含：AltServer-Linux + netmuxd + Anisette v3 + Avahi(mDNS) + D-Bus
# 设计目标：无 USB 直通、无特权模式，纯网络（Wi-Fi）侧载

ARG ALTSERVER_VERSION=0.0.5
ARG NETMUXD_VERSION=0.1.4

# ============================================================
# Stage 1: 构建 libimobiledevice 全套用户态库
# ============================================================
FROM debian:bookworm-slim AS libs

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        pkg-config \
        git \
        autoconf \
        automake \
        libtool-bin \
        libssl-dev \
        libcurl4-openssl-dev \
        libusb-1.0-0-dev \
        libudev-dev \
        libavahi-client-dev \
        python3 \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

RUN set -eux; \
    for repo in libplist libimobiledevice-glue libtatsu libusbmuxd libimobiledevice; do \
        git clone --depth 1 "https://github.com/libimobiledevice/${repo}.git"; \
        cd "/build/${repo}"; \
        ./autogen.sh --prefix=/usr/local --disable-static; \
        make -j"$(nproc)"; \
        make install; \
        cd /build; \
        ldconfig; \
    done

# ============================================================
# Stage 2: 源码构建 Anisette v3（带 provisioning 诊断日志）
# ============================================================
FROM debian:bookworm-slim AS anisette

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        ldc \
        dub \
        clang \
        git \
        curl \
        libz-dev \
        libssl-dev \
        libplist-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY anisette-src/ /src/

RUN set -eux; \
    DC=ldc2 dub build -c static --build-mode allAtOnce -b release --compiler=ldc2; \
    mkdir -p /opt; \
    cp /src/anisette-v3-server /opt/anisette-v3-server; \
    chmod +x /opt/anisette-v3-server

# ============================================================
# Stage 3: 运行时镜像
# ============================================================
FROM debian:bookworm-slim

ARG ALTSERVER_VERSION=0.0.5
ARG NETMUXD_VERSION=0.1.4
ARG TARGETARCH=amd64
ARG VERSION=dev
ARG COMMIT=unknown

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Shanghai \
    LANG=C.UTF-8 \
    ALTSERVER_ANISETTE_SERVER=http://127.0.0.1:6970 \
    USBMUXD_SOCKET_ADDRESS=127.0.0.1:27015 \
    RUST_LOG=info

RUN apt-get update && apt-get install -y --no-install-recommends \
        supervisor \
        dbus \
        avahi-daemon \
        avahi-utils \
        libavahi-client3 \
        libavahi-compat-libdnssd1 \
        libssl3 \
        libcurl4 \
        libplist3 \
        libusb-1.0-0 \
        libzip4 \
        tzdata \
        curl \
        wget \
        ca-certificates \
        unzip \
        util-linux \
        python3 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/lib/$(uname -m)-linux-gnu/libdns_sd.so.1 /usr/lib/$(uname -m)-linux-gnu/libdns_sd.so || true

# Apple Root CA（SHA1 旧根）：Mozilla/Debian 信任库已移除，但 gsa.apple.com 等
# Apple 服务链仍以它锚定，anisette v3 拉取 provisioning 需要它，否则返回 500
COPY assets/certs/AppleRootCA.pem /usr/local/share/ca-certificates/apple-root-ca.crt
RUN update-ca-certificates

# 自编译库覆盖 Debian 发行版库
COPY --from=libs /usr/local/lib /usr/local/lib
COPY --from=libs /usr/local/bin /usr/local/bin
COPY --from=libs /usr/local/include /usr/local/include
RUN ldconfig

# Anisette v3 二进制与 provisioning 目录
COPY --from=anisette /opt /opt
RUN chmod +x /opt/anisette-v3-server

# 下载 AltServer 与 netmuxd 官方 release 二进制
RUN set -eux; \
    case "${TARGETARCH}" in \
        arm64) ALTSERVER_BIN="AltServer-aarch64"; NETMUXD_BIN="aarch64-linux-netmuxd" ;; \
        arm)   ALTSERVER_BIN="AltServer-armv7";   NETMUXD_BIN="armv7-linux-netmuxd" ;; \
        *)     ALTSERVER_BIN="AltServer-x86_64";  NETMUXD_BIN="x86_64-linux-netmuxd" ;; \
    esac; \
    wget -q -O /usr/local/bin/AltServer \
        "https://github.com/NyaMisty/AltServer-Linux/releases/download/v${ALTSERVER_VERSION}/${ALTSERVER_BIN}"; \
    wget -q -O /usr/local/bin/netmuxd \
        "https://github.com/jkcoxson/netmuxd/releases/download/v${NETMUXD_VERSION}/${NETMUXD_BIN}"; \
    chmod +x /usr/local/bin/AltServer /usr/local/bin/netmuxd; \
    mkdir -p /app/ipa /app/data /app/log /var/run/dbus /var/run/avahi-daemon /app/data/anisette \
        /var/lib/lockdown /etc/supervisor/conf.d

COPY supervisord.conf /etc/supervisor/supervisord.conf
COPY scripts/ /app/scripts/
RUN chmod +x /app/scripts/* \
    && ln -sf /app/scripts/alt-anisette /usr/local/bin/alt-anisette

ENV PATH="/app/scripts:${PATH}"

LABEL net.unraid.docker.managed="dockerman" \
      net.unraid.docker.icon="/mnt/user/icons/AltServer.png" \
      net.unraid.docker.webui="" \
      net.unraid.docker.shell="" \
      org.opencontainers.image.title="AltServer" \
      org.opencontainers.image.description="AltServer-Linux + netmuxd + Anisette v3 + Avahi，无线 iOS 侧载一体容器" \
      org.opencontainers.image.source="https://github.com/deltrivx/AltServer" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${COMMIT}" \
      org.opencontainers.image.licenses="MIT"

VOLUME ["/app/ipa", "/app/data", "/var/lib/lockdown"]

# 6970 = Anisette 代理（AltServer 实际指向）；6969 = 内置 Anisette v3；27015 = netmuxd
EXPOSE 6970 6969 27015

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
CMD ["supervisord"]
