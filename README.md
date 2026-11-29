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
| Anisette v3 | AOSKit 数据模拟 | 复用 dadoum 官方镜像产物，内置运行 |
| Avahi + D-Bus | mDNS 服务发现 | 让 iOS 设备能发现本机 AltServer |

镜像在 GitHub Actions 云端构建并推送 GHCR，仓库本身不参与本地构建。

## 特性

- **无 USB 直通**：不需要 `privileged`、不需要映射 `/dev/bus/usb`，纯网络侧载
- **单容器闭环**：Anisette v3 内置并只监听 `127.0.0.1:6969`，不额外暴露端口
- **host 网络就绪**：mDNS 广播与设备直连一体，适配 Unraid / NAS 场景
- **严格 Unraid 模板**：`unraid/my-AltServer.xml` 为 Container v2 规范模板，可直接放入 `templates-user`
- **GHCR 云端构建**：多阶段编译 libimobiledevice 全套库，构建缓存复用

## 快速开始

```bash
docker run -d \
  --name AltServer \
  --network host \
  --restart unless-stopped \
  -e TZ=Asia/Shanghai \
  -v /mnt/user/appdata/altserver/ipa:/app/ipa \
  -v /mnt/user/appdata/altserver/data:/app/data \
  -v /mnt/user/appdata/altserver/log:/app/log \
  ghcr.io/deltrivx/altserver:latest
```

或使用 compose：

```bash
git clone https://github.com/deltrivx/AltServer.git
cd AltServer
docker compose up -d
```

## Unraid 部署

1. 拉取镜像：`docker pull ghcr.io/deltrivx/altserver:latest`
2. 图标：把 `assets/icon.png` 复制到 `/mnt/user/icons/AltServer.png`
3. 模板：把 `unraid/my-AltServer.xml` 复制到 `/boot/config/plugins/dockerMan/templates-user/my-AltServer.xml`
4. 打开 Unraid → Docker → Add Container → 选择 **AltServer** 模板 → 应用

模板参数：

| 类型 | 名称 | 容器路径 / 变量 | 默认值 |
| --- | --- | --- | --- |
| Path | IPA 目录 | `/app/ipa` | `/mnt/user/appdata/altserver/ipa` |
| Path | 数据目录 | `/app/data` | `/mnt/user/appdata/altserver/data` |
| Path | 日志目录 | `/app/log` | `/mnt/user/appdata/altserver/log` |
| Variable | 时区 | `TZ` | `Asia/Shanghai` |
| Variable | Anisette 地址 | `ALTSERVER_ANISETTE_SERVER` | `http://127.0.0.1:6969` |
| Variable | netmuxd 日志级别 | `RUST_LOG` | `info` |

网络必须为 **host**（mDNS 与设备发现依赖）；容器**不需要**特权模式。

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

## 端口

| 端口 | 服务 | 暴露范围 |
| --- | --- | --- |
| 27015/tcp | netmuxd（usbmux over TCP） | 局域网 |
| 6969/tcp | Anisette v3 | 仅 `127.0.0.1` |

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

## 故障排查：Anisette 返回 500

镜像已内置 Apple Root CA（SHA1 旧根）。Mozilla/Debian 信任库已移除该根，而 `gsa.apple.com` 的证书链仍以它锚定，缺失会导致 anisette provisioning 失败（`GET /` 返回 500、AltServer 签名报错）。

自检：

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:6969/
```

返回 200 为正常；返回 500 请确认未把宿主的 `ca-certificates.crt` 覆盖挂载进容器。
