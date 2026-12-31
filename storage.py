# -*- coding: utf-8 -*-
"""魔法骑士 · 配置与战报持久化存储模块（线程安全原子落盘 + 内存缓存）"""
import copy
import datetime
import json
import math
import os
import re
import sys
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
IS_FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable) if IS_FROZEN else ROOT


def _writable(d):
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, ".wtest")
        open(p, "w").close()
        os.remove(p)
        return True
    except Exception:
        return False


_DEFAULT_USER_DATA = (
    os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "DouyuMagicKnight")
    if sys.platform == "win32"
    else os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "DouyuMagicKnight")
)
DATA_DIR = APP_DIR if _writable(APP_DIR) else _DEFAULT_USER_DATA
os.makedirs(DATA_DIR, exist_ok=True)
LOGDIR = os.path.join(DATA_DIR, "logs")


def _cfg_attr(name, default):
    m = sys.modules.get("bot")
    return getattr(m, name) if (m is not None and hasattr(m, name)) else default


CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
STATS_FILE = os.path.join(DATA_DIR, "daily_stats.json")
AVATAR_DIR = os.path.join(DATA_DIR, "avatars")
APP_VERSION = "v0.0.13"


def cleanup_old_logs(log_dir=None, keep_days=14):
    """清理过期的运行日志与调试截图（严格保留 stats_archive_*.jsonl 历史战报归档）。"""
    target = log_dir or _cfg_attr("LOGDIR", LOGDIR)
    if not target or not os.path.isdir(target):
        return 0
    cutoff = time.time() - max(1, float(keep_days)) * 86400.0
    removed = 0
    try:
        for fn in os.listdir(target):
            if fn.startswith("stats_archive_") and fn.endswith(".jsonl"):
                continue
            if not fn.lower().endswith((".log", ".jsonl", ".png")):
                continue
            fp = os.path.join(target, fn)
            if not os.path.isfile(fp):
                continue
            try:
                if os.path.getmtime(fp) < cutoff:
                    os.remove(fp)
                    removed += 1
            except OSError:
                pass
    except OSError:
        pass
    return removed

DEFAULT_RID = 84452
DEFAULT_GLOBAL_STRATEGY = "default"
DEFAULT_SKILL_STRATEGY = "default"
DEFAULT_HERO_STRATEGY = "default"
DEFAULT_COMBAT_MODE = "limit_dmg"
DEFAULT_AUTO_CLAIM_DAILY = True
DEFAULT_AUTO_CLAIM_WEEK_ACH = True
DEFAULT_AUTO_CLAIM_PERM_ACH = False
DEFAULT_AUTO_CLAIM_ACH = True
DEFAULT_HEADLESS_MODE = False
DEFAULT_SHOW_HEADER_STAMP = True
DEFAULT_MINIMIZE_TO_TRAY = False
DEFAULT_NOTIFY_ON_STOP = False
DEFAULT_NOTIFY_ENABLED = True
DEFAULT_NOTIFY_PROVIDER = "serverchan"
DEFAULT_NOTIFY_SENDKEY = ""
DEFAULT_NOTIFY_QMSG_KEY = ""
DEFAULT_NOTIFY_QMSG_GROUP = ""
DEFAULT_NOTIFY_PUSHPLUS_TOKEN = ""
DEFAULT_NOTIFY_PUSHPLUS_CHANNEL = "cmcc"
DEFAULT_NOTIFY_DETAIL_MODE = "detail"
DEFAULT_NOTIFY_ON_COMPLETE = True
DEFAULT_NOTIFY_ON_ERROR = True
DEFAULT_AUTO_SCHEDULE_ENABLED = False
DEFAULT_SIGN_ENABLED = False
DEFAULT_SIGN_OPTS = {
    "client": True,
    "yuba": True,
    "fanshome": True,
    "points": True,
    "watchpoints": True,
    "stardiscover": True,
    "leveltask": True,
}
DEFAULT_SIGN_STAR_ALLOW_FOLLOW = True
DEFAULT_QMX_ENABLED = False
DEFAULT_RUN_MAGIC_KNIGHT = True
DEFAULT_RUN_QMX = False
DEFAULT_RUN_PRIORITY = "magic_knight"
DEFAULT_QMX_OPTS = {
    "max_wait_sec": 180,
    "max_success": 20,
    "max_switches": 15,
    "prefer_big_reward": True,
    "quiet_enabled": True,
}
DEFAULT_STAMP_LIMIT_ENABLED = False
DEFAULT_STAMP_LIMIT_THRESHOLD = 2000
DEFAULT_ROUND_MODE = "unlimited_free"
DEFAULT_CUSTOM_ROUNDS = 1
DEFAULT_GAP_MIN, DEFAULT_GAP_MAX = 1.0, 3.0
DEFAULT_PLAY_MIN, DEFAULT_PLAY_MAX = 40.0, 60.0
DEFAULT_REST_MIN, DEFAULT_REST_MAX = 5.0, 20.0
DEFAULT_THEME_MODE = "light"

_CFG_LOCK = threading.RLock()
_CFG_CACHE = None  # (path, mtime_ns, size, dict)
_STATS_LOCK = threading.RLock()
_STATS_CACHE = None  # (path, mtime_ns, size, dict)
_STATS_VIEW_CACHE = {}  # (sig, uid_key, today) -> view dict
_STATS_SINKS = []


def _file_sig(path):
    try:
        st = os.stat(path)
        return (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _atomic_write_json(path, data, indent=2):
    os.makedirs(os.path.dirname(path) or _cfg_attr("DATA_DIR", DATA_DIR), exist_ok=True)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.flush()
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _load_config_ro():
    global _CFG_CACHE
    path = _cfg_attr("CONFIG_FILE", CONFIG_FILE)
    with _CFG_LOCK:
        sig = _file_sig(path)
        if sig is None:
            _CFG_CACHE = None
            return {}
        if _CFG_CACHE and _CFG_CACHE[:3] == sig:
            return _CFG_CACHE[3]
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _CFG_CACHE = (*sig, dict(data))
                return _CFG_CACHE[3]
        except Exception:
            try:
                bak = path + ".corrupt.bak"
                if os.path.isfile(path) and not os.path.exists(bak):
                    os.replace(path, bak)
            except OSError:
                pass
        _CFG_CACHE = None
        return {}


def load_config():
    """读取本地持久化配置（带 mtime 内存缓存；损坏时自动备份避免误覆盖）"""
    ro = _load_config_ro()
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in ro.items()}


def save_config(cfg):
    """线程安全原子写入 config.json 并刷新内存缓存"""
    global _CFG_CACHE
    path = _cfg_attr("CONFIG_FILE", CONFIG_FILE)
    with _CFG_LOCK:
        if not _atomic_write_json(path, cfg):
            return False
        sig = _file_sig(path)
        _CFG_CACHE = (*sig, dict(cfg)) if sig else None
        return True


def update_config(updates):
    """批量原子更新多个配置键（仅 1 次磁盘写入）"""
    with _CFG_LOCK:
        cfg = load_config()
        for k, v in (updates or {}).items():
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        return save_config(cfg)


# ---------------- 声明式配置读写表（保留全部历史函数名兼容） ----------------
_BOOL_FIELDS = {
    "auto_claim_daily": DEFAULT_AUTO_CLAIM_DAILY,
    "auto_claim_perm_ach": DEFAULT_AUTO_CLAIM_PERM_ACH,
    "headless_mode": DEFAULT_HEADLESS_MODE,
    "show_header_stamp": DEFAULT_SHOW_HEADER_STAMP,
    "minimize_to_tray": DEFAULT_MINIMIZE_TO_TRAY,
    "notify_on_stop": DEFAULT_NOTIFY_ON_STOP,
    "notify_enabled": DEFAULT_NOTIFY_ENABLED,
    "notify_on_complete": DEFAULT_NOTIFY_ON_COMPLETE,
    "notify_on_error": DEFAULT_NOTIFY_ON_ERROR,
    "auto_schedule_enabled": DEFAULT_AUTO_SCHEDULE_ENABLED,
    "stamp_limit_enabled": DEFAULT_STAMP_LIMIT_ENABLED,
}

_ENUM_FIELDS = {
    "skill_strategy": (("default", "weekly_achievement", "weekly_perm_optimal"), DEFAULT_SKILL_STRATEGY),
    "hero_strategy": (("default", "achievement_priority"), DEFAULT_HERO_STRATEGY),
    "combat_mode": (("limit_dmg", "god"), DEFAULT_COMBAT_MODE),
    "round_mode": (("unlimited_free", "custom"), DEFAULT_ROUND_MODE),
    "theme_mode": (("dark", "light"), DEFAULT_THEME_MODE),
}


def _make_bool_pair(key, default):
    def _get():
        v = _load_config_ro().get(key)
        return bool(v) if isinstance(v, bool) else default
    def _save(enabled):
        return update_config({key: bool(enabled)})
    return _get, _save


def _make_enum_pair(cfg_key, allowed, default):
    def _get():
        v = str(_load_config_ro().get(cfg_key) or "").strip()
        return v if v in allowed else default
    def _save(val):
        return update_config({cfg_key: val if val in allowed else default})
    return _get, _save


for _k, _d in _BOOL_FIELDS.items():
    globals()[f"get_saved_{_k}"], globals()[f"save_{_k}"] = _make_bool_pair(_k, _d)

for _k, (_allowed, _d) in _ENUM_FIELDS.items():
    _ck = "theme" if _k == "theme_mode" else _k
    globals()[f"get_saved_{_k}"], globals()[f"save_{_k}"] = _make_enum_pair(_ck, _allowed, _d)


def get_saved_rid():
    raw = str(_load_config_ro().get("rid") or "").strip()
    return raw if (raw.isdigit() and int(raw) > 0) else ""

def get_saved_notify_provider():
    p = str(_load_config_ro().get("notify_provider") or DEFAULT_NOTIFY_PROVIDER).strip().lower()
    return p if p in ("serverchan", "qmsg", "pushplus") else DEFAULT_NOTIFY_PROVIDER

def save_notify_provider(provider):
    p = str(provider or DEFAULT_NOTIFY_PROVIDER).strip().lower()
    return update_config({"notify_provider": p if p in ("serverchan", "qmsg", "pushplus") else DEFAULT_NOTIFY_PROVIDER})

def get_saved_notify_sendkey():
    return str(_load_config_ro().get("notify_sendkey") or "").strip()

def save_notify_sendkey(sendkey):
    s = str(sendkey or "").strip()
    return update_config({"notify_sendkey": s if s else None})

def get_saved_notify_qmsg_key():
    return str(_load_config_ro().get("notify_qmsg_key") or "").strip()

def save_notify_qmsg_key(key):
    s = str(key or "").strip()
    return update_config({"notify_qmsg_key": s if s else None})

def get_saved_notify_qmsg_group():
    return str(_load_config_ro().get("notify_qmsg_group") or "").strip()

def save_notify_qmsg_group(group):
    s = str(group or "").strip()
    return update_config({"notify_qmsg_group": s if s else None})

def get_saved_notify_pushplus_token():
    return str(_load_config_ro().get("notify_pushplus_token") or "").strip()

def save_notify_pushplus_token(token):
    s = str(token or "").strip()
    return update_config({"notify_pushplus_token": s if s else None})

def get_saved_notify_pushplus_channel():
    c = str(_load_config_ro().get("notify_pushplus_channel") or DEFAULT_NOTIFY_PUSHPLUS_CHANNEL).strip()
    return c if c else DEFAULT_NOTIFY_PUSHPLUS_CHANNEL

def save_notify_pushplus_channel(channel):
    c = str(channel or DEFAULT_NOTIFY_PUSHPLUS_CHANNEL).strip()
    return update_config({"notify_pushplus_channel": c if c else DEFAULT_NOTIFY_PUSHPLUS_CHANNEL})

def get_saved_notify_detail_mode():
    m = str(_load_config_ro().get("notify_detail_mode") or DEFAULT_NOTIFY_DETAIL_MODE).strip().lower()
    return m if m in ("brief", "detail") else DEFAULT_NOTIFY_DETAIL_MODE

def save_notify_detail_mode(mode):
    m = str(mode or DEFAULT_NOTIFY_DETAIL_MODE).strip().lower()
    return update_config({"notify_detail_mode": m if m in ("brief", "detail") else DEFAULT_NOTIFY_DETAIL_MODE})

def get_saved_last_cookie_renew_ts(uid=None):
    cfg = _load_config_ro()
    uk = str(uid or "").strip()
    if uk == "default":
        uk = ""
    by_uid = cfg.get("cookie_renew_ts")
    if isinstance(by_uid, dict) and uk:
        raw = by_uid.get(uk)
    elif uk:
        # 兼容旧版未按 uid 隔离的标量字段：指定 uid 时若字典无记录则返回 0，避免串号跳过续签
        raw = 0.0
    else:
        raw = cfg.get("last_cookie_renew_ts")
    try:
        v = float(raw or 0.0)
        return v if (math.isfinite(v) and v > 0) else 0.0
    except Exception:
        return 0.0

def save_last_cookie_renew_ts(ts, uid=None):
    try:
        v = float(ts)
        val = round(v, 3) if (math.isfinite(v) and v > 0) else 0.0
        uk = str(uid or "").strip()
        if uk and uk != "default":
            cur = _load_config_ro().get("cookie_renew_ts")
            nxt = dict(cur) if isinstance(cur, dict) else {}
            nxt[uk] = val
            return update_config({"cookie_renew_ts": nxt})
        return update_config({"last_cookie_renew_ts": val})
    except Exception:
        return False

def get_saved_sign_enabled():
    return bool(_load_config_ro().get("sign_enabled", DEFAULT_SIGN_ENABLED))

def save_sign_enabled(enabled):
    return update_config({"sign_enabled": bool(enabled)})

def get_saved_sign_opts():
    raw = _load_config_ro().get("sign_opts")
    out = dict(DEFAULT_SIGN_OPTS)
    if isinstance(raw, dict):
        for k in DEFAULT_SIGN_OPTS:
            if k in raw:
                out[k] = bool(raw[k])
    return out

def save_sign_opts(opts):
    cur = get_saved_sign_opts()
    if isinstance(opts, dict):
        for k in DEFAULT_SIGN_OPTS:
            if k in opts:
                cur[k] = bool(opts[k])
    return update_config({"sign_opts": cur})

def get_saved_sign_star_allow_follow():
    return bool(_load_config_ro().get("sign_star_allow_follow", DEFAULT_SIGN_STAR_ALLOW_FOLLOW))

def save_sign_star_allow_follow(enabled):
    return update_config({"sign_star_allow_follow": bool(enabled)})

def get_saved_sign_last_date(uid=None):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return ""
    m = _load_config_ro().get("sign_last_date_by_uid")
    return str(m.get(uk) or "").strip() if isinstance(m, dict) else ""

def save_sign_last_date(uid, date_str):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return False
    cur = _load_config_ro().get("sign_last_date_by_uid")
    nxt = dict(cur) if isinstance(cur, dict) else {}
    nxt[uk] = str(date_str or "").strip()
    return update_config({"sign_last_date_by_uid": nxt})

def get_saved_watchpoints_last_date(uid=None):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return ""
    m = _load_config_ro().get("watchpoints_last_date_by_uid")
    return str(m.get(uk) or "").strip() if isinstance(m, dict) else ""

def save_watchpoints_last_date(uid, date_str):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return False
    cur = _load_config_ro().get("watchpoints_last_date_by_uid")
    nxt = dict(cur) if isinstance(cur, dict) else {}
    nxt[uk] = str(date_str or "").strip()
    return update_config({"watchpoints_last_date_by_uid": nxt})

def get_saved_sign_last_summary(uid=None):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return {}
    m = _load_config_ro().get("sign_last_summary_by_uid")
    val = m.get(uk) if isinstance(m, dict) else None
    return dict(val) if isinstance(val, dict) else {}

def save_sign_last_summary(uid, summary):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return False
    cur = _load_config_ro().get("sign_last_summary_by_uid")
    nxt = dict(cur) if isinstance(cur, dict) else {}
    if isinstance(summary, dict) and summary:
        nxt[uk] = dict(summary)
    else:
        nxt.pop(uk, None)
    return update_config({"sign_last_summary_by_uid": nxt})

def get_saved_qmx_enabled():
    return bool(_load_config_ro().get("qmx_enabled", DEFAULT_QMX_ENABLED))

def save_qmx_enabled(enabled):
    return update_config({"qmx_enabled": bool(enabled)})

def get_saved_run_magic_knight():
    v = _load_config_ro().get("run_magic_knight")
    return bool(v) if isinstance(v, bool) else DEFAULT_RUN_MAGIC_KNIGHT

def save_run_magic_knight(enabled):
    return update_config({"run_magic_knight": bool(enabled)})

def get_saved_run_qmx():
    v = _load_config_ro().get("run_qmx")
    return bool(v) if isinstance(v, bool) else get_saved_qmx_enabled()

def save_run_qmx(enabled):
    return update_config({"run_qmx": bool(enabled)})

def get_saved_run_priority():
    v = str(_load_config_ro().get("run_priority") or DEFAULT_RUN_PRIORITY).strip()
    return v if v in ("magic_knight", "qmx") else DEFAULT_RUN_PRIORITY

def save_run_priority(priority):
    v = str(priority or DEFAULT_RUN_PRIORITY).strip()
    return update_config({"run_priority": v if v in ("magic_knight", "qmx") else DEFAULT_RUN_PRIORITY})

def get_saved_last_seen_version():
    return str(_load_config_ro().get("last_seen_version") or "").strip()

def save_last_seen_version(version):
    return update_config({"last_seen_version": str(version or "").strip() or None})

def get_saved_qmx_opts():
    raw = _load_config_ro().get("qmx_opts")
    out = dict(DEFAULT_QMX_OPTS)
    if isinstance(raw, dict):
        for k in DEFAULT_QMX_OPTS:
            if k in raw:
                out[k] = raw[k]
    return out

def save_qmx_opts(opts):
    cur = get_saved_qmx_opts()
    if isinstance(opts, dict):
        for k in DEFAULT_QMX_OPTS:
            if k in opts:
                cur[k] = opts[k]
    return update_config({"qmx_opts": cur})

def get_saved_qmx_state(uid=None):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return {}
    m = _load_config_ro().get("qmx_state_by_uid")
    val = m.get(uk) if isinstance(m, dict) else None
    return dict(val) if isinstance(val, dict) else {}

def save_qmx_state(uid, state):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return False
    cur = _load_config_ro().get("qmx_state_by_uid")
    nxt = dict(cur) if isinstance(cur, dict) else {}
    if isinstance(state, dict) and state:
        nxt[uk] = dict(state)
    else:
        nxt.pop(uk, None)
    return update_config({"qmx_state_by_uid": nxt})

def get_saved_star_follow_pending(uid=None):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return []
    m = _load_config_ro().get("star_follow_pending_by_uid")
    arr = m.get(uk) if isinstance(m, dict) else None
    return [str(x) for x in arr if str(x).strip()] if isinstance(arr, list) else []

def save_star_follow_pending(uid, rids):
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return False
    cur = _load_config_ro().get("star_follow_pending_by_uid")
    nxt = dict(cur) if isinstance(cur, dict) else {}
    clean = [str(x).strip() for x in (rids or []) if str(x).strip()]
    if clean:
        nxt[uk] = clean
    else:
        nxt.pop(uk, None)
    return update_config({"star_follow_pending_by_uid": nxt})

def save_rid(rid):
    val = str(rid or "").strip()
    return update_config({"rid": val if (val.isdigit() and int(val) > 0) else None})

def get_saved_global_strategy():
    cfg = _load_config_ro()
    val = str(cfg.get("global_strategy") or "").strip()
    if val in ("default", "weekly_perm_optimal", "custom"):
        return val
    sk, hr = get_saved_skill_strategy(), get_saved_hero_strategy()
    if sk == "default" and hr == "default":
        return "default"
    return "weekly_perm_optimal" if (sk == "weekly_perm_optimal" and hr == "achievement_priority") else "custom"

def save_global_strategy(strategy):
    return update_config({"global_strategy": strategy if strategy in ("default", "weekly_perm_optimal", "custom") else DEFAULT_GLOBAL_STRATEGY})

def get_saved_auto_claim_week_ach():
    cfg = _load_config_ro()
    v = cfg.get("auto_claim_week_ach")
    if isinstance(v, bool):
        return v
    legacy = cfg.get("auto_claim_ach")
    return bool(legacy) if isinstance(legacy, bool) else DEFAULT_AUTO_CLAIM_WEEK_ACH

def save_auto_claim_week_ach(enabled): return update_config({"auto_claim_week_ach": bool(enabled)})
get_saved_auto_claim_ach, save_auto_claim_ach = get_saved_auto_claim_week_ach, save_auto_claim_week_ach

def get_saved_stamp_limit_threshold():
    raw = _load_config_ro().get("stamp_limit_threshold")
    try:
        if raw is not None and str(raw).strip() != "":
            f = float(raw)
            if math.isfinite(f):
                return max(0, int(f))
    except Exception:
        pass
    return DEFAULT_STAMP_LIMIT_THRESHOLD


def save_stamp_limit_threshold(threshold):
    try:
        f = float(threshold)
        val = max(0, int(f)) if math.isfinite(f) else DEFAULT_STAMP_LIMIT_THRESHOLD
    except Exception:
        val = DEFAULT_STAMP_LIMIT_THRESHOLD
    return update_config({"stamp_limit_threshold": val})


def get_saved_window_pos():
    pos = _load_config_ro().get("window_pos")
    if isinstance(pos, dict) and pos.get("x") is not None and pos.get("y") is not None:
        try:
            return int(pos["x"]), int(pos["y"])
        except Exception:
            pass
    return None

def save_window_pos(x, y):
    try:
        return update_config({"window_pos": {"x": int(x), "y": int(y)}})
    except Exception:
        return False

def _get_saved_range(k_min, k_max, d_min, d_max):
    cfg = _load_config_ro()
    if k_min in cfg or k_max in cfg:
        return str(cfg.get(k_min) or "0").strip(), str(cfg.get(k_max) or "0").strip()
    return str(int(d_min)), str(int(d_max))

def _save_range(k_min, k_max, v_min, v_max, extra_pop=()):
    upd = {k_min: str(v_min if v_min is not None else "").strip() or "0",
           k_max: str(v_max if v_max is not None else "").strip() or "0"}
    for ek in extra_pop:
        upd[ek] = None
    return update_config(upd)

def get_saved_gap(): return _get_saved_range("gap_min_val", "gap_max_val", DEFAULT_GAP_MIN, DEFAULT_GAP_MAX)
def save_gap(a, b): return _save_range("gap_min_val", "gap_max_val", a, b, ("gap_sec_min", "gap_sec_max", "gap_min", "gap_max"))
def get_saved_play_duration(): return _get_saved_range("play_min", "play_max", DEFAULT_PLAY_MIN, DEFAULT_PLAY_MAX)
def save_play_duration(a, b): return _save_range("play_min", "play_max", a, b)
def get_saved_rest_duration(): return _get_saved_range("rest_min", "rest_max", DEFAULT_REST_MIN, DEFAULT_REST_MAX)
def save_rest_duration(a, b): return _save_range("rest_min", "rest_max", a, b)
def get_saved_custom_rounds():
    raw = str(_load_config_ro().get("custom_rounds") or "").strip()
    return raw if (raw.isdigit() and int(raw) >= 1) else ""
def save_custom_rounds(val):
    s = str(val or "").strip()
    return update_config({"custom_rounds": str(int(s)) if (s.isdigit() and int(s) >= 1) else None})


# ---------------- 头像缓存 ----------------
def get_avatar_path(uid):
    uid_s = str(uid or "").strip()
    if not uid_s or uid_s == "default":
        return None
    p = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.png")
    return p if os.path.isfile(p) else None


def fetch_and_save_avatar(uid, avt_url):
    uid_s, url_s = str(uid or "").strip(), str(avt_url or "").strip()
    if not uid_s or uid_s == "default" or not url_s.startswith("http"):
        return None
    try:
        av_dir = _cfg_attr("AVATAR_DIR", AVATAR_DIR)
        os.makedirs(av_dir, exist_ok=True)
        dst_png = os.path.join(av_dir, f"{uid_s}.png")
        url_tag = os.path.join(av_dir, f"{uid_s}.url")
        if os.path.isfile(dst_png) and os.path.isfile(url_tag):
            with open(url_tag, "r", encoding="utf-8") as uf:
                if uf.read().strip() == url_s:
                    return dst_png
        import urllib.request
        req = urllib.request.Request(url_s, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw_bytes = resp.read()
        tmp_png = os.path.join(av_dir, f"{uid_s}.tmp.png")
        with open(tmp_png, "wb") as wf:
            wf.write(raw_bytes)
        os.replace(tmp_png, dst_png)
        with open(url_tag, "w", encoding="utf-8") as uf:
            uf.write(url_s)
        _notify_stats_changed()
        return dst_png
    except Exception:
        return None


# ---------------- 今日收益与对局数据统计（账号隔离 + 跨日重置 + 内存缓存） ----------------
def add_stats_sink(fn):
    if fn not in _STATS_SINKS:
        _STATS_SINKS.append(fn)


def _notify_stats_changed():
    for fn in list(_STATS_SINKS):
        try:
            fn()
        except Exception:
            pass


REWARD_NAME_ALIASES = {
    "金币": "骑士币", "骑士币": "骑士币",
    "英雄碎片": "英雄碎片", "碎片": "英雄碎片",
    "装备宝箱": "装备宝箱", "宝箱": "装备宝箱",
    "陪伴印章": "陪伴印章", "印章": "陪伴印章",
    "鱼丸": "鱼丸",
    "个人额...": "个人额外亲密度buff", "个人额…": "个人额外亲密度buff",
    "个人额度": "个人额外亲密度buff", "个人额外亲密度": "个人额外亲密度buff",
    "个人额外亲密度buff": "个人额外亲密度buff",
}


def _norm_reward_num(val):
    if isinstance(val, bool) or val is None:
        return 0
    try:
        raw = float(val)
    except Exception:
        return 0
    if not math.isfinite(raw):
        return 0
    f = round(raw, 2)
    return 0 if f <= 0 else (int(f) if f.is_integer() else f)


def normalize_reward_name(name):
    s = str(name or "").strip()
    return REWARD_NAME_ALIASES.get(s, s) if s else ""


def _today_str():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _load_stats_raw(for_write=False):
    global _STATS_CACHE
    path = _cfg_attr("STATS_FILE", STATS_FILE)
    sig = _file_sig(path)
    if sig is None:
        _STATS_CACHE = None
        return {"last_account": {"uid": "default", "nn": "未登录账号"}, "accounts": {}}
    if _STATS_CACHE and _STATS_CACHE[:3] == sig:
        return copy.deepcopy(_STATS_CACHE[3]) if for_write else _STATS_CACHE[3]
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _STATS_CACHE = (*sig, data)
            return copy.deepcopy(data) if for_write else data
    except Exception:
        pass
    _STATS_CACHE = None
    return {"last_account": {"uid": "default", "nn": "未登录账号"}, "accounts": {}}


def _save_stats_raw(data):
    global _STATS_CACHE
    path = _cfg_attr("STATS_FILE", STATS_FILE)
    if not _atomic_write_json(path, data):
        return False
    sig = _file_sig(path)
    _STATS_CACHE = (*sig, copy.deepcopy(data)) if sig else None
    _STATS_VIEW_CACHE.clear()
    return True


def _ensure_today_account(data, uid, nn=""):
    today = _cfg_attr("_today_str", _today_str)()
    uid_key = str(uid or "default").strip() or "default"
    accounts = data.setdefault("accounts", {})
    acc = accounts.get(uid_key)
    dirty = False
    if acc and acc.get("date") != today:
        try:
            logdir = _cfg_attr("LOGDIR", LOGDIR)
            os.makedirs(logdir, exist_ok=True)
            arc = os.path.join(logdir, "stats_archive_%s.jsonl" % acc.get("date", "old"))
            with open(arc, "a", encoding="utf-8") as f:
                f.write(json.dumps({"uid": uid_key, **acc}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        acc = None
    if not acc:
        acc = {
            "date": today,
            "nn": nn or (accounts.get(uid_key) or {}).get("nn") or uid_key,
            "battles": [],
            "rewards_by_source": {"battle": {}, "daily_task": {}, "achievement": {}},
        }
        accounts[uid_key] = acc
        dirty = True
    elif nn and acc.get("nn") != nn:
        acc["nn"] = nn
        dirty = True
    return uid_key, acc, dirty


def set_current_account(uid, nn=""):
    uid_key = str(uid or "").strip()
    if not uid_key:
        return
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=True)
        _, acc, _ = _ensure_today_account(data, uid_key, nn=nn)
        data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        _save_stats_raw(data)
    _notify_stats_changed()


NON_STACK_REWARDS = frozenset({"个人额外亲密度buff"})


def _merge_rewards(dst, src):
    for k, v in (src or {}).items():
        name, amt = normalize_reward_name(k), _norm_reward_num(v)
        if name and amt > 0:
            prev = dst.get(name, 0) or 0
            dst[name] = _norm_reward_num(max(prev, amt) if name in NON_STACK_REWARDS else prev + amt)


def format_rewards(rewards_dict):
    norm = {}
    _merge_rewards(norm, rewards_dict)
    items = [(k, _norm_reward_num(v)) for k, v in norm.items() if _norm_reward_num(v) > 0]
    if not items:
        return "无"
    return ", ".join("%s ×%s" % (k, ("%d" % v if isinstance(v, int) else "%g" % v)) for k, v in items)


def _build_stats_view(uid_key, acc, is_today=True):
    rbs = acc.get("rewards_by_source") or {}
    by_src = {}
    total_r = {}
    for sk in ("battle", "daily_task", "achievement"):
        d = {}
        _merge_rewards(d, rbs.get(sk))
        by_src[sk] = d
        _merge_rewards(total_r, d)
    norm_battles = []
    for b in (acc.get("battles") or []):
        cr = {}
        _merge_rewards(cr, b.get("rewards"))
        norm_battles.append({**b, "rewards": cr})
    norm_claims = []
    for c in (acc.get("claim_records") or []):
        if not isinstance(c, dict):
            continue
        cr = {}
        _merge_rewards(cr, c.get("rewards"))
        if cr:
            norm_claims.append({
                "time": str(c.get("time") or "-"),
                "source": str(c.get("source") or "daily_task"),
                "trigger": str(c.get("trigger") or "自动领奖"),
                "rewards": cr,
            })
    return {
        "uid": uid_key, "nn": acc.get("nn") or uid_key, "date": acc.get("date"),
        "is_today": bool(is_today), "battle_count": len(norm_battles),
        "battles": norm_battles, "claim_records": norm_claims,
        "rewards_total": total_r, "rewards_by_source": by_src,
    }


def _resolve_uid_nn(data, uid):
    last_acc = data.get("last_account") or {}
    uid_key = str(uid or last_acc.get("uid") or "default")
    nn = last_acc.get("nn") or ("未登录账号" if uid_key == "default" else uid_key)
    return uid_key, nn


def get_current_account_stats(uid=None):
    with _STATS_LOCK:
        today = _cfg_attr("_today_str", _today_str)()
        path = _cfg_attr("STATS_FILE", STATS_FILE)
        sig = _file_sig(path)
        data = _load_stats_raw(for_write=False)
        uid_key, nn = _resolve_uid_nn(data, uid)
        vk = (sig, uid_key, today)
        if sig is not None and vk in _STATS_VIEW_CACHE:
            return _STATS_VIEW_CACHE[vk]
        acc = (data.get("accounts") or {}).get(uid_key)
        if acc and acc.get("date") == today and (not nn or acc.get("nn") == nn):
            view = _build_stats_view(uid_key, acc, is_today=True)
            if sig is not None:
                _STATS_VIEW_CACHE[vk] = view
            return view
        data = _load_stats_raw(for_write=True)
        uid_key, acc, dirty = _ensure_today_account(data, uid_key, nn=nn)
        if dirty:
            _save_stats_raw(data)
            sig = _file_sig(path)
        view = _build_stats_view(uid_key, acc, is_today=True)
        if sig is not None:
            _STATS_VIEW_CACHE[(sig, uid_key, today)] = view
        return view


def get_available_stats_dates(uid=None):
    today = _cfg_attr("_today_str", _today_str)()
    dates = {today}
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=False)
        uid_key, nn = _resolve_uid_nn(data, uid)
        acc = (data.get("accounts") or {}).get(uid_key)
        if acc and acc.get("date") != today:
            data = _load_stats_raw(for_write=True)
            _, _, dirty = _ensure_today_account(data, uid_key, nn=nn)
            if dirty:
                _save_stats_raw(data)
        logdir = _cfg_attr("LOGDIR", LOGDIR)
        try:
            if os.path.isdir(logdir):
                for fn in os.listdir(logdir):
                    m = re.match(r"^stats_archive_(\d{4}-\d{2}-\d{2})\.jsonl$", fn)
                    if not m:
                        continue
                    try:
                        with open(os.path.join(logdir, fn), "r", encoding="utf-8") as f:
                            for line in f:
                                line = line.strip()
                                if line and str(json.loads(line).get("uid") or "default") == uid_key:
                                    dates.add(m.group(1))
                                    break
                    except Exception:
                        continue
        except Exception:
            pass
    return sorted(dates, reverse=True)


def get_account_stats_by_date(date_str=None, uid=None):
    today = _cfg_attr("_today_str", _today_str)()
    d_str = str(date_str or "").strip() or today
    if d_str == today:
        return get_current_account_stats(uid=uid)
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=False)
        uid_key, nn = _resolve_uid_nn(data, uid)
        merged = {"date": d_str, "nn": nn, "battles": [], "claim_records": [],
                  "rewards_by_source": {"battle": {}, "daily_task": {}, "achievement": {}}}
        arc = os.path.join(_cfg_attr("LOGDIR", LOGDIR), "stats_archive_%s.jsonl" % d_str)
        if os.path.isfile(arc):
            try:
                with open(arc, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        rec = json.loads(line)
                        if str(rec.get("uid") or "default") != uid_key:
                            continue
                        if rec.get("nn"):
                            merged["nn"] = rec["nn"]
                        merged["battles"].extend(rec.get("battles") or [])
                        merged["claim_records"].extend(rec.get("claim_records") or [])
                        rbs = rec.get("rewards_by_source") or {}
                        for sk in ("battle", "daily_task", "achievement"):
                            _merge_rewards(merged["rewards_by_source"][sk], rbs.get(sk))
            except Exception:
                pass
        return _build_stats_view(uid_key, merged, is_today=False)


def record_battle_stats(uid, nn, start_ts, duration_sec, config_label, rewards=None, victory=False):
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=True)
        uid_key, acc, _ = _ensure_today_account(data, uid or (data.get("last_account") or {}).get("uid"), nn=nn)
        if uid_key != "default":
            data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        clean = {}
        _merge_rewards(clean, rewards)
        acc.setdefault("battles", []).append({
            "start_time": datetime.datetime.fromtimestamp(start_ts).strftime("%H:%M:%S"),
            "duration_sec": max(0, int(round(duration_sec))),
            "config": str(config_label or "默认配置"),
            "rewards": clean, "victory": bool(victory),
        })
        _merge_rewards(acc.setdefault("rewards_by_source", {"battle": {}, "daily_task": {}, "achievement": {}}).setdefault("battle", {}), clean)
        _save_stats_raw(data)
    _notify_stats_changed()


def record_source_rewards(uid, nn, source, rewards, trigger=None):
    if source not in ("battle", "daily_task", "achievement") or not rewards:
        return
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=True)
        uid_key, acc, _ = _ensure_today_account(data, uid or (data.get("last_account") or {}).get("uid"), nn=nn)
        if uid_key != "default":
            data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        clean = {}
        _merge_rewards(clean, rewards)
        _merge_rewards(acc.setdefault("rewards_by_source", {"battle": {}, "daily_task": {}, "achievement": {}}).setdefault(source, {}), clean)
        if source in ("daily_task", "achievement") and clean:
            acc.setdefault("claim_records", []).append({
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
                "source": source, "trigger": str(trigger or "自动领奖"), "rewards": clean,
            })
        _save_stats_raw(data)
    _notify_stats_changed()


def get_saved_stamp_balance(uid=None):
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=False)
        uid_key = str(uid or (data.get("last_account") or {}).get("uid") or "").strip()
        if not uid_key or uid_key == "default":
            return None
        rec = (data.get("stamp_balances") or {}).get(uid_key)
        if not isinstance(rec, dict) or rec.get("count") is None:
            return None
        try:
            return {"count": int(rec["count"]), "updated_at": str(rec.get("updated_at") or "")}
        except Exception:
            return None


def save_stamp_balance(uid, count, notify=True):
    uid_key = str(uid or "").strip()
    if not uid_key or uid_key == "default" or count is None:
        return
    try:
        cnt_val = max(0, int(count))
    except Exception:
        return
    with _STATS_LOCK:
        data = _load_stats_raw(for_write=True)
        data.setdefault("stamp_balances", {})[uid_key] = {
            "count": cnt_val,
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save_stats_raw(data)
    if notify:
        _notify_stats_changed()


def _cookie_cache_file():
    return os.path.join(_cfg_attr("LOGDIR", LOGDIR), ".douyu_cookies.json")


_COOKIE_LOCK = threading.RLock()
_COOKIE_CACHE = None  # (sig, dict)
COOKIE_FILE_RELS = (
    os.path.join("Default", "Cookies"),
    os.path.join("Default", "Cookies-wal"),
    os.path.join("Default", "Cookies-shm"),
    os.path.join("Default", "Cookies-journal"),
    os.path.join("Default", "Network", "Cookies"),
    os.path.join("Default", "Network", "Cookies-wal"),
    os.path.join("Default", "Network", "Cookies-shm"),
    os.path.join("Default", "Network", "Cookies-journal"),
)


def clear_profile_cookie_files(profile_dir):
    removed = 0
    for rel in COOKIE_FILE_RELS:
        fp = os.path.join(profile_dir, rel)
        if os.path.isfile(fp):
            try:
                os.remove(fp)
                removed += 1
            except Exception:
                pass
    return removed


def _load_cookie_cache_ro():
    global _COOKIE_CACHE
    p = _cookie_cache_file()
    sig = _file_sig(p)
    with _COOKIE_LOCK:
        if sig is None:
            _COOKIE_CACHE = (None, {})
            return {}
        if _COOKIE_CACHE is not None and _COOKIE_CACHE[0] == sig:
            return _COOKIE_CACHE[1]
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            data = raw if isinstance(raw, dict) else {}
        except Exception:
            data = {}
        _COOKIE_CACHE = (sig, data)
        return data


def get_saved_douyu_cookie(uid=None):
    uid_key = str(uid or "").strip()
    if not uid_key or uid_key == "default":
        with _STATS_LOCK:
            uid_key = str((_load_stats_raw(for_write=False).get("last_account") or {}).get("uid") or "").strip()
    if not uid_key or uid_key == "default":
        return ""
    return str(_load_cookie_cache_ro().get(uid_key) or "").strip()


def save_douyu_cookie(uid, cookie_header):
    global _COOKIE_CACHE
    uid_key, ck = str(uid or "").strip(), str(cookie_header or "").strip()
    if not uid_key or uid_key == "default":
        return
    p = _cookie_cache_file()
    with _COOKIE_LOCK:
        cur = _load_cookie_cache_ro()
        if not ck:
            if uid_key not in cur:
                return
            nxt = dict(cur)
            nxt.pop(uid_key, None)
            if _atomic_write_json(p, nxt, indent=None):
                _COOKIE_CACHE = (_file_sig(p), nxt)
            return
        if cur.get(uid_key) == ck:
            return
        nxt = dict(cur)
        nxt[uid_key] = ck
        if _atomic_write_json(p, nxt, indent=None):
            _COOKIE_CACHE = (_file_sig(p), nxt)
