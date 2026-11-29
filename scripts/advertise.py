#!/usr/bin/env python3
"""独立 mDNS 广告守护：向宿主/容器 Avahi 注册 _altserver._tcp 与 _apple-mobdev2._tcp。

AltServer-Linux 本身是触发式 CLI（装一次就退出），不能当守护进程用；
而 iOS 端 AltStore 靠 _altserver._tcp 发现服务器，所以把广告单独拆出来常驻。

依赖 libdns_sd.so（avahi-compat-libdns_sd）+ 可用的 D-Bus system bus。
若 D-Bus 不可用则直接以 0 退出，由 supervisord 不重启（exitcodes=0）。
"""
import ctypes
import os
import socket
import sys
import time

PORT = int(os.environ.get("ALTSERVER_ADVERTISE_PORT", "27015"))
TXT = b"\x10serverID=1234567"


def main():
    sock = "/var/run/dbus/system_bus_socket"
    if not os.path.exists(sock):
        print(f"[advertise] D-Bus socket 不存在（{sock}），跳过 mDNS 广告", flush=True)
        return 0
    try:
        dll = ctypes.CDLL("libdns_sd.so")
    except OSError as e:
        print(f"[advertise] libdns_sd.so 不可用: {e}", flush=True)
        return 0

    refs = []
    for regtype in (b"_altserver._tcp", b"_apple-mobdev2._tcp"):
        sd_ref = ctypes.c_int()
        ret = dll.DNSServiceRegister(
            ctypes.byref(sd_ref), 0, 0,
            None, regtype, None, None,
            ctypes.c_uint16(socket.htons(PORT)),  # Bonjour 要求网络字节序，否则 27015 会被读成 34665
            ctypes.c_uint16(len(TXT)), TXT,
            None, None,
        )
        print(f"[advertise] {regtype.decode()} -> {PORT} ret={ret}", flush=True)
        refs.append(sd_ref)

    print("[advertise] 广告已注册，守护中", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
