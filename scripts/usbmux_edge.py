#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
usbmux-edge —— usbmux 端序自适应前置代理

背景
----
netmuxd 在 TCP 监听模式下以 **小端(little-endian)** 解析 usbmux 报文的 16 字节头
（length / version / message / tag），而 iOS 侧标准 usbmux 客户端
（libimobiledevice、SideStore/AltStore 内置实现、Apple 官方 usbmuxd）一律使用
**大端(big-endian)**。两者直接对接会导致首帧 length 被误读成一个天文数字
（典型现象：netmuxd 日志 "Packet size: 1694564352" + "Not enough data to parse a
raw packet body"），连接随即被对端关闭 —— 表现为 SideStore 必须开启回环 VPN
（走本地 unix socket）才能工作。

本代理做三件事
--------------
1. 对外监听 0.0.0.0:<PUBLIC_PORT>，接受任意端序的 usbmux 客户端；
2. 按客户端首帧自动识别其端序（不靠猜：length 字段大小端解释只有一个落在合法区间）；
3. 对上游 netmuxd 统一以它期望的小端转发，回程再翻转回客户端的端序。

body 部分始终透传，不做任何解析，因此对所有 usbmux 消息
（ListDevices / Connect / Attached / Detached / ReadBUID ...）都成立。
"""
import os
import socket
import struct
import sys
import threading
import time

LISTEN_HOST = os.environ.get("USBMUX_EDGE_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("USBMUX_EDGE_PORT", "27015"))
UPSTREAM_HOST = os.environ.get("USBMUX_EDGE_UPSTREAM_HOST", "127.0.0.1")
UPSTREAM_PORT = int(os.environ.get("USBMUX_EDGE_UPSTREAM_PORT", "27016"))
IDLE_TIMEOUT = int(os.environ.get("USBMUX_EDGE_IDLE", "1800"))     # 空闲���连接回收(秒)
MAX_FRAME = 32 * 1024 * 1024                                      # 单帧上限 32MB
LOG = os.environ.get("USBMUX_EDGE_LOG", "1") == "1"

def log(msg):
    if LOG:
        sys.stdout.write("[%s] usbmux-edge: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
        sys.stdout.flush()

def flip_header(frame):
    """16 字节头中的 4 个 u32 端序翻转，body 原样保留。"""
    return struct.pack("<IIII", *struct.unpack(">IIII", frame[:16])) + frame[16:]

def detect_endian(buf):
    """返回 'be' / 'le' / None(数据不足或非法)。"""
    if len(buf) < 4:
        return None
    raw = buf[:4]
    be, le = struct.unpack(">I", raw)[0], struct.unpack("<I", raw)[0]
    be_ok = 16 <= be <= MAX_FRAME
    le_ok = 16 <= le <= MAX_FRAME
    if be_ok and not le_ok:
        return "be"
    if le_ok and not be_ok:
        return "le"
    if be_ok and le_ok:
        # 极端情况下两者都合法（极小帧），取更"像" header 的：version 字段应为 1
        if len(buf) >= 8:
            if struct.unpack(">I", buf[4:8])[0] == 1:
                return "be"
            if struct.unpack("<I", buf[4:8])[0] == 1:
                return "le"
        return "be"
    return None

def repack_header(frame, from_e, to_e):
    """把 16 字节头从 from_e 端序改为 to_e 端序，body 透传。"""
    if from_e == to_e:
        return frame
    return struct.pack(to_e + "IIII", *struct.unpack(from_e + "IIII", frame[:16])) + frame[16:]

def forward(src, dst, to_upstream, state):
    """按帧切割 + 端序转换后转发。

    上行(客户端→netmuxd)：解析用客户端端序，输出固定小端(LE)。
    下行(netmuxd→客户端)：解析固定小端(LE)，输出用客户端端序。
    下行固定按 LE 解析，因为 netmuxd 的应答恒为 LE，与客户端无关。
    """
    buf = b""
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            buf += data
            out = []
            while True:
                if to_upstream:
                    if state["endian"] is None:
                        e = detect_endian(buf)
                        if e is None:
                            break
                        state["endian"] = e
                        log("客户端端序判定: %s (来自 %s)" % (e.upper(), state["peer"]))
                    parse_e = ">" if state["endian"] == "be" else "<"
                    out_e = "<"
                else:
                    if state["endian"] is None:
                        # 客户端还没发过数据就收到下行：按 LE 解析，原样转出
                        parse_e = "<"
                        out_e = "<"
                    else:
                        parse_e = "<"
                        out_e = ">" if state["endian"] == "be" else "<"
                if len(buf) < 16:
                    break
                ln = struct.unpack(parse_e + "I", buf[:4])[0]
                if not (16 <= ln <= MAX_FRAME):
                    out.append(buf); buf = b""; break
                if len(buf) < ln:
                    break
                frame = buf[:ln]
                buf = buf[ln:]
                out.append(repack_header(frame, parse_e, out_e))
            if out:
                dst.sendall(b"".join(out))
            if len(buf) > MAX_FRAME:
                break
    except (socket.timeout, OSError):
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass

def handle(client, addr):
    peer = "%s:%d" % addr[:2]
    try:
        client.settimeout(IDLE_TIMEOUT)
        up = socket.create_connection((UPSTREAM_HOST, UPSTREAM_PORT), timeout=10)
        up.settimeout(IDLE_TIMEOUT)
    except OSError as e:
        log("上游连接失败 %s: %s" % (peer, e))
        client.close()
        return
    state = {"endian": None, "peer": peer}
    t1 = threading.Thread(target=forward, args=(client, up, True, state), daemon=True)
    t2 = threading.Thread(target=forward, args=(up, client, False, state), daemon=True)
    t1.start(); t2.start()
    t1.join(); t2.join()
    try: up.close()
    except OSError: pass
    try: client.close()
    except OSError: pass

def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(64)
    log("监听 %s:%d → 上游 %s:%d（端序自适应）" % (LISTEN_HOST, LISTEN_PORT, UPSTREAM_HOST, UPSTREAM_PORT))
    while True:
        try:
            c, a = srv.accept()
        except OSError:
            continue
        threading.Thread(target=handle, args=(c, a), daemon=True).start()

if __name__ == "__main__":
    main()
