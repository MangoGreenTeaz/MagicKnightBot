# -*- coding: utf-8 -*-
"""无头浏览器扫码登录会话（从 bot.py 拆分独立维护，供 Web 控制台端口扫码使用）。"""
import base64
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.parse
import urllib.request

from cdp_browser import sync_playwright
from storage import (
    DEFAULT_RID,
    clear_profile_cookie_files,
    fetch_and_save_avatar,
    save_douyu_cookie,
    set_current_account,
)


def _bot_attr(name, default=None):
    import sys
    m = sys.modules.get("bot")
    return getattr(m, name, default) if m is not None else default


class WebQRLoginSession:
    """无头浏览器扫码登录会话（供 HTTP Web UI 端口直接展示二维码与轮询登录状态）。"""

    _LOGIN_URL = "https://passport.douyu.com/member/login"
    _JS_DETECT_LOGIN = r"""() => {
      const text = (document.body && document.body.innerText) || '';
      const expired = /二维码已失效|二维码已过期|点击刷新|重新获取/.test(text);
      const scanned = /扫描成功|请在手机上确认|已扫码/.test(text);
      const sels = [
        '.login-box', '.layout-Login', '.login-container',
        '[class*="qrcode"]', '[class*="Qrcode"]', '[class*="login-scan"]',
        '[class*="scanCode"]', '[class*="loginBox"]', 'iframe'
      ];
      let best = null;
      const vw = window.innerWidth || 1000, vh = window.innerHeight || 720;
      for (const sel of sels) {
        for (const el of document.querySelectorAll(sel)) {
          const r = el.getBoundingClientRect();
          if (r.width >= 160 && r.height >= 160 && r.width <= vw * 0.92 && r.height <= vh * 0.92) {
            const st = window.getComputedStyle(el);
            if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) continue;
            const area = r.width * r.height;
            if (!best || (area < best.area && area >= 28000)) {
              best = {x: r.x, y: r.y, width: r.width, height: r.height, area};
            }
          }
        }
      }
      return {expired, scanned, clip: best ? {x: best.x, y: best.y, width: best.width, height: best.height} : null};
    }"""

    def __init__(self, on_update=None, on_complete=None):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._refresh_ev = threading.Event()
        self._on_update = on_update
        self._on_complete = on_complete
        self._thread = None
        self._state = {
            "status": "idle",
            "message": "",
            "image_uri": "",
            "updated_at": 0,
            "uid": "",
            "nickname": "",
        }

    def get_state(self):
        with self._lock:
            return dict(self._state)

    def is_active(self):
        return self._thread is not None and self._thread.is_alive()

    def _set_state(self, **kw):
        with self._lock:
            self._state.update(kw)
            self._state["updated_at"] = int(time.time() * 1000)
            snap = dict(self._state)
        if self._on_update:
            try:
                self._on_update(snap)
            except Exception:
                pass
        return snap

    def start(self, timeout=180):
        if self.is_active():
            return False
        if not _bot_attr('CHROME'):
            self._set_state(status="error", message="未检测到 Chrome/Chromium 浏览器，无法生成登录二维码", image_uri="")
            return False
        self._stop.clear()
        self._refresh_ev.clear()
        self._set_state(status="starting", message="正在启动无头浏览器并加载斗鱼登录页…", image_uri="", uid="", nickname="")
        self._thread = threading.Thread(target=self._run, args=(int(timeout),), daemon=True)
        self._thread.start()
        return True

    def refresh(self):
        self._refresh_ev.set()

    def cancel(self):
        self._stop.set()
        self._refresh_ev.set()

    def _capture_uri(self, page, raw_clip=None, vw=1000, vh=720):
        import base64
        clip = None
        if raw_clip:
            pad = 24
            rx, ry = int(raw_clip["x"]), int(raw_clip["y"])
            rw, rh = int(raw_clip["width"]), int(raw_clip["height"])
            if rx + rw > 0 and ry + rh > 0 and rx < vw and ry < vh:
                x = max(0, rx - pad)
                y = max(0, ry - pad)
                w = min(vw - x, rw + pad * 2)
                h = min(vh - y, rh + pad * 2)
                if w >= 160 and h >= 160:
                    clip = {"x": x, "y": y, "width": w, "height": h, "scale": 1}
        png = page.screenshot(clip=clip)
        return "data:image/png;base64," + base64.b64encode(png).decode("ascii")

    def _try_click_qr_tab(self, page):
        try:
            page.evaluate(r"""() => {
              const keys = ['扫码登录', '二维码登录', '扫码'];
              for (const el of document.querySelectorAll('a,button,span,div,li')) {
                const t = (el.innerText || '').trim();
                if (t.length > 0 && t.length <= 8 && keys.some(k => t.includes(k))) {
                  const r = el.getBoundingClientRect();
                  if (r.width > 10 && r.height > 10) { el.click(); return true; }
                }
              }
              return false;
            }""")
        except Exception:
            pass

    def _fetch_avatar_silent(self, uid, ck_header):
        try:
            import urllib.parse
            import urllib.request
            ctn = ""
            for part in (ck_header or "").split(";"):
                k, sep, v = part.strip().partition("=")
                if sep and k.strip() == "acf_ccn":
                    ctn = v.strip()
                    break
            body = urllib.parse.urlencode({"rid": str(DEFAULT_RID), "uid": str(uid), "ctn": ctn}).encode("utf-8")
            req = urllib.request.Request(
                "https://www.douyu.com/japi/revenuenc/web/acthero/basics/panelInfo",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": ck_header,
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                },
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.loads(r.read().decode("utf-8", "ignore"))
            avt = ((j or {}).get("data") or {}).get("avt")
            if avt:
                fetch_and_save_avatar(uid, avt)
        except Exception:
            pass

    def _run(self, timeout):
        import urllib.parse
        pw = ctx = None
        tmp_profile = None
        logged_ok = False
        try:
            _bot_attr('kill_stale_chrome', lambda: None)()
            pw = sync_playwright().start()
            vw, vh = 1000, 720
            # 使用独立临时 profile 承载扫码页面：
            # 1) 切换账号时保证页面一定是未登录态，必然展示新二维码；
            # 2) 用户取消扫码时不会破坏原有账号的 chrome_profile 登录态。
            tmp_profile = tempfile.mkdtemp(prefix="mk_qr_login_")
            ctx, _exe = _bot_attr('launch_persistent')(pw, tmp_profile, headless=True, viewport=(vw, vh))
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                page.set_viewport(vw, vh, 1)
            except Exception:
                pass

            page.goto(self._LOGIN_URL, timeout=45000)
            self._stop.wait(1.6)
            if self._stop.is_set():
                self._set_state(status="cancelled", message="已取消扫码登录", image_uri="")
                return
            self._try_click_qr_tab(page)
            self._stop.wait(0.8)

            t0 = time.monotonic()
            last_shot_ts = 0.0
            while not self._stop.is_set() and (time.monotonic() - t0) < timeout:
                if self._refresh_ev.is_set():
                    self._refresh_ev.clear()
                    self._set_state(status="starting", message="正在刷新登录二维码…")
                    try:
                        page.goto(self._LOGIN_URL, timeout=45000)
                        self._stop.wait(1.4)
                        self._try_click_qr_tab(page)
                        self._stop.wait(0.6)
                        t0 = time.monotonic()
                        last_shot_ts = 0.0
                    except Exception as e:
                        self._set_state(status="error", message=f"刷新二维码失败：{str(e)[:80]}")
                        return

                cookies = ctx.cookies("https://www.douyu.com") or []
                ck_map = {c.get("name"): c.get("value") for c in cookies if c.get("name")}
                uid = str(ck_map.get("acf_uid") or "").strip()
                auth = str(ck_map.get("acf_auth") or "").strip()
                nn = urllib.parse.unquote(str(ck_map.get("acf_nickname") or ck_map.get("acf_username") or "")).strip()

                if uid and auth:
                    ck_header = "; ".join("%s=%s" % (k, v) for k, v in ck_map.items())
                    # 清掉旧账号在主 chrome_profile 内的 Cookies 文件，确保下次开局自动注入新账号 Cookie
                    clear_profile_cookie_files(_bot_attr('PROFILE'))
                    set_current_account(uid, nn)
                    if ck_header:
                        save_douyu_cookie(uid, ck_header)
                    self._fetch_avatar_silent(uid, ck_header)
                    logged_ok = True
                    self._set_state(
                        status="success",
                        message=f"登录成功：{nn or uid}",
                        image_uri="",
                        uid=uid,
                        nickname=nn or uid,
                    )
                    break

                now = time.monotonic()
                if now - last_shot_ts >= 1.2:
                    last_shot_ts = now
                    try:
                        info = page.evaluate(self._JS_DETECT_LOGIN) or {}
                    except Exception:
                        info = {}
                    try:
                        img_uri = self._capture_uri(page, info.get("clip"), vw=vw, vh=vh)
                    except Exception:
                        img_uri = self.get_state().get("image_uri", "")
                    if info.get("expired"):
                        self._set_state(status="expired", message="二维码已过期，请点击「刷新二维码」", image_uri=img_uri)
                    elif info.get("scanned"):
                        self._set_state(status="scanned", message="已扫码，请在手机斗鱼 App 上确认登录", image_uri=img_uri)
                    else:
                        self._set_state(status="qr_ready", message="请使用手机斗鱼 App 扫码登录 / 切换账号", image_uri=img_uri)

                self._stop.wait(0.8)

            if self._stop.is_set() and not logged_ok:
                self._set_state(status="cancelled", message="已取消扫码登录", image_uri="")
            elif not logged_ok:
                self._set_state(status="expired", message="扫码超时，请点击「刷新二维码」重试")
        except Exception as e:
            if not self._stop.is_set():
                self._set_state(status="error", message=f"扫码登录异常：{str(e)[:120]}", image_uri="")
        finally:
            try:
                if ctx is not None:
                    ctx.close()
            except Exception:
                pass
            try:
                if pw is not None:
                    pw.stop()
            except Exception:
                pass
            if tmp_profile:
                try:
                    shutil.rmtree(tmp_profile, ignore_errors=True)
                except Exception:
                    pass
            if self._on_complete:
                try:
                    self._on_complete(logged_ok)
                except Exception:
                    pass
