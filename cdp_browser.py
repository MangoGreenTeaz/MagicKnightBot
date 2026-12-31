# -*- coding: utf-8 -*-
"""零依赖纯 Python Chrome DevTools Protocol (CDP) 浏览器引擎（替代 Playwright + Node.js）"""
import base64
import hashlib
import json
import os
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request


class CDPTimeoutError(TimeoutError):
    pass


class _RawWebSocket:
    """极简 RFC 6455 客户端 WebSocket（纯标准库，面向 localhost CDP）"""

    def __init__(self, ws_url, timeout=15.0):
        u = urllib.parse.urlparse(ws_url)
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        path = u.path + (f"?{u.query}" if u.query else "")
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._send_lock = threading.Lock()
        self.closed = False

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._sock.sendall(req)

        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket handshake EOF")
            buf += chunk
        head, self._extra = buf.split(b"\r\n\r\n", 1)
        if b"101" not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("WebSocket handshake failed: " + head.decode("latin1", errors="ignore"))
        self._sock.settimeout(None)

    def _recv_exact(self, n):
        chunks = []
        need = n
        if self._extra:
            take = self._extra[:need]
            self._extra = self._extra[need:]
            chunks.append(take)
            need -= len(take)
        while need > 0:
            data = self._sock.recv(min(65536, need))
            if not data:
                raise ConnectionError("WebSocket closed")
            chunks.append(data)
            need -= len(data)
        return b"".join(chunks)

    def send_text(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def _send_frame(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytearray([0x80 | opcode])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", n))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", n))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            if self.closed:
                raise ConnectionError("WebSocket closed")
            self._sock.sendall(bytes(hdr) + masked)

    def recv_text(self):
        msg_parts = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(ln) if ln else b""
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:  # Close
                self.close()
                return None
            if opcode == 0x9:  # Ping
                try:
                    self._send_frame(0xA, payload)
                except Exception:
                    pass
                continue
            if opcode == 0xA:  # Pong
                continue
            msg_parts.append(payload)
            if fin:
                return b"".join(msg_parts).decode("utf-8", errors="replace")

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass


class CDPResponse:
    def __init__(self, page, request_id, url, status=200):
        self._page = page
        self._request_id = request_id
        self.url = url
        self.status = status
        self._body_cache = None

    def text(self):
        if self._body_cache is None:
            res = self._page._send("Network.getResponseBody", {"requestId": self._request_id}, timeout=8.0)
            body = res.get("body", "")
            if res.get("base64Encoded"):
                body = base64.b64decode(body).decode("utf-8", errors="replace")
            self._body_cache = body
        return self._body_cache

    def json(self):
        return json.loads(self.text())


class CDPMouse:
    def __init__(self, page):
        self._page = page

    def click(self, x, y, button="left", click_count=1):
        xf, yf = float(x), float(y)
        self._page._send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": xf, "y": yf})
        self._page._send("Input.dispatchMouseEvent", {
            "type": "mousePressed", "x": xf, "y": yf, "button": button, "clickCount": click_count,
        })
        self._page._send("Input.dispatchMouseEvent", {
            "type": "mouseReleased", "x": xf, "y": yf, "button": button, "clickCount": click_count,
        })


class CDPKeyboard:
    _KEY_MAP = {
        "Escape": ("Escape", "Escape", 27),
        "Enter": ("Enter", "Enter", 13),
        "Tab": ("Tab", "Tab", 9),
        "Backspace": ("Backspace", "Backspace", 8),
    }

    def __init__(self, page):
        self._page = page

    def press(self, key):
        k, code, vk = self._KEY_MAP.get(key, (key, key, 0))
        self._page._send("Input.dispatchKeyEvent", {"type": "keyDown", "key": k, "code": code, "windowsVirtualKeyCode": vk})
        self._page._send("Input.dispatchKeyEvent", {"type": "keyUp", "key": k, "code": code, "windowsVirtualKeyCode": vk})


_JS_LOCATOR_QUERY = r"""({sel, action}) => {
  const findAll = (selector) => {
    if (selector.startsWith('text=')) {
      const needle = selector.slice(5).trim();
      const out = [];
      for (const el of document.querySelectorAll('button,a,span,div,p,li,label')) {
        const t = (el.innerText || '').trim();
        if (t && t.includes(needle)) {
          const r = el.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) out.push(el);
        }
      }
      // 优先最深层叶子元素
      out.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
      return out;
    }
    const m = selector.match(/^([a-zA-Z0-9_.*#\[\]=:-]+):has-text\((['"])(.*)\2\)$/);
    if (m) {
      const baseSel = m[1] || '*';
      const needle = m[3];
      return [...document.querySelectorAll(baseSel)].filter(el => (el.innerText || '').replace(/\s+/g, ' ').includes(needle));
    }
    return [...document.querySelectorAll(selector)];
  };
  const els = findAll(sel);
  if (action === 'count') return els.length;
  const el = els[0];
  if (!el) return null;
  const st = window.getComputedStyle(el);
  const r = el.getBoundingClientRect();
  const visible = st.display !== 'none' && st.visibility !== 'hidden' && parseFloat(st.opacity || '1') > 0 && r.width > 0 && r.height > 0;
  if (action === 'visible') return visible;
  if (action === 'box') return r.width > 0 && r.height > 0 ? {x: r.x, y: r.y, width: r.width, height: r.height} : null;
  if (action === 'scroll_and_box') {
    try { el.scrollIntoView({block: 'center', inline: 'center'}); } catch (e) {}
    const r2 = el.getBoundingClientRect();
    return r2.width > 0 && r2.height > 0 ? {x: r2.x, y: r2.y, width: r2.width, height: r2.height} : null;
  }
  return null;
}"""


class CDPLocator:
    def __init__(self, page, selector):
        self._page = page
        self._selector = selector

    @property
    def first(self):
        return self

    def count(self):
        try:
            return int(self._page.evaluate(_JS_LOCATOR_QUERY, {"sel": self._selector, "action": "count"}) or 0)
        except Exception:
            return 0

    def is_visible(self):
        try:
            return bool(self._page.evaluate(_JS_LOCATOR_QUERY, {"sel": self._selector, "action": "visible"}))
        except Exception:
            return False

    def bounding_box(self):
        return self._page.evaluate(_JS_LOCATOR_QUERY, {"sel": self._selector, "action": "box"})

    def click(self, timeout=5000):
        deadline = time.monotonic() + max(0.5, float(timeout) / 1000.0)
        while time.monotonic() < deadline:
            box = self._page.evaluate(_JS_LOCATOR_QUERY, {"sel": self._selector, "action": "scroll_and_box"})
            if box and box.get("width", 0) > 0 and box.get("height", 0) > 0:
                self._page.mouse.click(box["x"] + box["width"] / 2.0, box["y"] + box["height"] / 2.0)
                return
            time.sleep(0.1)
        raise CDPTimeoutError(f"Locator click timeout: {self._selector}")


class CDPPage:
    def __init__(self, ctx, target_id, ws_url):
        self._ctx = ctx
        self._target_id = target_id
        self._ws_url = ws_url
        self._ws = _RawWebSocket(ws_url, timeout=15.0)
        self._lock = threading.Lock()
        self._next_id = 1
        self._pending = {}       # id -> (Event, box)
        self._closed = False
        self._dom_ready = threading.Event()
        self._load_ready = threading.Event()
        self._req_meta = {}      # requestId -> (url, status)
        self._resp_q = queue.Queue()
        self.mouse = CDPMouse(self)
        self.keyboard = CDPKeyboard(self)

        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()
        self._resp_thread = threading.Thread(target=self._resp_loop, daemon=True)
        self._resp_thread.start()

        self._send("Page.enable")
        self._send("Runtime.enable")
        self._send("Network.enable")

    def _read_loop(self):
        try:
            while not self._closed:
                txt = self._ws.recv_text()
                if txt is None:
                    break
                msg = json.loads(txt)
                mid = msg.get("id")
                if mid is not None:
                    with self._lock:
                        slot = self._pending.pop(mid, None)
                    if slot is not None:
                        ev, box = slot
                        box.append(msg)
                        ev.set()
                    continue
                method = msg.get("method")
                params = msg.get("params") or {}
                if method == "Page.domContentEventFired":
                    self._dom_ready.set()
                elif method == "Page.loadEventFired":
                    self._load_ready.set()
                elif method == "Network.responseReceived":
                    rid = params.get("requestId")
                    resp = params.get("response") or {}
                    if rid:
                        self._req_meta[rid] = (str(resp.get("url") or ""), int(resp.get("status") or 200))
                        if len(self._req_meta) > 1000:
                            self._req_meta.clear()
                elif method == "Network.loadingFinished":
                    rid = params.get("requestId")
                    meta = self._req_meta.pop(rid, None)
                    if meta and self._ctx._response_listeners:
                        self._resp_q.put((rid, meta[0], meta[1]))
                elif method == "Inspector.detached":
                    break
        except Exception:
            pass
        finally:
            self._closed = True
            with self._lock:
                for ev, box in self._pending.values():
                    box.append({"error": {"message": "Target page closed"}})
                    ev.set()
                self._pending.clear()
            self._resp_q.put(None)

    def _resp_loop(self):
        while True:
            item = self._resp_q.get()
            if item is None:
                break
            rid, url, status = item
            listeners = list(self._ctx._response_listeners)
            if not listeners:
                continue
            resp = CDPResponse(self, rid, url, status)
            for fn in listeners:
                try:
                    fn(resp)
                except Exception:
                    pass

    def _send(self, method, params=None, timeout=30.0):
        if self._closed:
            raise RuntimeError("Target page, context or browser has been closed")
        ev = threading.Event()
        box = []
        with self._lock:
            mid = self._next_id
            self._next_id += 1
            self._pending[mid] = (ev, box)
        payload = {"id": mid, "method": method}
        if params:
            payload["params"] = params
        try:
            self._ws.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception as e:
            with self._lock:
                self._pending.pop(mid, None)
            self._closed = True
            raise RuntimeError(f"Target page closed: {e}") from e
        if not ev.wait(timeout=timeout):
            with self._lock:
                self._pending.pop(mid, None)
            raise CDPTimeoutError(f"CDP command timeout: {method}")
        msg = box[0]
        if "error" in msg:
            raise RuntimeError(f"CDP {method} error: {msg['error']}")
        return msg.get("result") or {}

    def is_closed(self):
        if self._closed:
            return True
        proc = self._ctx._proc
        if proc is not None and proc.poll() is not None:
            self._closed = True
            return True
        return False

    @property
    def url(self):
        try:
            return str(self.evaluate("() => window.location.href") or "")
        except Exception:
            return ""

    def goto(self, url, wait_until="domcontentloaded", timeout=60000):
        self._dom_ready.clear()
        self._load_ready.clear()
        res = self._send("Page.navigate", {"url": url}, timeout=max(10.0, timeout / 1000.0))
        if res.get("errorText"):
            raise RuntimeError(f"Page.navigate failed: {res['errorText']}")
        ev = self._load_ready if wait_until == "load" else self._dom_ready
        if not ev.wait(timeout=max(5.0, timeout / 1000.0)):
            raise CDPTimeoutError(f"Page.goto timeout: {url}")
        return res

    def reload(self, wait_until="domcontentloaded", timeout=60000, ignore_cache=False):
        self._dom_ready.clear()
        self._load_ready.clear()
        params = {"ignoreCache": True} if ignore_cache else {}
        res = self._send("Page.reload", params, timeout=max(10.0, timeout / 1000.0))
        ev = self._load_ready if wait_until == "load" else self._dom_ready
        if not ev.wait(timeout=max(5.0, timeout / 1000.0)):
            raise CDPTimeoutError("Page.reload timeout")
        return res

    def evaluate(self, expression, arg=None):
        expr = str(expression or "").strip()
        arg_json = json.dumps(arg, ensure_ascii=False)
        wrapped = (
            "(async () => {"
            f" const __fn = ({expr});"
            f" return typeof __fn === 'function' ? await __fn({arg_json}) : await __fn;"
            "})()"
        )
        res = self._send("Runtime.evaluate", {
            "expression": wrapped,
            "awaitPromise": True,
            "returnByValue": True,
        }, timeout=30.0)
        if "exceptionDetails" in res:
            exc = res["exceptionDetails"]
            desc = (exc.get("exception") or {}).get("description") or exc.get("text") or str(exc)
            raise RuntimeError(f"JS evaluate error: {desc}")
        obj = res.get("result") or {}
        if obj.get("type") == "undefined":
            return None
        return obj.get("value")

    def locator(self, selector):
        return CDPLocator(self, selector)

    def screenshot(self, path=None, clip=None):
        params = {"format": "png"}
        if clip:
            params["clip"] = clip
        res = self._send("Page.captureScreenshot", params, timeout=15.0)
        data = base64.b64decode(res.get("data") or "")
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        return data

    def set_viewport(self, width, height, device_scale_factor=1):
        self._send("Emulation.setDeviceMetricsOverride", {
            "width": int(width),
            "height": int(height),
            "deviceScaleFactor": float(device_scale_factor or 1),
            "mobile": False,
        })

    def close(self):
        self._closed = True
        self._ws.close()


class CDPContext:
    def __init__(self, proc, port, user_data_dir, viewport=None, device_scale_factor=1):
        self._proc = proc
        self._port = port
        self._user_data_dir = user_data_dir
        self._viewport = viewport
        self._dsf = device_scale_factor
        self._response_listeners = []
        self.pages = []
        self._attach_initial_page()

    def _http_json(self, path, method="GET", timeout=5.0):
        req = urllib.request.Request(f"http://127.0.0.1:{self._port}{path}", method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _attach_initial_page(self):
        targets = self._http_json("/json/list")
        page_t = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
        if page_t is None:
            page_t = self._http_json("/json/new?about:blank", method="PUT")
        pg = CDPPage(self, page_t["id"], page_t["webSocketDebuggerUrl"])
        if self._viewport:
            try:
                pg.set_viewport(self._viewport[0], self._viewport[1], self._dsf)
            except Exception:
                pass
        self.pages.append(pg)

    def new_page(self):
        try:
            t = self._http_json("/json/new?about:blank", method="PUT")
        except Exception:
            t = self._http_json("/json/new?about:blank", method="GET")
        pg = CDPPage(self, t["id"], t["webSocketDebuggerUrl"])
        if self._viewport:
            try:
                pg.set_viewport(self._viewport[0], self._viewport[1], self._dsf)
            except Exception:
                pass
        self.pages.append(pg)
        return pg

    def on(self, event, callback):
        if event == "response" and callback not in self._response_listeners:
            self._response_listeners.append(callback)

    def remove_listener(self, event, callback):
        if event == "response" and callback in self._response_listeners:
            self._response_listeners.remove(callback)

    def add_init_script(self, script):
        """在所有现有及后续页面加载前集成初始化脚本（兼容 Playwright ctx.add_init_script）。"""
        src = str(script or "")
        if not src:
            return
        if not hasattr(self, "_init_scripts"):
            self._init_scripts = []
        self._init_scripts.append(src)
        for pg in list(self.pages):
            if pg is not None and not pg.is_closed():
                try:
                    pg._send("Page.addScriptToEvaluateOnNewDocument", {"source": src}, timeout=5.0)
                except Exception:
                    pass

    def wait_for_event(self, event, timeout=3000):
        """兼容 Playwright ctx.wait_for_event('close', timeout=ms)。超时抛出 CDPTimeoutError。"""
        if event != "close":
            time.sleep(max(0.0, float(timeout or 0) / 1000.0))
            raise CDPTimeoutError(f"Timed out waiting for event: {event}")
        deadline = time.monotonic() + max(0.0, float(timeout or 0) / 1000.0)
        while True:
            if self._proc is None or self._proc.poll() is not None:
                return None
            if not self.pages or all(pg.is_closed() for pg in list(self.pages)):
                return None
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise CDPTimeoutError("Timed out waiting for browser close")
            time.sleep(min(0.25, rem))

    def clear_cookies(self):
        pg = self.pages[0] if self.pages else None
        if pg is None or pg.is_closed():
            return False
        try:
            pg._send("Network.clearBrowserCookies", {}, timeout=8.0)
            return True
        except Exception:
            return False

    def add_cookies(self, cookie_list):
        pg = self.pages[0] if self.pages else None
        if pg is None or pg.is_closed() or not cookie_list:
            return False
        try:
            pg._send("Network.setCookies", {"cookies": list(cookie_list)}, timeout=8.0)
            return True
        except Exception:
            return False

    def cookies(self, urls=None):
        pg = self.pages[0] if self.pages else None
        if pg is None or pg.is_closed():
            return []
        try:
            if urls:
                url_list = [urls] if isinstance(urls, str) else list(urls)
                res = pg._send("Network.getCookies", {"urls": url_list}, timeout=8.0)
            else:
                res = pg._send("Storage.getCookies", {}, timeout=8.0)
            return res.get("cookies") or []
        except Exception:
            return []

    def close(self):
        pg0 = self.pages[0] if self.pages else None
        if pg0 is not None and not pg0.is_closed():
            try:
                pg0._send("Browser.close", timeout=2.0)
            except Exception:
                pass
        if self._proc is not None:
            try:
                self._proc.wait(timeout=2.5)
            except Exception:
                pass
        for pg in list(self.pages):
            try:
                pg.close()
            except Exception:
                pass
        self.pages.clear()
        if self._proc is not None:
            if self._proc.poll() is None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=3.0)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
            for pipe in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            self._proc = None


class CDPManager:
    """兼容 sync_playwright().start() / pw.stop() 接口"""

    def __init__(self):
        self._contexts = []

    def start(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False

    def launch_persistent_context(self, executable_path, user_data_dir, headless=False,
                                  viewport=None, device_scale_factor=1, args=None, timeout=30.0):
        os.makedirs(user_data_dir, exist_ok=True)
        port_file = os.path.join(user_data_dir, "DevToolsActivePort")
        try:
            if os.path.exists(port_file):
                os.remove(port_file)
        except OSError:
            pass

        if not headless and sys.platform != "win32" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            headless = True
        cmd = [
            executable_path,
            f"--user-data-dir={user_data_dir}",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
        ]
        if headless:
            cmd.append("--headless=new")
            for extra in (
                "--mute-audio",
                "--disable-extensions",
                "--disable-smooth-scrolling",
                "--disable-default-apps",
                "--disable-spell-checking",
                "--disable-notifications",
                "--disable-breakpad",
                "--disable-crash-reporter",
                "--renderer-process-limit=1",
                "--disable-site-isolation-trials",
                "--disk-cache-size=16777216",
                "--media-cache-size=1",
                "--disable-features=Translate,MediaRouter,OptimizationHints,AudioServiceOutOfProcess,BackForwardCache,SpareRendererForSitePerProcess",
            ):
                if extra not in cmd:
                    cmd.append(extra)
        if sys.platform != "win32":
            for extra in (
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--use-gl=angle",
                "--use-angle=swiftshader-webgl",
                "--enable-webgl",
                "--enable-unsafe-swiftshader",
                "--ignore-gpu-blocklist",
                "--js-flags=--max-old-space-size=256",
            ):
                if extra not in cmd:
                    cmd.append(extra)
        # 合并所有 --disable-features，避免后传参数覆盖前者导致低内存优化失效
        merged_features = []
        filtered_args = []
        for a in (args or []):
            if str(a).startswith("--disable-features="):
                for feat in str(a).split("=", 1)[1].split(","):
                    ft = feat.strip()
                    if ft and ft not in merged_features:
                        merged_features.append(ft)
            else:
                filtered_args.append(a)
        if merged_features:
            kept_cmd = []
            for c in cmd:
                if str(c).startswith("--disable-features="):
                    for feat in str(c).split("=", 1)[1].split(","):
                        ft = feat.strip()
                        if ft and ft not in merged_features:
                            merged_features.append(ft)
                else:
                    kept_cmd.append(c)
            cmd = kept_cmd
            cmd.append("--disable-features=" + ",".join(merged_features))
        for a in filtered_args:
            if a not in cmd:
                cmd.append(a)
        cmd.append("about:blank")

        popen_kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE}
        if sys.platform == "win32" and headless:
            popen_kw["creationflags"] = 0x08000000
        proc = subprocess.Popen(cmd, **popen_kw)

        port = None
        port_box = []
        err_tail = []

        def _watch_stderr():
            try:
                for raw in proc.stderr:
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    err_tail.append(line)
                    if len(err_tail) > 6:
                        del err_tail[0]
                    m = re.search(r"DevTools listening on ws://127\.0\.0\.1:(\d+)/", line)
                    if m:
                        port_box.append(int(m.group(1)))
                        break
            except Exception:
                pass

        t_err = threading.Thread(target=_watch_stderr, daemon=True)
        t_err.start()
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                t_err.join(timeout=0.3)
                detail = " | ".join(err_tail[-2:]) if err_tail else ""
                msg = f"Browser exited early (code={proc.returncode})"
                if detail:
                    msg += f": {detail[:180]}"
                raise RuntimeError(msg)
            if port_box:
                port = port_box[0]
                break
            if os.path.isfile(port_file):
                try:
                    with open(port_file, "r", encoding="utf-8") as f:
                        first = f.readline().strip()
                    if first.isdigit():
                        port = int(first)
                        break
                except Exception:
                    pass
            time.sleep(0.05)

        if port is None:
            try:
                proc.terminate()
            except Exception:
                pass
            raise CDPTimeoutError("Timed out waiting for Chrome DevTools port")

        # 等 /json/list 就绪
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2.0) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.08)

        vp_tuple = None
        if isinstance(viewport, dict) and viewport.get("width") and viewport.get("height"):
            vp_tuple = (viewport["width"], viewport["height"])
        elif isinstance(viewport, (tuple, list)) and len(viewport) >= 2:
            vp_tuple = (viewport[0], viewport[1])

        ctx = CDPContext(proc, port, user_data_dir, viewport=vp_tuple, device_scale_factor=device_scale_factor)
        self._contexts.append(ctx)
        return ctx

    def stop(self):
        for ctx in list(self._contexts):
            try:
                ctx.close()
            except Exception:
                pass
        self._contexts.clear()


def sync_playwright():
    return CDPManager()
