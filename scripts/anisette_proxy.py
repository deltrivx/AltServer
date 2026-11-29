#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
anisette-proxy —— 固定本地端点 + 多上游自动探测 / 故障转移 / 手动选择

AltServer 只认一个固定地址（ALTSERVER_ANISETTE_SERVER=http://127.0.0.1:6970），
本代理负责把 GET / 与 /v3/* 请求转发到当前最优的 anisette 上游，
并在后台上游健康探测：失败自动摘除、恢复自动回选、支持 CLI 手动指定。

控制端点（不转发给上游）：
  GET  /_status          当前上游 + 各候选健康度
  GET  /_probe           立即触发一轮全量探测
  POST /_select          {"target": "<name>|auto"}  手动选择 / 交回自动
  GET  /_servers         候选清单
  GET  /_healthz         代理自身存活
"""
import json
import os
import ssl
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------- 配置
LISTEN_HOST = os.environ.get("ANISETTE_PROXY_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("ANISETTE_PROXY_PORT", "6970"))
DATA_DIR = os.environ.get("ALTSERVER_DATA_DIR", "/app/data")
CONF_DIR = os.path.join(DATA_DIR, "anisette")

SERVERS_FILE = os.path.join(CONF_DIR, "servers.json")
SELECT_FILE = os.path.join(CONF_DIR, "selection.json")
STATE_FILE = os.path.join(CONF_DIR, "state.json")

PROBE_INTERVAL = int(os.environ.get("ANISETTE_PROBE_INTERVAL", "120"))   # 正常轮询间隔(秒)
PROBE_TIMEOUT = int(os.environ.get("ANISETTE_PROBE_TIMEOUT", "12"))
FAIL_THRESHOLD = int(os.environ.get("ANISETTE_FAIL_THRESHOLD", "2"))     # 连续失败 N 次判定 down
DOWN_COOLDOWN = int(os.environ.get("ANISETTE_DOWN_COOLDOWN", "180"))     # down 后冷却(秒)再试
PREFER_LOCAL = os.environ.get("ANISETTE_PREFER_LOCAL", "false").lower() in ("1", "true", "yes")
FWD_TIMEOUT = int(os.environ.get("ANISETTE_FWD_TIMEOUT", "40"))

# 用户在模板里自定义候选（不改文件即可增删）：
#   ANISETTE_SERVERS="家宽Mac=http://192.168.1.20:6969,备用=https://ani.example.com"
#   ANISETTE_SERVERS_ONLY=true  则完全替换内置清单（内置 local 实例始终保留可用）
UA = "akd/1.0 CFNetwork/808.1.4"

def _parse_servers_env():
    raw = os.environ.get("ANISETTE_SERVERS", "").strip()
    if not raw:
        return []
    out = []
    for i, item in enumerate(raw.split(",")):
        item = item.strip()
        if not item:
            continue
        if "=" in item:
            name, url = item.split("=", 1)
        else:
            name, url = "custom%d" % (i + 1), item
        name, url = name.strip(), url.strip().rstrip("/")
        if not url.startswith("http"):
            log("忽略非法候选 %r（需以 http/https 开头）" % item)
            continue
        out.append({"name": name, "url": url, "priority": 200 + i,
                    "note": "来自 ANISETTE_SERVERS 环境变量"})
    return out

# 启动时初始选择：ANISETTE_MODE=auto|manual，ANISETTE_SELECT=<名称或URL>
ENV_SERVERS = _parse_servers_env()
SERVERS_ONLY = os.environ.get("ANISETTE_SERVERS_ONLY", "false").lower() in ("1", "true", "yes")
ENV_MODE = os.environ.get("ANISETTE_MODE", "").strip().lower()
ENV_SELECT = os.environ.get("ANISETTE_SELECT", "").strip()
LOCAL_ENTRY = {"name": "local", "url": "http://127.0.0.1:6969", "priority": 80,
               "enabled": True, "note": "容器内置 anisette-v3 实例"}

# 默认候选清单：2026-11-29 实测 v1 端点可用的公共实例
DEFAULT_SERVERS = [
    {"name": "sidestore-new",  "url": "https://new.ani.sidestore.io",       "priority": 10,
     "note": "native-c 0.2.0 / macOS 10.12.6 akd 身份，实测 0.7s"},
    {"name": "jkcoxson-mac",   "url": "https://mac-ani.jkcoxson.com",       "priority": 20,
     "note": "native-c 0.2.0 / macOS 10.12.6 akd 身份，实测 0.8s"},
    {"name": "sidestore-zip",  "url": "https://ani.sidestore.zip",          "priority": 40,
     "note": "v2.2.2 / Xcode 伪装身份"},
    {"name": "sidestore-xyz",  "url": "https://ani.846969.xyz",             "priority": 42,
     "note": "v2.2.2，与 sidestore-zip 同一后端（共享机器身份）"},
    {"name": "npeg",           "url": "https://ani.npeg.us",                "priority": 44,
     "note": "v2.2.2，与 sidestore-zip 同一后端（共享机器身份）"},
    {"name": "crystall1ne",    "url": "https://anisette.crystall1ne.dev",   "priority": 50,
     "note": "v2.2.2 / Xcode 伪装身份"},
    {"name": "jayden",         "url": "https://ani.jaydenha.uk",            "priority": 52,
     "note": "v2.2.2 / Xcode 伪装身份"},
    {"name": "flydev",         "url": "https://ani3server.fly.dev",         "priority": 54,
     "note": "v2.1.0 / Xcode 伪装身份"},
    {"name": "ethxn-omni",     "url": "https://omni.ethxn.xyz",             "priority": 56,
     "note": "omnisette-server 1.0.0-beta.1"},
    {"name": "stex",           "url": "https://ani.xu30.top",               "priority": 60,
     "note": "v2.2.2 / Xcode 伪装身份，延迟较高"},
    {"name": "uwucloud",       "url": "https://ani.uwucloud.fun",           "priority": 70,
     "note": "v2.2.2，实测不稳定"},
]

SSL_CTX = ssl.create_default_context()
# 容器内已通过 update-ca-certificates 注入 Apple Root CA；此处再显式加载一次做兜底
for _ca in ("/usr/local/share/ca-certificates/apple-root-ca.crt",
            "/etc/ssl/certs/ca-certificates.crt"):
    try:
        if os.path.exists(_ca):
            SSL_CTX.load_verify_locations(cafile=_ca)
    except Exception:
        pass

LOCK = threading.RLock()


def log(msg):
    sys.stdout.write("[%s] anisette-proxy: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    sys.stdout.flush()


# ---------------------------------------------------------------- 配置文件
def ensure_conf():
    os.makedirs(CONF_DIR, exist_ok=True)
    if not os.path.exists(SERVERS_FILE):
        base = [] if SERVERS_ONLY else list(DEFAULT_SERVERS)
        cfg = {"auto_select": True, "prefer_local": PREFER_LOCAL,
               "probe_interval": PROBE_INTERVAL,
               "servers": base + ENV_SERVERS + [LOCAL_ENTRY]}
        with open(SERVERS_FILE, "w") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        log("生成默认候选清单 -> %s (%d 个)" % (SERVERS_FILE, len(cfg["servers"])))


def load_conf():
    ensure_conf()
    with open(SERVERS_FILE) as f:
        cfg = json.load(f)
    cfg.setdefault("servers", [])
    cfg.setdefault("auto_select", True)
    cfg.setdefault("prefer_local", PREFER_LOCAL)
    # env 提供的候选以 env 为准（同名覆盖，URL 变化则替换）
    if ENV_SERVERS:
        if SERVERS_ONLY:
            cfg["servers"] = [x for x in cfg["servers"] if x["name"] == "local"]
        for e in ENV_SERVERS:
            for i, cur in enumerate(cfg["servers"]):
                if cur["name"] == e["name"]:
                    cfg["servers"][i] = dict(e)
                    break
            else:
                cfg["servers"].append(dict(e))
    # 内置实例始终存在（enabled 可关）
    if not any(s["name"] == "local" for s in cfg["servers"]):
        cfg["servers"].append(dict(LOCAL_ENTRY))
    return cfg


def load_select():
    try:
        with open(SELECT_FILE) as f:
            return json.load(f)
    except Exception:
        return {"mode": "auto", "target": ""}


def save_select(sel):
    tmp = SELECT_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sel, f, indent=2)
    os.replace(tmp, SELECT_FILE)


def save_state(state):
    try:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


# ---------------------------------------------------------------- 运行时状态
class Registry:
    def __init__(self):
        self.servers = []          # [{name,url,priority,enabled,note}]
        self.health = {}           # name -> dict
        self.current = ""          # 当前上游 name
        self.current_url = ""
        self.last_served = ""   # 最近一次真正服务成功的上游（探测未完成时用于展示）
        self.last_switch = 0.0
        self.switch_reason = ""

    def refresh_servers(self):
        cfg = load_conf()
        with LOCK:
            self.servers = [s for s in cfg["servers"] if s.get("enabled", True)]
            for s in self.servers:
                self.health.setdefault(s["name"], {
                    "ok": None, "latency": None, "fails": 0,
                    "last_ok": 0, "last_err": "", "down_until": 0, "mdm": "",
                })
        return cfg


REG = Registry()


# ---------------------------------------------------------------- 探测
def probe_one(entry, _retry=0):
    """探测单个上游。内置实例(local)启动较慢，连接被拒时短重试，避免启动期误判。"""
    url = entry["url"].rstrip("/") + "/"
    t0 = time.time()
    h = {"ok": False, "latency": None, "err": "", "mdm": ""}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
        with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT, context=SSL_CTX) as r:
            body = r.read().decode("utf-8", "ignore")
            code = r.status
        h["latency"] = round(time.time() - t0, 2)
        if code != 200:
            h["err"] = "HTTP %d" % code
            return h
        j = json.loads(body)
        need = ("X-Apple-I-MD", "X-Apple-I-MD-M", "X-MMe-Client-Info")
        missing = [k for k in need if not j.get(k)]
        if missing:
            h["err"] = "字段缺失: " + ",".join(missing)
            return h
        h["ok"] = True
        h["mdm"] = j.get("X-Apple-I-MD-M", "")[:16]
    except urllib.error.HTTPError as e:
        h["latency"] = round(time.time() - t0, 2)
        if entry.get("name") == "local" and e.code >= 500:
            h["err"] = "HTTP %d（内置实例被 Apple 以 -29003 拒绝，属预期，仅兜底）" % e.code
        else:
            h["err"] = "HTTP %d" % e.code
    except urllib.error.URLError as e:
        refused = isinstance(getattr(e, "reason", None), ConnectionRefusedError) or \
                  "Connection refused" in str(getattr(e, "reason", ""))
        if entry.get("name") == "local" and refused and _retry < 3:
            time.sleep(3)
            return probe_one(entry, _retry + 1)
        h["latency"] = round(time.time() - t0, 2)
        h["err"] = "连接失败: %s" % str(e.reason)[:100]
    except Exception as e:
        h["err"] = "%s: %s" % (type(e).__name__, str(e)[:120])
        h["latency"] = round(time.time() - t0, 2)
    return h


def probe_all(reason="scheduled"):
    with LOCK:
        entries = list(REG.servers)
    results = {}

    def worker(e):
        results[e["name"]] = probe_one(e)

    ths = [threading.Thread(target=worker, args=(e,), daemon=True) for e in entries]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=PROBE_TIMEOUT + 5)

    now = time.time()
    with LOCK:
        for e in entries:
            n = e["name"]
            r = results.get(n)
            if r is None:
                r = {"ok": False, "err": "probe timeout", "latency": None, "mdm": ""}
            st = REG.health.setdefault(n, {})
            if r["ok"]:
                st["ok"] = True
                st["latency"] = r["latency"]
                st["fails"] = 0
                st["last_ok"] = now
                st["last_err"] = ""
                st["down_until"] = 0
                st["mdm"] = r.get("mdm", "")
            else:
                st["ok"] = False
                st["fails"] = int(st.get("fails", 0)) + 1
                st["last_err"] = r.get("err", "")
                st["latency"] = r.get("latency")
                if st["fails"] >= FAIL_THRESHOLD:
                    st["down_until"] = now + DOWN_COOLDOWN
        pick_best_locked(now, reason)
        snapshot = build_status_locked()
    save_state(snapshot)
    log("探测完成(%s) 当前上游=%s" % (reason, REG.current))
    return snapshot


def candidates_locked(now, prefer_local):
    out = []
    for e in REG.servers:
        n = e["name"]
        st = REG.health.get(n, {})
        if st.get("down_until", 0) > now:
            continue
        if st.get("ok") is False and st.get("fails", 0) >= FAIL_THRESHOLD:
            continue
        pr = int(e.get("priority", 100))
        if e["name"] == "local" and (prefer_local or PREFER_LOCAL):
            pr = -1
        lat = st.get("latency")
        lat = 999 if lat is None else lat
        out.append((pr, lat, e["name"], e))
    out.sort(key=lambda x: (x[0], x[1]))
    return [(n, e) for _, _, n, e in out]


def pick_best_locked(now, reason=""):
    cfg = load_conf()
    sel = load_select()
    prefer_local = bool(cfg.get("prefer_local", PREFER_LOCAL))

    if sel.get("mode") == "manual" and sel.get("target"):
        tgt = sel["target"]
        for e in REG.servers:
            if e["name"] == tgt or e["url"].rstrip("/") == tgt.rstrip("/"):
                st = REG.health.get(e["name"], {})
                # 手动指定即使不健康也先用；连续失败超阈值才回退自动
                if st.get("fails", 0) >= max(FAIL_THRESHOLD + 1, 3):
                    log("手动目标 %s 连续失败 %d 次，回退自动选择" % (e["name"], st["fails"]))
                    save_select({"mode": "auto", "target": ""})
                    break
                if REG.current != e["name"]:
                    REG.current = e["name"]
                    REG.current_url = e["url"].rstrip("/")
                    REG.last_switch = now
                    REG.switch_reason = "manual:" + (reason or "cli")
                    log("切换到手动指定上游 %s (%s)" % (e["name"], REG.current_url))
                return True
        # 手动目标不存在 -> 忽略，走自动

    cands = candidates_locked(now, prefer_local)
    if not cands:
        cfg2 = load_conf()
        cands = [(s["name"], s) for s in cfg2["servers"] if s.get("enabled", True)][:1]
    if not cands:
        return False
    name, entry = cands[0]
    if REG.current != name:
        REG.current = name
        REG.current_url = entry["url"].rstrip("/")
        REG.last_switch = now
        REG.switch_reason = "auto:" + (reason or "scheduled")
        log("自动切换到上游 %s (%s)" % (name, REG.current_url))
    return True


def build_status_locked():
    cfg = load_conf()
    sel = load_select()
    items = []
    for e in REG.servers:
        st = REG.health.get(e["name"], {})
        items.append({
            "name": e["name"], "url": e["url"], "priority": e.get("priority", 100),
            "note": e.get("note", ""),
            "ok": st.get("ok"), "latency": st.get("latency"),
            "fails": st.get("fails", 0), "last_ok": st.get("last_ok", 0),
            "last_err": st.get("last_err", ""),
            "down": st.get("down_until", 0) > time.time(),
            "mdm": st.get("mdm", ""),
            "current": e["name"] == REG.current,
        })
    return {
        "current": REG.current, "current_url": REG.current_url,
        "last_served": REG.last_served,
        "switch_reason": REG.switch_reason, "last_switch": REG.last_switch,
        "mode": sel.get("mode", "auto"), "manual_target": sel.get("target", ""),
        "prefer_local": bool(cfg.get("prefer_local", PREFER_LOCAL)),
        "probe_interval": cfg.get("probe_interval", PROBE_INTERVAL),
        "servers": items, "ts": time.time(),
    }


# ---------------------------------------------------------------- 转发
def _forward_to(url, method, path, headers, body):
    target = url.rstrip("/") + path
    hdrs = {k: v for k, v in headers.items()
            if k.lower() not in ("host", "content-length", "connection", "accept-encoding")}
    hdrs["User-Agent"] = headers.get("User-Agent", UA)
    hdrs["Accept-Encoding"] = "identity"
    req = urllib.request.Request(target, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=FWD_TIMEOUT, context=SSL_CTX) as r:
        return r.status, dict(r.headers), r.read()


def _mark_fail(name, err, hard=True):
    with LOCK:
        st = REG.health.setdefault(name, {})
        st["fails"] = int(st.get("fails", 0)) + 1
        st["ok"] = False
        st["last_err"] = err[:160]
        if hard and st["fails"] >= FAIL_THRESHOLD:
            st["down_until"] = time.time() + DOWN_COOLDOWN
        pick_best_locked(time.time(), "failover")


def forward_with_failover(method, path, headers, body):
    """先打当前上游；失败则临时借用自动候选（不改变手动 pin），最多再试 2 个。"""
    tried = []
    with LOCK:
        first = (REG.current, REG.current_url)
        backup = [e for n, e in candidates_locked(time.time(), False)
                  if e["name"] != REG.current][:2]
    plan = ([first] if first[0] else []) + [(e["name"], e["url"].rstrip("/")) for e in backup]

    for name, url in plan:
        if not url:
            continue
        try:
            out = _forward_to(url, method, path, headers, body)
            with LOCK:
                REG.last_served = name
            return out
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                tried.append("%s:%d" % (name, e.code))
                _mark_fail(name, "HTTP %d" % e.code, hard=(name == first[0]))
                log("上游 %s 返回 %d，尝试下一个" % (name, e.code))
                continue
            return e.code, dict(e.headers), e.read()
        except Exception as e:
            tried.append("%s:%s" % (name, type(e).__name__))
            _mark_fail(name, str(e), hard=(name == first[0]))
            log("上游 %s 请求异常 %s，尝试下一个" % (name, type(e).__name__))
            continue
    raise RuntimeError("all upstreams failed: %s" % tried)


# ---------------------------------------------------------------- HTTP 服务
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "anisette-proxy/1.0"

    def log_message(self, fmt, *args):
        pass  # 静默，避免刷爆 supervisor 日志

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        path = self.path
        base = path.split("?")[0]

        # ---- 控制端点 ----
        if base == "/_healthz":
            return self._json({"ok": True, "current": REG.current})
        if base == "/_status":
            with LOCK:
                return self._json(build_status_locked())
        if base == "/_servers":
            with LOCK:
                return self._json({"servers": REG.servers, "current": REG.current})
        if base == "/_probe":
            return self._json(probe_all("manual-probe"))
        if base == "/_select" and method == "POST":
            n = int(self.headers.get("Content-Length", 0) or 0)
            raw = self.rfile.read(n) if n else b"{}"
            try:
                payload = json.loads(raw.decode() or "{}")
            except Exception:
                return self._json({"error": "invalid json"}, 400)
            tgt = (payload.get("target") or "").strip()
            if not tgt:
                return self._json({"error": "target required"}, 400)
            if tgt.lower() == "auto":
                save_select({"mode": "auto", "target": ""})
                with LOCK:
                    pick_best_locked(time.time(), "cli-auto")
                return self._json({"ok": True, "mode": "auto", "current": REG.current})
            found = None
            tgt_l = tgt.lower().rstrip("/")
            tgt_host = tgt_l.split("://")[-1].split("/")[0]
            for e in REG.servers:
                if e["name"] == tgt or e["url"].rstrip("/") == tgt_l:
                    found = e
                    break
            if not found:   # 允许只写域名，如 mac-ani.jkcoxson.com
                for e in REG.servers:
                    if e["url"].rstrip("/").lower().split("://")[-1].split("/")[0] == tgt_host:
                        found = e
                        break
            if not found:   # 允许名称前缀唯一匹配，如 jkcoxson
                cands = [e for e in REG.servers if e["name"].lower().startswith(tgt_l)]
                if len(cands) == 1:
                    found = cands[0]
            if not found:
                names = ", ".join(e["name"] for e in REG.servers)
                return self._json({"error": "unknown target: %s" % tgt, "available": names}, 404)
            save_select({"mode": "manual", "target": found["name"]})
            with LOCK:
                pick_best_locked(time.time(), "cli-manual")
            return self._json({"ok": True, "mode": "manual",
                               "current": REG.current, "url": REG.current_url})

        # ---- 业务转发 ----
        n = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(n) if n else None
        try:
            code, hdrs, data = forward_with_failover(method, path, dict(self.headers), body)
        except Exception as e:
            log("转发失败: %s" % e)
            tb = traceback.format_exc().splitlines()[-3:]
            return self._json({"error": "upstream failure", "detail": str(e), "trace": tb}, 502)
        self.send_response(code)
        for k, v in hdrs.items():
            if k.lower() in ("content-length", "connection", "transfer-encoding", "content-encoding"):
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


def scheduler():
    # 首轮探测由 startup 线程负责，这里先等一个周期，避免启动瞬间对上游重复打两遍
    time.sleep(max(30, int(load_conf().get("probe_interval", PROBE_INTERVAL) or PROBE_INTERVAL)))
    while True:
        try:
            cfg = load_conf()
            REG.refresh_servers()
            interval = int(cfg.get("probe_interval", PROBE_INTERVAL) or PROBE_INTERVAL)
            probe_all("scheduled")
            time.sleep(max(30, interval))
        except Exception:
            log("调度器异常:\n" + traceback.format_exc())
            time.sleep(30)


def init_selection_from_env():
    """首次启动按 ANISETTE_MODE / ANISETTE_SELECT 落盘初始选择；已存在选择则不覆盖。"""
    if os.path.exists(SELECT_FILE):
        return
    mode = ENV_MODE if ENV_MODE in ("auto", "manual") else "auto"
    target = ""
    if mode == "manual" and ENV_SELECT:
        cfg = load_conf()
        hit = None
        for srv in cfg.get("servers", []):
            if srv["name"] == ENV_SELECT or srv["url"].rstrip("/") == ENV_SELECT.rstrip("/"):
                hit = srv
                break
        if hit:
            target = hit["name"]
            log("初始手动上游 = %s (%s)" % (hit["name"], hit["url"]))
        else:
            mode = "auto"
            log("ANISETTE_SELECT=%r 未在候选清单中命中，回退 auto" % ENV_SELECT)
    save_select({"mode": mode, "target": target})
    log("初始化选择模式 = %s" % mode)


def main():
    ensure_conf()
    init_selection_from_env()
    REG.refresh_servers()
    log("启动探测中（%d 个候选）…" % len(REG.servers))

    # 先 bind 再探测：容器内 AltServer 的 priority 低于本进程时可能立刻发起请求，
    # 端口必须尽早就绪，否则会被 Connection refused 直接打挂一次签名流程。
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    srv.daemon_threads = True
    log("已监听 %s:%d（上游探测进行中，首批请求将按候选顺序现场择优）"
        % (LISTEN_HOST, LISTEN_PORT))

    def startup():
        probe_all("startup")
        log("启动探测完成，当前上游=%s (%s)" % (REG.current, REG.current_url))

    threading.Thread(target=startup, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
