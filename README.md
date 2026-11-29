<div align="center">

<img src="assets/logo.svg" alt="AltServer Logo" width="128" />

# AltServer

[![Debian](https://img.shields.io/badge/Debian-bookworm-A81D33.svg)](https://www.debian.org/)
[![AltServer-Linux](https://img.shields.io/badge/AltServer--Linux-0.0.5-1E6FE0.svg)](https://github.com/NyaMisty/AltServer-Linux)
[![netmuxd](https://img.shields.io/badge/netmuxd-0.1.4-6E4AFF.svg)](https://github.com/jkcoxson/netmuxd)
[![Anisette](https://img.shields.io/badge/Anisette-v3-34C759.svg)](https://github.com/Dadoum/anisette-v3-server)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)
[![GHCR](https://img.shields.io/badge/GHCR-ghcr.io%2Fdeltrivx%2Faltserver-24292F.svg)](https://github.com/deltrivx/AltServer/pkgs/container/altserver)

**iOS 无线侧载一体容器 — AltServer + netmuxd + Anisette v3 + Avahi**

中文 | [English](README_EN.md)

</div>

## 简介

AltServer 把 iOS 自签侧载所需的全部组件打成一个容器镜像：

| 组件 | 作用 | 说明 |
| --- | --- | --- |
| AltServer-Linux | 侧载与续签核心 | NyaMisty 官方 release 二进制 |
| netmuxd | usbmux over TCP | 替代 USB 直通，走网络发现设备 |
| Anisette 代理 | 上游选路 | 自动探测公共实例、故障转移、手动锁定，AltServer 只连它 |
| Anisette v3 | AOSKit 数据模拟 | 复用 dadoum 官方镜像产物，内置运行，作为兜底 |
| Avahi + D-Bus | mDNS 服务发现 | 让 iOS 设备能发现本机 AltServer |

镜像在 GitHub Actions 云端构建并推送 GHCR，仓库本身不参与本地构建。

## 特性

- **无 USB 直通**：不需要 `privileged`、不需要映射 `/dev/bus/usb`，纯网络侧载
- **单容器闭环**：Anisette 代理对外只暴露 `127.0.0.1:6970`，上游切换全部在容器内完成
- **Anisette 自愈**：内置 11 个公共候选，每 120s 探测，按延迟与成功率择优，失败自动顺延，可手动锁定
- **可续期**：内置 `alt-refresh`，按配置周期用同一 Apple ID 重新签名，续满 7 天有效期
- **host 网络就绪**：mDNS 广播与设备直连一体，适配 Unraid / NAS 场景
- **严格 Unraid 模板**：`unraid/my-AltServer.xml` 为 Container v2 规范模板，可直接放入 `templates-user`
- **GHCR 云端构建**：多阶段编译 libimobiledevice 全套库，构建缓存复用

## 快速开始

```bash
docker run -d \
  --name AltServer \
  --network host \
  --restart unless-stopped \
  --hostname altserver \
  --label net.unraid.docker.managed=dockerman \
  --label net.unraid.docker.icon=/mnt/user/icons/AltServer.png \
  --label net.unraid.docker.shell=/bin/bash \
  --label net.unraid.docker.webui= \
  -e TZ=Asia/Shanghai \
  -e ALTSERVER_ANISETTE_SERVER=http://127.0.0.1:6970 \
  -e USBMUXD_SOCKET_ADDRESS=127.0.0.1:27015 \
  -v /mnt/user/appdata/altserver/ipa:/app/ipa \
  -v /mnt/user/appdata/altserver/data:/app/data \
  -v /mnt/user/appdata/altserver/log:/app/log \
  -v /mnt/user/appdata/altserver/lockdown:/var/lib/lockdown \
  ghcr.io/deltrivx/altserver:latest
```

`net.unraid.docker.managed=dockerman` 不能省，否则 Unraid 会把容器显示为「第三方部署」，Docker 页签不可编辑。

或使用 compose：

```bash
git clone https://github.com/deltrivx/AltServer.git
cd AltServer
docker compose up -d
```

## Unraid 部署

1. 拉取镜像：`docker pull ghcr.io/deltrivx/altserver:latest`
2. 直接执行 `bash unraid/install.sh`（自动落盘模板、图标并补齐 dockerMan label），或手工：图标 `unraid/icon.png` → `/mnt/user/icons/AltServer.png`，模板 `unraid/my-AltServer.xml` → `/boot/config/plugins/dockerMan/templates-user/`
3. 打开 Unraid → Docker → Add Container → 选择 **AltServer** 模板 → 应用

模板参数：

| 类型 | 名称 | 容器路径 / 变量 | 默认值 |
| --- | --- | --- | --- |
| Path | IPA 目录 | `/app/ipa` | `/mnt/user/appdata/altserver/ipa` |
| Path | 数据目录 | `/app/data` | `/mnt/user/appdata/altserver/data` |
| Path | 日志目录 | `/app/log` | `/mnt/user/appdata/altserver/log` |
| Path | 配对记录目录 | `/var/lib/lockdown` | `/mnt/user/appdata/altserver/lockdown` |
| Variable | 时区 | `TZ` | `Asia/Shanghai` |
| Variable | Anisette 地址 | `ALTSERVER_ANISETTE_SERVER` | `http://127.0.0.1:6970` |
| Variable | 探测间隔（秒） | `ANISETTE_PROBE_INTERVAL` | `120` |
| Variable | 优先内置实例 | `ANISETTE_PREFER_LOCAL` | `false` |
| Variable | mDNS 模式 | `AVAHI_MODE` | `auto` |
| Variable | mDNS 主机名 | `AVAHI_HOST_NAME` | `altserver` |
| Variable | 自动续期 | `REFRESH_ENABLED` | `false` |
| Variable | Apple ID / 密码 | `APPLE_ID` / `APPLE_ID_PASSWORD` | 空（仅服务器端续期需要） |
| Variable | netmuxd 日志级别 | `RUST_LOG` | `info` |

网络必须为 **host**（mDNS 与设备发现依赖）；容器**不需要**特权模式。

### mDNS 模式（`AVAHI_MODE`）

| 取值 | 行为 | 适用 |
| --- | --- | --- |
| `auto`（默认） | 启动时检测 UDP 5353：若宿主已有 mDNS（Unraid 自带 avahi）则**跳过**容器内 avahi，避免两套 mDNS 抢端口导致发现不稳定；否则自建 dbus+avahi 并注册 `_altserver._tcp/27015` | 绝大多数情况 |
| `dedicated` | 强制容器内自跑 dbus+avahi，注册 `_altserver._tcp` 与 `_apple-mobdev2._tcp` | 宿主没有 avahi 时 |
| `host-dbus` | 不启动容器内 dbus/avahi，复用宿主 avahi（需挂载 `/var/run/dbus/system_bus_socket`） | 想让 Unraid 统一管理 mDNS |
| `off` | 不开 mDNS，仅保留 TCP 27015 | 只用 IP 直连、不想有任何广播 |

> mDNS 不是必需项：SideStore 直接填 `<NAS IP>:27015` 即可，netmuxd 自身也会广播 usbmux 服务。

## 首次配对与安装

无线侧载要求设备与 NAS 在同一二层网络。配对完成后即可脱离 USB：

```bash
# 1. 查看是否发现设备
docker exec -it AltServer alt-devices

# 2. 检查配对状态（未配对时给出提示）
docker exec -it AltServer alt-pair

# 3. 安装 IPA（IPA 放在映射的 ipa 目录）
docker exec -it AltServer alt-install AltStore.ipa you@example.com 'your-apple-id-password'

# 4. 查看日志
docker exec -it AltServer alt-logs altserver
```

> iOS 17.4+ 的无线配对由 AltServer 的 RP 配对流程完成；如自动配对失败，可用 jitterbugpair 在外部生成 `.mobiledevicepairing` 文件放入 `/app/data` 后重试。

## Anisette 上游：自动探测与手动选择

AltServer 只认一个固定地址（`ALTSERVER_ANISETTE_SERVER=http://127.0.0.1:6970`），由容器内的代理负责选路：

- 内置 11 个公共候选（SideStore 官方列表实测可用项），外加容器内 Anisette v3 作兜底
- 每 `ANISETTE_PROBE_INTERVAL` 秒并发探测一次，按「健康 → 后端未锁定 → 延迟 → 静态优先级」排序
- 转发失败会在同一请求内顺延到下一个候选，实现无缝故障转移
- 全部不可用时回落内置实例（本机 ADI 通常被 Apple 以 `-29003` 拒绝，仅作最后手段）

```bash
docker exec -it AltServer alt-anisette                      # 当前上游 + 候选健康度
docker exec -it AltServer alt-anisette list                 # 简洁列表
docker exec -it AltServer alt-anisette use sidestore-new     # 手动锁定
docker exec -it AltServer alt-anisette use new.ani.sidestore.io
docker exec -it AltServer alt-anisette use auto             # 交回自动
docker exec -it AltServer alt-anisette log 60               # 代理日志
```

四个同后端域名（`sidestore-zip` / `sidestore-xyz` / `npeg`、`jkcoxson-mac` / `jkcoxson-win`）共享同一台机器的身份（`X-Apple-I-MD-M` 相同），代理会优先选择未共享后端的实例，避免 Apple ID 被关联。

## 续期

自签有效期 7 天。两条路径任选其一。

### A. SideStore 设备端自签（推荐）

签名在设备本地完成，服务器只提供 usbmux 与 anisette。不需要服务器存 Apple ID 密码，也不需要定时任务。

- 设备端 SideStore 的「Connect to」填 `http://<服务器IP>:27015`
- 需先导入 pairing file（jitterbugpair 生成，或从已配对机器导出）
- 这类用法**不需要** LocalDevVPN / StosVPN 回环隧道，普通局域网 WiFi 直连即可

### B. 容器内定时重新签名

```bash
cp /app/data/refresh.json.example /app/data/refresh.json   # 首次启动会自动生成示例
docker exec -it AltServer alt-refresh --dry-run            # 预览
docker exec -it AltServer alt-refresh                      # 立即执行一轮
```

`refresh.json` 中 `password` 支持 `${ENV}` 展开，推荐用 App 专用密码并放在 `APPLE_ID_PASSWORD` 环境变量里。模板设 `REFRESH_ENABLED=true` 后，`alt-refresh --loop` 会按 `interval_hours` 周期执行。

> 前提：容器需持有该设备的 pairing record，放在挂载的 `/var/lib/lockdown`（Windows 从 `%ProgramData%\Apple\Lockdown`、macOS 从 `/var/db/lockdown` 复制）。

> 限制：AltServer-Linux 上游尚未实现 AltServer 桌面版的 Wi-Fi Refresh 服务，因此 **iOS 端 AltStore 的自动后台刷新无法由本容器提供**，续期只能走 A 或 B。

## 已知限制

| 项 | 说明 |
| --- | --- |
| AltStore 无线自动刷新 | 上游未实现，需用 SideStore 或路径 B |
| 公共上游共享身份 | 同后端多域名共用机器身份，存在 Apple ID 关联风险 |
| 公共上游可用性 | 社区服务无 SLA，靠 120s 探测自愈 |
| 内置 Anisette | 本机 ADI 大概率 `-29003`，只作兜底 |
| 凭据存放 | `APPLE_ID_PASSWORD` 以环境变量存在，`docker inspect` 可见，请用 App 专用密码 |

## 端口

| 端口 | 服务 | 暴露范围 |
| --- | --- | --- |
| 27015/tcp | netmuxd（usbmux over TCP） | 局域网（host 网络） |
| 6970/tcp | Anisette 代理 | 仅 `127.0.0.1` |
| 6969/tcp | Anisette v3（内置，兜底） | 仅 `127.0.0.1` |

## 云端构建

`.github/workflows/docker.yml` 定义了完整的构建流水线：

- 触发：`main` 分支推送、`v*` 标签、手动 `workflow_dispatch`
- 平台：`linux/amd64`
- 缓存：`type=gha`（Dockerfile 分层缓存）
- 推送：`ghcr.io/deltrivx/altserver`（`sha-*`、分支、语义化版本标签）
- 附加：`provenance` + `sbom`

首次推送需要在仓库 Secrets 中提供 `GHCR_TOKEN`（含 `write:packages`）；后续可直接用 `GITHUB_TOKEN`。

## 目录结构

```text
.
├── .github/workflows/docker.yml   # GHCR 云端构建
├── assets/                        # Logo 与图标
├── scripts/                       # entrypoint 与运维脚本
│   ├── entrypoint.sh
│   ├── alt-install
│   ├── alt-devices
│   ├── alt-pair
│   ├── alt-refresh                # 定时重新签名
│   ├── alt-anisette               # 上游查看/切换
│   ├── anisette_proxy.py          # 上游代理与探测
│   └── alt-logs
├── unraid/my-AltServer.xml        # Unraid Container v2 模板
├── Dockerfile
├── supervisord.conf
└── docker-compose.yml
```

## 常见问题

**设备发现不到？**
确认容器使用 host 网络；NAS 与 iPhone 在同一 VLAN/网段；路由器未开启 AP 隔离；`docker exec -it AltServer alt-logs avahi` 与 `alt-logs netmuxd` 中应有设备广播记录。

**6969 端口被占用？**
内置 Anisette 只绑定 `127.0.0.1:6969`。若宿主机已有其他 Anisette 容器占用该地址，请先移除或改用 `ALTSERVER_ANISETTE_SERVER` 指向外部实例。

**Anisette 启动慢？**
首次启动会下载 provisioning 数据到 `/app/data/anisette`，属正常现象，后续启动可直接命中缓存。

## 致谢

- [NyaMisty/AltServer-Linux](https://github.com/NyaMisty/AltServer-Linux)
- [jkcoxson/netmuxd](https://github.com/jkcoxson/netmuxd)
- [Dadoum/anisette-v3-server](https://github.com/Dadoum/anisette-v3-server)
- [FacuM/altserver-docker](https://github.com/FacuM/altserver-docker)

## 许可

MIT

## 故障排查

| 现象 | 排查 |
| --- | --- |
| `alt-anisette` 显示全部候选 DOWN | 检查容器出网（`docker exec AltServer curl -sI https://new.ani.sidestore.io`） |
| 代理日志出现连续 500 | `alt-anisette log 60`；`alt-anisette use auto` 后若仍失败，说明所有上游同时被 Apple 限流 |
| 内置 6969 返回 500 且日志 `ec=-29003` | 本机 ADI 被 Apple 环境一致性校验拒绝，属预期；请依赖公共上游 |
| `alt-devices` 列不出设备 | 同网段？27015 放行？`docker exec AltServer avahi-browse -rt _apple-mobdev2._tcp` |
| 设备连上但安装报 pairing 错误 | 路径 B 需 `/var/lib/lockdown` 内有该 UDID 的 plist；路径 A 需设备端导入配对文件 |
| Unraid 显示「第三方部署」 | 缺 `--label net.unraid.docker.managed=dockerman`，用 `unraid/install.sh` 重建 |

Apple Root CA 已内置（`assets/certs/AppleRootCA.pem`）。Debian/Mozilla 信任库移除了这枚 SHA1 旧根，而 `gsa.apple.com` 的链仍以它锚定，缺失会导致 provisioning TLS 失败。切勿把宿主的 `ca-certificates.crt` 覆盖挂载进容器。
