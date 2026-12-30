# -*- coding: utf-8 -*-
"""魔法骑士 · 内置 HTTP Web 控制台（零第三方依赖，支持公网 HTTP Basic Auth）"""
import base64
import collections
import hmac
import http.server
import json
import mimetypes
import os
import signal
import sys
import threading
import time
import urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import notifier

_STATIC_DIR = os.path.join(ROOT, "web")
_ALLOWED_API = frozenset({
    "get_init_state", "start_bot", "stop_after_match", "force_stop", "skip_rest",
    "refresh_stamp_balance", "save_round_config", "save_run_selection", "save_config", "reset_default_config",
    "test_push_notification", "preview_claimable_rewards", "claim_daily_tasks",
    "claim_achievements", "run_daily_sign", "get_sign_state", "get_qmx_state", "stop_qmx", "check_for_update", "ack_welcome", "open_github_repo", "get_battle_history", "get_timeout_screenshot", "trigger_douyu_login", "get_qr_login_state",
    "refresh_qr_login", "cancel_qr_login", "logout_account",
    "open_data_dir", "export_debug_logs", "clear_summary_logs", "clear_debug_logs",
    "copy_to_clipboard",
})


def load_web_auth(user=None, password=None):
    notifier._load_dotenv_once()
    u = str(user if user is not None else os.environ.get("MK_WEB_USER") or "").strip()
    p = str(password if password is not None else os.environ.get("MK_WEB_PASS") or "")
    return u, p


def _check_basic_auth(header_val, expected_user, expected_pass):
    if not expected_user and not expected_pass:
        return True
    if not header_val or not header_val.startswith("Basic "):
        return False
    try:
        raw = base64.b64decode(header_val[6:].strip()).decode("utf-8")
        if ":" not in raw:
            return False
        u, p = raw.split(":", 1)
        return hmac.compare_digest(u, expected_user) and hmac.compare_digest(p, expected_pass)
    except Exception:
        return False


def create_server(host="0.0.0.0", port=8765, user=None, password=None, allow_no_auth=False):
    import desktop_app

    auth_user, auth_pass = load_web_auth(user, password)
    is_loopback = host in ("127.0.0.1", "localhost", "::1")
    if (not auth_user or not auth_pass) and not is_loopback and not allow_no_auth:
        raise ValueError(
            "公网/非本机绑定 (%s) 必须配置账号密码（MK_WEB_USER / MK_WEB_PASS 或 --web-user / --web-pass）" % host
        )

    # 轻量 IP 登录失败限流：60 秒内失败满 5 次，锁定 300 秒返回 429
    _auth_lock = threading.Lock()
    _auth_fails = {}       # ip -> deque of monotonic timestamps
    _auth_locked_until = {}  # ip -> monotonic deadline
    _AUTH_MAX_FAILS = 5
    _AUTH_WINDOW_SEC = 60.0
    _AUTH_LOCK_SEC = 300.0

    ctrl = desktop_app.AppController()
    ctrl.web_mode = True
    api = desktop_app.BridgeAPI(ctrl)

    ev_lock = threading.Lock()
    ev_seq = [0]
    ev_buf = collections.deque(maxlen=400)

    def _on_batch(batch):
        with ev_lock:
            ev_seq[0] += 1
            ev_buf.append((ev_seq[0], batch))

    ctrl.batch_sink = _on_batch
    ctrl.start_background_tasks()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _require_auth(self):
            if not auth_user and not auth_pass:
                return True
            ip = (self.client_address[0] if self.client_address else "") or "unknown"
            now = time.monotonic()
            with _auth_lock:
                until = _auth_locked_until.get(ip, 0.0)
                if until > now:
                    retry = max(1, int(until - now))
                    self.send_response(429)
                    self.send_header("Retry-After", str(retry))
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    body = f"429 Too Many Requests (retry after {retry}s)".encode("utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return False
                if until:
                    _auth_locked_until.pop(ip, None)
            if _check_basic_auth(self.headers.get("Authorization", ""), auth_user, auth_pass):
                with _auth_lock:
                    _auth_fails.pop(ip, None)
                    _auth_locked_until.pop(ip, None)
                return True
            with _auth_lock:
                dq = _auth_fails.setdefault(ip, collections.deque())
                while dq and now - dq[0] > _AUTH_WINDOW_SEC:
                    dq.popleft()
                dq.append(now)
                if len(dq) >= _AUTH_MAX_FAILS:
                    _auth_locked_until[ip] = now + _AUTH_LOCK_SEC
                    dq.clear()
                if len(_auth_fails) > 2048:
                    _auth_fails.clear()
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="MagicKnightBot Web UI"')
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            body = b"401 Unauthorized"
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False

        def _send_json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._require_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/events":
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    since = int((qs.get("since") or ["0"])[0])
                except Exception:
                    since = 0
                with ev_lock:
                    items = [b for seq, b in ev_buf if seq > since]
                    cur_seq = ev_seq[0]
                return self._send_json({"seq": cur_seq, "batches": items})

            if path == "/favicon.ico":
                ico_path = os.path.join(ROOT, "game_data", "icon.ico")
                if os.path.isfile(ico_path):
                    with open(ico_path, "rb") as f:
                        ico = f.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/x-icon")
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.send_header("Content-Length", str(len(ico)))
                    self.end_headers()
                    self.wfile.write(ico)
                    return

            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            base_dir = os.path.normpath(_STATIC_DIR)
            full = os.path.normpath(os.path.join(base_dir, rel))
            try:
                safe = os.path.commonpath([full, base_dir]) == base_dir
            except ValueError:
                safe = False
            if not safe or not os.path.isfile(full):
                self.send_error(404)
                return
            mime = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
                mime += "; charset=utf-8"
            with open(full, "rb") as f:
                data = f.read()
            if rel == "index.html":
                data = data.replace(b"</head>", b"<script>window.__MK_WEB_MODE__=true;</script></head>", 1)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if not self._require_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            if not parsed.path.startswith("/api/"):
                self.send_error(404)
                return
            method = parsed.path[5:].strip("/")
            if method not in _ALLOWED_API:
                return self._send_json({"ok": False, "message": f"未知接口: {method}"}, status=404)
            try:
                ln = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(ln) if ln > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8")) if raw else {}
                args = payload.get("args", []) if isinstance(payload, dict) else []
                if not isinstance(args, list):
                    args = [args]
                fn = getattr(api, method)
                res = fn(*args)
                return self._send_json({"ok": True, "result": res})
            except Exception as e:
                return self._send_json({"ok": False, "message": str(e)}, status=500)

    httpd = http.server.ThreadingHTTPServer((host, int(port)), Handler)
    httpd._mk_ctrl = ctrl
    return httpd


def serve_forever(host="0.0.0.0", port=8765, user=None, password=None, allow_no_auth=False):
    httpd = create_server(host=host, port=port, user=user, password=password, allow_no_auth=allow_no_auth)
    auth_u, auth_p = load_web_auth(user, password)
    auth_desc = f"Basic Auth 已启用（账号: {auth_u}）" if (auth_u and auth_p) else "无认证（仅本机）"
    print(f"[WebUI] 已启动: http://{host}:{port}  |  {auth_desc}", flush=True)

    stopping = threading.Event()
    prev_handlers = {}

    def _on_stop_sig(signum, _frame):
        if stopping.is_set():
            return
        stopping.set()
        print(f"[WebUI] 收到退出信号 ({signum})，正在快速关闭服务...", flush=True)
        # serve_forever() 必须在非主线程调用 shutdown() 才能立即唤醒返回，避免 systemd 等满 90s 超时强杀
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    if threading.current_thread() is threading.main_thread():
        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    prev_handlers[sig] = signal.getsignal(sig)
                    signal.signal(sig, _on_stop_sig)
                except Exception:
                    pass
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        for sig, prev in prev_handlers.items():
            try:
                signal.signal(sig, prev)
            except Exception:
                pass
        try:
            httpd._mk_ctrl.shutdown()
        except Exception:
            pass
        httpd.server_close()
    return 0
