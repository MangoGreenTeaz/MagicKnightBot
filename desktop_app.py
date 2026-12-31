# -*- coding: utf-8 -*-
"""魔法骑士 · 挂机助手（pywebview Edge WebView2 桌面端）

用法：
    python desktop_app.py
"""
import base64
import collections
import ctypes
import datetime
import json
import mimetypes
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback

try:
    import webview
except ImportError:
    webview = None

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import bot as botmod  # noqa: E402

LOG_Q = queue.Queue()
SUMMARY_Q = queue.Queue()
STATS_Q = queue.Queue()
STATUS_Q = queue.Queue()

STAMP_POLL_INTERVAL_SEC = 10 * 60
UPDATE_CHECK_INTERVAL_SEC = 30 * 60
GITHUB_RELEASES_API = "https://api.github.com/repos/MangoGreenTeaz/MagicKnightBot/releases/latest"
GITHUB_RELEASES_LATEST_URL = "https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest"
GITHUB_REPO_URL = "https://github.com/MangoGreenTeaz/MagicKnightBot"
QMX_QUIET_PUSH_NOTE = "全明星推荐当前处于静默时段，等待非静默时段将开始挂机"


def should_show_welcome(is_frozen, last_seen_version, current_version, force_env=False, web_mode=False):
    """判断是否自动弹出首次启动/更新欢迎与免责声明弹窗。"""
    if web_mode:
        return False
    if force_env:
        return True
    if not is_frozen:
        return False
    return str(last_seen_version or "").strip() != str(current_version or "").strip()


def decide_serial_order(run_mk, run_qmx, priority="magic_knight", qmx_quiet=False, mk_done=False, qmx_done=False):
    """返回本次双活动串行执行队列，元素为 'magic_knight' 或 'qmx'。

    规则：
    - 若某项今日已完成/达上限，则跳过；
    - 全明星处于静默时段（00:30~10:00）时，即便设为全明星优先，也自动先执行魔法骑士，
      再在队列中保留 'qmx' 供魔法骑士完成后进入可中断静默等待。
    """
    tasks = []
    if run_mk and not mk_done:
        tasks.append("magic_knight")
    if run_qmx and not qmx_done:
        tasks.append("qmx")
    if len(tasks) <= 1:
        return tasks
    if priority == "qmx" and not qmx_quiet:
        return ["qmx", "magic_knight"]
    return ["magic_knight", "qmx"]


def _parse_version_tuple(ver):
    s = str(ver or "").strip().lstrip("vV")
    m = re.search(r"\d+(?:\.\d+)*", s)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(0).split("."))


def _parse_version_key(ver):
    s = str(ver or "").strip().lstrip("vV")
    m = re.search(r"(\d+(?:\.\d+)*)(?:-([0-9A-Za-z._-]+))?", s)
    if not m:
        return (), 0, ""
    nums = tuple(int(x) for x in m.group(1).split("."))
    pre = (m.group(2) or "").strip().lower()
    return nums, (0 if pre else 1), pre


def _is_newer_version(latest, current):
    lt, l_fin, l_pre = _parse_version_key(latest)
    ct, c_fin, c_pre = _parse_version_key(current)
    if not lt or not ct:
        return False
    ln = max(len(lt), len(ct))
    lp = lt + (0,) * (ln - len(lt))
    cp = ct + (0,) * (ln - len(ct))
    if lp != cp:
        return lp > cp
    if l_fin != c_fin:
        return l_fin > c_fin
    return l_pre > c_pre


def fetch_latest_release(timeout=8):
    """检测 GitHub 最新 Release 版本号。

    优先请求网页版 /releases/latest 读取 302 Location 中的 tag（不受 api.github.com
    匿名 60 次/小时限流影响，适合共享代理 IP）；未命中时回退至 GitHub REST API。
    """
    import urllib.request
    import urllib.error

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            return None

    def _result(tag, url):
        return {
            "ok": True,
            "current": botmod.APP_VERSION,
            "latest": tag,
            "url": url if str(url).startswith("https://") else GITHUB_RELEASES_LATEST_URL,
            "has_update": _is_newer_version(tag, botmod.APP_VERSION),
            "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
        }

    # 方案 1：网页版 302 重定向（无 API 限流，偶发代理 EOF 自动重试 1 次）
    for _attempt in range(2):
        try:
            opener = urllib.request.build_opener(_NoRedirect)
            req = urllib.request.Request(
                GITHUB_RELEASES_LATEST_URL,
                headers={
                    "User-Agent": f"Mozilla/5.0 MagicKnightBot/{botmod.APP_VERSION}",
                    "Connection": "close",
                },
                method="HEAD",
            )
            try:
                with opener.open(req, timeout=timeout) as resp:
                    loc = resp.headers.get("Location") or resp.geturl() or ""
            except urllib.error.HTTPError as e:
                loc = (e.headers.get("Location") if e.headers else "") or ""
            m = re.search(r"/releases/tag/([^/?#]+)", loc)
            if m:
                tag = m.group(1).strip()
                full_url = loc if loc.startswith("https://") else ("https://github.com" + loc if loc.startswith("/") else GITHUB_RELEASES_LATEST_URL)
                return _result(tag, full_url)
            break
        except Exception:
            if _attempt == 0:
                time.sleep(0.4)

    # 方案 2：兜底 GitHub REST API
    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={
            "User-Agent": f"MagicKnightBot/{botmod.APP_VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        tag = str((data or {}).get("tag_name") or "").strip()
        html_url = str((data or {}).get("html_url") or GITHUB_RELEASES_LATEST_URL).strip()
        if not tag:
            return {"ok": False, "message": "未获取到最新版本号"}
        return _result(tag, html_url)
    except Exception as e:
        return {"ok": False, "message": str(e)[:80] or "网络请求失败"}


def _enable_dpi_awareness():
    if sys.platform != "win32":
        return
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try: ctypes.windll.user32.SetProcessDPIAware()
        except Exception: pass

def _resource_path(*parts):
    p = os.path.join(getattr(sys, "_MEIPASS", ROOT), *parts)
    return p if os.path.exists(p) else os.path.join(ROOT, *parts)

def _file_to_data_uri(path):
    if not path or not os.path.isfile(path):
        return ""
    try:
        mime = mimetypes.guess_type(path)[0] or "image/png"
        with open(path, "rb") as f:
            return f"data:{mime};base64,{base64.b64encode(f.read()).decode('ascii')}"
    except Exception:
        return ""

def _drain_q(q):
    items = []
    while True:
        try: items.append(q.get_nowait())
        except queue.Empty: return items

_RE_ROUND = re.compile(r"=== 第 (\d+) 局 ===")
_RE_HUD = re.compile(r"局内 分钟=(\S+) 击杀=(\S+) (?:金币|骑士币)=(\S+).*血=(\S+) 无敌=(\S+)")

def _classify_tag(line):
    if any(k in line for k in ("异常", "失败", "报错", "不足", "!!")):
        return "warn" if "[印章控领] ⚠️" in line else "err"
    if "定时休息" in line or "等待下一把" in line: return "warn"
    if "升级选卡" in line: return "pick"
    if "局内 " in line or "局内分钟=" in line or line.startswith("[网络"): return "dim"
    if ("胜" in line and ("搭配存档" in line or "对局结束" in line)) or "核验通过" in line: return "win"
    if "领取" in line: return "claim"
    return "sys" if any(k in line for k in ("[系统]", "对局开始", "开始挂机")) else ""


def _format_summary_line(msg):
    s = (msg or "").strip()
    m = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*(.*)$", s)
    if m:
        ts, s = m.group(1), m.group(2)
    else:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
    if s.startswith("[系统]"):
        s = s[4:].lstrip()
    return ts, s


class AppController:
    def __init__(self):
        self.window = None
        self.batch_sink = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._ui_event_q = queue.Queue()

        self.bot = None
        self.running = False
        self.logging_in = False
        self.claiming = False
        self.claiming_ach = False
        self._stamp_refreshing = False
        self._stamp_last_click_ts = 0.0
        self._stamp_warn_active = False
        self._stamp_timer = None
        self._update_timer = None
        self._update_checking = False
        self._update_info = {
            "current": botmod.APP_VERSION,
            "latest": "",
            "url": GITHUB_RELEASES_LATEST_URL,
            "has_update": False,
            "checked_at": "",
            "checking": False,
            "error": "",
        }
        self._last_schedule_slot = None
        self._sign_last_check_ts = 0.0
        self._sign_sched_state = {}
        self._qmx_last_check_ts = 0.0
        self._last_qmx_slot = None
        self._qmx_retry_at_mono = 0.0
        self._qmx_pushed_date = {}
        self._qmx_running = False
        self._start_lock = threading.Lock()
        self._qmx_stop_event = threading.Event()
        self._serial_cancelled = False
        self._active_task = ""  # "" | "magic_knight" | "qmx" | "qmx_waiting"
        self._pending_task = ""  # "" | "magic_knight" | "qmx"
        self._mk_exhausted_date = ""
        self._deferred_mk_notify = None
        self._qmx_hud = {"active": False, "rid": "", "wait_sec": 0, "ok": 0, "max_success": 20, "phase": "idle"}

        self._run_start_ts = None
        self._active_round_idx = 0
        self._active_rounds_total = 0
        self._stop_after_requested = False
        self._rest_status_override = ""
        self._hud_max_hp = 0.0
        self._last_hud_state = {
            "status": "idle",
            "statusText": "未运行",
            "roundIdx": 0,
            "roundsTotal": 0,
            "stopAfterRequested": False,
            "elapsedSec": 0,
            "restRatio": 0.0,
            "hud": {"active": False, "remaining": "--:--", "kills": "0", "coins": "0", "hp": "0", "maxHp": 0},
        }

        self.web_mode = False
        self._qr_session = None
        self.summary_logs = collections.deque(maxlen=300)
        self.debug_logs = collections.deque(maxlen=1000)

        self._icons_cache = self._load_all_icons()
        self._load_initial_logs()

        botmod.add_log_sink(LOG_Q.put)
        botmod.add_summary_sink(SUMMARY_Q.put)
        botmod.add_stats_sink(lambda: STATS_Q.put(True))
        botmod.add_status_sink(STATUS_Q.put)

    def _load_all_icons(self):
        logo_uri = _file_to_data_uri(_resource_path("game_data", "logo.png"))
        reward_icons = {}
        icon_dir = _resource_path("game_data", "icons")
        if os.path.isdir(icon_dir):
            for fn in os.listdir(icon_dir):
                if fn.lower().endswith(".png"):
                    name = os.path.splitext(fn)[0]
                    uri = _file_to_data_uri(os.path.join(icon_dir, fn))
                    if uri:
                        reward_icons[name] = uri
        return {"logo": logo_uri, "reward_icons": reward_icons}

    def _load_initial_logs(self):
        mode_labels = {"limit_dmg": "限伤", "god": "无敌"}
        strat_labels = {"default": "默认策略", "weekly_achievement": "周成就优先", "weekly_perm_optimal": "周成就+永久接力"}
        c_mode = botmod.get_saved_combat_mode()
        s_strat = botmod.get_saved_skill_strategy()
        m_label = mode_labels.get(c_mode, "限伤")
        s_label = strat_labels.get(s_strat, "默认策略")
        self._append_log_local(
            "[系统] 就绪 · %s / %s" % (m_label, s_label),
            "sys",
            summary=True,
            debug=False,
        )
        self._append_log_local(
            "[系统] 界面就绪。当前模式：%s | 选卡策略：%s" % (m_label, s_label),
            "sys",
            summary=False,
            debug=True,
        )
        self._append_log_local(
            "[系统] 首次使用请先点击右上角「登录斗鱼」完成扫码，登录态将自动保存在本机。",
            "dim",
            summary=False,
            debug=True,
        )
        self._append_log_local("[系统] 数据目录：%s" % botmod.DATA_DIR, "dim", summary=False, debug=True)

    def _append_log_local(self, msg, tag=None, summary=True, debug=True):
        t = tag or _classify_tag(msg)
        if summary:
            ts, body = _format_summary_line(msg)
            self.summary_logs.append({"ts": ts, "text": body, "tag": t})
        if debug:
            self.debug_logs.append({"text": msg, "tag": t})

    def _emit_ui(self, payload):
        self._ui_event_q.put(payload)

    def _log(self, msg, tag=None):
        t = tag or _classify_tag(msg)
        ts, body = _format_summary_line(msg)
        s_entry = {"ts": ts, "text": body, "tag": t}
        d_entry = {"text": msg, "tag": t}
        self.summary_logs.append(s_entry)
        self.debug_logs.append(d_entry)
        self._emit_ui({"summary_logs": [s_entry], "debug_logs": [d_entry]})

    def _log_debug(self, msg, tag=None):
        t = tag or _classify_tag(msg)
        d_entry = {"text": msg, "tag": t}
        self.debug_logs.append(d_entry)
        self._emit_ui({"debug_logs": [d_entry]})

    def get_config_dict(self):
        g_strat, s_strat, h_strat = botmod.get_saved_global_strategy(), botmod.get_saved_skill_strategy(), botmod.get_saved_hero_strategy()
        if g_strat == "default":
            s_strat, h_strat = "default", "default"
        elif g_strat == "weekly_perm_optimal":
            s_strat, h_strat = "weekly_perm_optimal", "achievement_priority"
        gap_min, gap_max = botmod.get_saved_gap()
        play_min, play_max = botmod.get_saved_play_duration()
        rest_min, rest_max = botmod.get_saved_rest_duration()
        return {
            "rid": botmod.get_saved_rid(), "combat_mode": botmod.get_saved_combat_mode(),
            "global_strategy": g_strat, "skill_strategy": s_strat, "hero_strategy": h_strat,
            "round_mode": botmod.get_saved_round_mode(), "custom_rounds": botmod.get_saved_custom_rounds(),
            "gap_min": gap_min, "gap_max": gap_max, "play_min": play_min, "play_max": play_max,
            "rest_min": rest_min, "rest_max": rest_max,
            "auto_claim_daily": botmod.get_saved_auto_claim_daily(),
            "auto_claim_week_ach": botmod.get_saved_auto_claim_week_ach(),
            "auto_claim_perm_ach": botmod.get_saved_auto_claim_perm_ach(),
            "stamp_limit_enabled": botmod.get_saved_stamp_limit_enabled(),
            "stamp_limit_threshold": botmod.get_saved_stamp_limit_threshold(),
            "headless_mode": botmod.get_saved_headless_mode(),
            "show_header_stamp": botmod.get_saved_show_header_stamp(),
            "minimize_to_tray": botmod.get_saved_minimize_to_tray(),
            "notify_on_stop": botmod.get_saved_notify_on_stop(),
            "notify_enabled": botmod.get_saved_notify_enabled(),
            "notify_provider": botmod.get_saved_notify_provider(),
            "notify_sendkey": botmod.get_saved_notify_sendkey(),
            "notify_qmsg_key": botmod.get_saved_notify_qmsg_key(),
            "notify_qmsg_group": botmod.get_saved_notify_qmsg_group(),
            "notify_pushplus_token": botmod.get_saved_notify_pushplus_token(),
            "notify_pushplus_channel": botmod.get_saved_notify_pushplus_channel(),
            "notify_detail_mode": botmod.get_saved_notify_detail_mode(),
            "notify_on_complete": botmod.get_saved_notify_on_complete(),
            "notify_on_error": botmod.get_saved_notify_on_error(),
            "auto_schedule_enabled": botmod.get_saved_auto_schedule_enabled(),
            "sign_enabled": botmod.get_saved_sign_enabled(),
            "sign_opts": botmod.get_saved_sign_opts(),
            "sign_star_allow_follow": botmod.get_saved_sign_star_allow_follow(),
            "qmx_enabled": botmod.get_saved_qmx_enabled(),
            "qmx_opts": botmod.get_saved_qmx_opts(),
            "run_magic_knight": botmod.get_saved_run_magic_knight(),
            "run_qmx": botmod.get_saved_run_qmx(),
            "run_priority": botmod.get_saved_run_priority(),
        }

    def get_account_dict(self):
        acc = botmod.get_login_account_info()
        if acc is None and self.running and self.bot and getattr(self.bot, "uid", None):
            uid_s = str(self.bot.uid)
            acc = {
                "uid": uid_s,
                "nn": str(getattr(self.bot, "nn", "") or ""),
                "avatar": botmod.get_avatar_path(uid_s),
            }
        if acc is None:
            return {"logged_in": False, "uid": "", "nickname": "未登录", "avatar_uri": ""}
        uid = str(acc.get("uid") or "")
        nn = str(acc.get("nn") or uid or "斗鱼玩家")
        avt_path = acc.get("avatar") or botmod.get_avatar_path(uid)
        return {
            "logged_in": True,
            "uid": uid,
            "nickname": nn,
            "avatar_uri": _file_to_data_uri(avt_path),
        }

    def get_stamp_info(self):
        bal = botmod.get_saved_stamp_balance()
        cnt = int(bal["count"]) if (bal and bal.get("count") is not None) else None
        limit_on = botmod.get_saved_stamp_limit_enabled()
        thresh = botmod.get_saved_stamp_limit_threshold()
        warn = bool(self._stamp_warn_active or (limit_on and cnt is not None and cnt >= thresh))
        return cnt, warn

    def start_background_tasks(self):
        threading.Thread(target=lambda: botmod.cleanup_old_logs(keep_days=14), daemon=True).start()
        threading.Thread(target=self._pump_loop, daemon=True).start()
        threading.Timer(3.0, lambda: self.check_update_async(manual=False)).start()
        self._schedule_update_poll(reset=True)
        if botmod.has_login():
            threading.Timer(
                0.4,
                lambda: self.refresh_stamp_balance_async(
                    allow_browser_fallback=(botmod.get_saved_stamp_balance() is None),
                    manual=False,
                    quiet=True,
                ),
            ).start()
            self._schedule_stamp_poll(reset=True)

    def _schedule_update_poll(self, reset=False):
        if self._stop_event.is_set():
            return
        if reset and self._update_timer is not None:
            try:
                self._update_timer.cancel()
            except Exception:
                pass
            self._update_timer = None
        if self._update_timer is not None:
            return
        t = threading.Timer(UPDATE_CHECK_INTERVAL_SEC, self._poll_update_tick)
        t.daemon = True
        self._update_timer = t
        t.start()

    def _poll_update_tick(self):
        self._update_timer = None
        if self._stop_event.is_set():
            return
        self.check_update_async(manual=False)
        self._schedule_update_poll()

    def check_update_async(self, manual=False):
        if self._update_checking:
            return {"ok": True, "async": True, "checking": True}
        self._update_checking = True
        self._update_info["checking"] = True
        self._emit_ui({"update_info": dict(self._update_info)})

        def _worker():
            toast = ""
            try:
                res = fetch_latest_release(timeout=8)
                if res.get("ok"):
                    self._update_info.update({
                        "current": botmod.APP_VERSION,
                        "latest": res["latest"],
                        "url": res["url"],
                        "has_update": bool(res["has_update"]),
                        "checked_at": res["checked_at"],
                        "error": "",
                    })
                    if res["has_update"]:
                        toast = f"发现新版本 {res['latest']}（当前 {botmod.APP_VERSION}）"
                        if manual:
                            self._log(f"[更新] {toast}，点击顶栏版本号可前往 GitHub 下载", "win")
                    elif manual:
                        toast = f"当前已是最新版本（{botmod.APP_VERSION}）"
                else:
                    msg = res.get("message") or "网络异常"
                    self._update_info["error"] = msg
                    if manual:
                        toast = f"检查更新失败：{msg}"
            except Exception as e:
                self._update_info["error"] = str(e)[:80]
                if manual:
                    toast = f"检查更新异常：{e}"
            finally:
                self._update_checking = False
                self._update_info["checking"] = False
                ev = {"update_info": dict(self._update_info)}
                if manual and toast:
                    ev["toast"] = toast
                self._emit_ui(ev)

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "async": True}

    def _schedule_stamp_poll(self, reset=False):
        if self._stop_event.is_set():
            return
        if reset and self._stamp_timer is not None:
            try:
                self._stamp_timer.cancel()
            except Exception:
                pass
            self._stamp_timer = None
        if self._stamp_timer is not None or not botmod.has_login():
            return
        t = threading.Timer(STAMP_POLL_INTERVAL_SEC, self._poll_stamp_tick)
        t.daemon = True
        self._stamp_timer = t
        t.start()

    def _poll_stamp_tick(self):
        self._stamp_timer = None
        if self._stop_event.is_set() or not botmod.has_login():
            return
        self.refresh_stamp_balance_async(allow_browser_fallback=(not self.running), manual=False, quiet=True)
        self._schedule_stamp_poll()

    def refresh_stamp_balance_async(self, allow_browser_fallback=False, manual=False, quiet=False):
        if self._stamp_refreshing:
            return
        self._stamp_refreshing = True
        raw_rid = botmod.get_saved_rid()
        rid_val = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID

        def _worker():
            cnt = None
            try:
                cnt = botmod.query_backpack_stamp_silent(
                    rid=rid_val,
                    allow_browser_fallback=(allow_browser_fallback and not self.running),
                )
            except Exception:
                cnt = None
            finally:
                self._stamp_refreshing = False

            cur_cnt, warn = self.get_stamp_info()
            if cnt is not None:
                limit_on = botmod.get_saved_stamp_limit_enabled()
                thresh = botmod.get_saved_stamp_limit_threshold()
                warn = bool(limit_on and int(cnt) < thresh)
                self._stamp_warn_active = warn
                cur_cnt = int(cnt)

            payload = {
                "stats": {
                    "stats": botmod.get_current_account_stats(),
                    "stamp_count": cur_cnt,
                    "stamp_warn": warn,
                }
            }
            if manual:
                if cnt is not None:
                    self._log_debug("[背包余额] 陪伴印章当前持有：%s" % "{:,}".format(int(cnt)), "dim")
                    payload["toast"] = "陪伴印章余额已刷新：%s" % "{:,}".format(int(cnt))
                else:
                    self._log("[背包余额] 静默查询未成功（Cookie 可能过期或浏览器Profile占用中）", "warn")
                    payload["toast"] = "印章余额刷新失败，请检查登录状态"
            self._emit_ui(payload)

        threading.Thread(target=_worker, daemon=True).start()

    def _pump_loop(self):
        while not self._stop_event.is_set():
            batch, new_summary, new_debug = {}, [], []
            status_changed = stats_dirty = clear_warn = False

            for line in _drain_q(LOG_Q):
                d_entry = {"text": line, "tag": _classify_tag(line)}
                self.debug_logs.append(d_entry)
                new_debug.append(d_entry)
                m = _RE_ROUND.search(line)
                if m:
                    self._hud_max_hp = 0.0
                    self._active_round_idx = int(m.group(1))
                    if self.running and not self._rest_status_override:
                        self._last_hud_state.update(status="running", roundIdx=self._active_round_idx,
                                                    statusText=f"运行中 · 第 {self._active_round_idx} 局")
                        status_changed = True
                m2 = _RE_HUD.search(line)
                if m2:
                    self._update_hud_metrics(m2.group(1), m2.group(2), m2.group(3), m2.group(4))
                    status_changed = True

            for raw in _drain_q(STATUS_Q):
                st_txt = str(raw or "")
                if st_txt == "__CLEAR_STAMP_WARN__":
                    self._stamp_warn_active = False
                    self.summary_logs = collections.deque(
                        (e for e in self.summary_logs if "[印章控领] ⚠️" not in (e.get("text") or "")), maxlen=300)
                    clear_warn = True
                    continue
                if st_txt.startswith("__HUD__|"):
                    parts = st_txt.split("|")
                    if len(parts) >= 6:
                        self._rest_status_override = ""
                        if self.running:
                            r_idx = self._active_round_idx
                            self._last_hud_state.update(status="running",
                                                        statusText=f"运行中 · 第 {r_idx} 局" if r_idx > 0 else "运行中")
                            self._update_hud_metrics(parts[1], parts[2], parts[3], parts[4])
                            status_changed = True
                    continue
                raw_st, rest_ratio = st_txt, None
                if "|" in raw_st and raw_st.startswith("休息中"):
                    ps = raw_st.split("|")
                    raw_st = ps[0]
                    if len(ps) >= 3:
                        try:
                            tot_s = max(1.0, float(ps[2]))
                            rest_ratio = max(0.0, min(1.0, (tot_s - float(ps[1])) / tot_s))
                        except Exception:
                            pass
                self._rest_status_override = raw_st
                if raw_st:
                    is_rest = (rest_ratio is not None) or raw_st.startswith("休息中")
                    self._last_hud_state.update(status="resting", statusText=raw_st if is_rest else "等待中",
                                                restRatio=rest_ratio if rest_ratio is not None else 0.0)
                    self._last_hud_state["hud"]["active"] = False
                    status_changed = True
                elif self.running:
                    r_idx = self._active_round_idx
                    self._last_hud_state.update(status="running", restRatio=0.0,
                                                statusText=f"运行中 · 第 {r_idx} 局" if r_idx > 0 else "运行中")
                    status_changed = True

            for sline in _drain_q(SUMMARY_Q):
                ts, body = _format_summary_line(sline)
                s_entry = {"ts": ts, "text": body, "tag": _classify_tag(sline)}
                self.summary_logs.append(s_entry)
                new_summary.append(s_entry)
                if "[印章控领] ⚠️" in sline:
                    self._stamp_warn_active = True

            if _drain_q(STATS_Q):
                stats_dirty = True

            for ev in _drain_q(self._ui_event_q):
                if ev.get("summary_logs"):
                    new_summary.extend(ev["summary_logs"])
                if ev.get("debug_logs"):
                    new_debug.extend(ev["debug_logs"])
                for k in ("toast", "dialog", "claim_done", "push_test_done", "account", "stats", "status", "qr_login", "update_info", "sign_state", "qmx_state", "qmx_hud"):
                    if k in ev:
                        batch[k] = ev[k]

            if self.running and self._run_start_ts is not None:
                sec = max(0, int(time.time() - self._run_start_ts))
                if sec != self._last_hud_state["elapsedSec"]:
                    self._last_hud_state["elapsedSec"] = sec
                    status_changed = True

            if clear_warn:
                batch["clear_stamp_warn"] = True
            if new_summary:
                batch["summary_logs"] = new_summary
            if new_debug:
                batch["debug_logs"] = new_debug
            if status_changed and "status" not in batch:
                batch["status"] = {**self._last_hud_state, "hud": dict(self._last_hud_state["hud"])}
            if stats_dirty and "stats" not in batch:
                cnt, warn = self.get_stamp_info()
                batch["stats"] = {"stats": botmod.get_current_account_stats(), "stamp_count": cnt, "stamp_warn": warn}

            if batch:
                if self.batch_sink is not None:
                    try:
                        self.batch_sink(batch)
                    except Exception:
                        pass
                if self.window is not None:
                    try:
                        self.window.evaluate_js(f"window.__onBackendBatch({json.dumps(batch, ensure_ascii=False)})")
                    except Exception:
                        pass

            self._check_hourly_auto_schedule()
            self._check_auto_sign()
            self._check_auto_qmx()
            self._stop_event.wait(0.2)

    def _reset_schedule_lock(self):
        self._schedule_done_date = None
        self._schedule_zero_hits = 0
        self._schedule_zero_date = None
        self._emit_ui({"schedule_done_today": False})

    def _check_hourly_auto_schedule(self, now=None):
        """每小时第 05 分（00:05~23:05）检查：
        - 服务端剩余体力 0 且今日记录 >= 10 局：立刻锁定今日完成，明日 00:05 恢复；
        - 服务端剩余体力 0 且今日记录 < 10 局：连续确认 2 次仍为 0 后才锁定今日完成（防偶发抖动）；
        - 跨天、手动开局或换号时自动解除锁定。
        """
        if not botmod.get_saved_auto_schedule_enabled():
            return
        cur = now or datetime.datetime.now()
        today_key = cur.strftime("%Y-%m-%d")
        if getattr(self, "_schedule_zero_date", None) != today_key:
            self._schedule_zero_date = today_key
            self._schedule_zero_hits = 0
        if getattr(self, "_schedule_done_date", None) not in (None, today_key):
            self._schedule_done_date = None
            self._emit_ui({"schedule_done_today": False})
        if cur.minute != 5:
            return
        slot = (today_key, cur.hour)
        if slot == self._last_schedule_slot:
            return
        self._last_schedule_slot = slot

        if getattr(self, "_schedule_done_date", None) == today_key:
            return

        if self.running or self.logging_in or getattr(self, "_active_task", ""):
            return
        if not botmod.CHROME or not botmod.has_login():
            self._log("[定时挂机] %02d:05 检查：未检测到登录态或浏览器，跳过本次" % cur.hour, "dim")
            return

        st = botmod.get_current_account_stats()
        battle_cnt = int((st or {}).get("battle_count") or 0)
        limit = int(getattr(botmod, "DEFAULT_DAILY_FREE_LIMIT", 10))
        raw_rid = botmod.get_saved_rid()
        rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
        free_left = botmod.query_free_left_http(rid=rid)
        if free_left is not None:
            if free_left <= 0:
                self._mk_exhausted_date = today_key
                self._last_hud_state["mkExhausted"] = True
                if battle_cnt >= limit:
                    self._schedule_done_date = today_key
                    self._schedule_zero_hits = 0
                    self._emit_ui({"schedule_done_today": True, "status": {**self._last_hud_state, "hud": dict(self._last_hud_state["hud"])}})
                    self._log("[定时挂机] %02d:05 检查：服务端剩余 0（今日已打 %d/%d 局），今日不再重复检查，明日 00:05 自动恢复" % (cur.hour, battle_cnt, limit), "dim")
                    return
                hits = int(getattr(self, "_schedule_zero_hits", 0) or 0) + 1
                self._schedule_zero_hits = hits
                if hits >= 2:
                    self._schedule_done_date = today_key
                    self._emit_ui({"schedule_done_today": True, "status": {**self._last_hud_state, "hud": dict(self._last_hud_state["hud"])}})
                    self._log("[定时挂机] %02d:05 检查：服务端剩余 0（今日记录 %d/%d 局，第 %d/2 次确认），今日不再重复检查，明日 00:05 自动恢复" % (cur.hour, battle_cnt, limit, hits), "dim")
                else:
                    self._emit_ui({"status": {**self._last_hud_state, "hud": dict(self._last_hud_state["hud"])}})
                    self._log("[定时挂机] %02d:05 检查：服务端剩余 0（今日记录 %d/%d 局，第 %d/2 次确认），下个整点再确认一次" % (cur.hour, battle_cnt, limit, hits), "dim")
                return
            self._schedule_zero_hits = 0
            self._schedule_done_date = None
            self._emit_ui({"schedule_done_today": False})
            self._log("[定时挂机] %02d:05 检查：服务端剩余免费体力 %d，自动开启挂机…" % (cur.hour, free_left), "sys")
        else:
            if battle_cnt >= limit:
                self._schedule_done_date = today_key
                self._schedule_zero_hits = 0
                self._emit_ui({"schedule_done_today": True})
                self._log("[定时挂机] %02d:05 检查：今日已完成 %d/%d 局（离线兜底），今日不再重复检查，明日 00:05 自动恢复" % (cur.hour, battle_cnt, limit), "dim")
                return
            self._log("[定时挂机] %02d:05 检查：今日已打 %d/%d 局（未查到服务端体力），自动开启挂机…" % (cur.hour, battle_cnt, limit), "sys")

        res = self.start_bot(botmod.get_saved_round_mode(), botmod.get_saved_custom_rounds())
        if res and res.get("ok"):
            self._emit_ui({"toast": f"定时自动挂机：{cur.hour:02d}:05 自动开启挂机"})

    def _update_hud_metrics(self, tm_txt, kill_txt, coin_txt, hp_txt):
        try:
            hp_val = float(re.sub(r"[^\d.]", "", str(hp_txt or "0")) or 0)
        except Exception:
            hp_val = 0.0
        if hp_val > self._hud_max_hp:
            self._hud_max_hp = hp_val
        self._last_hud_state["hud"] = {
            "active": True,
            "remaining": str(tm_txt),
            "kills": str(kill_txt),
            "coins": str(coin_txt),
            "hp": str(hp_txt),
            "maxHp": self._hud_max_hp,
        }

    def _mk_exhausted_today(self):
        return bool(self._mk_exhausted_date and self._mk_exhausted_date == botmod._today_str())

    def _sync_task_status(self, status, status_text, active_task="", pending_task="", rest_ratio=0.0):
        self._active_task = active_task
        self._pending_task = pending_task
        self._last_hud_state.update(
            status=status,
            statusText=status_text,
            activeTask=active_task,
            pendingTask=pending_task,
            restRatio=rest_ratio,
        )
        self._emit_ui({"status": json.loads(json.dumps(self._last_hud_state))})

    def _build_qmx_summary_text(self, st):
        st = st or {}
        ok_n = int(st.get("ok") or 0)
        coins = int(st.get("coins") or 0)
        sticks = int(st.get("sticks") or 0)
        sw = int(st.get("switches") or 0)
        return f"今日已领 **{ok_n}** 次 · 切房 **{sw}** 次 · 金币 **+{coins}** · 星光棒 **+{sticks}**"

    def _send_merged_or_qmx_push(self, qmx_res, mk_deferred=None, event="complete"):
        import notifier
        q_st = (qmx_res or {}).get("state") or self.get_qmx_state()
        q_line = self._build_qmx_summary_text(q_st)
        if mk_deferred:
            title = f"{mk_deferred['title']} + 全明星推荐"
            desp = f"{mk_deferred['desp']}\n\n---\n\n### 全明星推荐战果\n{q_line}"
            short = f"{mk_deferred.get('short') or '双任务完成'} · 星荐+{int(q_st.get('coins') or 0)}金"
        else:
            title = "MagicKnightBot · 全明星推荐完成"
            desp = notifier.format_markdown_report(
                heading="全明星推荐挂机完成",
                summary=q_line,
                fields=[
                    ("已领次数", f"**{int(q_st.get('ok') or 0)}** / {int(q_st.get('max_success') or 20)}"),
                    ("切房次数", f"**{int(q_st.get('switches') or 0)}** / {int(q_st.get('max_switches') or 15)}"),
                    ("时间", f"`{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`"),
                ],
            )
            short = f"星荐完成 · 金币+{int(q_st.get('coins') or 0)}"
        try:
            notifier.send_wechat(title, desp, options={"short": short[:60]}, log_fn=botmod.log, event=event)
        except Exception as e:
            self._log(f"[推送] 发送异常：{e}", "warn")

    def _is_qmx_quiet_now(self):
        import qmx_redbag
        opts = botmod.get_saved_qmx_opts()
        return bool(opts.get("quiet_enabled", True)) and qmx_redbag.in_quiet_hours()

    def _run_qmx_phase(self, uid, rid, mk_deferred=None):
        import qmx_redbag
        import random
        opts = botmod.get_saved_qmx_opts()
        quiet_on = bool(opts.get("quiet_enabled", True))
        if quiet_on and qmx_redbag.in_quiet_hours():
            # 命中静默时段：先立刻发魔法骑士推送并附静默提示
            if mk_deferred:
                import notifier
                seg_desp = f"{mk_deferred['desp']}\n\n> {QMX_QUIET_PUSH_NOTE}"
                try:
                    notifier.send_wechat(mk_deferred["title"], seg_desp, options={"short": (mk_deferred.get("short") or "")[:60]}, log_fn=botmod.log, event="complete")
                except Exception as e:
                    self._log(f"[推送] 分段发送异常：{e}", "warn")
                mk_deferred = None

            rem_base = qmx_redbag.seconds_until_quiet_end()
            jitter = random.randint(0, 180)
            wait_sec = max(1, rem_base + jitter)
            target_dt = datetime.datetime.now() + datetime.timedelta(seconds=wait_sec)
            self._log(f"[全明星推荐] 当前处于静默时段（00:30~10:00），已释放浏览器并进入等待（预计 {target_dt.strftime('%H:%M:%S')} 启动，含随机抖动 {jitter}s）", "dim")
            end_mono = time.monotonic() + wait_sec
            while not self._stop_event.is_set() and not self._qmx_stop_event.is_set():
                rem = max(0, int(end_mono - time.monotonic()))
                if rem <= 0:
                    break
                hh, mm, ss = rem // 3600, (rem % 3600) // 60, rem % 60
                self._sync_task_status(
                    "resting",
                    f"夜间休眠 · 预计 10:00 启动全明星（{hh:02d}:{mm:02d}:{ss:02d}）",
                    active_task="qmx_waiting",
                    pending_task="qmx",
                    rest_ratio=max(0.0, min(1.0, (wait_sec - rem) / max(1, wait_sec))),
                )
                self._qmx_stop_event.wait(1.0)
            if self._stop_event.is_set() or self._qmx_stop_event.is_set():
                self._log("[全明星推荐] 静默等待已手动停止", "sys")
                return None

        ck = botmod.get_saved_douyu_cookie(uid) if uid else ""
        if not ck or "acf_uid=" not in ck:
            self._log("[全明星推荐] 缺少斗鱼登录态 Cookie，跳过", "warn")
            return None

        self._qmx_running = True
        self._sync_task_status("running", "全明星推荐运行中", active_task="qmx", pending_task="")
        try:
            def _on_hud(h):
                self._qmx_hud = dict(h or {})
                self._emit_ui({"qmx_hud": dict(self._qmx_hud)})

            res = qmx_redbag.run_qmx_session(
                ck,
                state=botmod.get_saved_qmx_state(uid),
                save_state_fn=lambda s: (botmod.save_qmx_state(uid, s), self._emit_ui({"qmx_state": self.get_qmx_state()})),
                opts=opts,
                anchor_rid=rid,
                stop_event=self._qmx_stop_event,
                log_fn=lambda msg, kind="info": self._log(msg, kind),
                on_hud_fn=_on_hud,
            )
            self._emit_ui({"qmx_state": self.get_qmx_state()})
            if not self._qmx_stop_event.is_set() and not self._stop_event.is_set():
                q_st = (res or {}).get("state") or self.get_qmx_state()
                max_ok = int(opts.get("max_success") or 20)
                max_sw = int(opts.get("max_switches") or 15)
                ok_n = int(q_st.get("ok") or 0)
                sw_n = int(q_st.get("switches") or 0)
                qmx_done = bool(q_st.get("limit_hit") or ok_n >= max_ok or sw_n >= max_sw)
                if qmx_done:
                    self._qmx_retry_at_mono = 0.0
                    today_k = botmod._today_str()
                    uid_k = str(uid or "default")
                    if not (res or {}).get("skipped") and self._qmx_pushed_date.get(uid_k) != today_k:
                        self._send_merged_or_qmx_push(res, mk_deferred=mk_deferred)
                        self._qmx_pushed_date[uid_k] = today_k
                    elif mk_deferred:
                        import notifier
                        try:
                            notifier.send_wechat(
                                mk_deferred["title"],
                                mk_deferred["desp"],
                                options={"short": (mk_deferred.get("short") or "")[:60]},
                                log_fn=botmod.log,
                                event="complete",
                            )
                        except Exception as e:
                            self._log(f"[推送] 发送异常：{e}", "warn")
                        self._deferred_mk_notify = None
                else:
                    import qmx_redbag
                    in_quiet = bool(opts.get("quiet_enabled", True)) and qmx_redbag.in_quiet_hours()
                    in_cd = float(q_st.get("cooldown_until") or 0.0) > time.time()
                    if not in_quiet and not in_cd:
                        self._qmx_retry_at_mono = time.monotonic() + 300.0
                        retry_dt = datetime.datetime.now() + datetime.timedelta(seconds=300)
                        next_txt = f"5 分钟后（{retry_dt.strftime('%H:%M')}）自动重新筛选"
                    else:
                        self._qmx_retry_at_mono = 0.0
                        next_dt = datetime.datetime.now().replace(minute=5, second=0, microsecond=0)
                        if next_dt <= datetime.datetime.now():
                            next_dt = next_dt + datetime.timedelta(hours=1)
                        next_txt = f"下次将于 {next_dt.strftime('%H:%M')} 自动巡检"
                    self._log(
                        f"[星荐红包] 本轮未达今日上限（已领 {ok_n}/{max_ok}，切房 {sw_n}/{max_sw}），暂不发送完成推送；{next_txt}",
                        "dim",
                    )
                    if mk_deferred:
                        # 魔法骑士已完成但全明星暂未达上限，先补发魔法骑士推送，避免战果丢失
                        import notifier
                        try:
                            notifier.send_wechat(
                                mk_deferred["title"],
                                f"{mk_deferred['desp']}\n\n> 全明星推荐本轮暂未筛选到活跃红包房（已领 {ok_n}/{max_ok}），{next_txt}，达上限后再推送星荐结果。",
                                options={"short": (mk_deferred.get("short") or "")[:60]},
                                log_fn=botmod.log,
                                event="complete",
                            )
                        except Exception as e:
                            self._log(f"[推送] 发送异常：{e}", "warn")
                        self._deferred_mk_notify = None
            return res
        except Exception as e:
            self._log(f"[星荐红包] 执行异常：{e}", "warn")
            return None
        finally:
            self._qmx_running = False
            self._qmx_hud = {"active": False, "rid": "", "wait_sec": 0, "ok": 0, "max_success": int(opts.get("max_success") or 20), "phase": "idle"}
            self._emit_ui({"qmx_hud": dict(self._qmx_hud)})

    def stop_qmx(self):
        self._serial_cancelled = True
        self._qmx_retry_at_mono = 0.0
        cur = datetime.datetime.now()
        self._last_qmx_slot = (cur.strftime("%Y-%m-%d"), cur.hour)
        self._qmx_stop_event.set()
        self._log("[系统] 正在停止全明星推荐任务…", "warn")
        return {"ok": True}

    def start_bot(self, round_mode, custom_count):
        with self._start_lock:
            if self.running or self._active_task or self._qmx_running:
                return {"ok": False, "title": "提示", "message": "挂机或全明星推荐任务已在运行中"}
            run_mk = botmod.get_saved_run_magic_knight()
            run_qmx = botmod.get_saved_run_qmx()
            if not run_mk and not run_qmx:
                return {"ok": False, "title": "未选择活动", "message": "请至少勾选「魔法骑士」或「全明星推荐」中的一项后再开始挂机。"}
            if not botmod.CHROME:
                return {
                    "ok": False,
                    "title": "缺少浏览器",
                    "message": "未检测到 Chrome/Edge。\n请先安装 Google Chrome，或设置环境变量 CHROME_PATH 指向 chrome.exe",
                }
            if not botmod.has_login():
                self._log("[拦截] 未检测到斗鱼登录态，请先点击右上角「登录斗鱼」完成登录", "warn")
                return {"ok": False, "title": "未登录", "message": "当前尚未登录斗鱼账号，请先点击右上角完成登录后再开始挂机！"}
            self._reset_schedule_lock()

            q_st = self.get_qmx_state()
            qmx_done = bool(q_st.get("limit_hit") or int(q_st.get("ok") or 0) >= int(q_st.get("max_success") or 20) or int(q_st.get("switches") or 0) >= int(q_st.get("max_switches") or 15))
            mk_done = bool(self._mk_exhausted_today() and round_mode != "custom")
            priority = botmod.get_saved_run_priority()
            queue_tasks = decide_serial_order(
                run_mk, run_qmx, priority=priority,
                qmx_quiet=self._is_qmx_quiet_now(),
                mk_done=mk_done, qmx_done=qmx_done,
            )
            if not queue_tasks:
                return {"ok": False, "title": "今日已完成", "message": "所选活动今日均已完成或达到上限。"}

            raw_rid = botmod.get_saved_rid()
            used_default_rid = False
            if not raw_rid:
                rid = botmod.DEFAULT_RID
                used_default_rid = True
            else:
                rid = int(raw_rid)

            if round_mode == "custom":
                rounds = max(1, int(custom_count or 1))
                botmod.save_custom_rounds(rounds)
            else:
                rounds = 0
            botmod.save_round_mode(round_mode)

            def _pair(lo, hi, d_lo, d_hi):
                try:
                    lo_f = max(0.0, float(lo))
                    hi_f = max(0.0, float(hi))
                except Exception:
                    return d_lo, d_hi
                if hi_f <= 0 and lo_f > 0:
                    hi_f = lo_f
                if lo_f > hi_f:
                    lo_f, hi_f = hi_f, lo_f
                return lo_f, hi_f

            g_lo, g_hi = botmod.get_saved_gap()
            p_lo, p_hi = botmod.get_saved_play_duration()
            r_lo, r_hi = botmod.get_saved_rest_duration()
            gap_min, gap_max = _pair(g_lo, g_hi, botmod.DEFAULT_GAP_MIN, botmod.DEFAULT_GAP_MAX)
            play_min, play_max = _pair(p_lo, p_hi, botmod.DEFAULT_PLAY_MIN, botmod.DEFAULT_PLAY_MAX)
            rest_min, rest_max = _pair(r_lo, r_hi, botmod.DEFAULT_REST_MIN, botmod.DEFAULT_REST_MAX)

            self.running = True
            self._serial_cancelled = False
            self._qmx_stop_event.clear()
            self._deferred_mk_notify = None
            self._active_rounds_total = rounds
            self._active_round_idx = 0
            self._stop_after_requested = False
            self._run_start_ts = time.time()
            self._rest_status_override = ""
            first_task = queue_tasks[0]
            pending_task = queue_tasks[1] if len(queue_tasks) > 1 else ""
            self._active_task = first_task
            self._pending_task = pending_task
            self._last_hud_state = {
                "status": "running",
                "statusText": "核验中" if first_task == "magic_knight" else "全明星推荐运行中",
                "activeTask": first_task,
                "pendingTask": pending_task,
                "roundIdx": 0,
                "roundsTotal": rounds,
                "stopAfterRequested": False,
                "elapsedSec": 0,
                "restRatio": 0.0,
                "mkExhausted": self._mk_exhausted_today(),
                "hud": {"active": False, "remaining": "--:--", "kills": "0", "coins": "0", "hp": "0", "maxHp": 0},
            }
            self._emit_ui({"status": json.loads(json.dumps(self._last_hud_state))})

            if used_default_rid and first_task == "magic_knight":
                self._log("[系统] 房间号未设置，已使用默认房间号 %d" % rid, "sys")

            threading.Thread(
                target=self._run_serial_worker,
                args=(queue_tasks, rid, used_default_rid, rounds, round_mode, gap_min, gap_max, play_min, play_max, rest_min, rest_max),
                daemon=True,
            ).start()
            return {"ok": True}

    def _run_serial_worker(self, queue_tasks, rid, used_default_rid, rounds, round_mode, gap_min, gap_max, play_min, play_max, rest_min, rest_max):
        st_acc = botmod.get_current_account_stats() or {}
        uid = str(st_acc.get("uid") or "").strip()
        if uid == "default":
            uid = ""
        has_qmx_after_mk = ("magic_knight" in queue_tasks and "qmx" in queue_tasks and queue_tasks.index("magic_knight") < queue_tasks.index("qmx"))
        try:
            for idx, task in enumerate(queue_tasks):
                if self._stop_event.is_set() or self._serial_cancelled:
                    break
                next_task = queue_tasks[idx + 1] if (idx + 1 < len(queue_tasks)) else ""
                self._pending_task = next_task
                if task == "qmx":
                    self._run_qmx_phase(uid, rid, mk_deferred=self._deferred_mk_notify)
                    self._deferred_mk_notify = None
                    continue

                # task == "magic_knight"
                self._active_task = "magic_knight"
                self._sync_task_status("running", "核验中", active_task="magic_knight", pending_task=next_task)
                self._log("[系统] 正在核验直播间 %d 是否存在…" % rid, "sys")
                ok, detail = botmod.verify_room(rid)
                if not ok:
                    self._log("[核验失败] %s" % detail, "warn")
                    self._emit_ui({"dialog": {"title": "房间号核验失败", "message": detail}})
                    continue
                if not used_default_rid:
                    botmod.save_rid(str(rid))

                c_mode = botmod.get_saved_combat_mode()
                god_on = (c_mode == "god")
                limit_dmg = (c_mode == "limit_dmg")
                g_strat = botmod.get_saved_global_strategy()
                s_strat = botmod.get_saved_skill_strategy()
                h_strat = botmod.get_saved_hero_strategy()
                if g_strat == "default":
                    s_strat, h_strat = "default", "default"
                elif g_strat == "weekly_perm_optimal":
                    s_strat, h_strat = "weekly_perm_optimal", "achievement_priority"
                mode_txt = "无敌 开" if god_on else "限伤 开"
                gap_txt = "立即开下一把" if gap_max <= 0 else "随机 %g~%g 分钟" % (gap_min, gap_max)
                room_info = ("（%s）" % detail) if detail else ""
                rounds_txt = ("%d 局（自定义）" % rounds) if round_mode == "custom" else "耗尽体力（不限局数）"
                self._log("[系统] 直播间核验通过：%d%s" % (rid, room_info), "win")
                self._log("[系统] 开始挂机：房间 %d，局数 %s，模式 %s，间隔 %s，防沉迷 %g~%g分/休%g~%g分" % (rid, rounds_txt, mode_txt, gap_txt, play_min, play_max, rest_min, rest_max), "sys")
                self._sync_task_status("running", "运行中", active_task="magic_knight", pending_task=next_task)

                def _hook(title, desp, event, short):
                    if has_qmx_after_mk and event == "complete" and not self._serial_cancelled:
                        self._deferred_mk_notify = {"title": title, "desp": desp, "short": short}
                        return True
                    return False

                try:
                    botmod.MagicKnightBot._kill_stale_chrome()
                    eff_headless = bool(self.web_mode or botmod.get_saved_headless_mode())
                    if not eff_headless and sys.platform != "win32" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                        eff_headless = True
                    self.bot = botmod.MagicKnightBot(
                        rid=rid, rounds=rounds, headless=eff_headless,
                        god=god_on, gap_min=gap_min, gap_max=gap_max,
                        play_min=play_min, play_max=play_max, rest_min=rest_min, rest_max=rest_max,
                        limit_dmg=limit_dmg, skill_strategy=s_strat, hero_strategy=h_strat,
                        global_strategy=g_strat,
                        auto_claim_daily=botmod.get_saved_auto_claim_daily(),
                        auto_claim_week_ach=botmod.get_saved_auto_claim_week_ach(),
                        auto_claim_perm_ach=botmod.get_saved_auto_claim_perm_ach(),
                        round_mode=round_mode,
                        stamp_limit_enabled=botmod.get_saved_stamp_limit_enabled(),
                        stamp_limit_threshold=botmod.get_saved_stamp_limit_threshold(),
                        on_notify_hook=_hook,
                    )
                    self.bot.run()
                    fl = getattr(self.bot, "free_left", None)
                    if fl is not None and fl <= 0:
                        self._mk_exhausted_date = botmod._today_str()
                        self._last_hud_state["mkExhausted"] = True
                        self._emit_ui({"status": {**self._last_hud_state, "hud": dict(self._last_hud_state["hud"])}})
                except Exception as e:
                    self._log("[挂机运行异常] %r" % e, "err")
                    self._log_debug(traceback.format_exc(), "err")
                    self._emit_ui({"dialog": {"title": "挂机运行异常", "message": str(e)}})
                finally:
                    self.bot = None
        finally:
            if self._deferred_mk_notify:
                # 若串行提前被取消或全明星未跑，补发已暂存的魔法骑士推送
                import notifier
                try:
                    notifier.send_wechat(
                        self._deferred_mk_notify["title"],
                        self._deferred_mk_notify["desp"],
                        options={"short": (self._deferred_mk_notify.get("short") or "")[:60]},
                        log_fn=botmod.log,
                        event="complete",
                    )
                except Exception:
                    pass
                self._deferred_mk_notify = None
            self.running = False
            self.bot = None
            self._run_start_ts = None
            self._active_round_idx = 0
            self._stop_after_requested = False
            self._rest_status_override = ""
            self._active_task = ""
            self._pending_task = ""
            self._last_hud_state = {
                "status": "idle",
                "statusText": "未运行",
                "activeTask": "",
                "pendingTask": "",
                "roundIdx": 0,
                "roundsTotal": 0,
                "stopAfterRequested": False,
                "elapsedSec": 0,
                "restRatio": 0.0,
                "mkExhausted": self._mk_exhausted_today(),
                "hud": {"active": False, "remaining": "--:--", "kills": "0", "coins": "0", "hp": "0", "maxHp": 0},
            }
            self._log("[系统] 已停止", "sys")
            ev = {"status": json.loads(json.dumps(self._last_hud_state))}
            if botmod.get_saved_notify_on_stop():
                ev["toast"] = "挂机任务已停止（请查看运行日志）"
            self._emit_ui(ev)

    def stop_after_match(self):
        self._serial_cancelled = True
        self._qmx_stop_event.set()
        if self._qr_session is not None:
            try:
                self._qr_session.cancel()
            except Exception:
                pass
        if self.bot:
            self._stop_after_requested = True
            self._last_hud_state["stopAfterRequested"] = True
            self.bot.request_stop_after_round()
            self._log("[系统] 已预约「本局完成后停止」：本局结束后将终止整个串行队列", "sys")
        return {"ok": True}

    def force_stop(self):
        self._serial_cancelled = True
        self._qmx_retry_at_mono = 0.0
        cur = datetime.datetime.now()
        self._last_qmx_slot = (cur.strftime("%Y-%m-%d"), cur.hour)
        self._qmx_stop_event.set()
        if self._qr_session is not None:
            try:
                self._qr_session.cancel()
            except Exception:
                pass
        if self.bot:
            self.bot.request_stop()
            self._log("[系统] 正在强制停止挂机…", "warn")
        return {"ok": True}

    def skip_rest(self):
        if self.bot and hasattr(self.bot, "skip_rest"):
            self.bot.skip_rest()
            self._log("[系统] 用户手动跳过剩余休息，立即开始下一局", "sys")
            self._emit_ui({"toast": "已跳过剩余休息，立即准备开局"})
        return {"ok": True}

    def _claim_async(self, kind):
        is_daily = (kind == "daily")
        flag_attr = "claiming" if is_daily else "claiming_ach"
        label = "任务奖励" if is_daily else "成就奖励"
        if getattr(self, flag_attr):
            return {"immediate_done": True, "message": f"正在领取{label}，请稍候"}
        if not botmod.CHROME:
            return {"immediate_done": True, "message": "未检测到 Chrome/Edge 浏览器"}
        if not botmod.has_login():
            return {"immediate_done": True, "message": "请先登录斗鱼账号"}
        if self.running and self.bot:
            setattr(self.bot, "_manual_claim_pending" if is_daily else "_manual_claim_ach_pending", True)
            self._log(f"[系统] 挂机运行中，已预约在本局结算返回主页后自动执行{label}领取", "sys")
            return {"immediate_done": True, "message": f"已预约在本局结束后自动领取{label}"}
        raw_rid = botmod.get_saved_rid()
        rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
        setattr(self, flag_attr, True)
        self._log_debug(f"[系统] 开始一键检测并领取{label}（房间 {rid}）…", "sys")
        fn = botmod.claim_daily_rewards_standalone if is_daily else botmod.claim_achievement_rewards_standalone

        def _worker():
            toast_msg = f"当前无未领取的{label}"
            try:
                cnt = fn(rid=rid)
                if cnt > 0:
                    if is_daily:
                        self._log(f"[系统] 一键领取完成，共领取 {cnt} 项{label}", "win")
                    toast_msg = f"领取完成，共领取 {cnt} 项{label}"
                else:
                    self._log_debug(f"[系统] 一键检测完成：当前无未领取的{label}", "dim")
            except Exception as e:
                self._log(f"[一键领取{label}失败] {e}", "err")
                toast_msg = f"领取失败：{e}"
            finally:
                setattr(self, flag_attr, False)
                self._emit_ui({"claim_done": kind, "toast": toast_msg})

        threading.Thread(target=_worker, daemon=True).start()
        return {"immediate_done": False}

    def preview_claimable_rewards(self, kind):
        if not botmod.has_login():
            return {"ok": False, "message": "请先登录斗鱼账号"}
        raw_rid = botmod.get_saved_rid()
        rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
        return botmod.preview_claimable_rewards(kind=kind, rid=rid, allow_browser_fallback=(not self.running))

    def claim_daily_tasks(self):
        return self._claim_async("daily")

    def claim_achievements(self):
        return self._claim_async("ach")

    def _ensure_qr_session(self):
        if self._qr_session is None:
            def _on_update(st):
                self._emit_ui({"qr_login": st})

            def _on_done(ok):
                self.logging_in = False
                self._log("[系统] 网页扫码登录%s" % ("成功" if ok else "已结束"), "win" if ok else "sys")
                acc = self.get_account_dict()
                cnt, warn = self.get_stamp_info()
                self._emit_ui({
                    "account": acc,
                    "stats": {"stats": botmod.get_current_account_stats(), "stamp_count": cnt, "stamp_warn": warn},
                })
                if ok:
                    self.refresh_stamp_balance_async(allow_browser_fallback=False, manual=False, quiet=True)
                    self._schedule_stamp_poll(reset=True)

            self._qr_session = botmod.WebQRLoginSession(on_update=_on_update, on_complete=_on_done)
        return self._qr_session

    def get_qr_login_state(self):
        if self._qr_session is None:
            return {"status": "idle", "message": "", "image_uri": "", "updated_at": 0, "uid": "", "nickname": ""}
        return self._qr_session.get_state()

    def refresh_qr_login(self):
        if self.running:
            return {"ok": False, "message": "挂机运行中，请先停止再登录"}
        sess = self._ensure_qr_session()
        if sess.is_active():
            sess.refresh()
            return {"ok": True, "mode": "qr", "message": "正在刷新二维码…"}
        self.logging_in = True
        ok = sess.start(timeout=180)
        if not ok:
            self.logging_in = False
            st = sess.get_state()
            return {"ok": False, "mode": "qr", "message": st.get("message") or "启动扫码登录失败"}
        return {"ok": True, "mode": "qr", "message": "正在重新生成二维码…"}

    def cancel_qr_login(self):
        if self._qr_session is not None:
            self._qr_session.cancel()
        self.logging_in = False
        return {"ok": True}

    def trigger_login(self):
        if self.running:
            return {"ok": False, "message": "挂机运行中，请先停止再登录"}
        if self.web_mode:
            sess = self._ensure_qr_session()
            if sess.is_active():
                return {"ok": True, "mode": "qr", "message": "扫码登录会话进行中", "state": sess.get_state()}
            self.logging_in = True
            self._log("[系统] 正在启动网页扫码登录…", "sys")
            ok = sess.start(timeout=180)
            if not ok:
                self.logging_in = False
                st = sess.get_state()
                return {"ok": False, "mode": "qr", "message": st.get("message") or "启动扫码登录失败"}
            return {"ok": True, "mode": "qr", "message": "正在生成登录二维码…"}
        if self.logging_in:
            return {"ok": False, "message": "登录窗口已打开，请在浏览器中完成登录后关闭窗口"}
        self.logging_in = True
        self._log("[系统] 正在打开登录窗口…", "sys")

        def _worker():
            try:
                botmod.open_login()
                ok = botmod.has_login()
                self._append_log_local(
                    "[系统] 登录成功" if ok else "[系统] 登录流程结束（未检测到登录态）",
                    "win" if ok else "warn",
                    summary=True,
                    debug=False,
                )
                self._append_log_local(
                    "[系统] 登录流程结束（%s）" % ("已登录" if ok else "未检测到登录态"),
                    "win" if ok else "warn",
                    summary=False,
                    debug=True,
                )
                acc = self.get_account_dict()
                cnt, warn = self.get_stamp_info()
                self._emit_ui({
                    "account": acc,
                    "stats": {"stats": botmod.get_current_account_stats(), "stamp_count": cnt, "stamp_warn": warn},
                })
                if ok:
                    self.refresh_stamp_balance_async(allow_browser_fallback=True, manual=False, quiet=True)
                    self._schedule_stamp_poll(reset=True)
            except Exception as e:
                self._log("[登录失败] %s" % e, "err")
            finally:
                self.logging_in = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "message": "已打开登录窗口，请扫码完成后关闭浏览器"}

    def logout(self):
        if self.running:
            return {"ok": False, "message": "请先停止当前挂机后再退出登录。"}
        try:
            st = botmod.get_current_account_stats()
            uid = str(st.get("uid") or "").strip()
            if uid and uid != "default":
                botmod.save_douyu_cookie(uid, "")
            botmod.set_current_account("default", "")
        except Exception:
            pass
        botmod.clear_profile_cookie_files(botmod.PROFILE)
        self._stamp_warn_active = False
        self._reset_schedule_lock()
        return {
            "ok": True,
            "account": self.get_account_dict(),
            "stats": botmod.get_current_account_stats(),
        }

    def _check_auto_sign(self, now=None):
        """独立于挂机锁与定时挂机开关的自动签到调度（复用 douyu_sign 共享状态机）。"""
        if not botmod.get_saved_sign_enabled():
            return
        cur = now or datetime.datetime.now()
        mono = time.monotonic()
        if now is None and (mono - getattr(self, "_sign_last_check_ts", 0.0)) < 30.0:
            return
        self._sign_last_check_ts = mono

        if getattr(self, "_signing", False) or self.logging_in or not botmod.has_login():
            return
        st = botmod.get_current_account_stats() or {}
        uid = str(st.get("uid") or "").strip()
        if not uid or uid == "default":
            return

        import douyu_sign
        today_key = cur.strftime("%Y-%m-%d")
        opts = botmod.get_saved_sign_opts()
        mode, log_msg = douyu_sign.decide_auto_sign_action(
            uid, cur, self._sign_sched_state,
            sign_enabled=True,
            has_login=True,
            sign_last_date=botmod.get_saved_sign_last_date(uid),
            watchpoints_enabled=bool(opts.get("watchpoints")),
            watchpoints_last_date=botmod.get_saved_watchpoints_last_date(uid),
            mono_now=mono,
        )
        if log_msg:
            self._log(f"[每日签到] {log_msg}", "dim")
        if mode:
            self.run_daily_sign_async(auto=True, mode=mode, now=cur)

    def run_daily_sign_async(self, opts=None, allow_follow=None, auto=False, mode="full", now=None):
        if getattr(self, "_signing", False):
            return {"ok": False, "message": "签到正在进行中，请稍候"}
        if not botmod.has_login():
            if not auto:
                self._log("[每日签到] 未检测到斗鱼登录态，请先登录", "warn")
            return {"ok": False, "message": "未检测到斗鱼登录态，请先登录"}
        self._signing = True
        cur_now = now or datetime.datetime.now()
        today_key = cur_now.strftime("%Y-%m-%d")

        def _worker():
            import douyu_sign
            tag = "晚间观播积分补领" if mode == "watchpoints_late" else "每日签到"
            try:
                st = botmod.get_current_account_stats() or {}
                uid = str(st.get("uid") or "").strip()
                if uid == "default":
                    uid = ""
                ck = botmod.get_saved_douyu_cookie(uid or None)
                raw_rid = botmod.get_saved_rid()
                rid = int(raw_rid) if (raw_rid and raw_rid.isdigit() and int(raw_rid) > 0) else botmod.DEFAULT_RID
                saved_opts = botmod.get_saved_sign_opts()
                eff_opts = (
                    {k: True for k in ("watchpoints", "leveltask") if saved_opts.get(k)} or {"watchpoints": True}
                    if mode == "watchpoints_late"
                    else (opts if isinstance(opts, dict) else saved_opts)
                )
                eff_follow = botmod.get_saved_sign_star_allow_follow() if allow_follow is None else bool(allow_follow)
                pending = botmod.get_saved_star_follow_pending(uid)
                self._log(f"[{tag}] 开始执行{('（静默，不推送）' if mode == 'watchpoints_late' else '')}…", "sys")
                res = douyu_sign.run_daily_sign(
                    ck,
                    opts=eff_opts,
                    rid=rid,
                    allow_follow=eff_follow,
                    pending_rids=pending,
                    save_pending_fn=(lambda lst: botmod.save_star_follow_pending(uid, lst)) if uid else None,
                    log_fn=lambda msg, kind="info": self._log(msg, kind),
                )
                _, retry_msg = douyu_sign.record_auto_sign_outcome(
                    uid, today_key, cur_now.hour, mode, res, self._sign_sched_state,
                    auto=auto,
                    save_summary_fn=botmod.save_sign_last_summary,
                    save_sign_date_fn=botmod.save_sign_last_date,
                    save_watchpoints_date_fn=botmod.save_watchpoints_last_date,
                )
                if retry_msg:
                    self._log(f"[{tag}] {retry_msg}", "warn")
                self._log(f"[{tag}] {res.get('message')}", "win" if res.get("ok") else "warn")
                if mode != "watchpoints_late":
                    self._emit_ui({
                        "toast": res.get("message") or "签到完成",
                        "sign_done": True,
                        "sign_state": self.get_sign_state(),
                    })
                else:
                    self._emit_ui({"sign_state": self.get_sign_state()})
            except Exception as e:
                douyu_sign.record_auto_sign_outcome(
                    "", today_key, cur_now.hour, mode, None, self._sign_sched_state, auto=auto,
                )
                self._log(f"[{tag}] 执行异常：{e}", "warn")
                if mode != "watchpoints_late":
                    self._emit_ui({"toast": f"签到异常：{e}", "sign_done": True})
            finally:
                self._signing = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "async": True}

    def get_sign_state(self):
        st = botmod.get_current_account_stats() or {}
        uid = str(st.get("uid") or "").strip()
        if uid == "default":
            uid = ""
        last_dt = botmod.get_saved_sign_last_date(uid) if uid else ""
        return {
            "signed_today": bool(last_dt and last_dt == botmod._today_str()),
            "last_date": last_dt,
            "pending_unfollow": len(botmod.get_saved_star_follow_pending(uid)) if uid else 0,
            "signing": bool(getattr(self, "_signing", False)),
        }

    def get_qmx_state(self):
        import qmx_redbag
        st = botmod.get_current_account_stats() or {}
        uid = str(st.get("uid") or "").strip()
        if uid == "default":
            uid = ""
        raw = botmod.get_saved_qmx_state(uid) if uid else {}
        norm = qmx_redbag.normalize_state(raw)
        opts = botmod.get_saved_qmx_opts()
        return {
            "ok": int(norm.get("ok") or 0),
            "max_success": int(opts.get("max_success") or qmx_redbag.DEFAULT_MAX_SUCCESS),
            "coins": int(norm.get("coins") or 0),
            "sticks": int(norm.get("sticks") or 0),
            "switches": int(norm.get("switches") or 0),
            "max_switches": int(opts.get("max_switches") or qmx_redbag.DEFAULT_MAX_SWITCHES),
            "running": bool(getattr(self, "_qmx_running", False)),
            "limit_hit": bool(norm.get("limit_hit")),
        }

    def _check_auto_qmx(self, now=None):
        """每小时第 05 分（与定时值守对齐）巡检触发星荐红包；本轮因无活跃房提前结束时 5 分钟后自动重试。"""
        if not botmod.get_saved_qmx_enabled():
            self._qmx_retry_at_mono = 0.0
            return
        cur = now or datetime.datetime.now()
        mono = time.monotonic()
        retry_at = float(getattr(self, "_qmx_retry_at_mono", 0.0) or 0.0)
        is_retry_due = bool(retry_at > 0.0 and mono >= retry_at)
        slot = (cur.strftime("%Y-%m-%d"), cur.hour)
        is_hourly_due = bool(cur.minute == 5 and slot != getattr(self, "_last_qmx_slot", None))
        if not is_retry_due and not is_hourly_due:
            return
        if is_hourly_due:
            self._last_qmx_slot = slot
        self._qmx_retry_at_mono = 0.0
        with self._start_lock:
            if self.running or self.logging_in or getattr(self, "_qmx_running", False) or getattr(self, "_active_task", ""):
                return
            if not botmod.CHROME or not botmod.has_login():
                return
            st = botmod.get_current_account_stats() or {}
            uid = str(st.get("uid") or "").strip()
            if not uid or uid == "default":
                return
            ck = botmod.get_saved_douyu_cookie(uid)
            if not ck or "acf_uid=" not in ck:
                return
            import qmx_redbag as _qmx_mod
            _opts0 = botmod.get_saved_qmx_opts()
            _st0 = _qmx_mod.normalize_state(botmod.get_saved_qmx_state(uid))
            _max_ok0 = int(_opts0.get("max_success") or _qmx_mod.DEFAULT_MAX_SUCCESS)
            _max_sw0 = int(_opts0.get("max_switches") or _qmx_mod.DEFAULT_MAX_SWITCHES)
            if _st0.get("limit_hit") or int(_st0.get("ok") or 0) >= _max_ok0 or int(_st0.get("switches") or 0) >= _max_sw0:
                return
            self._qmx_running = True
            self._active_task = "qmx"
            self._qmx_stop_event.clear()
            self._sync_task_status("running", "全明星推荐运行中", active_task="qmx")

        def _worker():
            import qmx_redbag
            opts = botmod.get_saved_qmx_opts()
            try:
                raw_rid = botmod.get_saved_rid()
                resolved_rid, _err = botmod.resolve_room_id(raw_rid) if raw_rid else (str(botmod.DEFAULT_RID), None)
                rid = int(resolved_rid) if (resolved_rid and str(resolved_rid).isdigit() and int(resolved_rid) > 0) else botmod.DEFAULT_RID
                res = qmx_redbag.run_qmx_session(
                    ck,
                    state=botmod.get_saved_qmx_state(uid),
                    save_state_fn=lambda s: (botmod.save_qmx_state(uid, s), self._emit_ui({"qmx_state": self.get_qmx_state()})),
                    opts=opts,
                    anchor_rid=rid,
                    stop_event=self._qmx_stop_event,
                    log_fn=lambda msg, kind="info": self._log(msg, kind),
                    on_hud_fn=lambda h: (setattr(self, "_qmx_hud", dict(h)), self._emit_ui({"qmx_hud": dict(h)})),
                )
                self._emit_ui({"qmx_state": self.get_qmx_state()})
                if not self._qmx_stop_event.is_set() and not self._stop_event.is_set():
                    q_st = (res or {}).get("state") or self.get_qmx_state()
                    max_ok = int(opts.get("max_success") or 20)
                    max_sw = int(opts.get("max_switches") or 15)
                    ok_n = int(q_st.get("ok") or 0)
                    sw_n = int(q_st.get("switches") or 0)
                    qmx_done = bool(q_st.get("limit_hit") or ok_n >= max_ok or sw_n >= max_sw)
                    if qmx_done:
                        self._qmx_retry_at_mono = 0.0
                        today_k = botmod._today_str()
                        if not (res or {}).get("skipped") and self._qmx_pushed_date.get(uid) != today_k:
                            self._send_merged_or_qmx_push(res)
                            self._qmx_pushed_date[uid] = today_k
                    else:
                        in_quiet = bool(opts.get("quiet_enabled", True)) and qmx_redbag.in_quiet_hours()
                        in_cd = float(q_st.get("cooldown_until") or 0.0) > time.time()
                        if not in_quiet and not in_cd:
                            self._qmx_retry_at_mono = time.monotonic() + 300.0
                            retry_dt = datetime.datetime.now() + datetime.timedelta(seconds=300)
                            self._log(
                                f"[星荐红包] 本轮未达今日上限（已领 {ok_n}/{max_ok}，切房 {sw_n}/{max_sw}），暂不发送完成推送；5 分钟后（{retry_dt.strftime('%H:%M')}）自动重新筛选",
                                "dim",
                            )
                return res
            except Exception as e:
                self._log(f"[星荐红包] 执行异常：{e}", "warn")
            finally:
                with self._start_lock:
                    self._qmx_running = False
                    if self._active_task == "qmx" and not self.running:
                        self._active_task = ""
                        self._sync_task_status("idle", "未运行", active_task="")
                    self._qmx_hud = {"active": False, "rid": "", "wait_sec": 0, "ok": 0, "max_success": int(opts.get("max_success") or 20), "phase": "idle"}
                    self._emit_ui({"qmx_hud": dict(self._qmx_hud)})

        threading.Thread(target=_worker, daemon=True).start()

    def shutdown(self):
        self._stop_event.set()
        if self._stamp_timer is not None:
            try:
                self._stamp_timer.cancel()
            except Exception:
                pass
        if self._update_timer is not None:
            try:
                self._update_timer.cancel()
            except Exception:
                pass
        if self._qr_session is not None:
            try:
                self._qr_session.cancel()
            except Exception:
                pass
        if self.bot:
            try:
                self.bot.request_stop()
            except Exception:
                pass


class BridgeAPI:
    def __init__(self, ctrl: AppController):
        self._ctrl = ctrl

    def get_init_state(self):
        cnt, warn = self._ctrl.get_stamp_info()
        return {
            "version": botmod.APP_VERSION,
            "config": self._ctrl.get_config_dict(),
            "account": self._ctrl.get_account_dict(),
            "stamp_count": cnt,
            "stamp_warn": warn,
            "stats": botmod.get_current_account_stats(),
            "icons": self._ctrl._icons_cache,
            "data_dir": botmod.DATA_DIR,
            "schedule_done_today": bool(getattr(self._ctrl, "_schedule_done_date", None) == botmod._today_str()),
            "sign_state": self._ctrl.get_sign_state(),
            "qmx_state": self._ctrl.get_qmx_state(),
            "qmx_hud": dict(self._ctrl._qmx_hud),
            "mk_exhausted_today": self._ctrl._mk_exhausted_today(),
            "show_welcome": should_show_welcome(
                bool(getattr(sys, "frozen", False)),
                botmod.get_saved_last_seen_version(),
                botmod.APP_VERSION,
                force_env=(os.environ.get("MKB_FORCE_WELCOME") == "1"),
                web_mode=bool(getattr(self._ctrl, "web_mode", False)),
            ),
            "update_info": dict(self._ctrl._update_info),
            "summary_logs": list(self._ctrl.summary_logs),
            "debug_logs": list(self._ctrl.debug_logs),
        }

    def start_bot(self, match_mode, custom_count): return self._ctrl.start_bot(match_mode, custom_count)
    def stop_after_match(self): return self._ctrl.stop_after_match()
    def force_stop(self): return self._ctrl.force_stop()
    def stop_qmx(self): return self._ctrl.stop_qmx()
    def save_run_selection(self, run_mk, run_qmx):
        botmod.save_run_magic_knight(bool(run_mk))
        botmod.save_run_qmx(bool(run_qmx))
        return {"ok": True, "run_magic_knight": bool(run_mk), "run_qmx": bool(run_qmx)}
    def skip_rest(self): return self._ctrl.skip_rest()
    def preview_claimable_rewards(self, kind): return self._ctrl.preview_claimable_rewards(kind)
    def claim_daily_tasks(self): return self._ctrl.claim_daily_tasks()
    def claim_achievements(self): return self._ctrl.claim_achievements()
    def run_daily_sign(self, opts=None, allow_follow=None): return self._ctrl.run_daily_sign_async(opts=opts, allow_follow=allow_follow, auto=False)
    def get_sign_state(self): return self._ctrl.get_sign_state()
    def get_qmx_state(self): return self._ctrl.get_qmx_state()
    def check_for_update(self): return self._ctrl.check_update_async(manual=True)
    def ack_welcome(self):
        botmod.save_last_seen_version(botmod.APP_VERSION)
        return {"ok": True, "version": botmod.APP_VERSION}
    def open_github_repo(self):
        import webbrowser
        try:
            webbrowser.open(GITHUB_REPO_URL)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "message": str(e)}
    def trigger_douyu_login(self): return self._ctrl.trigger_login()
    def get_qr_login_state(self): return self._ctrl.get_qr_login_state()
    def refresh_qr_login(self): return self._ctrl.refresh_qr_login()
    def cancel_qr_login(self): return self._ctrl.cancel_qr_login()
    def logout_account(self): return self._ctrl.logout()
    def clear_summary_logs(self): self._ctrl.summary_logs.clear(); return {"ok": True}
    def clear_debug_logs(self): self._ctrl.debug_logs.clear(); return {"ok": True}

    def refresh_stamp_balance(self):
        now = time.time()
        if now - self._ctrl._stamp_last_click_ts < 3.0:
            return {"ok": False}
        self._ctrl._stamp_last_click_ts = now
        self._ctrl.refresh_stamp_balance_async(allow_browser_fallback=(not self._ctrl.running), manual=True, quiet=False)
        return {"ok": True}

    def save_round_config(self, round_mode, custom_rounds):
        botmod.save_round_mode(round_mode)
        botmod.save_custom_rounds(max(1, int(custom_rounds or 1)))
        return {"ok": True}

    def save_config(self, cfg):
        if not isinstance(cfg, dict):
            return {"ok": False}
        import math

        def _norm_pair(lo, hi, d_lo, d_hi):
            try:
                lo_f, hi_f = float(lo), float(hi)
                if not (math.isfinite(lo_f) and math.isfinite(hi_f)):
                    return d_lo, d_hi
                lo_f, hi_f = max(0.0, lo_f), max(0.0, hi_f)
            except Exception:
                return d_lo, d_hi
            if hi_f <= 0 and lo_f > 0:
                hi_f = lo_f
            if lo_f > hi_f:
                lo_f, hi_f = hi_f, lo_f
            return lo_f, hi_f

        rid_raw = str(cfg.get("rid") or "").strip()
        rid_resolved_note = ""
        if rid_raw:
            rid_s, rid_err = botmod.resolve_room_id(rid_raw)
            if rid_err or not rid_s:
                return {"ok": False, "title": "房间号无效", "message": rid_err or "无法识别该直播间号"}
            if not rid_raw.isdigit():
                tok, _ = botmod.extract_room_token(rid_raw)
                rid_resolved_note = f"已解析靓号 {tok} → {rid_s}"
        else:
            rid_s = ""
        g_lo, g_hi = _norm_pair(cfg.get("gap_min"), cfg.get("gap_max"), botmod.DEFAULT_GAP_MIN, botmod.DEFAULT_GAP_MAX)
        p_lo, p_hi = _norm_pair(cfg.get("play_min"), cfg.get("play_max"), botmod.DEFAULT_PLAY_MIN, botmod.DEFAULT_PLAY_MAX)
        r_lo, r_hi = _norm_pair(cfg.get("rest_min"), cfg.get("rest_max"), botmod.DEFAULT_REST_MIN, botmod.DEFAULT_REST_MAX)
        try:
            th_f = float(cfg.get("stamp_limit_threshold", botmod.DEFAULT_STAMP_LIMIT_THRESHOLD))
            th_val = max(0, int(th_f)) if math.isfinite(th_f) else botmod.DEFAULT_STAMP_LIMIT_THRESHOLD
        except Exception:
            th_val = botmod.DEFAULT_STAMP_LIMIT_THRESHOLD

        raw_qmx_opts = cfg.get("qmx_opts") if isinstance(cfg.get("qmx_opts"), dict) else {}
        def _clamp_int(val, lo, hi, default):
            try:
                v = float(val)
                return max(lo, min(hi, int(v))) if math.isfinite(v) else default
            except Exception:
                return default
        norm_qmx_opts = {
            "max_wait_sec": _clamp_int(raw_qmx_opts.get("max_wait_sec", botmod.DEFAULT_QMX_OPTS["max_wait_sec"]), 30, 600, botmod.DEFAULT_QMX_OPTS["max_wait_sec"]),
            "max_success": _clamp_int(raw_qmx_opts.get("max_success", botmod.DEFAULT_QMX_OPTS["max_success"]), 1, 100, botmod.DEFAULT_QMX_OPTS["max_success"]),
            "max_switches": _clamp_int(raw_qmx_opts.get("max_switches", botmod.DEFAULT_QMX_OPTS["max_switches"]), 1, 100, botmod.DEFAULT_QMX_OPTS["max_switches"]),
            "prefer_big_reward": bool(raw_qmx_opts.get("prefer_big_reward", botmod.DEFAULT_QMX_OPTS["prefer_big_reward"])),
            "quiet_enabled": bool(raw_qmx_opts.get("quiet_enabled", botmod.DEFAULT_QMX_OPTS["quiet_enabled"])),
        }

        cm = cfg.get("combat_mode", botmod.DEFAULT_COMBAT_MODE)
        gs = cfg.get("global_strategy", botmod.DEFAULT_GLOBAL_STRATEGY)
        ss = cfg.get("skill_strategy", botmod.DEFAULT_SKILL_STRATEGY)
        hs = cfg.get("hero_strategy", botmod.DEFAULT_HERO_STRATEGY)
        botmod.update_config({
            "rid": rid_s if (rid_s.isdigit() and int(rid_s) > 0) else None,
            "combat_mode": cm if cm in ("limit_dmg", "god") else botmod.DEFAULT_COMBAT_MODE,
            "global_strategy": gs if gs in ("default", "weekly_perm_optimal", "custom") else botmod.DEFAULT_GLOBAL_STRATEGY,
            "skill_strategy": ss if ss in ("default", "weekly_achievement", "weekly_perm_optimal") else botmod.DEFAULT_SKILL_STRATEGY,
            "hero_strategy": hs if hs in ("default", "achievement_priority") else botmod.DEFAULT_HERO_STRATEGY,
            "gap_min_val": str(g_lo), "gap_max_val": str(g_hi),
            "gap_sec_min": None, "gap_sec_max": None, "gap_min": None, "gap_max": None,
            "play_min": str(p_lo), "play_max": str(p_hi),
            "rest_min": str(r_lo), "rest_max": str(r_hi),
            "auto_claim_daily": bool(cfg.get("auto_claim_daily", True)),
            "auto_claim_week_ach": bool(cfg.get("auto_claim_week_ach", True)),
            "auto_claim_perm_ach": bool(cfg.get("auto_claim_perm_ach", False)),
            "stamp_limit_enabled": bool(cfg.get("stamp_limit_enabled", False)),
            "stamp_limit_threshold": th_val,
            "headless_mode": bool(cfg.get("headless_mode", False)),
            "show_header_stamp": bool(cfg.get("show_header_stamp", True)),
            "minimize_to_tray": bool(cfg.get("minimize_to_tray", False)),
            "notify_on_stop": bool(cfg.get("notify_on_stop", False)),
            "notify_enabled": bool(cfg.get("notify_enabled", botmod.DEFAULT_NOTIFY_ENABLED)),
            "notify_provider": cfg.get("notify_provider") if cfg.get("notify_provider") in ("serverchan", "qmsg", "pushplus") else botmod.DEFAULT_NOTIFY_PROVIDER,
            "notify_sendkey": str(cfg.get("notify_sendkey") or "").strip() or None,
            "notify_qmsg_key": str(cfg.get("notify_qmsg_key") or "").strip() or None,
            "notify_qmsg_group": str(cfg.get("notify_qmsg_group") or "").strip() or None,
            "notify_pushplus_token": str(cfg.get("notify_pushplus_token") or "").strip() or None,
            "notify_pushplus_channel": str(cfg.get("notify_pushplus_channel") or botmod.DEFAULT_NOTIFY_PUSHPLUS_CHANNEL).strip(),
            "notify_detail_mode": cfg.get("notify_detail_mode") if cfg.get("notify_detail_mode") in ("brief", "detail") else botmod.DEFAULT_NOTIFY_DETAIL_MODE,
            "notify_on_complete": bool(cfg.get("notify_on_complete", botmod.DEFAULT_NOTIFY_ON_COMPLETE)),
            "notify_on_error": bool(cfg.get("notify_on_error", botmod.DEFAULT_NOTIFY_ON_ERROR)),
            "auto_schedule_enabled": bool(cfg.get("auto_schedule_enabled", False)),
            "sign_enabled": bool(cfg.get("sign_enabled", botmod.DEFAULT_SIGN_ENABLED)),
            "sign_opts": cfg.get("sign_opts") if isinstance(cfg.get("sign_opts"), dict) else dict(botmod.DEFAULT_SIGN_OPTS),
            "sign_star_allow_follow": bool(cfg.get("sign_star_allow_follow", botmod.DEFAULT_SIGN_STAR_ALLOW_FOLLOW)),
            "qmx_enabled": bool(cfg.get("qmx_enabled", botmod.DEFAULT_QMX_ENABLED)),
            "qmx_opts": norm_qmx_opts,
            "run_magic_knight": bool(cfg.get("run_magic_knight", botmod.DEFAULT_RUN_MAGIC_KNIGHT)),
            "run_qmx": bool(cfg.get("run_qmx", botmod.DEFAULT_RUN_QMX)),
            "run_priority": cfg.get("run_priority") if cfg.get("run_priority") in ("magic_knight", "qmx") else botmod.DEFAULT_RUN_PRIORITY,
        })

        _, warn = self._ctrl.get_stamp_info()
        self._ctrl._log("[系统] 设置已保存" + (f"（{rid_resolved_note}）" if rid_resolved_note else ""), "sys")
        return {"ok": True, "config": self._ctrl.get_config_dict(), "stamp_warn": warn, "toast": rid_resolved_note or ""}

    def reset_default_config(self):
        return self.save_config({
            "rid": "", "combat_mode": botmod.DEFAULT_COMBAT_MODE,
            "global_strategy": botmod.DEFAULT_GLOBAL_STRATEGY, "skill_strategy": botmod.DEFAULT_SKILL_STRATEGY,
            "hero_strategy": botmod.DEFAULT_HERO_STRATEGY, "gap_min": botmod.DEFAULT_GAP_MIN, "gap_max": botmod.DEFAULT_GAP_MAX,
            "play_min": botmod.DEFAULT_PLAY_MIN, "play_max": botmod.DEFAULT_PLAY_MAX,
            "rest_min": botmod.DEFAULT_REST_MIN, "rest_max": botmod.DEFAULT_REST_MAX,
            "auto_claim_daily": botmod.DEFAULT_AUTO_CLAIM_DAILY, "auto_claim_week_ach": botmod.DEFAULT_AUTO_CLAIM_WEEK_ACH,
            "auto_claim_perm_ach": botmod.DEFAULT_AUTO_CLAIM_PERM_ACH, "stamp_limit_enabled": botmod.DEFAULT_STAMP_LIMIT_ENABLED,
            "stamp_limit_threshold": botmod.DEFAULT_STAMP_LIMIT_THRESHOLD, "headless_mode": botmod.DEFAULT_HEADLESS_MODE,
            "show_header_stamp": botmod.DEFAULT_SHOW_HEADER_STAMP, "minimize_to_tray": botmod.DEFAULT_MINIMIZE_TO_TRAY,
            "notify_on_stop": botmod.DEFAULT_NOTIFY_ON_STOP, "notify_enabled": botmod.DEFAULT_NOTIFY_ENABLED,
            "notify_provider": botmod.DEFAULT_NOTIFY_PROVIDER,
            "notify_sendkey": "", "notify_qmsg_key": "", "notify_qmsg_group": "",
            "notify_pushplus_token": "", "notify_pushplus_channel": botmod.DEFAULT_NOTIFY_PUSHPLUS_CHANNEL,
            "notify_detail_mode": botmod.DEFAULT_NOTIFY_DETAIL_MODE,
            "notify_on_complete": botmod.DEFAULT_NOTIFY_ON_COMPLETE,
            "notify_on_error": botmod.DEFAULT_NOTIFY_ON_ERROR, "auto_schedule_enabled": botmod.DEFAULT_AUTO_SCHEDULE_ENABLED,
            "sign_enabled": botmod.DEFAULT_SIGN_ENABLED, "sign_opts": dict(botmod.DEFAULT_SIGN_OPTS),
            "sign_star_allow_follow": botmod.DEFAULT_SIGN_STAR_ALLOW_FOLLOW,
            "qmx_enabled": botmod.DEFAULT_QMX_ENABLED,
            "qmx_opts": dict(botmod.DEFAULT_QMX_OPTS),
            "run_magic_knight": botmod.DEFAULT_RUN_MAGIC_KNIGHT,
            "run_qmx": botmod.DEFAULT_RUN_QMX,
            "run_priority": botmod.DEFAULT_RUN_PRIORITY,
        })

    def test_push_notification(self, sendkey="", provider=None, qmsg_key="", qmsg_group="",
                               pushplus_token="", pushplus_channel="cmcc"):
        import notifier
        prov = str(provider or notifier.get_provider()).strip().lower()
        if prov not in ("serverchan", "qmsg", "pushplus"):
            prov = "serverchan"
        is_qmsg = prov == "qmsg"
        is_pp = prov == "pushplus"
        label = "PushPlus" if is_pp else ("Qmsg酱" if is_qmsg else "Server酱")
        ch_desc = "PushPlus（新消息 ClawBot / 微信）" if is_pp else ("Qmsg酱（QQ）" if is_qmsg else "Server酱（微信）")
        sk_arg = str(sendkey or "").strip() or None
        qk_arg = str(qmsg_key or "").strip() or None
        qg_arg = str(qmsg_group or "").strip() or None
        pt_arg = str(pushplus_token or "").strip() or None
        pc_arg = str(pushplus_channel or "cmcc").strip() or "cmcc"

        def _worker():
            try:
                desp = notifier.format_markdown_report(
                    heading="✅ MagicKnightBot · 推送测试",
                    summary=f"如果你收到这条消息，说明 **{label} 推送** 配置正确！",
                    fields=[
                        ("渠道", ch_desc),
                        ("状态", "正常连接"),
                        ("时间", f"`{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`"),
                    ],
                )
                res = notifier.send_wechat(
                    "MagicKnightBot · 推送测试",
                    desp,
                    options={"short": "推送配置测试成功"},
                    sendkey=sk_arg,
                    provider=prov,
                    qmsg_key=qk_arg,
                    qmsg_group=qg_arg,
                    pushplus_token=pt_arg,
                    pushplus_channel=pc_arg,
                    force=True,
                )
                if res.get("ok"):
                    self._ctrl._log(f"[系统] {label}测试推送已发送", "win")
                    if is_pp:
                        toast = "测试通知已发送，请查收 5G 消息" if pc_arg.lower() == "cmcc" else "测试通知已发送，请查收微信"
                    else:
                        toast = "测试通知已发送，请查收 QQ" if is_qmsg else "测试通知已发送，请查收微信"
                else:
                    reason = res.get("message") or str(res.get("response") or "请检查密钥配置")
                    self._ctrl._log(f"[系统] {label}测试推送未发送：{reason}", "warn")
                    toast = f"推送失败：{reason}"
            except Exception as e:
                self._ctrl._log(f"[系统] {label}测试推送异常：{e}", "warn")
                toast = f"推送异常：{e}"
            self._ctrl._emit_ui({"toast": toast, "push_test_done": True})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "async": True}

    def get_battle_history(self, date_str=""):
        dates = botmod.get_available_stats_dates() or [botmod._today_str()]
        target = date_str if (date_str and date_str in dates) else dates[0]
        return {"dates": dates, "date": target, "stats": botmod.get_account_stats_by_date(target)}

    def get_timeout_screenshot(self):
        fp = os.path.join(botmod.LOGDIR, "open_panel_timeout.png")
        if not os.path.isfile(fp):
            return {"ok": True, "exists": False, "image_uri": "", "updated_at": "", "size_bytes": 0}
        try:
            st = os.stat(fp)
            ts_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            return {
                "ok": True,
                "exists": True,
                "image_uri": _file_to_data_uri(fp),
                "updated_at": ts_str,
                "size_bytes": int(st.st_size),
            }
        except Exception as e:
            return {"ok": False, "exists": False, "message": str(e)}

    def open_data_dir(self):
        try:
            os.makedirs(botmod.LOGDIR, exist_ok=True)
            os.startfile(botmod.DATA_DIR)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def export_debug_logs(self, text=""):
        if not self._ctrl.window:
            return {"ok": False}
        default_name = "magic_knight_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dlg_type = getattr(getattr(webview, "FileDialog", None), "SAVE", getattr(webview, "SAVE_DIALOG", 30))
        res = self._ctrl.window.create_file_dialog(
            dlg_type,
            directory=botmod.DATA_DIR,
            save_filename=default_name,
            file_types=("Log Files (*.log;*.txt)", "All files (*.*)"),
        )
        if not res:
            return {"ok": False}
        path = res[0] if isinstance(res, (list, tuple)) else str(res)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text or "")
            return {"ok": True, "path": path}
        except Exception as e:
            return {"ok": False, "message": str(e)}

    def copy_to_clipboard(self, text):
        try:
            subprocess.run(
                ["clip.exe"],
                input=(text or "").encode("utf-16le"),
                check=True,
                creationflags=0x08000000,
            )
            return {"ok": True}
        except Exception:
            return {"ok": False}


def _get_saved_valid_window_pos(win_w=960, win_h=690):
    pos = botmod.get_saved_window_pos()
    if not pos:
        return None, None
    x, y = pos
    if sys.platform == "win32":
        try:
            vx = ctypes.windll.user32.GetSystemMetrics(76)
            vy = ctypes.windll.user32.GetSystemMetrics(77)
            vw = ctypes.windll.user32.GetSystemMetrics(78)
            vh = ctypes.windll.user32.GetSystemMetrics(79)
            if vw > 0 and vh > 0:
                if x < vx - 100 or y < vy - 40 or x > vx + vw - 120 or y > vy + vh - 80:
                    return None, None
        except Exception:
            pass
    return x, y


def main():
    global webview
    if webview is None:
        raise RuntimeError("桌面 GUI 需要安装 pywebview（无头/端口访问请使用 python3 server_cli.py --web）")
    _enable_dpi_awareness()
    ctrl = AppController()
    api = BridgeAPI(ctrl)

    html_path = _resource_path("web", "index.html")
    icon_path = _resource_path("game_data", "icon.ico")
    x, y = _get_saved_valid_window_pos(960, 690)

    win = webview.create_window(
        "MagicKnightBot",
        url=html_path,
        js_api=api,
        width=960,
        height=690,
        min_size=(900, 620),
        x=x,
        y=y,
        frameless=False,
        background_color="#F3F5F8",
        text_select=True,
    )
    ctrl.window = win

    def on_closing():
        if ctrl.running:
            if botmod.get_saved_minimize_to_tray():
                try:
                    win.minimize()
                except Exception:
                    pass
                return False
            if sys.platform == "win32":
                # MB_YESNO (0x04) | MB_ICONQUESTION (0x20) | MB_DEFBUTTON2 (0x100)
                ans = ctypes.windll.user32.MessageBoxW(
                    0,
                    "当前正在挂机中，确定要停止任务并退出吗？",
                    "退出确认",
                    0x04 | 0x20 | 0x100,
                )
                if ans != 6:  # IDYES = 6
                    return False
        try:
            botmod.save_window_pos(win.x, win.y)
        except Exception:
            pass
        ctrl.shutdown()
        return True

    win.events.closing += on_closing
    win.events.loaded += lambda: ctrl.start_background_tasks()

    start_kw = {"gui": "edgechromium", "debug": False}
    if os.path.isfile(icon_path):
        start_kw["icon"] = icon_path
    webview.start(**start_kw)


def selftest():
    out = [f"frozen={getattr(sys, 'frozen', False)}", f"MEIPASS={getattr(sys, '_MEIPASS', None)}",
           f"APP_DIR={botmod.APP_DIR}", f"DATA_DIR={botmod.DATA_DIR}", f"CHROME={botmod.CHROME}"]
    ok = True
    try:
        pw = botmod.sync_playwright().start()
        ctx, exe = botmod.launch_persistent(pw, botmod.PROFILE + "_selftest", headless=False)
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        pg.goto("about:blank", timeout=30000)
        ctx.close(); pw.stop()
        out.extend([f"launched_with={exe}", "page=ok", "driver=stopped"])
    except Exception as e:
        ok = False; out.append(f"FAIL: {e!r}")
    out.append("SELFTEST " + ("OK" if ok else "FAIL"))
    try:
        with open(os.path.join(botmod.APP_DIR, "selftest.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    except Exception:
        pass
    return ok


def _add_file_log_sink():
    os.makedirs(botmod.DATA_DIR, exist_ok=True)
    logf = os.path.join(botmod.DATA_DIR, "run.log")
    def sink(s):
        try:
            with open(logf, "a", encoding="utf-8") as f:
                f.write(s + "\n")
        except Exception:
            pass
    botmod.add_log_sink(sink)


def cli_run(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true"); ap.add_argument("--god", action="store_true")
    ap.add_argument("--limit-dmg", action="store_true"); ap.add_argument("--headless", action="store_true")
    ap.add_argument("--auto-claim-daily", action="store_true")
    ap.add_argument("--strategy", choices=["default", "weekly_achievement"], default="default")
    ap.add_argument("--rid", type=int, default=84452); ap.add_argument("--rounds", type=int, default=0)
    for nm, dv in (("gap-min", botmod.DEFAULT_GAP_MIN), ("gap-max", botmod.DEFAULT_GAP_MAX),
                   ("play-min", botmod.DEFAULT_PLAY_MIN), ("play-max", botmod.DEFAULT_PLAY_MAX),
                   ("rest-min", botmod.DEFAULT_REST_MIN), ("rest-max", botmod.DEFAULT_REST_MAX)):
        ap.add_argument(f"--{nm}", type=float, default=dv)
    a = ap.parse_args(argv)
    _add_file_log_sink()
    botmod.log("=== CLI 启动 rid=%s rounds=%s god=%s limit=%s ===" % (a.rid, a.rounds, a.god, a.limit_dmg))
    botmod.MagicKnightBot._kill_stale_chrome()
    botmod.MagicKnightBot(
        rid=a.rid, rounds=a.rounds, headless=a.headless, god=a.god, limit_dmg=a.limit_dmg,
        gap_min=a.gap_min, gap_max=a.gap_max, play_min=a.play_min, play_max=a.play_max,
        rest_min=a.rest_min, rest_max=a.rest_max, skill_strategy=a.strategy, auto_claim_daily=a.auto_claim_daily,
    ).run()


def cli_login():
    _add_file_log_sink()
    botmod.log("=== 登录模式 ===")
    try:
        botmod.open_login()
    except Exception as e:
        botmod.log("登录失败：%s" % e)
        return 1
    botmod.log("登录态：%s" % ("已登录" if botmod.has_login() else "未检测到"))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    if "--login" in sys.argv:
        sys.exit(cli_login())
    if "--run" in sys.argv:
        cli_run(sys.argv[1:])
        sys.exit(0)
    main()
