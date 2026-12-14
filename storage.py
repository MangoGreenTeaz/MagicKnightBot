# -*- coding: utf-8 -*-
"""魔法骑士 · 配置与战报持久化存储模块"""
import datetime
import json
import math
import os
import re
import sys
import threading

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


DATA_DIR = APP_DIR if _writable(APP_DIR) else os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "DouyuMagicKnight")
os.makedirs(DATA_DIR, exist_ok=True)
LOGDIR = os.path.join(DATA_DIR, "logs")


def _cfg_attr(name, default):
    m = sys.modules.get("bot")
    if m is not None and hasattr(m, name):
        return getattr(m, name)
    return default


CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
STATS_FILE = os.path.join(DATA_DIR, "daily_stats.json")
DEFAULT_RID = 84452
DEFAULT_GLOBAL_STRATEGY = "default"      # default | weekly_perm_optimal | custom
DEFAULT_SKILL_STRATEGY = "default"       # default | weekly_achievement | weekly_perm_optimal
DEFAULT_HERO_STRATEGY = "default"        # default | achievement_priority
DEFAULT_COMBAT_MODE = "limit_dmg"        # limit_dmg | god
DEFAULT_AUTO_CLAIM_DAILY = True
DEFAULT_AUTO_CLAIM_WEEK_ACH = True
DEFAULT_AUTO_CLAIM_PERM_ACH = False
DEFAULT_AUTO_CLAIM_ACH = True
DEFAULT_HEADLESS_MODE = False
DEFAULT_ROUND_MODE = "unlimited_free"    # unlimited_coin | unlimited_free | custom
DEFAULT_CUSTOM_ROUNDS = 1
DEFAULT_GAP_MIN = 1.0                    # 局间随机间隔下限（分钟）
DEFAULT_GAP_MAX = 3.0                    # 局间随机间隔上限（分钟）
DEFAULT_PLAY_MIN = 40.0                  # 连续对局时长下限（分钟）
DEFAULT_PLAY_MAX = 60.0                  # 连续对局时长上限（分钟）
DEFAULT_REST_MIN = 5.0                   # 休息时长下限（分钟）
DEFAULT_REST_MAX = 20.0                  # 休息时长上限（分钟）
DEFAULT_THEME_MODE = "light"             # dark | light（默认浅色模式）
AVATAR_DIR = os.path.join(DATA_DIR, "avatars")


def load_config():
    """读取本地持久化配置（_cfg_attr("DATA_DIR", DATA_DIR)/config.json）"""
    try:
        if os.path.isfile(_cfg_attr("CONFIG_FILE", CONFIG_FILE)):
            with open(_cfg_attr("CONFIG_FILE", CONFIG_FILE), "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def save_config(cfg):
    """写入本地持久化配置（_cfg_attr("DATA_DIR", DATA_DIR)/config.json）"""
    try:
        os.makedirs(_cfg_attr("DATA_DIR", DATA_DIR), exist_ok=True)
        with open(_cfg_attr("CONFIG_FILE", CONFIG_FILE), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def get_saved_rid():
    """读取本地已保存的用户自定义房间号；无记录或无效时返回空串"""
    raw = str(load_config().get("rid") or "").strip()
    return raw if (raw.isdigit() and int(raw) > 0) else ""


def save_rid(rid):
    """保存或重置本地房间号记忆（传入空串/None 表示清空并恢复默认）"""
    cfg = load_config()
    val = str(rid or "").strip()
    if val and val.isdigit() and int(val) > 0:
        cfg["rid"] = val
    else:
        cfg.pop("rid", None)
    return save_config(cfg)


def get_saved_skill_strategy():
    """读取本地保存的技能选择策略（默认 'default'）"""
    val = str(load_config().get("skill_strategy") or "").strip()
    return val if val in ("default", "weekly_achievement", "weekly_perm_optimal") else DEFAULT_SKILL_STRATEGY


def save_skill_strategy(strategy):
    """持久化技能选择策略"""
    cfg = load_config()
    cfg["skill_strategy"] = strategy if strategy in ("default", "weekly_achievement", "weekly_perm_optimal") else DEFAULT_SKILL_STRATEGY
    return save_config(cfg)


def get_saved_global_strategy():
    """读取本地保存的全局策略（default | weekly_perm_optimal | custom）"""
    cfg = load_config()
    val = str(cfg.get("global_strategy") or "").strip()
    if val in ("default", "weekly_perm_optimal", "custom"):
        return val
    sk = get_saved_skill_strategy()
    hr = get_saved_hero_strategy()
    if sk == "default" and hr == "default":
        return "default"
    if sk == "weekly_perm_optimal" and hr == "achievement_priority":
        return "weekly_perm_optimal"
    return "custom"


def save_global_strategy(strategy):
    """持久化全局策略（default | weekly_perm_optimal | custom）"""
    cfg = load_config()
    cfg["global_strategy"] = strategy if strategy in ("default", "weekly_perm_optimal", "custom") else DEFAULT_GLOBAL_STRATEGY
    return save_config(cfg)


def get_saved_hero_strategy():
    """读取本地保存的英雄选择策略（默认 'default'）"""
    val = str(load_config().get("hero_strategy") or "").strip()
    return val if val in ("default", "achievement_priority") else DEFAULT_HERO_STRATEGY


def save_hero_strategy(strategy):
    """持久化英雄选择策略（default | achievement_priority）"""
    cfg = load_config()
    cfg["hero_strategy"] = strategy if strategy in ("default", "achievement_priority") else DEFAULT_HERO_STRATEGY
    return save_config(cfg)


def get_saved_combat_mode():
    """读取本地保存的战斗模式（默认 'limit_dmg'）"""
    val = str(load_config().get("combat_mode") or "").strip()
    return val if val in ("limit_dmg", "god") else DEFAULT_COMBAT_MODE


def save_combat_mode(mode):
    """持久化战斗模式（limit_dmg | god）"""
    cfg = load_config()
    cfg["combat_mode"] = mode if mode in ("limit_dmg", "god") else DEFAULT_COMBAT_MODE
    return save_config(cfg)


def get_saved_auto_claim_daily():
    """读取本地保存的「自动领取每日任务奖励」开关（默认 True）"""
    val = load_config().get("auto_claim_daily")
    return bool(val) if isinstance(val, bool) else DEFAULT_AUTO_CLAIM_DAILY


def save_auto_claim_daily(enabled):
    """持久化「自动领取每日任务奖励」开关"""
    cfg = load_config()
    cfg["auto_claim_daily"] = bool(enabled)
    return save_config(cfg)


def get_saved_auto_claim_week_ach():
    """读取本地保存的「自动领取周成就」开关（默认 True）"""
    cfg = load_config()
    val = cfg.get("auto_claim_week_ach")
    if isinstance(val, bool):
        return val
    legacy = cfg.get("auto_claim_ach")
    return bool(legacy) if isinstance(legacy, bool) else DEFAULT_AUTO_CLAIM_WEEK_ACH


def save_auto_claim_week_ach(enabled):
    """持久化「自动领取周成就」开关"""
    cfg = load_config()
    cfg["auto_claim_week_ach"] = bool(enabled)
    return save_config(cfg)


def get_saved_auto_claim_perm_ach():
    """读取本地保存的「自动领取永久成就」开关（默认 False）"""
    val = load_config().get("auto_claim_perm_ach")
    return bool(val) if isinstance(val, bool) else DEFAULT_AUTO_CLAIM_PERM_ACH


def save_auto_claim_perm_ach(enabled):
    """持久化「自动领取永久成就」开关"""
    cfg = load_config()
    cfg["auto_claim_perm_ach"] = bool(enabled)
    return save_config(cfg)


def get_saved_headless_mode():
    """读取本地保存的「静默后台挂机（隐藏浏览器）」开关（默认 False）"""
    val = load_config().get("headless_mode")
    return bool(val) if isinstance(val, bool) else DEFAULT_HEADLESS_MODE


def save_headless_mode(enabled):
    """持久化「静默后台挂机（隐藏浏览器）」开关"""
    cfg = load_config()
    cfg["headless_mode"] = bool(enabled)
    return save_config(cfg)


def get_saved_auto_claim_ach():
    """读取本地保存的「自动领取成就奖励」开关（兼容旧调用，等价周成就）"""
    return get_saved_auto_claim_week_ach()


def save_auto_claim_ach(enabled):
    """持久化「自动领取成就奖励」开关（兼容旧调用）"""
    return save_auto_claim_week_ach(enabled)


def get_saved_gap():
    """读取本地保存的局间随机间隔 (gap_min, gap_max) 字符串（单位：分钟），无记录返回 ('1', '3')"""
    cfg = load_config()
    if "gap_min_val" in cfg or "gap_max_val" in cfg:
        lo = str(cfg.get("gap_min_val") or "0").strip()
        hi = str(cfg.get("gap_max_val") or "0").strip()
        return lo, hi
    return str(int(DEFAULT_GAP_MIN)), str(int(DEFAULT_GAP_MAX))


def save_gap(gap_min, gap_max):
    """持久化局间随机间隔（单位：分钟）"""
    cfg = load_config()
    lo = str(gap_min if gap_min is not None else "").strip()
    hi = str(gap_max if gap_max is not None else "").strip()
    cfg["gap_min_val"] = lo if lo else "0"
    cfg["gap_max_val"] = hi if hi else "0"
    cfg.pop("gap_sec_min", None)
    cfg.pop("gap_sec_max", None)
    cfg.pop("gap_min", None)
    cfg.pop("gap_max", None)
    return save_config(cfg)


def _get_saved_range(key_min, key_max, def_min, def_max):
    cfg = load_config()
    if key_min in cfg or key_max in cfg:
        lo = str(cfg.get(key_min) or "0").strip()
        hi = str(cfg.get(key_max) or "0").strip()
        return lo, hi
    return str(int(def_min)), str(int(def_max))


def _save_range(key_min, key_max, val_min, val_max):
    cfg = load_config()
    lo = str(val_min if val_min is not None else "").strip()
    hi = str(val_max if val_max is not None else "").strip()
    cfg[key_min] = lo if lo else "0"
    cfg[key_max] = hi if hi else "0"
    return save_config(cfg)


def get_saved_play_duration():
    """读取连续对局时长随机区间（单位：分钟），默认 ('40', '60')"""
    return _get_saved_range("play_min", "play_max", DEFAULT_PLAY_MIN, DEFAULT_PLAY_MAX)


def save_play_duration(play_min, play_max):
    """持久化连续对局时长随机区间（单位：分钟）"""
    return _save_range("play_min", "play_max", play_min, play_max)


def get_saved_rest_duration():
    """读取休息时长随机区间（单位：分钟），默认 ('5', '20')"""
    return _get_saved_range("rest_min", "rest_max", DEFAULT_REST_MIN, DEFAULT_REST_MAX)


def save_rest_duration(rest_min, rest_max):
    """持久化休息时长随机区间（单位：分钟）"""
    return _save_range("rest_min", "rest_max", rest_min, rest_max)


def get_saved_round_mode():
    """读取本地保存的局数模式（unlimited_free | custom），旧配置 unlimited_coin 自动迁移为 unlimited_free"""
    val = str(load_config().get("round_mode") or "").strip()
    return val if val in ("unlimited_free", "custom") else DEFAULT_ROUND_MODE


def save_round_mode(mode):
    """持久化局数模式"""
    cfg = load_config()
    cfg["round_mode"] = mode if mode in ("unlimited_free", "custom") else DEFAULT_ROUND_MODE
    return save_config(cfg)


def get_saved_theme_mode():
    """读取本地保存的界面主题（dark | light）"""
    val = str(load_config().get("theme") or "").strip()
    return val if val in ("dark", "light") else DEFAULT_THEME_MODE


def save_theme_mode(mode):
    """持久化界面主题"""
    cfg = load_config()
    cfg["theme"] = mode if mode in ("dark", "light") else DEFAULT_THEME_MODE
    return save_config(cfg)


def get_avatar_path(uid):
    """返回本地已缓存的圆形头像 PNG 路径，不存在则返回 None"""
    uid_s = str(uid or "").strip()
    if not uid_s or uid_s == "default":
        return None
    p = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.png")
    return p if os.path.isfile(p) else None


def _save_circle_avatar_png(src_path, dst_path, size=38):
    """使用 Windows GDI+ 将任意头像图片裁剪缩放为透明底圆形 PNG（零第三方依赖）"""
    if sys.platform != "win32":
        return False
    import ctypes
    gdip = ctypes.windll.gdiplus

    class GdiplusStartupInput(ctypes.Structure):
        _fields_ = [
            ("GdiplusVersion", ctypes.c_uint32),
            ("DebugEventCallback", ctypes.c_void_p),
            ("SuppressBackgroundThread", ctypes.c_int),
            ("SuppressExternalCodecs", ctypes.c_int),
        ]

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_uint8 * 8)]

    png_clsid = GUID(0x557CF406, 0x1A04, 0x11D3, (ctypes.c_uint8 * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))
    token = ctypes.c_ulonglong()
    si = GdiplusStartupInput(1, None, 0, 0)
    if gdip.GdiplusStartup(ctypes.byref(token), ctypes.byref(si), None) != 0:
        return False
    src_img = ctypes.c_void_p()
    dst_bmp = ctypes.c_void_p()
    gfx = ctypes.c_void_p()
    path = ctypes.c_void_p()
    try:
        if gdip.GdipLoadImageFromFile(ctypes.c_wchar_p(src_path), ctypes.byref(src_img)) != 0:
            return False
        if gdip.GdipCreateBitmapFromScan0(size, size, 0, 0x26200A, None, ctypes.byref(dst_bmp)) != 0:
            return False
        if gdip.GdipGetImageGraphicsContext(dst_bmp, ctypes.byref(gfx)) != 0:
            return False
        gdip.GdipGraphicsClear(gfx, ctypes.c_uint32(0x00000000))
        gdip.GdipSetSmoothingMode(gfx, 4)
        gdip.GdipSetInterpolationMode(gfx, 7)
        gdip.GdipCreatePath(0, ctypes.byref(path))
        gdip.GdipAddPathEllipse(path, ctypes.c_float(0.5), ctypes.c_float(0.5),
                                ctypes.c_float(size - 1.0), ctypes.c_float(size - 1.0))
        gdip.GdipSetClipPath(gfx, path, 0)
        gdip.GdipDrawImageRectI(gfx, src_img, 0, 0, size, size)
        return gdip.GdipSaveImageToFile(dst_bmp, ctypes.c_wchar_p(dst_path), ctypes.byref(png_clsid), None) == 0
    finally:
        if path:
            gdip.GdipDeletePath(path)
        if gfx:
            gdip.GdipDeleteGraphics(gfx)
        if dst_bmp:
            gdip.GdipDisposeImage(dst_bmp)
        if src_img:
            gdip.GdipDisposeImage(src_img)
        gdip.GdiplusShutdown(token)


def fetch_and_save_avatar(uid, avt_url):
    """下载斗鱼用户头像并持久化为圆形 PNG 到 _cfg_attr("DATA_DIR", DATA_DIR)/avatars/<uid>.png"""
    uid_s = str(uid or "").strip()
    url_s = str(avt_url or "").strip()
    if not uid_s or uid_s == "default" or not url_s.startswith("http"):
        return None
    try:
        os.makedirs(_cfg_attr("AVATAR_DIR", AVATAR_DIR), exist_ok=True)
        dst_png = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.png")
        url_tag = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.url")
        if os.path.isfile(dst_png) and os.path.isfile(url_tag):
            with open(url_tag, "r", encoding="utf-8") as uf:
                if uf.read().strip() == url_s:
                    return dst_png
        import urllib.request
        raw_path = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.raw.jpg")
        req = urllib.request.Request(url_s, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp, open(raw_path, "wb") as rf:
            rf.write(resp.read())
        tmp_png = os.path.join(_cfg_attr("AVATAR_DIR", AVATAR_DIR), f"{uid_s}.tmp.png")
        if _save_circle_avatar_png(raw_path, tmp_png, size=38):
            os.replace(tmp_png, dst_png)
            with open(url_tag, "w", encoding="utf-8") as uf:
                uf.write(url_s)
        try:
            os.remove(raw_path)
        except Exception:
            pass
        if os.path.isfile(dst_png):
            _notify_stats_changed()
            return dst_png
    except Exception:
        pass
    return None


def get_saved_custom_rounds():
    """读取本地保存的自定义局数（正整数；无记录或无效返回空串，由 UI 占位符回退为 1）"""
    raw = str(load_config().get("custom_rounds") or "").strip()
    return raw if (raw.isdigit() and int(raw) >= 1) else ""


def save_custom_rounds(val):
    """持久化自定义局数（正整数，空串表示清空并回退默认 1）"""
    cfg = load_config()
    s = str(val or "").strip()
    if s.isdigit() and int(s) >= 1:
        cfg["custom_rounds"] = str(int(s))
    else:
        cfg.pop("custom_rounds", None)
    return save_config(cfg)


# ---------------- 今日收益与对局数据统计（账号隔离 + 跨日重置） ----------------
_STATS_SINKS = []


def add_stats_sink(fn):
    if fn not in _STATS_SINKS:
        _STATS_SINKS.append(fn)


def _notify_stats_changed():
    for fn in list(_STATS_SINKS):
        try:
            fn()
        except Exception:
            pass


_STATS_LOCK = threading.RLock()

REWARD_NAME_ALIASES = {
    "金币": "骑士币",
    "骑士币": "骑士币",
    "英雄碎片": "英雄碎片",
    "碎片": "英雄碎片",
    "装备宝箱": "装备宝箱",
    "宝箱": "装备宝箱",
    "陪伴印章": "陪伴印章",
    "印章": "陪伴印章",
    "鱼丸": "鱼丸",
    "个人额...": "个人额外亲密度buff",
    "个人额…": "个人额外亲密度buff",
    "个人额度": "个人额外亲密度buff",
    "个人额外亲密度": "个人额外亲密度buff",
    "个人额外亲密度buff": "个人额外亲密度buff",
}


def _norm_reward_num(val):
    """规范化奖励数量：排除布尔/NaN/Inf，整数保留 int，小数保留最多 2 位小数"""
    import math
    if isinstance(val, bool) or val is None:
        return 0
    try:
        raw = float(val)
    except Exception:
        return 0
    if not math.isfinite(raw):
        return 0
    f = round(raw, 2)
    if f <= 0:
        return 0
    return int(f) if f.is_integer() else f


def normalize_reward_name(name):
    """奖励名称归一化：统一别名（如 金币 -> 骑士币）并清理多余空白"""
    s = str(name or "").strip()
    if not s:
        return ""
    return REWARD_NAME_ALIASES.get(s, s)


def _today_str():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _load_stats_raw():
    try:
        if os.path.isfile(_cfg_attr("STATS_FILE", STATS_FILE)):
            with open(_cfg_attr("STATS_FILE", STATS_FILE), "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {"last_account": {"uid": "default", "nn": "未登录账号"}, "accounts": {}}


def _save_stats_raw(data):
    try:
        os.makedirs(_cfg_attr("DATA_DIR", DATA_DIR), exist_ok=True)
        tmp_path = _cfg_attr("STATS_FILE", STATS_FILE) + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, _cfg_attr("STATS_FILE", STATS_FILE))
        return True
    except Exception:
        return False


def _ensure_today_account(data, uid, nn=""):
    """确保指定账号处于今日统计周期；若跨日则归档旧数据并重置当日统计"""
    today = _cfg_attr("_today_str", _today_str)()
    uid_key = str(uid or "default").strip() or "default"
    accounts = data.setdefault("accounts", {})
    acc = accounts.get(uid_key)
    if acc and acc.get("date") != today:
        # 跨日自动归档旧数据到 logs/stats_archive_<date>.jsonl
        try:
            os.makedirs(_cfg_attr("LOGDIR", LOGDIR), exist_ok=True)
            arc_file = os.path.join(_cfg_attr("LOGDIR", LOGDIR), "stats_archive_%s.jsonl" % acc.get("date", "old"))
            with open(arc_file, "a", encoding="utf-8") as f:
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
    elif nn:
        acc["nn"] = nn
    return uid_key, acc


def set_current_account(uid, nn=""):
    """更新当前登录账号信息并检查跨日状态"""
    uid_key = str(uid or "").strip()
    if not uid_key:
        return
    with _STATS_LOCK:
        data = _load_stats_raw()
        _, acc = _ensure_today_account(data, uid_key, nn=nn)
        data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        _save_stats_raw(data)
    _notify_stats_changed()


def _build_stats_view(uid_key, acc, is_today=True):
    rbs = acc.get("rewards_by_source") or {}
    battle_r = {}
    daily_r = {}
    ach_r = {}
    _merge_rewards(battle_r, rbs.get("battle"))
    _merge_rewards(daily_r, rbs.get("daily_task"))
    _merge_rewards(ach_r, rbs.get("achievement"))
    total_r = {}
    for src_dict in (battle_r, daily_r, ach_r):
        _merge_rewards(total_r, src_dict)
    norm_battles = []
    for b in (acc.get("battles") or []):
        nb = dict(b)
        cr = {}
        _merge_rewards(cr, b.get("rewards"))
        nb["rewards"] = cr
        norm_battles.append(nb)
    return {
        "uid": uid_key,
        "nn": acc.get("nn") or uid_key,
        "date": acc.get("date"),
        "is_today": bool(is_today),
        "battle_count": len(norm_battles),
        "battles": norm_battles,
        "rewards_total": total_r,
        "rewards_by_source": {
            "battle": battle_r,
            "daily_task": daily_r,
            "achievement": ach_r,
        },
    }


def get_current_account_stats(uid=None):
    """获取当前（或指定）账号的今日完整统计数据，自动处理跨日重置"""
    with _STATS_LOCK:
        data = _load_stats_raw()
        last_acc = data.get("last_account") or {}
        uid_key = str(uid or last_acc.get("uid") or "default")
        nn = last_acc.get("nn") or ("未登录账号" if uid_key == "default" else uid_key)
        uid_key, acc = _ensure_today_account(data, uid_key, nn=nn)
        _save_stats_raw(data)
        return _build_stats_view(uid_key, acc, is_today=True)


def get_available_stats_dates(uid=None):
    """获取当前（或指定）账号可查看的统计日期列表（按倒序排列，始终包含今日）"""
    today = _cfg_attr("_today_str", _today_str)()
    dates = {today}
    with _STATS_LOCK:
        data = _load_stats_raw()
        last_acc = data.get("last_account") or {}
        uid_key = str(uid or last_acc.get("uid") or "default")
        nn = last_acc.get("nn") or ("未登录账号" if uid_key == "default" else uid_key)
        uid_key, _ = _ensure_today_account(data, uid_key, nn=nn)
        _save_stats_raw(data)
        try:
            if os.path.isdir(_cfg_attr("LOGDIR", LOGDIR)):
                for fn in os.listdir(_cfg_attr("LOGDIR", LOGDIR)):
                    m = re.match(r"^stats_archive_(\d{4}-\d{2}-\d{2})\.jsonl$", fn)
                    if not m:
                        continue
                    d_str = m.group(1)
                    p = os.path.join(_cfg_attr("LOGDIR", LOGDIR), fn)
                    try:
                        with open(p, "r", encoding="utf-8") as f:
                            for line in f:
                                line = line.strip()
                                if not line:
                                    continue
                                rec = json.loads(line)
                                if str(rec.get("uid") or "default") == uid_key:
                                    dates.add(d_str)
                                    break
                    except Exception:
                        continue
        except Exception:
            pass
    return sorted(dates, reverse=True)


def get_account_stats_by_date(date_str=None, uid=None):
    """按日期获取统计数据；若为今日或空则实时返回当日统计，否则从归档读取并合并"""
    today = _cfg_attr("_today_str", _today_str)()
    d_str = str(date_str or "").strip() or today
    if d_str == today:
        return get_current_account_stats(uid=uid)
    with _STATS_LOCK:
        data = _load_stats_raw()
        last_acc = data.get("last_account") or {}
        uid_key = str(uid or last_acc.get("uid") or "default")
        nn = last_acc.get("nn") or ("未登录账号" if uid_key == "default" else uid_key)
        merged_acc = {
            "date": d_str,
            "nn": nn,
            "battles": [],
            "rewards_by_source": {"battle": {}, "daily_task": {}, "achievement": {}},
        }
        arc_file = os.path.join(_cfg_attr("LOGDIR", LOGDIR), "stats_archive_%s.jsonl" % d_str)
        if os.path.isfile(arc_file):
            try:
                with open(arc_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        rec = json.loads(line)
                        if str(rec.get("uid") or "default") != uid_key:
                            continue
                        if rec.get("nn"):
                            merged_acc["nn"] = rec.get("nn")
                        merged_acc["battles"].extend(rec.get("battles") or [])
                        rbs = rec.get("rewards_by_source") or {}
                        for src_k in ("battle", "daily_task", "achievement"):
                            _merge_rewards(merged_acc["rewards_by_source"][src_k], rbs.get(src_k))
            except Exception:
                pass
        return _build_stats_view(uid_key, merged_acc, is_today=False)


def _merge_rewards(dst, src):
    for k, v in (src or {}).items():
        name = normalize_reward_name(k)
        try:
            amt = _norm_reward_num(v)
        except Exception:
            continue
        if name and amt > 0:
            dst[name] = _norm_reward_num((dst.get(name, 0) or 0) + amt)


def format_rewards(rewards_dict):
    """将奖励字典格式化为可读字符串，如 '骑士币 ×500, 个人额外亲密度 ×0.4'"""
    norm = {}
    _merge_rewards(norm, rewards_dict)
    items = [(k, _norm_reward_num(v)) for k, v in norm.items() if _norm_reward_num(v) > 0]
    if not items:
        return "无"
    return ", ".join("%s ×%s" % (k, ("%d" % v if isinstance(v, int) else "%g" % v)) for k, v in items)


def record_battle_stats(uid, nn, start_ts, duration_sec, config_label, rewards=None, victory=False):
    """Hook A：记录单局对局明细并累加对局结算奖励"""
    with _STATS_LOCK:
        data = _load_stats_raw()
        uid_key, acc = _ensure_today_account(data, uid or (data.get("last_account") or {}).get("uid"), nn=nn)
        if uid_key != "default":
            data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        clean_rewards = {}
        _merge_rewards(clean_rewards, rewards)
        start_str = datetime.datetime.fromtimestamp(start_ts).strftime("%H:%M:%S")
        acc.setdefault("battles", []).append({
            "start_time": start_str,
            "duration_sec": max(0, int(round(duration_sec))),
            "config": str(config_label or "默认配置"),
            "rewards": clean_rewards,
            "victory": bool(victory),
        })
        rbs = acc.setdefault("rewards_by_source", {"battle": {}, "daily_task": {}, "achievement": {}})
        _merge_rewards(rbs.setdefault("battle", {}), clean_rewards)
        _save_stats_raw(data)
    _notify_stats_changed()


def record_source_rewards(uid, nn, source, rewards):
    """Hook B/C：累加每日任务(daily_task)或图鉴(achievement)来源的奖励"""
    if source not in ("battle", "daily_task", "achievement") or not rewards:
        return
    with _STATS_LOCK:
        data = _load_stats_raw()
        uid_key, acc = _ensure_today_account(data, uid or (data.get("last_account") or {}).get("uid"), nn=nn)
        if uid_key != "default":
            data["last_account"] = {"uid": uid_key, "nn": acc.get("nn") or uid_key}
        rbs = acc.setdefault("rewards_by_source", {"battle": {}, "daily_task": {}, "achievement": {}})
        _merge_rewards(rbs.setdefault(source, {}), rewards)
        _save_stats_raw(data)
    _notify_stats_changed()


