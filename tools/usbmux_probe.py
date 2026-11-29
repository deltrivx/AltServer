#!/usr/bin/env python3
"""usbmux ListDevices 探针：验证 27015 对 BE / LE 两种端序都可用。"""
import plistlib
import socket
import struct
import sys

PLIST_BODY = plistlib.dumps({"MessageType": "ListDevices", "ClientVersionString": "probe", "ProgName": "probe"})


def frame(length, version, msg, tag, body, big_endian):
    fmt = ">IIII" if big_endian else "<IIII"
    return struct.pack(fmt, length, version, msg, tag) + body


def probe(host, port, big_endian):
    tag = "BE" if big_endian else "LE"
    try:
        s = socket.create_connection((host, port), timeout=8)
        body = PLIST_BODY
        total = 16 + len(body)
        s.sendall(frame(total, 1, 8, 1, body, big_endian))
        hdr = s.recv(16)
        if len(hdr) < 16:
            return f"{tag}: short header ({len(hdr)}B)"
        fmt = ">IIII" if big_endian else "<IIII"
        length, version, msg, tg = struct.unpack(fmt, hdr)
        payload = b""
        while len(payload) < length - 16:
            chunk = s.recv(length - 16 - len(payload))
            if not chunk:
                break
            payload += chunk
        s.close()
        d = plistlib.loads(payload)
        n = len(d.get("DeviceList") or [])
        return f"{tag}: len={length} msg={msg} DeviceList={n} -> {'PASS' if n is not None else 'FAIL'}"
    except Exception as e:
        return f"{tag}: ERROR {type(e).__name__}: {e}"


if __name__ == "__main__":
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 27015
    for be in (True, False):
        print(probe(host, port, be))
