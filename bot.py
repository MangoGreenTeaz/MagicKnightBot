# -*- coding: utf-8 -*-
"""
斗鱼「魔法骑士」H5 小游戏自动挂机 bot
====================================
原理：
  1. Playwright 持久化 Chrome 直接打开游戏面板页
     https://www.douyu.com/pages/vibe-lab-act202608-game/home?rid=<房间号>
  2. 点击「开始游戏」（DOM 按钮）
  3. 向页面注入 JS bot：读取 Cocos 引擎运行时状态（fight/player/enemy/dropProp），
     直接写 keyboardInput.dir 实现走位（躲怪 + 吸经验宝石）
  4. 升级弹窗(fightUpLevel)自动选中间技能卡；死亡/结算等弹窗自动点确认
  5. 一局结束后自动开下一局；全程状态落盘到 logs/*.jsonl

用法：
  python bot.py                    # 默认挂机，直到手动 Ctrl+C 或免费次数用尽
  python bot.py --rounds 3         # 只打 3 局
  python bot.py --rid 84452        # 指定房间号
  python bot.py --no-move          # 只开局不走位（对照用）
  python bot.py --god              # 无敌模式（真实免伤，血条不掉）
"""
import os
import re
import sys
import json
import time
import threading
import traceback
import random
import shutil
import argparse
import datetime
import tempfile
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeoutError

ROOT = os.path.dirname(os.path.abspath(__file__))
IS_FROZEN = getattr(sys, "frozen", False)          # PyInstaller 打包后为 True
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


# 数据目录：优先放到 exe 旁边（便于查看 logs / 迁移 chrome_profile），
# 不可写时（如装在 Program Files）回退到 %LOCALAPPDATA%\MagicKnight
DATA_DIR = APP_DIR if _writable(APP_DIR) else os.path.join(
    os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "MagicKnight")
PROFILE = os.path.join(DATA_DIR, "chrome_profile")
LOGDIR = os.path.join(DATA_DIR, "logs")


import threading
_DRIVER_LOCK = threading.Lock()


def ensure_playwright_driver():
    """打包版首次启动时按需解压 LZMA 压缩的 Playwright 驱动至 DATA_DIR/_pw_driver"""
    if not IS_FROZEN:
        return
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return
    arc_path = os.path.join(meipass, "driver.tar.xz")
    if not os.path.isfile(arc_path):
        return

    import tarfile
    import lzma
    import playwright._impl._driver as pw_drv
    import playwright._impl.transport as pw_tr

    with _DRIVER_LOCK:
        cur_tag = "%d" % os.path.getsize(arc_path)
        drv_dir = os.path.join(DATA_DIR, "_pw_driver_%s" % cur_tag)
        node_exe = os.path.join(drv_dir, "node.exe")
        cli_js = os.path.join(drv_dir, "package", "cli.js")
        tag_file = os.path.join(drv_dir, ".ready_tag")

        ready = (
            os.path.isfile(node_exe)
            and os.path.isfile(cli_js)
            and os.path.isfile(tag_file)
        )
        if not ready:
            tmp_dir = os.path.join(DATA_DIR, "_pw_driver_tmp_%d" % os.getpid())
            shutil.rmtree(tmp_dir, ignore_errors=True)
            os.makedirs(tmp_dir, exist_ok=True)
            with lzma.open(arc_path, "rb") as xf:
                with tarfile.open(fileobj=xf, mode="r:*") as tf:
                    tf.extractall(tmp_dir)
            with open(os.path.join(tmp_dir, ".ready_tag"), "w", encoding="utf-8") as tf:
                tf.write(cur_tag)
            try:
                if os.path.isdir(drv_dir):
                    shutil.rmtree(drv_dir, ignore_errors=True)
                os.replace(tmp_dir, drv_dir)
            except OSError:
                os.makedirs(drv_dir, exist_ok=True)
                shutil.copytree(tmp_dir, drv_dir, dirs_exist_ok=True)
                shutil.rmtree(tmp_dir, ignore_errors=True)

        os.environ["PLAYWRIGHT_NODEJS_PATH"] = node_exe
        pw_drv.compute_driver_executable = lambda: (node_exe, cli_js)
        pw_tr.compute_driver_executable = lambda: (node_exe, cli_js)
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
STATS_FILE = os.path.join(DATA_DIR, "daily_stats.json")
DEFAULT_RID = 84452
DEFAULT_SKILL_STRATEGY = "default"       # default | weekly_achievement
DEFAULT_HERO_STRATEGY = "default"        # default | achievement_priority
DEFAULT_COMBAT_MODE = "limit_dmg"        # limit_dmg | god
DEFAULT_AUTO_CLAIM_DAILY = True
DEFAULT_AUTO_CLAIM_ACH = True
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
    """读取本地持久化配置（DATA_DIR/config.json）"""
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def save_config(cfg):
    """写入本地持久化配置（DATA_DIR/config.json）"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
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
    return val if val in ("default", "weekly_achievement") else DEFAULT_SKILL_STRATEGY


def save_skill_strategy(strategy):
    """持久化技能选择策略"""
    cfg = load_config()
    cfg["skill_strategy"] = strategy if strategy in ("default", "weekly_achievement") else DEFAULT_SKILL_STRATEGY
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


def get_saved_auto_claim_ach():
    """读取本地保存的「自动领取图鉴奖励」开关（默认 True）"""
    val = load_config().get("auto_claim_ach")
    return bool(val) if isinstance(val, bool) else DEFAULT_AUTO_CLAIM_ACH


def save_auto_claim_ach(enabled):
    """持久化「自动领取图鉴奖励」开关"""
    cfg = load_config()
    cfg["auto_claim_ach"] = bool(enabled)
    return save_config(cfg)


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
    p = os.path.join(AVATAR_DIR, f"{uid_s}.png")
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
    """下载斗鱼用户头像并持久化为圆形 PNG 到 DATA_DIR/avatars/<uid>.png"""
    uid_s = str(uid or "").strip()
    url_s = str(avt_url or "").strip()
    if not uid_s or uid_s == "default" or not url_s.startswith("http"):
        return None
    try:
        os.makedirs(AVATAR_DIR, exist_ok=True)
        dst_png = os.path.join(AVATAR_DIR, f"{uid_s}.png")
        url_tag = os.path.join(AVATAR_DIR, f"{uid_s}.url")
        if os.path.isfile(dst_png) and os.path.isfile(url_tag):
            with open(url_tag, "r", encoding="utf-8") as uf:
                if uf.read().strip() == url_s:
                    return dst_png
        import urllib.request
        raw_path = os.path.join(AVATAR_DIR, f"{uid_s}.raw.jpg")
        req = urllib.request.Request(url_s, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp, open(raw_path, "wb") as rf:
            rf.write(resp.read())
        tmp_png = os.path.join(AVATAR_DIR, f"{uid_s}.tmp.png")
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
        if os.path.isfile(STATS_FILE):
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {"last_account": {"uid": "default", "nn": "未登录账号"}, "accounts": {}}


def _save_stats_raw(data):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp_path = STATS_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, STATS_FILE)
        return True
    except Exception:
        return False


def _ensure_today_account(data, uid, nn=""):
    """确保指定账号处于今日统计周期；若跨日则归档旧数据并重置当日统计"""
    today = _today_str()
    uid_key = str(uid or "default").strip() or "default"
    accounts = data.setdefault("accounts", {})
    acc = accounts.get(uid_key)
    if acc and acc.get("date") != today:
        # 跨日自动归档旧数据到 logs/stats_archive_<date>.jsonl
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            arc_file = os.path.join(LOGDIR, "stats_archive_%s.jsonl" % acc.get("date", "old"))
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
    today = _today_str()
    dates = {today}
    with _STATS_LOCK:
        data = _load_stats_raw()
        last_acc = data.get("last_account") or {}
        uid_key = str(uid or last_acc.get("uid") or "default")
        nn = last_acc.get("nn") or ("未登录账号" if uid_key == "default" else uid_key)
        uid_key, _ = _ensure_today_account(data, uid_key, nn=nn)
        _save_stats_raw(data)
        try:
            if os.path.isdir(LOGDIR):
                for fn in os.listdir(LOGDIR):
                    m = re.match(r"^stats_archive_(\d{4}-\d{2}-\d{2})\.jsonl$", fn)
                    if not m:
                        continue
                    d_str = m.group(1)
                    p = os.path.join(LOGDIR, fn)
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
    today = _today_str()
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
        arc_file = os.path.join(LOGDIR, "stats_archive_%s.jsonl" % d_str)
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


def verify_room(rid, timeout=8):
    """调用斗鱼公开接口核验直播间是否存在且状态正常。

    返回 (ok: bool, detail: str)：通过时 detail 为房间标题（可能为空），失败时为错误原因。
    """
    import urllib.request
    import urllib.error

    s = str(rid or "").strip()
    if not s or not s.isdigit() or int(s) <= 0:
        return False, "房间号格式无效，请输入纯数字房间号"
    url = "https://open.douyucdn.cn/api/RoomApi/room/%s" % s
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    log("[网络请求] GET %s (timeout=%ss)" % (url, timeout))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", "ignore")
        j = json.loads(raw)
        err_code = j.get("error") if isinstance(j, dict) else None
        log("[网络响应] %s -> HTTP=%s error=%s len=%d" % (url, status_code, err_code, len(raw)))
        if not isinstance(j, dict) or err_code != 0 or not isinstance(j.get("data"), dict):
            return False, "直播间不存在或状态异常，请检查房间号（%s）" % s
        data = j["data"]
        if not data.get("room_id"):
            return False, "直播间不存在，请检查房间号（%s）" % s
        return True, str(data.get("room_name") or "").strip()
    except urllib.error.HTTPError as e:
        log("[网络异常] GET %s -> HTTP %s: %s" % (url, e.code, e))
        if e.code == 404:
            return False, "直播间不存在，请检查房间号（%s）" % s
        return False, "直播间核验失败（HTTP %s），请稍后重试" % e.code
    except Exception as e:
        log("[网络异常] GET %s -> %s\n%s" % (url, e, traceback.format_exc().strip()))
        return False, "直播间核验失败（网络异常：%s）" % str(e)[:60]


def portable_marks(exe):
    """检测「便携改装版」Chrome（官方 Chrome / Edge 都不带这些）。

    典型是 RunningCheese Chrome 等集成了 **Chrome++（shuax/Bush2021 的 version.dll DLL 劫持）**
    的构建：Chrome++ 的便携化功能会**强制覆盖 data_dir / cache_dir**，把命令行里
    `--user-data-dir=<我们的 profile>` 改写成它自己的便携目录。若该目录已被用户
    日常浏览器实例占用，新进程会直接把请求转交给已有实例然后 **exit 0**，
    Playwright 侧表现为 `Target page, context or browser has been closed`。
    这类构建**无法做隔离 profile，也无法建立 CDP 连接**，只能尽量避开。
    """
    marks = []
    if not exe:
        return marks
    d = os.path.dirname(exe)
    if os.path.isfile(os.path.join(d, "version.dll")):
        marks.append("version.dll(Chrome++)")
    if os.path.isfile(os.path.join(d, "chrome++.ini")):
        marks.append("chrome++.ini")
    try:
        if os.path.isdir(os.path.join(os.path.dirname(d), "Data")):
            marks.append("..\\Data 便携目录")
    except Exception:
        pass
    return marks


def chrome_candidates():
    """按优先级列出候选浏览器：[{exe,label,marks,rank,prio}]（rank 越小越优先）

    0 = 官方 Chrome（无便携特征）
    1 = Microsoft Edge（Win10/11 自带，官方二进制，自动化兼容好）
    2 = 便携改装版（Chrome++ 等，最后才试）
    """
    raw = []
    seen = set()

    def add(p, prio):
        if not p:
            return
        try:
            p = os.path.abspath(p)
        except Exception:
            return
        if p.lower() in seen or not os.path.isfile(p):
            return
        seen.add(p.lower())
        raw.append((p, prio))

    env = os.environ.get("CHROME_PATH")
    if env:
        add(env, -1)                       # 用户显式指定 -> 最高优先
    try:
        import winreg
        for root, sub in ((winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
                          (winreg.HKEY_CURRENT_USER,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
                          (winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe")):
            try:
                with winreg.OpenKey(root, sub) as k:
                    add(winreg.QueryValue(k, None), 0)
            except Exception:
                pass
    except Exception:
        pass
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if not base:
            continue
        add(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"), 0)
        add(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"), 0)
    for name in ("chrome", "msedge"):
        add(shutil.which(name), 0)

    out = []
    for exe, prio in raw:
        marks = portable_marks(exe)
        is_edge = os.path.basename(exe).lower().startswith("msedge")
        rank = 2 if marks else (1 if is_edge else 0)
        label = "Edge" if is_edge else "Chrome"
        if marks:
            label += "（便携改装版：" + "、".join(marks) + "）"
        out.append({"exe": exe, "label": label, "marks": marks,
                    "rank": rank, "prio": prio})
    out.sort(key=lambda c: (c["rank"], c["prio"], c["exe"].lower()))
    return out


def find_chrome():
    """兼容旧接口：返回最优先的候选浏览器路径，找不到返回空串"""
    c = chrome_candidates()
    return c[0]["exe"] if c else ""


CHROME = find_chrome()


DESKTOP_WINDOW_SIZE = (516, 890)
DESKTOP_VIEWPORT = (500, 795)
DESKTOP_DEVICE_SCALE_FACTOR = 1


def get_canvas_box(page, selector="canvas"):
    """定位游戏主 <canvas>（或主容器）的 boundingBox，失败时回退至当前视口尺寸。"""
    try:
        loc = page.locator(selector).first
        box = loc.bounding_box()
        if box and box.get("width", 0) > 10 and box.get("height", 0) > 10:
            return box
    except Exception:
        pass
    vp = getattr(page, "viewport_size", None) or {
        "width": DESKTOP_VIEWPORT[0],
        "height": DESKTOP_VIEWPORT[1],
    }
    return {"x": 0.0, "y": 0.0, "width": float(vp["width"]), "height": float(vp["height"])}


def canvas_ratio_to_px(page, x_ratio, y_ratio, selector="canvas"):
    """将游戏画面内部相对比例 (0.0~1.0) 映射为桌面端页面绝对像素坐标（自动叠加 Canvas 左上角偏移）。"""
    box = get_canvas_box(page, selector=selector)
    xr = max(0.0, min(1.0, float(x_ratio)))
    yr = max(0.0, min(1.0, float(y_ratio)))
    px = box["x"] + box["width"] * xr
    py = box["y"] + box["height"] * yr
    return round(px, 1), round(py, 1)


def click_canvas_ratio(page, x_ratio, y_ratio, selector="canvas"):
    """基于游戏 <canvas> boundingBox() 相对比例执行桌面端鼠标点击。"""
    px, py = canvas_ratio_to_px(page, x_ratio, y_ratio, selector=selector)
    page.mouse.click(px, py)
    return px, py


def drag_canvas_ratio(page, x1_ratio, y1_ratio, x2_ratio, y2_ratio, steps=12, selector="canvas"):
    """基于游戏 <canvas> boundingBox() 相对比例执行桌面端鼠标拖拽/滑动。"""
    x1, y1 = canvas_ratio_to_px(page, x1_ratio, y1_ratio, selector=selector)
    x2, y2 = canvas_ratio_to_px(page, x2_ratio, y2_ratio, selector=selector)
    page.mouse.move(x1, y1)
    page.mouse.down()
    page.mouse.move(x2, y2, steps=max(2, int(steps)))
    page.mouse.up()
    return (x1, y1), (x2, y2)


def fit_desktop_viewport(page):
    """消除桌面端窄窗口下多余的横向滚动条，并返回页面与 Canvas 布局校验信息。"""
    try:
        return page.evaluate("""() => {
          const styleId = '__mk_desktop_fit__';
          let st = document.getElementById(styleId);
          if (!st) {
            st = document.createElement('style');
            st.id = styleId;
            st.textContent = [
              'html, body { margin: 0 !important; padding: 0 !important;',
              '  width: 100% !important; max-width: 100% !important;',
              '  overflow-x: hidden !important; }',
            ].join('\\n');
            (document.head || document.documentElement).appendChild(st);
          }
          const c = document.querySelector('canvas');
          const r = c ? c.getBoundingClientRect() : null;
          return {
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            scrollWidth: document.documentElement.scrollWidth,
            dpr: window.devicePixelRatio,
            canvas: r ? { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } : null,
          };
        }""")
    except Exception:
        return None


def launch_persistent(pw, user_data_dir, headless=False, viewport=DESKTOP_VIEWPORT,
                      window_size=DESKTOP_WINDOW_SIZE,
                      device_scale_factor=DESKTOP_DEVICE_SCALE_FACTOR,
                      no_viewport=True):
    """按候选顺序启动桌面端持久化浏览器（is_mobile=False, device_scale_factor=1），返回 (ctx, exe)。

    逐个候选尝试；每个候选重试 2 次（第一次失败通常是 profile 残留占用）。
    便携改装版会强制改写 user-data-dir，因此排到最后并在日志里给出提示。
    """
    cands = chrome_candidates()
    if not cands:
        raise RuntimeError("未检测到 Chrome/Edge，请先安装 Google Chrome")
    errs = []
    warned = set()
    for cand in cands:
        exe = cand["exe"]
        if cand["marks"] and exe not in warned:
            warned.add(exe)
            log("⚠️ 检测到便携改装版浏览器：%s" % exe)
            log("   （%s 会强制改写 user-data-dir，自动化经常启动即退出，已排到最后尝试）"
                % cand["label"])
        for attempt in range(2):
            try:
                args = [
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-timer-throttling",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding",
                    "--disable-features=CalculateNativeWinOcclusion",
                ]
                if device_scale_factor:
                    args.append("--force-device-scale-factor=%s" % device_scale_factor)
                if window_size:
                    args.append("--window-size=%d,%d" % (int(window_size[0]), int(window_size[1])))
                ctx_kw = dict(
                    user_data_dir=user_data_dir,
                    executable_path=exe,
                    headless=headless,
                    is_mobile=False,
                    args=args,
                    ignore_default_args=[
                        "--enable-automation",
                        "--start-maximized",
                        "--no-sandbox",
                        "--enable-unsafe-swiftshader",
                    ],
                )
                if no_viewport and not headless:
                    ctx_kw["no_viewport"] = True
                else:
                    ctx_kw["viewport"] = {"width": int(viewport[0]), "height": int(viewport[1])}
                    ctx_kw["device_scale_factor"] = device_scale_factor
                ctx = pw.chromium.launch_persistent_context(**ctx_kw)
                return ctx, exe
            except Exception as e:
                errs.append("%s -> %s" % (os.path.basename(exe), str(e).split("\n")[0][:90]))
                if attempt == 0:
                    log("  %s 启动失败，清理残留后重试：%s"
                        % (os.path.basename(exe), str(e).split("\n")[0][:70]))
                    kill_stale_chrome()
                    time.sleep(2)
    raise RuntimeError(
        "所有浏览器都启动失败（共试 %d 个）：\n  %s\n"
        "提示：若上表里有 RunningCheese 等「便携改装版 Chrome」（带 Chrome++ / version.dll），"
        "它会强制覆盖 user-data-dir，导致自动化无法启动 —— 请安装官方 Google Chrome，"
        "或改用系统自带的 Microsoft Edge。" % (len(cands), "\n  ".join(errs)))

# 技能体系硬上限（源码 SKILL_CONFIG 实测：maxLevel:6, maxActiveNum:5, maxPassiveNum:2）
MAX_SKILL_LEVEL = 6      # 单技能满级（卡片显示 MAX / 终极形态）
MAX_ACTIVE_NUM = 5       # 主动技能槽（武器）上限
MAX_PASSIVE_NUM = 2      # 被动技能槽上限

# ---------------- 注入的走位 bot ----------------
# 策略：出现即拾取（用户要求：经验宝石绿/红出现就立刻去吃，血瓶/磁铁同吃）
#   1) 找 800 内最近的掉落物(dropProp)作为目标，全力奔袭
#   2) 仅被贴身(<150)或近(<330)敌人威胁时叠加逃逸向量，避免撞怪掉血
#   3) 升级/其它弹窗打开（游戏暂停）时停走
MOVE_BOT_JS = r"""
(opt) => {
  if (window.__BOT__) clearInterval(window.__BOT__);
  const G = window.__BOT_STATE = {dir:{x:0,y:0}, battles:0, notes:[],
                                  bprev:{}, bullets:[], lastBulletScan:0,
                                  god: !!(opt && opt.god)};
  const find = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return;
      for(const c of n.components) if(pred(c)) r.push(c);
      for(const ch of (n.children||[])) w(ch); };
    const s=cc.director.getScene(); if(s) w(s); return r; };
  const getFight = () => find(c=>c.__classname__==='fight')[0] || null;
  window.__BOT_HELPERS = {find, getFight};

  window.__BOT__ = setInterval(() => {
    try {
      const f = getFight(); if (!f) { G.dir.x=0; G.dir.y=0; G.fight=false; return; }
      G.fight = true;
      // 弹窗（暂停）检测
      let popOpen = false;
      const s = cc.director.getScene();
      (function w(n){ if(!n || popOpen) return;
        if (n.name==='popupParent') {
          for (const c of n.children) if (c.activeInHierarchy && c.name!=='mask') popOpen = true;
          return;
        }
        for (const ch of n.children) w(ch);
      })(s);

      const now = Date.now();
      const pp = f.player.node.worldPosition;
      // 存活过滤（对齐游戏内判定：node 激活 + 未失败 + HP>0），
      // 否则对象池里已回收的敌人位置会残留，导致 bot 追着"幽灵怪"越跑越远
      const enemies = find(c=>c.__classname__==='enemy' && c.isInit).filter(e =>
        e.node && e.node.activeInHierarchy
        && !(e.state && e.state.lose)
        && !(e.data && typeof e.data.HP === 'number' && e.data.HP <= 0));
      // 精英 / Boss：源码判定为 data.bossLevel > 0（小 Boss），
      // >= spawn.finalBossLevel 为最终 Boss；isChallengeBoss 为挑战 Boss
      const isBossLike = (e) => (e.data && (e.data.bossLevel || 0) > 0)
                                || e.isChallengeBoss || !!e.finalBossDash;
      // ---- 敌方伤害弹道（实时抓取+躲避）----
      // 自动学习（每 ~100ms 扫描一次，跨帧缓存）：任何带 roleUid 且非玩家、
      // 非本体类的活动组件都视为敌方伤害实体（bulletItem/stonyItem/Boss 冲刺自动纳入）
      if (now - G.lastBulletScan > 100 || !G.bullets) {
        G.lastBulletScan = now;
        const SKIP_CLS = {'enemy':1, 'player':1, 'fight':1, 'dropProp':1,
                          'gameAnimation':1, 'animExt':1, 'colliderExt':1, 'rvo':1};
        const pUid2 = f.player.uid;
        const seenCls = G.threatSeen = G.threatSeen || {};
        const next = [];
        (function scan(n){ if(!n || !n.components) return;
          for (const c of n.components) {
            const cls = c.__classname__;
            if (!cls || SKIP_CLS[cls]) continue;
            if (!c.roleUid || c.roleUid === pUid2) continue;   // 我方实体忽略
            if (!c.node || !c.node.activeInHierarchy) continue;
            seenCls[cls] = (seenCls[cls] || 0) + 1;
            const q = c.node.worldPosition;
            next.push({uid:c.roleUid, cls:cls, x:q.x, y:q.y, node:c.node});
          }
          for (const ch of (n.children || [])) scan(ch);
        })(cc.director.getScene());
        G.bullets = next;
      }
      G.evBullets = G.bullets.length;
      // 敌弹逃逸向量：按"上一帧位置"算速度，对靠近玩家的弹做垂直切向规避
      let bx=0, by=0, bThreat=0;
      const prevMap = G.bprev;
      G.threats = [];                       // 实时弹道数据（供抓取落盘）
      for (const b of G.bullets) {
        const dx = b.x-pp.x, dy = b.y-pp.y, d = Math.hypot(dx,dy)||1;
        const pr = prevMap[b.uid];
        let vx=0, vy=0;
        if (pr) { vx = (b.x-pr.x)/0.12; vy = (b.y-pr.y)/0.12; }
        G.threats.push({cls:b.cls, x:Math.round(b.x), y:Math.round(b.y),
                        vx:Math.round(vx), vy:Math.round(vy),
                        d:Math.round(d)});
        if (d > 300) continue;
        // 来向接近判定（点积>0 → 朝向玩家）
        const closing = (vx*dx + vy*dy)/d > 40 || !pr;   // 无历史也当威胁（保守）
        if (!closing) continue;
        const w = (300-d)/300;
        // 切向规避：垂直弹道方向，取使玩家离开弹道的一侧
        const len = Math.hypot(vx,vy)||1;
        let tx=-vy/len, ty=vx/len;
        if (tx*dx + ty*dy < 0) { tx=-tx; ty=-ty; }
        bx += tx * w * w * 2.6; by += ty * w * w * 2.6;
        if (d < 260) bThreat = Math.max(bThreat, (260-d)/260);
      }
      G.bprev = {};
      for (const b of G.bullets) G.bprev[b.uid] = {x:b.x, y:b.y};

      // 本体排斥：挑战级大 Boss 强排斥；普通精英交给猎杀逻辑；
      // 普通小怪仅极端贴身(<90)轻排斥（用户：拾取经验优先于躲普通小怪）
      let ex=0, ey=0, nearEnemy=1e9;
      const elites = [];
      for (const e of enemies) {
        const p = e.node.worldPosition;
        const dx=pp.x-p.x, dy=pp.y-p.y, d=Math.hypot(dx,dy)||1;
        if (d < nearEnemy) nearEnemy = d;
        const isBoss = isBossLike(e);
        const isChal = e.isChallengeBoss;
        if (isBoss) elites.push(e);
        let k=0;
        if (isChal && d < 520) { k = 3.2 * (520-d)/520; }
        else if (!isBoss && d < 90) { k = 0.9 * (90-d)/90; }   // 普通小怪：贴着也优先捡经验
        else continue;
        ex += dx/d*k; ey += dy/d*k;
      }
      // ---- 掉落目标（分类独立，不互相短路）----
      // 分类依据 = 游戏内「带提示标签」的特殊掉落集合：
      //   dropBox/dropEquipBox/dropRoleChip/dropSkillChip/dropFireJet/healPotion/pickup
      // 优先级：宝箱(box/chest) > 稀有随机buff(磁铁pickup·火喷fireJet·血瓶healPotion·碎片chip)
      //         > 经验(exp1~3)/金币(gold)
      // ⚠️ 抽搐根因：玩家 moveSpeed 290~350，注入 tick 120ms -> 单帧位移 35~42 单位，
      //   比拾取判定半径还大。贴身时每帧都会冲过头再回头 -> 原地来回摆。
      //   对策：① 贴身死区 ② 卡住黑名单 ③ 软带降权 ④ 目标粘滞
      const drops = find(c=>c.__classname__==='dropProp' && c.isInit !== false);
      const dropTypes = G.dropTypes = G.dropTypes || {};
      const RE_CHEST = /box|chest/i;
      const RE_RARE  = /pickup|magnet|firejet|fire_jet|healpotion|heal_potion|chip|buff/i;
      const DZ = 40;                          // 贴身死区：进入即停手，交给游戏自身拾取
      const nearMap = G.nearMap = G.nearMap || {};
      const skipMap = G.skipMap = G.skipMap || {};
      // 卡住判定：贴到 70 以内 900ms 仍未消失 -> 认为该掉落捡不到，忽略 3 秒后再试
      const reachable = (type, x, y, d) => {
        const k = type + ':' + Math.round(x/60) + ',' + Math.round(y/60);
        if (skipMap[k] && now < skipMap[k]) return false;
        if (d > 70) { delete nearMap[k]; return true; }
        const s = nearMap[k] || (nearMap[k] = now);
        if (now - s > 900) { skipMap[k] = now + 3000; delete nearMap[k]; return false; }
        return true;
      };
      let cd=1e9, cx=0, cy=0;                 // 宝箱
      let rd=1e9, rx=0, ry=0;                 // 稀有（随机buff 类）
      let ggD=1e9, ggx=0, ggy=0;              // 经验/金币
      for (const dr of drops) {
        const p=dr.node.worldPosition;
        const ddx=p.x-pp.x, ddy=p.y-pp.y, d=Math.hypot(ddx,ddy);
        const t = String(dr.type || (dr.node && dr.node.name) || '?');
        dropTypes[t] = (dropTypes[t]||0) + 1;
        if (!(d > DZ)) continue;              // 贴身死区：不再推进
        const ux = ddx/d, uy = ddy/d;
        if (RE_CHEST.test(t)) {
          if (reachable('chest', p.x, p.y, d) && d < cd) { cd=d; cx=ux; cy=uy; }
        } else if (RE_RARE.test(t)) {
          if (reachable('rare', p.x, p.y, d) && d < rd) { rd=d; rx=ux; ry=uy; }
        } else {
          if (d < ggD) { ggD=d; ggx=ux; ggy=uy; }
        }
      }
      G.chest = cd < 1e9 ? Math.round(cd) : 0;
      G.rare  = rd < 1e9 ? Math.round(rd) : 0;
      G.buff  = G.rare;                       // 兼容旧字段名（GUI/日志）
      G.nearestDrop = ggD < 1e9 ? Math.round(ggD) : 0;
      if (Object.keys(skipMap).length > 300) {  // 防内存无限增长
        for (const k in skipMap) if (skipMap[k] < now) delete skipMap[k];
      }
      const hasChest = cd < 1e9, hasRare = rd < 1e9, hasExp = ggD < 1e9;
      // 软带降权：d>=180 全速，越近权重越低（配合死区，逼近过程不飘）
      const near = (d) => Math.min(1, d / 180);
      // 目标粘滞：同一目标 800ms 内锁定，避免两个等距目标来回切换
      const goalDir = (type, ux, uy, d) => {
        const gx0 = pp.x + ux*d, gy0 = pp.y + uy*d;
        const prev = G.goal;
        let g;
        if (prev && prev.type === type && now < prev.until
            && Math.hypot(prev.x - gx0, prev.y - gy0) < 240) g = prev;
        else { g = {type: type, x: gx0, y: gy0, until: now + 800}; G.goal = g; }
        const vx = g.x - pp.x, vy = g.y - pp.y, vd = Math.hypot(vx, vy) || 1;
        return {ux: vx/vd, uy: vy/vd, d: vd};
      };

      // ---- 精英猎杀向量：主动近身环绕输出清精英（仍受弹幕/贴脸保护优先）----
      let mdx=0, mdy=0, eliteMode=false, eliteD=1e9;
      if (elites.length && !popOpen) {
        let e0=null, ed=1e9;
        for (const e of elites) {
          const p=e.node.worldPosition;
          const d=Math.hypot(p.x-pp.x, p.y-pp.y)||1;
          if (d<ed) { ed=d; e0=p; }
        }
        if (e0) {
          eliteMode = true; eliteD = ed;
          const rx=pp.x-e0.x, ry=pp.y-e0.y;         // 背离精英方向
          const rd=Math.hypot(rx,ry)||1;
          const ux=rx/rd, uy=ry/rd;                 // 径向（向外）
          const tx=-uy, tyy=ux;                     // 切向
          if (ed > 300)      { mdx = -ux*1.6 + tx*0.8; mdy = -uy*1.6 + tyy*0.8; } // 靠近
          else if (ed < 170) { mdx = ux*1.8 + tx*0.6;  mdy = uy*1.8 + tyy*0.6; } // 退开
          else               { mdx = tx*2.0 - ux*0.25; mdy = tyy*2.0 - uy*0.25; } // 环绕输出
          if (bThreat > 0.42 || nearEnemy < 120) { mdx *= 0.3; mdy *= 0.3; }      // 紧急先撤
        }
      }
      G.eliteMode = eliteMode; G.eliteD = Math.round(eliteD);

      let dx, dy;
      if (G.god && !popOpen) {
        // ---- 无敌模式（v2）：不再无脑追小怪 ----
        // 规则：只主动找 精英/Boss(bossLevel>0)；其余时间专心吃经验/宝箱
        //  1) 场上有 Boss：螺旋逼近 -> 环绕输出（保持 130~240 的输出距离）
        //  2) 无 Boss：奔向最近的经验/血瓶掉落（不限距离，优先于任何走位）
        //  3) 宝箱永远最高优先
        let bx2=0, by2=0, bd=1e9, bosses=0;
        for (const e of enemies) {
          if (!isBossLike(e)) continue;
          bosses++;
          const p = e.node.worldPosition;
          const d = Math.hypot(p.x-pp.x, p.y-pp.y)||1;
          if (d < bd) { bd = d; bx2 = p.x; by2 = p.y; }
        }
        G.bosses = bosses; G.bossD = bd < 1e9 ? Math.round(bd) : 0;
        G.elites = bosses;
        dx = 0; dy = 0;
        if (bosses) {
          const rx = pp.x-bx2, ry = pp.y-by2, rd = Math.hypot(rx,ry)||1;
          const ux = rx/rd, uy = ry/rd;                 // 径向（背离 Boss）
          if (bd > 240)      { dx = -ux*1.8 - uy*0.9; dy = -uy*1.8 + ux*0.9; } // 螺旋逼近
          else if (bd < 130) { dx =  ux*1.3 - uy*0.7;  dy =  uy*1.3 + ux*0.7; } // 稍退防推挤
          else               { dx = -uy*1.6 - ux*0.2;  dy =  ux*1.6 - uy*0.2; } // 环绕输出
        }
        // 掉落物主动吃（分级 + 粘滞 + 近距衰减）：
        //   宝箱 > 稀有随机buff(磁铁/火喷/血瓶/碎片) > 经验/金币
        const gW = bosses ? 1.4 : 2.8;
        let hunt = 'idle';
        if (hasChest) {
          const g = goalDir('chest', cx, cy, cd), k = 2.6*near(g.d);
          dx += g.ux*k; dy += g.uy*k; hunt = 'chest';
        } else if (hasRare && rd < 1600) {
          const g = goalDir('rare', rx, ry, rd), k = gW*near(g.d);
          dx += g.ux*k; dy += g.uy*k; hunt = 'rare';
        } else if (hasExp && ggD < 4000) {
          const g = goalDir('exp', ggx, ggy, ggD), k = gW*near(g.d);
          dx += g.ux*k; dy += g.uy*k; hunt = 'exp';
        }
        if (bosses) hunt = 'boss+' + hunt;
        G.hunt = {enemies: enemies.length, nearest: Math.round(nearEnemy),
                  bosses: bosses, bossD: G.bossD,
                  chest: G.chest, rare: G.rare, exp: G.nearestDrop, target: hunt};
      }
      else if (popOpen) { dx=0; dy=0; }
      else if (bThreat > 0.42) {
        // 弹幕接近：侧移为主（伤害性技能必须躲）
        dx = bx*1.1 + ex*0.3; dy = by*1.1 + ey*0.3;
      }
      else if (eliteMode) {
        // 主动猎杀精英（解锁升级）
        dx = mdx + ex*0.2 + bx*0.3; dy = mdy + ey*0.2 + by*0.3;
      }
      else if (hasChest) {
        // 宝箱：最高优先（粘滞 + 近距衰减，避免贴身抽搐）
        const g = goalDir('chest', cx, cy, cd);
        dx = g.ux*3.0*near(g.d) + ex*0.3; dy = g.uy*3.0*near(g.d) + ey*0.3;
      }
      else if (hasRare && rd < 1600) {
        // 稀有随机buff（磁铁/火喷/血瓶/碎片）：专程去拿，优先级高于经验
        const g = goalDir('rare', rx, ry, rd);
        dx = g.ux*2.8*near(g.d) + ex*0.3 + bx*0.5;
        dy = g.uy*2.8*near(g.d) + ey*0.3 + by*0.5;
      }
      else if (hasExp && ggD < 1100) {
        // 经验/金币：优先于躲普通小怪，直接奔（近的贴脸也吃）
        const g = goalDir('exp', ggx, ggy, ggD);
        dx = g.ux*3.0*near(g.d) + ex*0.3 + bx*0.4;
        dy = g.uy*3.0*near(g.d) + ey*0.3 + by*0.4;
      } else {
        // 无目标：被大群围(<90)才轻规避，否则等待
        dx = ex + bx; dy = ey + by;
      }
      const m=Math.hypot(dx,dy);
      if (m>0.001) { G.dir.x=dx/m; G.dir.y=dy/m; } else { G.dir.x=0; G.dir.y=0; }
      if (f.keyboardInput) { f.keyboardInput.dir.x=G.dir.x; f.keyboardInput.dir.y=G.dir.y; }
      G.enemies=enemies.length; G.nearest=Math.round(nearEnemy);
      G.minute=f.minute;
      G.battleId=f.launchData && f.launchData.battleId;
      G.leftReviveNum=f.launchData && f.launchData.leftReviveNum;
    } catch(e) { G.err=String(e).slice(0,120); }
  }, 120);
  return 'ok';
}
"""

# ---------------- 注入的无敌模式 ----------------
# 机制（2026-09-09 逆向 player 原型链源码确认）：
#   setInvincible(t){ state.invincibleUntil = max(state.invincibleUntil||0, Date.now()+1000*t) }
#   isInvincible(){ return state.invincibleUntil > Date.now() }
#   setHP() 内首行判定：if (减血 && target.isInvincible()) return 0;   -> 伤害被完全吞掉
# 因此持续维持 state.invincibleUntil 即可真免伤（不是改血量，HP 条仍是正常数值）。
# 实测：5.5 分钟、敌人贴脸 8 距离，HP 恒定不掉，未死亡；可越过原本 4-5 分钟的暴毙点。
GOD_INTERVAL_MS = 300
GOD_MODE_JS = r"""
(opt) => {
  const on = !(opt && opt.god === false);
  if (window.__GOD_T__) { clearInterval(window.__GOD_T__); window.__GOD_T__ = null; }
  window.__GOD = null;
  if (!on) return 'off';
  const findFight = () => { let r=null; const w=n=>{ if(r||!n) return;
      for(const c of (n.components||[])) if(c.__classname__==='fight'){r=c;return;}
      for(const ch of (n.children||[])) w(ch); };
    w(cc.director.getScene()); return r; };
  const G = window.__GOD = {on:false, calls:0, hpMin:null, diedTicks:0, err:null};
  if (window.__GOD_T__) clearInterval(window.__GOD_T__);
  window.__GOD_T__ = setInterval(() => {
    try {
      const f = findFight(); if (!f || !f.player) return;
      const p = f.player;
      if (typeof p.setInvincible === 'function') p.setInvincible(60);
      else if (p.state) p.state.invincibleUntil = Date.now() + 60000;
      G.on = true; G.calls++;
      const hp = p.data && p.data.HP;
      if (typeof hp === 'number' && (G.hpMin === null || hp < G.hpMin)) G.hpMin = hp;
      if (p.state && p.state.lose) G.diedTicks++;
    } catch(e) { G.err = String(e).slice(0,120); }
  }, %d);
  return 'ok';
}
""" % GOD_INTERVAL_MS

# 限伤模式：每次受到的伤害固定为「总血量的 5%~10%」（随机），血量低于 20% 立刻回满。
# ⚠️ 关键机制（源码实测）：
#   setHP(target, opt, mode) 挂在**共享的 role 原型**上，由**攻击方**调用
#   （敌人打玩家展开为 enemy.setHP(player)），所以必须包装原型并判断 target === 玩家。
#   mode 省略时函数内部按阵营推断：this.group === target.group ? '+' : '-'。
#   伤害调用不传 value（默认 0），真实伤害在函数内部按 ATK/hurtPercent 算 ——
#   因此拦到伤害调用后直接塞一个 value（>0 会跳过内部 ATK 计算），即可精确控制伤害量。
LIMIT_DAMAGE_JS = r"""
(opt) => {
  const o = opt || {};
  const LO = 0.05, HI = 0.10, REFILL_BELOW = 0.20;
  const S = window.__LIMIT_DMG = window.__LIMIT_DMG ||
    {on: false, hits: 0, refills: 0, minRatio: 1, player: null, log: [], err: null};
  if (o.on === false) { S.on = false; S.player = null; return 'off'; }
  S.on = true;
  let fc = null;
  const w = n => { if (fc || !n) return;
    for (const c of (n.components || [])) if (c.__classname__ === 'fight') { fc = c; return; }
    for (const ch of (n.children || [])) w(ch); };
  const sc = cc.director.getScene(); if (sc) w(sc);
  if (!fc || !fc.player) return 'no player';
  S.player = fc.player;
  // ⚠️ setHP 由**攻击方**调用（敌人打玩家 = enemy.setHP(player)），而玩家/敌人/精英/Boss
  //    可能来自**不同的类**（各自原型上都有一份 setHP）。所以扫描整个场景，
  //    把每个「真正持有 setHP 的原型」都打上补丁（用 window.__LIMIT_PROTOS 记住已打的，避免重复）。
  const seen = window.__LIMIT_PROTOS = window.__LIMIT_PROTOS || [];
  let patched = 0;
  const scan = n => {
    if (!n) return;
    for (const c of (n.components || [])) {
      if (!c || typeof c.setHP !== 'function') continue;
      let pr = Object.getPrototypeOf(c), d = 0;
      while (pr && d < 6) {
        if (Object.prototype.hasOwnProperty.call(pr, 'setHP')) break;
        pr = Object.getPrototypeOf(pr); d++;
      }
      if (!pr || seen.indexOf(pr) >= 0) continue;
      seen.push(pr);
      const orig = pr.setHP;
      pr.setHP = function (target, e, i) {
        const st = window.__LIMIT_DMG;
        const self = st && st.on ? st.player : null;
        if (self && target === self && self.state && !self.state.lose
            && self.data && self.data.default) {
          let mode = i;
          if (!mode) mode = (this.group === target.group) ? '+' : '-';
          if (mode === '-') {
            const max = self.data.default.HP;
            if (max > 0) {
              const dmg = max * (LO + Math.random() * (HI - LO));
              st.hits++;
              if (st.log.length < 60)
                st.log.push({t: Date.now(), dmg: Math.round(dmg), hp0: Math.round(self.data.HP)});
              const r = orig.call(this, target, Object.assign({}, e, {value: dmg}), '-');
              const ratio = self.data.HP / max;
              if (ratio < st.minRatio) st.minRatio = ratio;
              if (ratio < REFILL_BELOW) {
                orig.call(this, target, {value: max}, '+');   // 低于 20% 立刻回满
                st.refills++;
              }
              return r;
            }
          }
        }
        return orig.apply(this, arguments);
      };
      patched++;
    }
    for (const ch of (n.children || [])) scan(ch);
  };
  scan(cc.director.getScene());
  S.protos = seen.length;
  S.playerCls = fc.player.__classname__ || '?';
  return patched ? ('patched+' + patched) : 'on';
}
"""

# 停服/活动公告浮层：它是**外层 H5 的 HTML 弹窗**（不是 Cocos 节点！），
# 所以 popupParent 那套完全看不到它 —— 它会盖住画布，导致「开始游戏」点不动、卡住不开下一把。
JS_NOTICE_INFO = r"""
() => {
  const c = document.querySelector('div[class*="index-module_container"]');
  if (!c) return null;
  const t = (c.innerText || '');
  if (!/公告|停服|升级维护|亲爱的玩家/.test(t)) return null;
  const b = c.querySelector('button[class*="index-module_close"]');
  return {len: t.length, hasClose: !!b, head: t.slice(0, 60)};
}
"""

JS_CLOSE_NOTICE = r"""
() => {
  // 类名带构建 hash，用子串匹配；先找公告容器内的关闭按钮
  const c = document.querySelector('div[class*="index-module_container"]');
  if (c) {
    const b = c.querySelector('button[class*="index-module_close"]')
           || [...c.querySelectorAll('button,div,span,i,a')].find(e => {
                const t = (e.innerText || '').trim();
                return t === '关闭' || /^[×✕✖]$/.test(t); });
    if (b) { try { b.click(); } catch (e) {} return 'clicked'; }
  }
  // 兜底：任何文字为「关闭」/× 的小按钮
  for (const b of document.querySelectorAll('button,div,span,i,a')) {
    const t = (b.innerText || '').trim();
    if (t !== '关闭' && !/^[×✕✖]$/.test(t)) continue;
    const r = b.getBoundingClientRect();
    if (r.width < 10 || r.height < 10 || r.width > 160) continue;
    try { b.click(); } catch (e) {}
    return 'fallback';
  }
  return 'none';
}
"""

# 节点世界坐标 -> 页面 CSS 坐标（同时返回当前窗口宽高，便于判断是否超出可视区域）
JS_WORLD_TO_CSS = r"""
(pos) => {
  const vis = cc.view.getVisibleSize();
  const canvas = document.querySelector('canvas');
  const r = canvas.getBoundingClientRect();
  return [r.left + pos.x / vis.width * r.width,
          r.top + (vis.height - pos.y) / vis.height * r.height,
          window.innerWidth || 0,
          window.innerHeight || 0];
}
"""

# 兜底：当按钮坐标超出可视区域或常规鼠标点击无效时，直接触发 Cocos cc.Button 点击事件
JS_COCOS_BTN_CLICK = r"""
(args) => {
  const s = cc.director.getScene(); let pp = null;
  (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;}
    for(const c of (n.children||[])) w(c); })(s);
  if (!pp) return 'no-pp';
  const pops = pp.children.filter(c=>c.activeInHierarchy);
  let node = pops.find(c=>c.name===args.popup) || pops[0];
  if (!node) return 'no-pop';
  let target = null;
  (function findBtn(n){
    if (target) return;
    if (n.name === args.btn && n.activeInHierarchy) {
      const btn = (n.components||[]).find(c=>c.__classname__==='cc.Button' || c instanceof cc.Button);
      if (btn) { target = {n, btn}; return; }
    }
    for (const c of (n.children||[])) findBtn(c);
  })(node);
  if (!target) return 'no-btn';
  const {n, btn} = target;
  if (btn.clickEvents && btn.clickEvents.length && cc.Component && cc.Component.EventHandler) {
    cc.Component.EventHandler.emitEvents(btn.clickEvents, {target: n, currentTarget: n});
  }
  if (typeof n.emit === 'function') n.emit('click', btn);
  return 'emitted';
}
"""

# 列出弹窗内全部按钮（含文字），由 Python 决策，避免误点付费项
JS_POPUP_TARGET = r"""
(args) => {
  const s = cc.director.getScene(); let pp = null;
  (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;}
    for(const c of n.children) w(c); })(s);
  if (!pp) return null;
  const pops = pp.children.filter(c=>c.activeInHierarchy);
  if (!pops.length) return null;
  let node = pops.find(c=>c.name===args.popup);
  if (!node) node = pops[0];
  if (args.child) {
    const dig=(n,d)=>{ if(!n.children||!n.children.length) return null;
      for(const c of n.children){ if(c.name===args.child && c.activeInHierarchy) return c;
        const r=dig(c,d+1); if(r) return r; } return null; };
    const ch = dig(node,0); if (ch) node = ch;
    const wp = node.worldPosition;
    return {buttons:[{name:node.name, wp:{x:wp.x,y:wp.y}, label:childLabel(node)}]};
  }
  const buttons = [];
  function childLabel(n){ let s='';
    (function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string;
      for(const c of (m.children||[])) w3(c);})(n); return s.trim(); }
  (function w2(n){
    const hasBtn=(n.components||[]).some(c=>c.__classname__==='cc.Button' || c instanceof cc.Button);
    if (hasBtn && n.activeInHierarchy) {
      const wp=n.worldPosition;
      buttons.push({name:n.name, wp:{x:wp.x,y:wp.y}, label:childLabel(n)});
    }
    for(const c of (n.children||[])) w2(c);
  })(node);
  return {buttons: buttons};
}
"""

JS_ACTIVE_POPUPS = r"""
() => {
  const s = cc.director.getScene(); let pp=null;
  (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;}
    for(const c of n.children) w(c); })(s);
  if (!pp) return [];
  return pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name);
}
"""

# 战斗内关键节点世界坐标（stopBtn/finalSkillButton/击杀金币/计时）
JS_HUD = r"""
() => {
  let fight=null;const w=n=>{if(fight)return;for(const c of(n.components||[]))
    if(c.__classname__==='fight'){fight=n;return;}
    for(const ch of(n.children||[]))w(ch);};w(cc.director.getScene());
  if(!fight) return null;
  const find=(name)=>{let r=null;(function w2(n){if(r)return;if(n.name===name){r=n;return;}
    for(const c of (n.children||[])) w2(c);})(fight);return r;};
  const labelStr=(n)=>{ if(!n) return ''; let s='';
    (function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string;
      for(const c of (m.children||[])) w3(c);})(n); return s.trim(); };
  const wp=(n)=>{ if(!n) return null; const p=n.worldPosition; return {x:p.x,y:p.y}; };
  return {
    stopBtn: wp(find('stopBtn')),
    finalSkillButton: wp(find('finalSkillButton')),
    finalSkillCount: labelStr(find('countBadge')),
    kills: labelStr(find('killCount')),
    gold: labelStr(find('goldCount')),
    timer: labelStr(find('secondLabel')),
    level: labelStr(find('levelLabel')),
  };
}
"""

JS_HAS_FIGHT = """() => {
  if (!window.cc || !cc.director.getScene) return false;
  let found = false;
  const w = (n) => { if (found || !n) return;
    for (const c of (n.components || [])) if (c.__classname__ === 'fight') { found = true; return; }
    for (const ch of (n.children || [])) w(ch); };
  const s = cc.director.getScene(); if (s) w(s);
  return found;
}"""

# 技能实时状态（技能档案抓取）：已拥有技能 + 本轮候选
JS_SKILLS_STATE = r"""
() => {
  let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
    if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);};
  w(cc.director.getScene());
  if(!fc) return null;
  return {active: (fc.serverActiveSkills||[]).map(a=>({type:a.skillType, name:a.skillName||null,
           level:a.level, num:a.num, max:a.max})),
          choices: (fc.serverSkillChoices||[]).map(c=>({type:c.skillType, num:c.num}))};
}
"""

# 升级弹窗三张候选卡的文字
JS_SKILL_CARDS = r"""
() => {
  const s = cc.director.getScene(); let pp = null;
  (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;}
    for(const c of n.children) w(c); })(s);
  if (!pp) return null;
  const pop = pp.children.find(c=>c.name==='fightUpLevel' && c.activeInHierarchy);
  if (!pop) return null;
  const textOf = (n) => { let t='';
    (function w2(m){ for(const c of (m.components||[])) if(typeof c.string==='string') t+=c.string;
      for(const c of (m.children||[])) w2(c); })(n); return t.trim(); };
  const bg = pop.getChildByName('bg');
  const cards = bg && bg.getChildByName('cards');
  if (!cards) return null;
  // 卡片等级状态（源码 fightUpLevel.renderLevelStatus）：
  //   statusNewNode 节点名 = 'new'  -> 新技能（level 0）
  //   statusMaxNode 节点名 = 'max'  -> level 已达 maxLevel-1（选后到 6 级）
  //   starNodes     节点名 = 'star0..starN' -> 点亮颗数 = level+1（level 1~4）
  const badgeOf = (n) => {
    let badge = null, stars = 0;
    (function w3(m){
      for (const c of (m.children||[])) {
        if (!c.activeInHierarchy) continue;
        if (c.name === 'new' || c.name === 'statusNew') badge = badge || 'new';
        else if (c.name === 'max' || c.name === 'statusMax') badge = 'max';
        else if (/^star-?\d+$/.test(c.name)) stars++;
        w3(c);
      }
    })(n);
    return {badge: badge, stars: stars};
  };
  const out = [];
  for (const card of ['skillCard0','skillCard1','skillCard2']) {
    const node = cards.getChildByName(card);
    if (node && node.activeInHierarchy) {
      const wp = node.worldPosition;
      const b = badgeOf(node);
      out.push({idx: parseInt(card.slice(-1), 10), text: textOf(node),
                max: b.badge === 'max', badge: b.badge, stars: b.stars,
                wp: {x: wp.x, y: wp.y}});
    }
  }
  return out;
}
"""

# 技能上下文：已有主动技能(名/等级) + 被动数量 + 本轮候选
# 用于把「卡片文本」映射到「该技能当前等级」——这是判定满级浪费/升6质变的关键
JS_CHOICES = r"""
() => {
  let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
    if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);};
  w(cc.director.getScene());
  if(!fc) return null;
  const actives = (fc.serverActiveSkills||[]).map(a=>({
    name: a.skillName || null, type: a.skillType, level: a.level || 0}));
  let passiveNum = 0;
  try { passiveNum = Object.keys(fc.player.passiveSkill||{}).length; } catch(e) {}
  const chs = (fc.serverSkillChoices||[]).map(c => ({
    type: c.skillType, num: c.num,
    have: actives.some(a=>a.type===c.skillType)}));
  return {choices: chs, actives: actives, passiveNum: passiveNum};
}
"""

JS_SNAPSHOT = r"""
() => {
  const G = window.__BOT_STATE || {};
  const f = window.__BOT_HELPERS && __BOT_HELPERS.getFight();
  const o = {ts: Date.now()/1000, enemies: G.enemies, nearest: G.nearest,
             nearestDrop: G.nearestDrop,
             minute: G.minute, battleId: G.battleId, leftReviveNum: G.leftReviveNum,
             dir: G.dir, popups: [], fight: !!f, threats: (G.threats||[]).slice(0,20),
             threatSeen: G.threatSeen ? Object.assign({}, G.threatSeen) : {},
             dropTypes: G.dropTypes ? Object.assign({}, G.dropTypes) : {},
             eliteMode: !!G.eliteMode, eliteD: G.eliteD, elites: G.elites,
             chest: G.chest, buff: G.buff, rare: G.rare,
             bosses: G.bosses, bossD: G.bossD, hunt: G.hunt};
  try {
    if (f) {
      const p = f.player.node.worldPosition;
      o.pos = [Math.round(p.x), Math.round(p.y)];
      o.hp = f.player.data ? f.player.data.HP : null;
      o.maxhp = (f.player.data && f.player.data.default) ? f.player.data.default.HP : null;
      try { o.inv = f.player.isInvincible ? f.player.isInvincible() : null; } catch(e) {}
      if (window.__GOD) o.god = {on: window.__GOD.on, calls: window.__GOD.calls,
                                 hpMin: window.__GOD.hpMin, died: window.__GOD.diedTicks};
      if (window.__LIMIT_DMG) o.limit = {on: window.__LIMIT_DMG.on,
                                         hits: window.__LIMIT_DMG.hits,
                                         refills: window.__LIMIT_DMG.refills,
                                         minRatio: window.__LIMIT_DMG.minRatio,
                                         protos: window.__LIMIT_DMG.protos};
      o.skills = f.activeSkills ? f.activeSkills.length : null;
      o.stage = f.launchData ? f.launchData.stage : null;
      // 经验条进度(0-100) 与 待处理升级轮（诊断 12 级卡升级问题）
      try {
        o.exp = f.expProgressBar ? Math.round((f.expProgressBar.progress || 0) * 100) : null;
      } catch(e) { o.exp = null; }
      try {
        o.upgradeRoundId = f.upgradeRoundId;
        o.skillChoiceRoundId = f.skillChoiceRoundId;
      } catch(e) {}
    }
    // 敌方/全弹道实体统计（bulletItem/stonyItem 疑似弹道，用于调试躲避）
    const find2 = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return;
        for(const c of n.components) if(pred(c)) r.push(c);
        for(const ch of (n.children||[])) w(ch); };
      const s=cc.director.getScene(); if(s) w(s); return r; };
    const bis = find2(c=>c.__classname__==='bulletItem');
    const sis = find2(c=>c.__classname__==='stonyItem');
    o.bullets = {bi: bis.length, si: sis.length};
    if (bis.length || sis.length) {
      const it = (bis[0] || sis[0]);
      const ch=[]; let e=it.node; while(e && ch.length<5){ ch.push(e.name); e=e.parent; }
      const fd={}; for(const k of Object.keys(it)){ if(k.startsWith('_')) continue;
        const v=it[k]; if(typeof v==='number'||typeof v==='boolean'||typeof v==='string') fd[k]=v; }
      const q=it.node.worldPosition;
      o.bulletSample = {cls: it.__classname__, chain: ch.join('>'),
                        pos:[Math.round(q.x),Math.round(q.y)], f: JSON.stringify(fd).slice(0,200)};
    }
    const s = cc.director.getScene(); let pp=null;
    (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;}
      for(const c of n.children) w(c); })(s);
    if (pp) o.popups = pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name);
  } catch(e) { o.err = String(e).slice(0,80); }
  return o;
}
"""

# 开始游戏按钮状态：免费 / 消耗体力 / 骑士币价格（免费次数用尽后显示 1000）
JS_START_INFO = r"""
() => {
  [...document.querySelectorAll('*')]
    .filter(e=>e.scrollHeight>e.clientHeight+50 && e.clientHeight>200)
    .forEach(e=>e.scrollTop=e.scrollHeight);
  const items = [...document.querySelectorAll('button,a')].filter(e=>
    /Action-module_item/.test(e.className||''));
  if (!items.length) return null;
  const btn = items.find(e => e.tagName === 'BUTTON') || items[items.length-1];
  const t = (btn.innerText||'').replace(/\s+/g,'');
  if (/免费/.test(t)) return {free: true};
  if (/体力/.test(t)) {
    const m = t.match(/(\d+)/);
    return {free: true, stamina: m ? parseInt(m[1], 10) : 1, text: t.slice(0,20)};
  }
  const m = t.match(/(\d+)/);
  if (m) return {free: false, cost: parseInt(m[1], 10), text: t.slice(0,20)};
  return {free: false, cost: 0, text: t.slice(0,20)};
}
"""

CLICK_START_JS = r"""
() => {
  [...document.querySelectorAll('*')]
    .filter(e=>e.scrollHeight>e.clientHeight+50 && e.clientHeight>200)
    .forEach(e=>e.scrollTop=e.scrollHeight);
  const items = [...document.querySelectorAll('button,a')].filter(e=>
    /Action-module_item/.test(e.className||''));
  const btn = items.find(e => e.tagName === 'BUTTON') || (items.length ? items[items.length-1] : null);
  if (!btn) return 'nf';
  btn.click();
  return 'ok';
}
"""


def ts():
    return datetime.datetime.now().strftime("%H:%M:%S")


# GUI / 外部日志订阅（线程安全：回调由调用方自行入队）
_LOG_SINKS = []
_SUMMARY_SINKS = []
_STATUS_SINKS = []


def log_exc(context, err):
    """记录带完整调用堆栈的异常详情"""
    tb = traceback.format_exc().strip()
    msg = "[异常详情] %s: %s" % (context, err)
    if tb and tb != "NoneType: None":
        msg += "\n" + tb
    log(msg)
    return msg


def add_log_sink(fn):
    if fn not in _LOG_SINKS:
        _LOG_SINKS.append(fn)


def add_summary_sink(fn):
    if fn not in _SUMMARY_SINKS:
        _SUMMARY_SINKS.append(fn)


def add_status_sink(fn):
    if fn not in _STATUS_SINKS:
        _STATUS_SINKS.append(fn)


def emit_status(text):
    """实时状态覆盖（如休息倒计时），不刷屏日志"""
    for fn in list(_STATUS_SINKS):
        try:
            fn(text)
        except Exception:
            pass


def log(*a):
    s = "[%s] %s" % (ts(), " ".join(str(x) for x in a))
    try:
        if sys.stdout is not None:      # 打包为窗口程序时 stdout 为 None
            print(s, flush=True)
    except Exception:
        pass
    for fn in list(_LOG_SINKS):
        try:
            fn(s)
        except Exception:
            pass


def log_summary(*a):
    """核心业务日志：同时输出到首页精简日志与完整调试日志"""
    s = "[%s] %s" % (ts(), " ".join(str(x) for x in a))
    try:
        if sys.stdout is not None:
            print(s, flush=True)
    except Exception:
        pass
    for fn in list(_LOG_SINKS):
        try:
            fn(s)
        except Exception:
            pass
    for fn in list(_SUMMARY_SINKS):
        try:
            fn(s)
        except Exception:
            pass


class MagicKnightBot:
    def __init__(self, rid=84452, rounds=0, headless=False, no_move=False, god=False,
                 gap_min=DEFAULT_GAP_MIN, gap_max=DEFAULT_GAP_MAX,
                 play_min=DEFAULT_PLAY_MIN, play_max=DEFAULT_PLAY_MAX,
                 rest_min=DEFAULT_REST_MIN, rest_max=DEFAULT_REST_MAX,
                 limit_dmg=False, skill_strategy="default",
                 hero_strategy="default",
                 auto_claim_daily=True, auto_claim_ach=True, round_mode=None):
        self.rid = int(rid)
        self.panel_url = ("https://www.douyu.com/pages/vibe-lab-act202608-game/home"
                          "?rid=%d&isAnchorSide=0" % self.rid)
        if round_mode in ("unlimited_free", "custom"):
            self.round_mode = round_mode
        elif round_mode == "unlimited_coin":
            self.round_mode = "unlimited_free"
        else:
            self.round_mode = "custom" if (rounds and int(rounds) > 0) else DEFAULT_ROUND_MODE
        if self.round_mode == "custom":
            self.rounds = max(1, int(rounds or DEFAULT_CUSTOM_ROUNDS))
        else:
            self.rounds = 0
        self.allow_coin = False  # 每日 30 体力制：骑士币不可购买开局次数，体力用完即止
        self.headless = headless
        self.no_move = no_move
        self.god = god
        self.limit_dmg = limit_dmg      # 限伤模式：伤害固定 5%~10% 总血量，<20% 回满
        self.skill_strategy = skill_strategy if skill_strategy in ("default", "weekly_achievement") else "default"
        self.active_skill_strategy = self.skill_strategy
        self.hero_strategy = hero_strategy if hero_strategy in ("default", "achievement_priority") else "default"
        self.current_hid = None
        self.current_hcid = None
        self.auto_claim_daily = bool(auto_claim_daily)
        self.auto_claim_ach = bool(auto_claim_ach)
        self._manual_claim_pending = False
        self._manual_claim_ach_pending = False
        self.weekly_skill_counts = {}   # {技能名: 本周累计达成次数}
        self.gap_min = max(0.0, float(gap_min if gap_min is not None else DEFAULT_GAP_MIN))   # 局间随机间隔下限（分钟）
        self.gap_max = max(0.0, float(gap_max if gap_max is not None else DEFAULT_GAP_MAX))   # 上限（分钟）；<=0 表示立即开下一把
        if self.gap_min > self.gap_max and self.gap_max > 0:
            self.gap_min, self.gap_max = self.gap_max, self.gap_min
        self.play_min = max(0.0, float(play_min if play_min is not None else DEFAULT_PLAY_MIN))  # 连续对局时长下限（分钟）
        self.play_max = max(0.0, float(play_max if play_max is not None else DEFAULT_PLAY_MAX))  # 连续对局时长上限（分钟）
        if self.play_min > self.play_max and self.play_max > 0:
            self.play_min, self.play_max = self.play_max, self.play_min
        self.rest_min = max(0.0, float(rest_min if rest_min is not None else DEFAULT_REST_MIN))  # 休息时长下限（分钟）
        self.rest_max = max(0.0, float(rest_max if rest_max is not None else DEFAULT_REST_MAX))  # 休息时长上限（分钟）
        if self.rest_min > self.rest_max and self.rest_max > 0:
            self.rest_min, self.rest_max = self.rest_max, self.rest_min
        self._cycle_start_ts = time.time()
        self._play_threshold_min = 0.0
        self._stop = False            # 强制停止：立即在所有检查点中止
        self._stop_after_round = False  # 本局完成后停止：对局中等待结算后退出，局间/休息立即退出
        os.makedirs(LOGDIR, exist_ok=True)

    def request_stop(self):
        self._stop = True

    def request_stop_after_round(self):
        self._stop_after_round = True

    def _reset_play_cycle(self):
        """重置连续对局计时并随机生成本轮连续对局时长阈值（分钟）"""
        self._cycle_start_ts = time.time()
        lo, hi = self.play_min, self.play_max
        if hi <= 0 and lo <= 0:
            self._play_threshold_min = 0.0
            return
        if hi <= 0:
            hi = lo
        if lo > hi:
            lo, hi = hi, lo
        self._play_threshold_min = random.uniform(lo, hi)
        log("防沉迷周期启动：本轮连续对局阈值 %.1f 分钟（区间 %g~%g 分钟）" % (self._play_threshold_min, lo, hi))

    def _should_rest(self):
        """检查累计连续对局时间是否达到本轮阈值（不中断进行中的对局，仅在局间/开局前判定）"""
        if self._play_threshold_min <= 0 or (self.rest_min <= 0 and self.rest_max <= 0):
            return False
        elapsed_min = (time.time() - self._cycle_start_ts) / 60.0
        return elapsed_min >= self._play_threshold_min

    def rest_break(self):
        """进入定时防沉迷休息状态，按区间随机生成休息时长并实时更新剩余倒计时"""
        r_lo, r_hi = self.rest_min, self.rest_max
        if r_hi <= 0 and r_lo <= 0:
            self._reset_play_cycle()
            return
        if r_hi <= 0:
            r_hi = r_lo
        if r_lo > r_hi:
            r_lo, r_hi = r_hi, r_lo
        rest_m = random.uniform(r_lo, r_hi)
        rest_s = rest_m * 60.0
        elapsed_min = (time.time() - self._cycle_start_ts) / 60.0
        log_summary("触发定时休息：已连续对局 %.1f 分钟，进入休息 %.1f 分钟（%g~%g 分钟）"
                    % (elapsed_min, rest_m, r_lo, r_hi))
        nxt = time.time() + rest_s
        last_log = 0.0
        try:
            while True:
                if self._stop or self._stop_after_round:
                    log("休息期间收到停止信号，退出")
                    return
                left = nxt - time.time()
                if left <= 0:
                    break
                sec_left = max(0, int(round(left)))
                mm, ss = divmod(sec_left, 60)
                emit_status("休息中 · 剩余 %d 分 %02d 秒" % (mm, ss))
                if time.time() - last_log >= 60:
                    log("休息中 · 剩余 %d 分 %02d 秒" % (mm, ss))
                    last_log = time.time()
                time.sleep(min(1.0, left))
        finally:
            emit_status("")
        if not self._stop:
            log_summary("定时休息结束，恢复挂机对局")
            self._reset_play_cycle()

    def round_gap(self):
        """一局结束后到下一局之间的随机等待（分钟）。

        未填 / 填 0 -> 立即开下一把。等待期间每秒检查停止信号与防沉迷阈值。
        """
        lo, hi = self.gap_min, self.gap_max
        if hi <= 0 and lo <= 0:
            log("随机间隔未设置 -> 立即开下一把")
            return
        if hi <= 0:                      # 只填了下限，按固定值处理
            hi = lo
        if lo > hi:
            lo, hi = hi, lo
        wait_s = random.uniform(lo, hi) * 60.0
        pretty = ("约 %d 秒" % round(wait_s)) if wait_s < 60 else \
                 ("约 %d 分 %02d 秒" % (int(wait_s // 60), int(wait_s % 60)))
        log("随机间隔 %g~%g 分钟 -> 本局等待 %s 后开下一把" % (lo, hi, pretty))
        nxt = time.time() + wait_s
        last_log = time.time()
        while True:
            left = nxt - time.time()
            if left <= 0:
                break
            if self._stop or self._stop_after_round:
                log("等待期间收到停止信号，退出")
                return
            if self._should_rest():
                log("局间等待期间达到连续对局时长阈值，提前结束等待并进入休息")
                return
            time.sleep(min(1.0, left))
            if time.time() - last_log >= 30:
                last_log = time.time()
                left = int(max(0, nxt - time.time()))
                log("  距下一把还有 %d 分 %02d 秒" % (left // 60, left % 60))
        if self._stop or self._stop_after_round:
            return
        log("等待结束，开始下一把")

    # ---------- 基础 ----------
    @staticmethod
    def _kill_stale_chrome():
        return kill_stale_chrome()

    def start_browser(self):
        if not CHROME:
            raise RuntimeError("未检测到 Chrome/Edge 浏览器，请先安装 Google Chrome，"
                               "或设置环境变量 CHROME_PATH 指向 chrome.exe")
        ensure_playwright_driver()
        self.pw = sync_playwright().start()
        self.ctx, exe = launch_persistent(self.pw, PROFILE, headless=self.headless)
        try:
            self.ctx.add_init_script("""(() => {
              try {
                Object.defineProperty(document, 'hidden', { get: () => false, configurable: true });
                Object.defineProperty(document, 'webkitHidden', { get: () => false, configurable: true });
                Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
                Object.defineProperty(document, 'webkitVisibilityState', { get: () => 'visible', configurable: true });
                const stopEvt = (e) => { try { e.stopImmediatePropagation(); } catch (_) {} };
                for (const ev of ['visibilitychange', 'webkitvisibilitychange', 'pagehide', 'blur', 'freeze']) {
                  window.addEventListener(ev, stopEvt, true);
                  document.addEventListener(ev, stopEvt, true);
                }
                document.hasFocus = () => true;
              } catch (_) {}
            })();""")
        except Exception:
            pass
        log("浏览器: %s" % exe)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.panel_state = {"body": ""}

        def on_resp(r):
            if "panelInfo" in r.url:
                try:
                    self.panel_state["body"] = r.text()[:200]
                    j = r.json()
                    d = (j or {}).get("data") or {}
                    self.coin = d.get("coin")
                    self.coin_at = time.time()
                    self.task_red_flag = d.get("taskRedFlag")
                    if d.get("uid"):
                        self.uid = str(int(d["uid"])) if isinstance(d["uid"], (int, float)) else str(d["uid"])
                        self.nn = str(d.get("nn") or self.uid)
                        set_current_account(self.uid, self.nn)
                        avt = d.get("avt")
                        if avt and not getattr(self, "_avatar_fetched_for", None) == (self.uid, avt):
                            self._avatar_fetched_for = (self.uid, avt)
                            import threading
                            threading.Thread(target=fetch_and_save_avatar, args=(self.uid, avt), daemon=True).start()
                    cg = d.get("curGameInfo") or {}
                    self.free_left = cg.get("leftDayFreeGameNum")
                    mh = d.get("mainHero") or {}
                    if mh.get("hid"):
                        self.current_hid = int(mh["hid"])
                    if mh.get("hcid"):
                        self.current_hcid = int(mh["hcid"])
                except Exception:
                    pass
        self.ctx.on("response", on_resp)
        self.coin = None
        self.coin_at = 0
        self.free_left = None
        self.task_red_flag = None
        self.uid = None
        self.nn = ""

    def stop(self):
        try:
            self.ctx.close()
        except Exception:
            pass
        try:
            self.pw.stop()
        except Exception:
            pass

    def open_panel(self):
        pg = self.page
        log("[关键步骤] 打开游戏面板: %s" % self.panel_url)
        pg.goto(self.panel_url, wait_until="domcontentloaded", timeout=60000)
        fit_desktop_viewport(pg)
        for i in range(40):
            time.sleep(2)
            try:
                if pg.evaluate("() => !!(window.cc && cc.director.getScene && cc.director.getScene())"):
                    break
            except Exception:
                pass
        else:
            raise RuntimeError("Cocos 引擎加载超时（未登录？网络？）")
        time.sleep(3)
        if not self.uid:
            for _ in range(3):
                try:
                    import urllib.parse
                    cookies = self.ctx.cookies()
                    ck_map = {c.get("name"): c.get("value") for c in (cookies or []) if c.get("name")}
                    ck_uid = str(ck_map.get("acf_uid") or "").strip()
                    ck_nn = urllib.parse.unquote(str(ck_map.get("acf_nickname") or ck_map.get("acf_username") or "")).strip()
                    if ck_uid:
                        self.uid = ck_uid
                        if ck_nn:
                            self.nn = ck_nn
                        set_current_account(self.uid, self.nn)
                        break
                except Exception:
                    pass
                time.sleep(1)
        try:
            body_txt = pg.evaluate("() => (document.body && document.body.innerText) || ''") or ""
        except Exception:
            body_txt = ""
        if "用户未登录" in body_txt or not self.uid:
            raise RuntimeError("斗鱼未登录或登录态已失效，请先点击「登录斗鱼」扫码登录")
        log("[状态变更] 面板就绪（uid=%s, nn=%s, free=%s, coin=%s）"
            % (self.uid, self.nn, self.free_left, self.coin))

    def dismiss_notice(self):
        """关掉外层 H5 的停服/活动公告浮层。

        ⚠️ 它是 HTML 弹窗（`div[class*=index-module_container]` + `button[class*=index-module_close]`），
        不是 Cocos 节点，所以 popupParent 那套逻辑看不到它；它会盖住画布让「开始游戏」点不动。
        """
        try:
            info = self.page.evaluate(JS_NOTICE_INFO)
            if not info:
                return False
            log("检测到公告弹窗（%s…），关闭它" % (info.get("head", "")[:28]))
            r = self.page.evaluate(JS_CLOSE_NOTICE)
            log("  关闭结果: %s" % r)
            time.sleep(0.8)
            return r != "none"
        except Exception as e:
            log("关闭公告失败:", str(e)[:80])
            return False

    def _close_task_modal(self):
        """安全关闭任务弹窗，确保恢复到主界面"""
        try:
            self.page.evaluate("""() => {
              for (const el of document.querySelectorAll('button,div,span,a')) {
                if ((el.innerText || '').trim() === '关闭') { el.click(); return true; }
              }
              return false;
            }""")
            time.sleep(0.4)
        except Exception:
            pass

    def _has_claimable_daily_rewards(self):
        """前置检测：查询 userTask/panelInfo 与红点状态，判断是否存在未领取的每日玩法奖励。
        返回 True(有或未知需检查) / False(明确无未领取奖励)。
        """
        try:
            res = self.page.evaluate("""async (rid) => {
              try {
                const r = await fetch(`/japi/revenuenc/web/acthero/userTask/panelInfo?rid=${rid}`, {credentials: 'include'});
                const j = await r.json();
                const data = (j && j.data) || {};
                const lists = [];
                if (data.accLoginTasks) lists.push(...Object.values(data.accLoginTasks));
                if (Array.isArray(data.dayTasks)) lists.push(...data.dayTasks);
                // taskType 2 为消费/送礼任务，其余(3=闯关,4=开局,5=签到)为免费玩法任务
                const claimable = lists.filter(t => t && t.taskStatus === 2 && t.taskType !== 2).length;
                return {ok: true, claimable, total: lists.length};
              } catch (e) {
                return {ok: false, err: String(e).slice(0, 60)};
              }
            }""", self.rid)
            if res and res.get("ok") and res.get("total", 0) > 0:
                if res.get("claimable", 0) == 0 and self.task_red_flag != 1:
                    return False
                return True
        except Exception:
            pass
        if self.task_red_flag == 0:
            return False
        return True

    def _get_ctn(self):
        """从浏览器上下文 Cookie 读取斗鱼 CSRF 令牌（acf_ccn / acf_ctn）"""
        try:
            ck = {c.get("name"): c.get("value") for c in (self.ctx.cookies("https://www.douyu.com") or []) if c.get("name")}
            val = ck.get("acf_ccn") or ck.get("acf_ctn") or ""
            if val:
                return str(val)
        except Exception:
            pass
        return ""

    def _claim_daily_tasks_silent(self, manual=False):
        """静默调用 userTask/panelInfo + userTask/receiveAward 领取已完成任务，返回 (ok, count, rewards_dict)"""
        ctn = self._get_ctn()
        if not self.uid or not ctn:
            return False, 0, {}
        try:
            res = self.page.evaluate("""async ({uid, rid, ctn}) => {
              try {
                const pr = await fetch(`/japi/revenuenc/web/acthero/userTask/panelInfo?rid=${rid}&uid=${uid}`, {credentials: 'include'});
                const pj = await pr.json();
                if (!pj || pj.error !== 0 || !pj.data) return {ok: false, reason: 'panel_err'};
                const todoIds = [];
                const seen = new Set();
                const scan = (obj) => {
                  if (!obj || typeof obj !== 'object') return;
                  if (Array.isArray(obj)) { obj.forEach(scan); return; }
                  if (obj.taskId !== undefined && Number(obj.taskStatus) === 2) {
                    const tid = String(Math.round(Number(obj.taskId)));
                    // 兜底跳过大额消费/充值类任务（type===2 且 total>=1000）
                    const isPay = (Number(obj.type) === 2 || Number(obj.taskType) === 2) && Number(obj.total || 0) >= 1000;
                    if (!isPay && !seen.has(tid)) {
                      seen.add(tid);
                      todoIds.push(tid);
                    }
                    return;
                  }
                  for (const v of Object.values(obj)) scan(v);
                };
                scan(pj.data);
                if (!todoIds.length) return {ok: true, claimed: 0, rewards: {}};
                const rewards = {};
                let claimed = 0;
                for (let idx = 0; idx < todoIds.length; idx++) {
                  const tid = todoIds[idx];
                  if (idx > 0) await new Promise(rs => setTimeout(rs, 60));
                  const body = `ctn=${encodeURIComponent(ctn)}&rid=${rid}&uid=${uid}&taskId=${tid}`;
                  const rr = await fetch('/japi/revenuenc/web/acthero/userTask/receiveAward', {
                    method: 'POST',
                    credentials: 'include',
                    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                    body,
                  });
                  const rj = await rr.json();
                  if (rj && rj.error === 0) {
                    claimed += 1;
                    const lst = (rj.data && Array.isArray(rj.data.list)) ? rj.data.list : (Array.isArray(rj.data) ? rj.data : []);
                    for (const aw of lst) {
                      const nm = String(aw.awardName || '').trim();
                      const num = Math.round(Number(aw.awardNumShow || aw.awardNum || 0));
                      if (nm && num > 0) rewards[nm] = (rewards[nm] || 0) + num;
                    }
                  }
                }
                return {ok: true, claimed, rewards};
              } catch (e) {
                return {ok: false, reason: String(e)};
              }
            }""", {"uid": self.uid, "rid": self.rid, "ctn": ctn})
            if res and res.get("ok"):
                cnt = int(res.get("claimed") or 0)
                r_dict = {}
                _merge_rewards(r_dict, res.get("rewards"))
                if cnt > 0:
                    self.task_red_flag = 0
                    if r_dict:
                        record_source_rewards(self.uid, self.nn, "daily_task", r_dict)
                    rew_txt = format_rewards(r_dict) if r_dict else ("共 %d 项" % cnt)
                    log("任务静默领奖完成（共 %d 项：%s）" % (cnt, rew_txt))
                    log_summary("%s领取任务奖励：%s" % ("手动" if manual else "自动", rew_txt))
                else:
                    log("当前无未领取的任务奖励")
                return True, cnt, r_dict
        except Exception:
            pass
        return False, 0, {}

    def claim_daily_tasks(self, timeout=15, manual=False):
        """前置检测 + 自动/手动共用：优先静默接口领取所有已完成免费任务奖励，失败时回退弹窗点击"""
        pg = self.page
        deadline = time.time() + max(5, float(timeout))
        if not self._has_claimable_daily_rewards():
            log("当前无未领取的任务奖励")
            return 0
        ok_s, cnt_s, r_s = self._claim_daily_tasks_silent(manual=manual)
        if ok_s:
            return cnt_s
        try:
            task_btn = pg.locator("button:has-text('任务')").first
            if not task_btn.count() or not task_btn.is_visible():
                log("当前界面未找到任务入口，跳过任务奖励检测")
                return 0
            task_btn.click(timeout=5000)
            time.sleep(1.2)
            if time.time() > deadline:
                raise TimeoutError("打开任务弹窗超时")
            daily_tab = pg.locator("text=每日常驻任务").first
            if daily_tab.count():
                daily_tab.click(timeout=5000)
                time.sleep(1.0)

            claimed = []
            total_rewards = {}
            for _ in range(12):
                if time.time() > deadline:
                    log("!! 任务领取超时（>%ds），提前结束并恢复主界面" % int(timeout))
                    break
                res = pg.evaluate("""() => {
                  const SKIP = /鱼翅|充值|消费|送礼/;
                  for (const btn of document.querySelectorAll('button')) {
                    if (btn.disabled || btn.__botClaimed) continue;
                    if ((btn.innerText || '').trim() !== '领取') continue;
                    let card = btn.parentElement;
                    let head = '';
                    for (let i = 0; i < 6 && card; i++) {
                      const txt = card.innerText || '';
                      if (/已过关|已登录|已达|已消费/.test(txt)) {
                        head = txt.split('\\n')[0].trim();
                        break;
                      }
                      card = card.parentElement;
                    }
                    if (SKIP.test(head)) continue;
                    // 定位当前卡片内该按钮是第几个档位，提取对应档位块的奖励数字
                    let nums = [];
                    let rewardText = '';
                    let cardBox = btn.parentElement;
                    for (let i = 0; i < 6 && cardBox; i++) {
                      const t = cardBox.innerText || '';
                      if (/已过关|已登录|已达|已消费/.test(t)) break;
                      cardBox = cardBox.parentElement;
                    }
                    if (cardBox) {
                      const allBtns = [...cardBox.querySelectorAll('button')].filter(
                        x => /^(领取|已领取)$/.test((x.innerText || '').trim())
                      );
                      const idx = allBtns.indexOf(btn);
                      const segs = (cardBox.innerText || '').split(/\\b(?:已领取|领取)\\b/);
                      if (idx >= 0 && idx + 1 < segs.length) {
                        rewardText = segs[idx + 1] || '';
                        const lines = rewardText.split(/\\s+/).map(s => s.trim()).filter(Boolean);
                        for (const s of lines) {
                          if (/^\\d+$/.test(s)) nums.push(parseInt(s, 10));
                        }
                      }
                    }
                    btn.__botClaimed = true;
                    btn.scrollIntoView({block: 'center', inline: 'center'});
                    btn.click();
                    return {head: head || '任务', nums: nums, rewardText: rewardText};
                  }
                  return null;
                }""")
                if not res:
                    break
                head = res.get("head") or "任务"
                nums = res.get("nums") or []
                r_dict = {}
                r_txt = str(res.get("rewardText") or "")
                for m_r in re.finditer(r"([^\s:：x×\n\d]+)\s*[x×]\s*(\d+)", r_txt):
                    r_dict[m_r.group(1)] = r_dict.get(m_r.group(1), 0) + int(m_r.group(2))
                if not r_dict:
                    if len(nums) >= 1 and nums[0] > 0:
                        r_dict["骑士币"] = nums[0]
                    if len(nums) >= 2 and nums[1] > 0:
                        r_dict["陪伴印章"] = nums[1]
                if r_dict:
                    record_source_rewards(self.uid, self.nn, "daily_task", r_dict)
                    for k, v in r_dict.items():
                        total_rewards[k] = total_rewards.get(k, 0) + v
                claimed.append(head)
                log("  领取任务奖励: %s (%s)" % (head, format_rewards(r_dict)))
                time.sleep(0.7)

            if claimed:
                self.task_red_flag = 0
                log("任务领奖完成（共 %d 项）" % len(claimed))
                rew_txt = format_rewards(total_rewards) if total_rewards else ("共 %d 项" % len(claimed))
                log_summary("%s领取任务奖励：%s" % ("手动" if manual else "自动", rew_txt))
            else:
                log("当前无未领取的任务奖励")
            return len(claimed)
        except Exception as e:
            log_exc("领取任务异常（已安全跳过，不影响后续挂机）", e)
            return 0
        finally:
            self._close_task_modal()

    @staticmethod
    def _summarize_ach_list(lst):
        total = len(lst or [])
        prog = 0
        claimable = 0
        for item in (lst or []):
            dets = item.get("detail") or []
            if any((d.get("cur") or 0) > 0 for d in dets):
                prog += 1
            claimable += sum(1 for d in dets if (d.get("claim") or 0) > 0)
        return total, prog, claimable

    def _fetch_achievement_lists(self):
        """在首页静默查询周成就与永久成就接口，不跳转成就页。返回 (week_list, perm_list) 或 (None, None)。"""
        if not self.uid:
            return None, None
        try:
            res = self.page.evaluate("""async ({uid, rid}) => {
              try {
                const [rw, rp] = await Promise.all([
                  fetch(`/japi/revenuenc/web/acthero/collect/userListWeek?uid=${uid}&rid=${rid}`, {credentials: 'include'}),
                  fetch(`/japi/revenuenc/web/acthero/collect/userList?uid=${uid}&rid=${rid}`, {credentials: 'include'}),
                ]);
                const [jw, jp] = await Promise.all([rw.json(), rp.json()]);
                if ((jw && jw.error === 0) && (jp && jp.error === 0)) {
                  return {
                    ok: true,
                    week: ((jw.data || {}).list) || [],
                    perm: ((jp.data || {}).list) || [],
                  };
                }
                return {ok: false};
              } catch (e) {
                return {ok: false};
              }
            }""", {"uid": self.uid, "rid": self.rid})
            if res and res.get("ok"):
                return res.get("week") or [], res.get("perm") or []
        except Exception:
            pass
        return None, None

    def _claim_achievements_silent(self, w_pre, p_pre, manual=False):
        """在首页并发静默调用 userFetchAwardWeek / userFetchAward 领取所有可领成就，返回领取数量"""
        ctn = self._get_ctn()
        if not self.uid or not ctn:
            return None
        tasks = []
        for is_week, lst in ((True, w_pre), (False, p_pre)):
            for item in (lst or []):
                bt = int(item.get("bizType") or 0)
                hs = 1 if bt in (311, 313) else (2 if bt in (312, 314) else 0)
                aid = int(item.get("id") or 0)
                if not hs or not aid:
                    continue
                for d in (item.get("detail") or []):
                    if (d.get("claim") or 0) > 0:
                        tasks.append({
                            "week": is_week,
                            "hs": hs,
                            "id": aid,
                            "step": int(d.get("step") or 0),
                        })
        if not tasks:
            return 0
        try:
            res = self.page.evaluate("""async ({uid, rid, ctn, tasks}) => {
              try {
                let claimed = 0;
                const rewards = {};
                for (let idx = 0; idx < tasks.length; idx++) {
                  const t = tasks[idx];
                  if (idx > 0) await new Promise(rs => setTimeout(rs, 60));
                  const url = t.week
                    ? '/japi/revenuenc/web/acthero/collect/userFetchAwardWeek'
                    : '/japi/revenuenc/web/acthero/collect/userFetchAward';
                  const body = `ctn=${encodeURIComponent(ctn)}&rid=${rid}&uid=${uid}&hs=${t.hs}&id=${t.id}&step=${t.step}`;
                  const r = await fetch(url, {
                    method: 'POST',
                    credentials: 'include',
                    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                    body,
                  });
                  const j = await r.json();
                  if (j && j.error === 0) {
                    claimed += 1;
                    const lst = Array.isArray(j.data) ? j.data : ((j.data && j.data.list) || []);
                    for (const aw of lst) {
                      const nm = String(aw.awardName || '').trim();
                      const num = Math.round(Number(aw.awardNumShow || aw.awardNum || 0));
                      if (nm && num > 0) rewards[nm] = (rewards[nm] || 0) + num;
                    }
                  }
                }
                return {ok: true, claimed, rewards};
              } catch (e) {
                return {ok: false, reason: String(e)};
              }
            }""", {"uid": self.uid, "rid": self.rid, "ctn": ctn, "tasks": tasks})
            if res and res.get("ok"):
                cnt = int(res.get("claimed") or 0)
                r_dict = {}
                _merge_rewards(r_dict, res.get("rewards"))
                if cnt > 0 and r_dict:
                    record_source_rewards(self.uid, self.nn, "achievement", r_dict)
                rew_txt = format_rewards(r_dict) if r_dict else ("共 %d 项" % cnt)
                wt, wp, wc = self._summarize_ach_list(w_pre)
                pt, pp, pc = self._summarize_ach_list(p_pre)
                log("成就静默领取完成: 周成就 %d项(可领%d), 永久成就 %d项(可领%d), 本次领取=%d (%s)"
                    % (wt, wc, pt, pc, cnt, rew_txt))
                if cnt > 0:
                    log_summary("%s领取成就奖励：%s" % ("手动" if manual else "自动", rew_txt))
                return cnt
        except Exception:
            pass
        return None

    def claim_achievements(self, claim=True, manual=False):
        """获取图鉴（成就墙：周成就 + 永久成就）进度信息，并在 claim=True 时优先静默接口领取"""
        pg = self.page
        w_pre, p_pre = self._fetch_achievement_lists()
        if w_pre is not None and p_pre is not None:
            wt, wp, wc = self._summarize_ach_list(w_pre)
            pt, pp, pc = self._summarize_ach_list(p_pre)
            need_skill_map = (self.skill_strategy == "weekly_achievement" and not self.weekly_skill_counts)
            if (not claim or (wc == 0 and pc == 0)) and not need_skill_map:
                log("成就检查(静默): 周成就 %d项(有进度%d/可领%d), 永久成就 %d项(有进度%d/可领%d), 无需跳转"
                    % (wt, wp, wc, pt, pp, pc))
                if self.skill_strategy == "weekly_achievement" and self.weekly_skill_counts:
                    self.active_skill_strategy = "weekly_achievement"
                return 0
            if claim and (wc > 0 or pc > 0) and not need_skill_map:
                silent_cnt = self._claim_achievements_silent(w_pre, p_pre, manual=manual)
                if silent_cnt is not None:
                    return silent_cnt

        ach_url = ("https://www.douyu.com/pages/vibe-lab-act202608-game/achievement?rid=%d"
                   % self.rid)
        week_data = []
        perm_data = []
        total_ach_rewards = {}

        def on_ach_resp(r):
            u = r.url
            if "collect/userListWeek" in u:
                try:
                    j = r.json()
                    week_data.append(((j or {}).get("data") or {}).get("list") or [])
                except Exception:
                    pass
            elif "collect/userList" in u and "Week" not in u:
                try:
                    j = r.json()
                    perm_data.append(((j or {}).get("data") or {}).get("list") or [])
                except Exception:
                    pass

        self.ctx.on("response", on_ach_resp)
        claimed_cnt = 0
        try:
            pg.goto(ach_url, wait_until="domcontentloaded", timeout=60000)
            for _ in range(16):
                if week_data and perm_data:
                    break
                time.sleep(0.3)
            if not week_data:
                wk_tab = pg.locator("text=周成就").first
                if wk_tab.count():
                    wk_tab.click(timeout=4000)
                    for _ in range(12):
                        if week_data:
                            break
                        time.sleep(0.3)

            summarize = self._summarize_ach_list

            def close_ach_modal():
                """多策略关闭图鉴卡片详情弹窗（Escape + 关闭按钮/图标 + 遮罩空白处）"""
                for _ in range(3):
                    try:
                        pg.keyboard.press("Escape")
                    except Exception:
                        pass
                    time.sleep(0.25)
                    try:
                        clicked = pg.evaluate("""() => {
                          const closeTexts = new Set(['关闭', '×', '✕', '✖', '确定']);
                          for (const e of document.querySelectorAll('button,div,span,a,i')) {
                            const txt = (e.innerText || '').trim();
                            const cls = String(e.className || '');
                            const aria = String(e.getAttribute && e.getAttribute('aria-label') || '');
                            if (closeTexts.has(txt) || /close/i.test(cls) || /close|关闭/i.test(aria)) {
                              const r = e.getBoundingClientRect();
                              if (r.width > 0 && r.height > 0 && r.width < 120 && r.height < 120) {
                                e.click();
                                return true;
                              }
                            }
                          }
                          return false;
                        }""")
                        if clicked:
                            time.sleep(0.35)
                            continue
                    except Exception:
                        pass
                    try:
                        # 尝试点击遮罩层空白边缘关闭弹窗
                        pg.mouse.click(12, 12)
                    except Exception:
                        pass
                    time.sleep(0.3)

            def get_claimable_keys(lst):
                keys = set()
                for item in (lst or []):
                    dets = item.get("detail") or []
                    if any((d.get("claim") or 0) > 0 for d in dets):
                        bt = item.get("bizType")
                        iid = item.get("id")
                        if bt is not None and iid is not None:
                            keys.add("%d-%d" % (int(bt), int(iid)))
                return keys

            def claim_current_tab(tab_name, api_list=None):
                nonlocal claimed_cnt
                # 精确识别可领卡片：DOM 上 data-lighted="true" 且未标记 data-received="true" 即为红点待领取卡片
                cards = pg.evaluate("""() => {
                  const res = [];
                  for (const b of document.querySelectorAll('button')) {
                    const t = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                    const m = t.match(/^(.+?)\\((\\d+)\\/(\\d+)\\)$/);
                    if (m) {
                      const lighted = b.getAttribute && b.getAttribute('data-lighted') === 'true';
                      const received = b.getAttribute && b.getAttribute('data-received') === 'true';
                      res.push({
                        name: m[1],
                        cur: parseInt(m[2], 10),
                        need: parseInt(m[3], 10),
                        text: t,
                        key: (b.getAttribute && b.getAttribute('data-key')) || '',
                        claimableDom: lighted && !received,
                      });
                    }
                  }
                  return res;
                }""")
                dom_claimable = [c for c in cards if c.get("claimableDom")]
                if dom_claimable:
                    active_cards = dom_claimable
                elif any(c.get("cur", 0) > 0 for c in cards):
                    # 若当前页已有卡片带 data-received="true" 且无红点卡片，说明已全部领完，无需再点
                    has_attr = pg.evaluate("() => !!document.querySelector('button[data-lighted]')")
                    if has_attr:
                        active_cards = []
                    elif api_list:
                        ck = get_claimable_keys(api_list)
                        active_cards = [c for c in cards if c.get("key") in ck]
                    else:
                        active_cards = [c for c in cards if c["cur"] > 0]
                else:
                    active_cards = []
                for c in active_cards:
                    if self._stop or pg.is_closed():
                        break
                    try:
                        pg.locator("button:has-text('%s')" % c["text"]).first.click(timeout=4000)
                        time.sleep(0.8)
                        for _ in range(6):
                            got = pg.evaluate("""() => {
                              for (const btn of document.querySelectorAll('button')) {
                                if (btn.disabled || btn.__botClaimed) continue;
                                if ((btn.innerText || '').trim() !== '领取') continue;
                                let boxText = '';
                                let p = btn.parentElement;
                                for (let i = 0; i < 3 && p; i++) {
                                  if ((p.innerText || '').includes('奖励')) { boxText = p.innerText; break; }
                                  p = p.parentElement;
                                }
                                btn.__botClaimed = true;
                                btn.scrollIntoView({block: 'center'});
                                btn.click();
                                return boxText || 'ok';
                              }
                              return null;
                            }""")
                            if not got:
                                break
                            r_dict = {}
                            for m_r in re.finditer(r"([^\s:：x×\n]+)\s*[x×]\s*(\d+)", str(got)):
                                r_dict[m_r.group(1)] = r_dict.get(m_r.group(1), 0) + int(m_r.group(2))
                            if r_dict:
                                record_source_rewards(self.uid, self.nn, "achievement", r_dict)
                                for k, v in r_dict.items():
                                    total_ach_rewards[k] = total_ach_rewards.get(k, 0) + v
                            claimed_cnt += 1
                            log("  自动领取[%s]成就奖励: %s (%s)" % (tab_name, c["text"], format_rewards(r_dict)))
                            time.sleep(0.6)
                    except Exception as ce:
                        log("  成就卡片处理跳过(%s): %s" % (c["text"], str(ce)[:60]))
                    finally:
                        close_ach_modal()

            # 解析周成就页面 DOM 技能进度：{技能名: 本周累计次数}
            skill_map = {}
            for _ in range(10):
                cards_dom = pg.evaluate("""() => {
                  const res = [];
                  for (const b of document.querySelectorAll('button')) {
                    const t = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                    const m = t.match(/^(.+?)技能\\((\\d+)\\/(\\d+)\\)$/);
                    if (m) res.push({name: m[1].trim(), cur: parseInt(m[2], 10)});
                  }
                  return res;
                }""")
                if cards_dom:
                    for c in cards_dom:
                        skill_map[c["name"]] = c["cur"]
                    break
                time.sleep(0.5)
            if skill_map:
                self.weekly_skill_counts = skill_map
                for a, b in (("立场", "力场"), ("回旋镖", "胡萝卜")):
                    if a in skill_map and b not in skill_map:
                        self.weekly_skill_counts[b] = skill_map[a]
                    elif b in skill_map and a not in skill_map:
                        self.weekly_skill_counts[a] = skill_map[b]

            w_lst = week_data[-1] if week_data else []
            wt, wp, wc = summarize(w_lst)
            if not wt and skill_map:
                wt = len(skill_map)
                wp = sum(1 for v in skill_map.values() if v > 0)
            has_wk_dom = pg.evaluate(
                "() => !!document.querySelector('button[data-lighted=\"true\"]:not([data-received=\"true\"])')")
            if claim and (has_wk_dom or wc > 0 or (not week_data and wp > 0)):
                claim_current_tab("周成就", w_lst)

            if claim and not self._stop and not pg.is_closed():
                perm_tab = pg.locator("text=永久成就").first
                if perm_tab.count():
                    perm_tab.click(timeout=5000)
                    time.sleep(2.0)
                p_lst = perm_data[-1] if perm_data else []
                pt, pp, pc = summarize(p_lst)
                has_pm_dom = pg.evaluate(
                    "() => !!document.querySelector('button[data-lighted=\"true\"]:not([data-received=\"true\"])')")
                if has_pm_dom or pc > 0 or (not perm_data and pp > 0):
                    claim_current_tab("永久成就", p_lst)
            else:
                pt, pp, pc = 0, 0, 0

            log("成就检查: 周成就 %d项(有进度%d/可领%d), 永久成就 %d项(有进度%d/可领%d), 本次领取=%d"
                % (wt, wp, wc, pt, pp, pc, claimed_cnt))
            if claimed_cnt > 0:
                rew_txt = format_rewards(total_ach_rewards) if total_ach_rewards else ("共 %d 项" % claimed_cnt)
                log_summary("%s领取成就奖励：%s" % ("手动" if manual else "自动", rew_txt))
            if self.skill_strategy == "weekly_achievement":
                if self.weekly_skill_counts:
                    self.active_skill_strategy = "weekly_achievement"
                    under30 = sorted((k, v) for k, v in self.weekly_skill_counts.items() if v < 30)
                    log("周成就策略就绪：未满30次技能 %d 个（%s）"
                        % (len(under30), ", ".join("%s:%d" % (k, v) for k, v in under30[:8])))
                else:
                    self.active_skill_strategy = "default"
                    log("!! [警告] 周成就进度抓取失败，已安全降级为「默认策略」")
        except Exception as e:
            log_exc("成就检查异常", e)
            if self.skill_strategy == "weekly_achievement" and not self.weekly_skill_counts:
                self.active_skill_strategy = "default"
                log("!! [警告] 周成就抓取异常，已安全降级为「默认策略」")
        finally:
            try:
                self.ctx.remove_listener("response", on_ach_resp)
            except Exception:
                pass
            # 返回游戏主页，确保后续开局正常
            try:
                if not self._stop and not pg.is_closed():
                    self.open_panel()
            except Exception as e:
                log("成就返回主页异常:", str(e)[:80])
        return claimed_cnt

    def click_start(self, wait=30):
        """等「开始游戏」按钮出现；返回 'ok'(免费点了) / ('cost', 单价) / 'nf'(无按钮)"""
        for _ in range(wait * 2):
            info = self.page.evaluate(JS_START_INFO)
            if info:
                if info.get("free"):
                    self.page.evaluate(CLICK_START_JS)
                    if info.get("stamina"):
                        log("点击开始游戏: 消耗 %d 点体力" % info["stamina"])
                    else:
                        log("点击开始游戏: 免费局")
                    return "ok"
                if info.get("cost"):
                    return ("cost", info["cost"])
                return "nf"
            time.sleep(0.5)
        return "nf"

    def refresh_coin(self):
        """重载面板刷新骑士币余额（panelInfo 明文 coin），返回最新余额或 None"""
        log("刷新骑士币余额（重载面板）...")
        self.coin = None
        try:
            self.page.reload(wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            log("reload 失败:", str(e)[:80])
            return self.coin
        try:
            for i in range(30):
                time.sleep(1)
                if self.coin is not None:
                    break
                if self.page.evaluate(
                        "() => !!(window.cc && cc.director.getScene && cc.director.getScene())"):
                    time.sleep(3)
                    if self.coin is not None:
                        break
        except Exception:
            pass
        log("余额: coin=%s 免费次数=%s" % (self.coin, self.free_left))
        return self.coin

    def detect_pay_modal(self):
        """检测页面是否弹出了购买体力/兑换/鱼翅付费窗口（命中则返回特征描述，否则 None）。"""
        try:
            return self.page.evaluate("""() => {
              const sels = [
                '[class*="StaminaPurchaseModal"]',
                '[class*="CoinExchangeModal"]',
                '[class*="PayModal"]',
                '[class*="RechargeModal"]'
              ];
              for (const s of sels) {
                for (const el of document.querySelectorAll(s)) {
                  const st = getComputedStyle(el);
                  if (st.display === 'none' || st.visibility === 'hidden') continue;
                  const r = el.getBoundingClientRect();
                  if (r.width > 100 && r.height > 80) {
                    const txt = (el.innerText || '').trim().replace(/\\s+/g, ' ');
                    if (txt) return 'modal:' + txt.slice(0, 60);
                  }
                }
              }
              const bodyTxt = (document.body && document.body.innerText) || '';
              for (const kw of ['获取体力', '购买体力', '灵光短剑', '确认支付', '立即充值']) {
                if (bodyTxt.includes(kw)) return 'kw:' + kw;
              }
              return null;
            }""")
        except Exception:
            return None

    def wait_fight(self, timeout=30):
        self._last_refresh_hint = False
        self._last_pay_modal = None
        for step in range(timeout * 2):
            time.sleep(0.5)
            try:
                if self.page.evaluate(JS_HAS_FIGHT):
                    return True
                if step >= 1:
                    pay_hit = self.detect_pay_modal()
                    if pay_hit:
                        self._last_pay_modal = pay_hit
                        return False
                if step >= 4 and step % 4 == 0:
                    hint = self.page.evaluate(
                        "() => (document.body && document.body.innerText || '').includes('请刷新直播间')")
                    if hint:
                        self._last_refresh_hint = True
                        return False
            except Exception:
                pass
        return False

    # ---------- 弹窗处理 ----------
    # 涉及付费（鱼翅）的按钮文字特征 —— 一律回避
    PAY_WORDS = ("鱼翅", "充值", "购买", "支付", "¥", "元", "元/", "获得", "升级", "购买次数")

    def popup_click(self, popup, child=None, prefer="free"):
        """prefer: free=优先非付费按钮; primary=点名 primaryButton; secondary=点名 secondaryButton"""
        t = self.page.evaluate(JS_POPUP_TARGET, {"popup": popup, "child": child})
        if not t or not t.get("buttons"):
            return False
        btns = t["buttons"]

        def pick():
            if child:
                return btns[0]
            if prefer == "secondary":
                for b in btns:
                    if b["name"] == "secondaryButton":
                        return b
            # 免费优先：label 不含付费词
            for b in btns:
                if not any(w in (b.get("label") or "") for w in self.PAY_WORDS):
                    return b
            if prefer == "free":
                # 全是付费按钮：宁可不点，也不能花钱
                log("  !! 弹窗[%s] 只有付费按钮，跳过不点: %s" %
                    (popup, [(b["name"], b.get("label")) for b in btns]))
                return None
            return btns[0]

        b = pick()
        if not b:
            return False
        css = self.page.evaluate(JS_WORLD_TO_CSS, b["wp"])
        x, y = css[0], css[1]
        win_w = css[2] if len(css) > 2 else 0
        win_h = css[3] if len(css) > 3 else 0
        out_of_view = bool(win_w and win_h and (x < 0 or y < 0 or x > win_w or y > win_h))
        if not out_of_view:
            self.page.mouse.click(x, y)
        else:
            res = self.page.evaluate(JS_COCOS_BTN_CLICK, {"popup": popup, "btn": b["name"]})
            log("  按钮坐标超出可视区域(%.0f, %.0f / %dx%d)，改用 Cocos 事件触发: %s"
                % (x, y, win_w, win_h, res))
        self._last_btn = b["name"]
        log("  点击弹窗[%s] 按钮=%s 文字='%s'" % (popup, b["name"], b.get("label", "")))
        return True

    # ---- 升级三选一策略 ----
    # 依据（2026-09-08 采集 8 次弹窗 24 张候选卡 + 斗鱼规则帖）：
    #   卡文字 = 技能名 + 描述/升级描述。技能分两类：武器技（火球/剑/龙卷风/炸弹/飞镖/
    #   毒液/反射粒子/陨石...）与属性技（攻击力/生命值上限/经验拾取范围 +5%/10%/20%）。
    #   武器技再次出现时是升级（+数量/冷却降低），叠加输出 > 开新武器。
    # 技能强度分：依据 ACTIVE_SKILL_GROWTH 的 6 级(MAX)成长表（源码实测）
    #   6 级几乎是质变：闪电/炸弹/胡萝卜 num 5→10、激光 num 3→6+scale5、
    #   陨石 cd→0+num5、龙卷风 num 1→5、魔法球 cd→0.1、飞镖/寒冰箭 pierce 无限…
    #   所以「能把技能顶到 6 级的卡」永远是最优解（用户 2026-09-09 指定）。
    SKILL_TIER = {
        "闪电": 95, "炸弹": 95, "胡萝卜": 95, "回旋镖": 95, "激光": 95, "陨石": 95,
        "龙卷风": 92, "魔法球": 92, "飞镖": 92, "寒冰箭": 90,
        "火球": 86, "剑": 86, "月光斩": 86, "毒液": 84, "立场": 84, "力场": 84,
        "反射粒子": 84, "宝石": 82,
    }
    ULTIMATE_TO_BASE = {
        "烈焰狂鲨": "火球",
        "毁灭流星": "陨石",
        "震天爆弹": "炸弹",
        "银月裂空": "月光斩",
        "水晶射线": "激光",
        "手里剑": "飞镖",
        "九天奔雷": "闪电",
        "极致璀璨": "反射粒子",
        "六脉神剑": "剑",
        "金胡萝卜": "胡萝卜",
        "绝对冰破": "寒冰箭",
        "剧毒腐蚀": "毒液",
        "无尽": "立场",
        "元气弹": "魔法球",
    }
    # 升级类型加成（同一技能内比较用）
    UPGRADE_BONUS = (
        ("终极形态", 40),      # 满级后的终极进化，战力大幅提升
        ("数量翻倍", 30), ("增加数量", 26), ("数量提升", 26), ("数量", 22),
        ("冷却降低", 18), ("冷却小幅降低", 10),
        ("伤害提升", 16), ("伤害大幅提升", 22),
        ("穿透", 14), ("区域扩大", 12), ("范围扩大", 12),
        ("长度升级", 14), ("格挡子弹", 10), ("环绕", 10),
    )
    PASSIVE_ATK = "攻击力"
    PASSIVE_HP = ("生命值上限",)
    PASSIVE_KEYWORDS = ("攻击力", "生命值上限", "移动速度", "移速", "经验拾取范围", "拾取范围", "速度提升")
    SKILL_BLACKLIST = ("经验拾取范围", "拾取范围", "移动速度", "移速", "速度提升")

    @staticmethod
    def match_skill_name(text):
        """卡片文本 -> 技能中文名（支持基础技能名与终极形态映射）"""
        best = None
        for name in MagicKnightBot.SKILL_TIER:
            if text.startswith(name) and (best is None or len(name) > len(best)):
                best = name
        if best is not None:
            return "胡萝卜" if best == "回旋镖" else best
        best_ult = None
        for ult_name, base_name in MagicKnightBot.ULTIMATE_TO_BASE.items():
            if text.startswith(ult_name) and (best_ult is None or len(ult_name) > len(best_ult)):
                best_ult = base_name
        return best_ult

    @classmethod
    def is_passive_card(cls, text):
        return cls.match_skill_name(text) is None and any(k in text for k in cls.PASSIVE_KEYWORDS)

    def score_card_default(self, text, level, is_new, n_active, n_passive, max_flag):
        """
        默认选卡策略（v3）：
        1) MAX 卡（选后技能直接到 6 级）= 无条件最高优先，立刻选
        2) 已满级(6)的技能卡 = 纯浪费，永不选
        3) 新技能：主动槽 5 个满后无效 -> 降权；否则按技能强度给分
        4) 已有技能：等级越高越值得继续推（集中资源顶满，收益远大于平均升级）
        5) 被动(攻击力/生命/移速/拾取范围)：最多 2 个槽，只留攻击力
        """
        name = self.match_skill_name(text)
        # 被动技能（属性卡）
        if name is None and any(k in text for k in ("攻击力", "生命值上限", "移速", "拾取范围")):
            if any(w in text for w in self.SKILL_BLACKLIST):
                return -100
            if n_passive >= MAX_PASSIVE_NUM:
                return -800
            if self.PASSIVE_ATK in text:
                return 60
            if any(w in text for w in self.PASSIVE_HP):
                return 8
            return -50
        if any(w in text for w in self.SKILL_BLACKLIST):
            return -100
        if level >= MAX_SKILL_LEVEL and not max_flag:
            return -900                    # 已满级(6)，选了没收益
        if max_flag:
            return 100000 + self.SKILL_TIER.get(name, 70)   # 出现就立刻选（用户指定）
        s = self.SKILL_TIER.get(name, 70)
        if level == MAX_SKILL_LEVEL - 1:
            return 10000 + s               # 服务器等级 5->6（即 MAX）亦最优先
        if is_new:
            if n_active >= MAX_ACTIVE_NUM:
                return -800                   # 主动槽已满，新技能无处安放
            s += 25
        else:
            s = s * 0.55 + level * 14         # 等级越高越优先继续推
        for kw, sc in self.UPGRADE_BONUS:
            if kw in text:
                s += sc
                break
        return s

    def score_card(self, text, level, is_new, n_active, n_passive, max_flag):
        """技能选卡策略分发：default（默认） / weekly_achievement（周成就图鉴优先）"""
        base = self.score_card_default(text, level, is_new, n_active, n_passive, max_flag)
        if self.active_skill_strategy != "weekly_achievement" or not self.weekly_skill_counts:
            return base

        name = self.match_skill_name(text)
        is_ult = ("终极形态" in text) or bool(max_flag)
        # 满级废卡或主动槽已满的新主动技能，直接拦截避免浪费卡槽
        if level >= MAX_SKILL_LEVEL and not is_ult:
            return -900
        if name is not None and is_new and n_active >= MAX_ACTIVE_NUM:
            return -800

        # 规则 3：被动技能后置（加攻击/生命/移速/拾取范围等统一放在最后面）
        if self.is_passive_card(text):
            if n_passive >= MAX_PASSIVE_NUM:
                return -800
            if self.PASSIVE_ATK in text:
                return 60
            if any(w in text for w in self.PASSIVE_HP):
                return 30
            return 10

        # 规则 4：未知技能（不在已知主动/被动列表）不要优先选，得分低于已知有效主动技能
        if name is None:
            if is_new and n_active >= MAX_ACTIVE_NUM:
                return -800
            return 400

        # 规则 1 & 2：已知主动技能 —— 周图鉴未完成优先，且同梯队内快满级（等级越高/终极形态）越优先
        cnt = self.weekly_skill_counts.get(name)
        is_incomplete = (cnt is not None and cnt < 30)
        tier_base = 200000 if is_incomplete else 10000
        if is_ult or level >= MAX_SKILL_LEVEL - 1:
            near_max_bonus = 60000
        else:
            near_max_bonus = max(0, level) * 8000
        gap_bonus = (30 - cnt) * 100 if is_incomplete else 0
        return tier_base + near_max_bonus + gap_bonus + max(0, base * 0.2)

    def _get_skill_archive_entry(self, key, skill_type=None):
        """获取或初始化局内技能档案条目，确保字段完整避免 KeyError"""
        if not hasattr(self, "_skill_archive") or self._skill_archive is None:
            self._skill_archive = {}
        ar = self._skill_archive.setdefault(
            key, {"type": skill_type, "seen": 0, "picked": 0,
                  "maxLevel": 0, "levels": [], "samples": []})
        if ar.get("type") is None and skill_type is not None:
            ar["type"] = skill_type
        ar.setdefault("levels", [])
        ar.setdefault("samples", [])
        return ar

    def _record_unknown_skills(self, items):
        """将未收录的未知技能持久化记录到 logs/unknown_skills.json"""
        try:
            os.makedirs(LOGDIR, exist_ok=True)
            path = os.path.join(LOGDIR, "unknown_skills.json")
            data = {"updated_at": "", "unknown": {}}
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict) and isinstance(loaded.get("unknown"), dict):
                        data = loaded
            unk = data.setdefault("unknown", {})
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")
            for text, picked in items:
                if not text:
                    continue
                is_new_unk = text not in unk
                cur = unk.setdefault(text, {"first_seen": now_str, "last_seen": now_str, "seen": 0, "picked": 0})
                cur["last_seen"] = now_str
                cur["seen"] = int(cur.get("seen") or 0) + 1
                if picked:
                    cur["picked"] = int(cur.get("picked") or 0) + 1
                if is_new_unk:
                    log("  [未知技能] 已记录（不优先选）: %s" % text[:48])
            data["updated_at"] = now_str
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def pick_skill_card(self, battle_log):
        cards = None
        cho = None
        self._skill_archive = getattr(self, "_skill_archive", {})
        try:
            cards = self.page.evaluate(JS_SKILL_CARDS)
        except Exception as e:
            log("选卡读取失败:", str(e)[:60])
        try:
            cho = self.page.evaluate(JS_CHOICES)
        except Exception as e:
            log("候选结构读取失败:", str(e)[:60])
        if not cards:
            if self.popup_click("fightUpLevel", child="skillCard1"):
                battle_log.append({"ev": "levelup", "pick": "skillCard1(fallback)", "ts": time.time()})
            return

        actives = (cho or {}).get("actives") or []
        n_active = len(actives)
        n_passive = (cho or {}).get("passiveNum") or 0
        lvl_by_name = {}
        lvl_by_type = {}
        for a in actives:
            if a.get("name"):
                nm_a = "胡萝卜" if a["name"] == "回旋镖" else a["name"]
                lvl_by_name[nm_a] = a.get("level") or 0
                lvl_by_name[a["name"]] = a.get("level") or 0
            if a.get("type") is not None:
                lvl_by_type[a["type"]] = a.get("level") or 0
        chs = (cho or {}).get("choices") or []

        scored = []
        for i, c in enumerate(cards):
            text = c["text"]
            name = self.match_skill_name(text)
            badge = c.get("badge")
            sv = 0
            if i < len(chs):
                sv = lvl_by_type.get(chs[i].get("skillType"), 0) or 0
            # 卡片自带等级状态优先（不受 title2 改名影响）：
            #   new -> 0；stars -> 点亮数-1（level 1~4）；max -> level 5（选后 6）
            if badge == "new":
                level = 0
            elif badge == "max":
                level = sv if sv >= MAX_SKILL_LEVEL - 1 else MAX_SKILL_LEVEL - 1
            elif badge == "stars" and c.get("stars"):
                level = max(1, c["stars"] - 1)
            else:
                level = lvl_by_name.get(name, 0) if name else sv
            if i < len(chs):
                is_new = (badge == "new") or (not chs[i].get("have"))
            elif badge in ("stars", "max") or ("终极形态" in text):
                is_new = False
            elif name:
                is_new = (badge == "new") or (name not in lvl_by_name)
            else:
                is_new = (badge == "new")
            s = self.score_card(text, level, is_new, n_active, n_passive,
                                c.get("max") or ("终极形态" in text))
            scored.append((s, -c["idx"], c, is_new, level, name, badge))
        scored.sort(key=lambda x: -x[0])
        top = scored[0]
        idx = top[2]["idx"]
        css = self.page.evaluate(JS_WORLD_TO_CSS, top[2]["wp"])
        self.page.mouse.click(css[0], css[1])
        is_max_pick = bool(top[2].get("max") or ("终极形态" in top[2]["text"]) or top[4] >= MAX_SKILL_LEVEL - 1)
        tag = "MAX" if is_max_pick else ("新" if top[3] else "升%d" % top[4])
        log("  升级选卡 #%d [%s] %s  (score=%d lv=%s %s 已选=%d/%d)" %
            (idx, tag, top[2]["text"][:36], top[0], top[4], top[6] or "-", n_active, MAX_ACTIVE_NUM))
        battle_log.append({"ev": "levelup", "pick": idx, "text": top[2]["text"],
                           "score": top[0], "max": is_max_pick,
                           "all": [c["text"][:40] for c in cards], "ts": time.time()})
        unknown_seen = []
        for i, c in enumerate(cards):
            raw_t = c["text"]
            matched_nm = self.match_skill_name(raw_t)
            nm = matched_nm or (raw_t.split("\n")[0].strip()[:12])
            if matched_nm is None and not self.is_passive_card(raw_t):
                unknown_seen.append((raw_t.replace("\n", " ").strip()[:80], c["idx"] == idx))
            st_type = chs[i].get("skillType") if i < len(chs) else None
            ar = self._get_skill_archive_entry(nm, st_type)
            ar["seen"] += 1
            if c["idx"] == idx:
                ar["picked"] += 1
            smp = raw_t.replace("\n", " ").strip()[:48]
            smps = ar["samples"]
            if smp and smp not in smps and len(smps) < 4:
                smps.append(smp)
        if unknown_seen:
            self._record_unknown_skills(unknown_seen)
        self._log_data({"ev": "skill_option", "ts": time.time(),
                        "options": [{"card": c["text"][:60],
                                     "score": next(x[0] for x in scored if x[2]["idx"] == c["idx"]),
                                     "picked": c["idx"] == idx} for c in cards],
                        "chosen": idx})

    @staticmethod
    def _parse_settle_label_nodes(nodes):
        """按节点归属与世界坐标邻近度配对结算弹窗奖励，避免独立提示文本导致错位"""
        import math

        if not nodes:
            return {}
        SKIP_LBL = {"游戏胜利", "游戏失败", "获得过关奖励", "收下", "确定", "返回", "继续", "点击空白处关闭"}
        res = {}
        num_items = []
        txt_items = []

        for idx, it in enumerate(nodes):
            if isinstance(it, str):
                s = it.strip()
                x, y, p, gp = float(idx * 20), 0.0, "", ""
            elif isinstance(it, dict):
                s = str(it.get("t") or "").strip()
                try:
                    x = float(it.get("x") or 0.0)
                    y = float(it.get("y") or 0.0)
                    if not (math.isfinite(x) and math.isfinite(y)):
                        x, y = 0.0, 0.0
                except Exception:
                    x, y = 0.0, 0.0
                p = str(it.get("p") or "")
                gp = str(it.get("gp") or "")
            else:
                continue
            if not s or s in SKIP_LBL or ":" in s or "：" in s:
                continue
            m_inline = re.match(r"^(.+?)\s*[x×]\s*(\d+(?:\.\d+)?)$", s)
            if m_inline:
                nm = normalize_reward_name(m_inline.group(1))
                val = _norm_reward_num(m_inline.group(2))
                if nm and val > 0:
                    res[nm] = _norm_reward_num((res.get(nm, 0) or 0) + val)
                continue
            if re.fullmatch(r"\d+(?:\.\d+)?", s):
                val = _norm_reward_num(s)
                if val > 0:
                    num_items.append((idx, val, x, y, p, gp))
            else:
                txt_items.append((idx, s, x, y, p, gp))

        if not num_items or not txt_items:
            return res

        # 仅当所有节点均为纯字符串（无坐标与父节点信息）时，用保守相邻配对；否则用全局最小代价邻近配对
        has_spatial = any(isinstance(it, dict) for it in nodes)
        if not has_spatial:
            used_t = set()
            for ni, val, *_ in num_items:
                best = None
                for ti, s, *_ in txt_items:
                    if ti in used_t:
                        continue
                    if abs(ti - ni) <= 1 and not s.endswith("...") and not s.endswith("…"):
                        best = (abs(ti - ni), ti, s)
                        break
                if best:
                    used_t.add(best[1])
                    nm = normalize_reward_name(best[2])
                    if nm:
                        res[nm] = res.get(nm, 0) + val
            return res

        candidates = []
        for ni, val, nx, ny, np, ngp in num_items:
            for ti, s, tx, ty, tp, tgp in txt_items:
                dist = math.hypot(nx - tx, ny - ty)
                same_p = bool(np and np == tp)
                same_gp = bool(ngp and ngp == tgp)
                if not (same_p or same_gp) and dist > 160.0:
                    continue
                if (same_p or same_gp) and dist > 260.0:
                    continue
                cost = dist - (1000.0 if same_p else (400.0 if same_gp else 0.0))
                if (s.endswith("...") or s.endswith("…")) and s not in REWARD_NAME_ALIASES:
                    cost += 200.0
                candidates.append((cost, ni, val, ti, s))

        candidates.sort(key=lambda c: c[0])
        used_n, used_t = set(), set()
        for _, ni, val, ti, s in candidates:
            if ni in used_n or ti in used_t:
                continue
            used_n.add(ni)
            used_t.add(ti)
            nm = normalize_reward_name(s)
            if nm:
                res[nm] = _norm_reward_num((res.get(nm, 0) or 0) + val)
        return res

    def _extract_settle_rewards(self):
        """从 fightStop 结算弹窗提取本局奖励明细 {道具名: 数量}"""
        try:
            nodes = self.page.evaluate("""() => {
              const s = cc.director.getScene(); let pp = null;
              (function w(n){ if(pp||!n)return; if(n.name==='popupParent'){pp=n;return;} for(const c of (n.children||[]))w(c); })(s);
              if (!pp) return [];
              const pop = pp.children.find(c => c.name === 'fightStop' && c.activeInHierarchy);
              if (!pop) return [];
              const out = [];
              (function walk(n, p, gp){
                if (!n || !n.activeInHierarchy) return;
                const pid = (p && (p.uuid || p._id || p.name)) ? String(p.uuid || p._id || p.name) : '';
                const gpid = (gp && (gp.uuid || gp._id || gp.name)) ? String(gp.uuid || gp._id || gp.name) : '';
                for (const c of (n.components||[])) {
                  if (typeof c.string === 'string' && c.string.trim()) {
                    let wx = 0, wy = 0;
                    try {
                      if (typeof n.convertToWorldSpaceAR === 'function' && window.cc && cc.v2) {
                        const wp = n.convertToWorldSpaceAR(cc.v2(0, 0));
                        wx = Number(wp.x || 0); wy = Number(wp.y || 0);
                      }
                    } catch(e) {}
                    out.push({t: c.string.trim(), x: wx, y: wy, p: pid, gp: gpid});
                  }
                }
                for (const ch of (n.children||[])) walk(ch, n, p);
              })(pop, null, null);
              return out;
            }""")
            return self._parse_settle_label_nodes(nodes)
        except Exception:
            return {}

    def handle_popups(self, pops, battle_log):
        self._popup_clicks = getattr(self, "_popup_clicks", {})
        for pop in pops:
            if pop == "fightStop" and not getattr(self, "_last_settle_rewards", None):
                sr = self._extract_settle_rewards()
                if sr:
                    self._last_settle_rewards = sr
            if pop == "fightUpLevel":
                self.pick_skill_card(battle_log)
                continue
            self._popup_clicks[pop] = self._popup_clicks.get(pop, 0) + 1
            n = self._popup_clicks[pop]
            if n > 12:
                # 同一弹窗连点 12 次仍未关闭（如结算网络慢/交互失效）-> 兜底重载
                log("  弹窗[%s] %d 次点击未关闭，重载面板兜底" % (pop, n))
                self.sh("popup_stuck_%s" % re.sub(r"\W", "_", pop)[:20])
                self.recover_home()
                battle_log.append({"ev": "popup_stuck_reload", "popup": pop, "ts": time.time()})
                return
            if pop == "fightPause":
                ok = self.popup_click(pop, prefer="secondary")
                if not ok:
                    self.popup_click(pop, prefer="free")
                continue
            if re.search(r"revive|relive|fuhuo|revive", pop, re.I):
                ok = self.popup_click(pop, prefer="secondary")
                if not ok:
                    self.popup_click(pop, prefer="free")
                battle_log.append({"ev": "revive_decline", "popup": pop, "ts": time.time()})
            else:
                if n <= 2 and pop not in self._seen_popups:
                    self._seen_popups.add(pop)
                    log("  处理弹窗:", pop)
                    self.sh("popup_%s" % re.sub(r"\W", "_", pop)[:24])
                ok = self.popup_click(pop, prefer="free")
                if ok and n % 3 == 0:
                    log("  弹窗[%s] 持续未关（第 %d 次点击），放慢节奏" % (pop, n))
                time.sleep(1.5 if n > 2 else 0.2)
                battle_log.append({"ev": "popup", "popup": pop, "click": n,
                                   "btn": self._last_btn, "ts": time.time()})

    def sh(self, name):
        try:
            self.page.screenshot(path=os.path.join(LOGDIR, name + ".png"))
        except Exception:
            pass

    def resume_battle(self):
        """计时器卡死时：点暂停按钮 -> 点「继续游戏」唤醒（均为免费操作）"""
        try:
            hud = self.page.evaluate(JS_HUD)
            if hud and hud.get("stopBtn"):
                css = self.page.evaluate(JS_WORLD_TO_CSS, hud["stopBtn"])
                self.page.mouse.click(css[0], css[1])
                time.sleep(2)
                pops = self.page.evaluate(JS_ACTIVE_POPUPS)
                if pops:
                    self.handle_popups(pops, [])
        except Exception as e:
            log("resume 失败:", str(e)[:80])

    def recover_home(self):
        """弹窗卡死兜底：重载面板页回主页（放弃当前结算展示，避免永久卡死）"""
        log("重载面板页面...")
        try:
            self.page.reload(wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            log("reload 失败:", str(e)[:80])
        try:
            for i in range(40):
                time.sleep(2)
                if self.page.evaluate(
                        "() => !!(window.cc && cc.director.getScene && cc.director.getScene())"):
                    break
        except Exception:
            pass
        time.sleep(4)
        self._popup_clicks = {}
        self._seen_popups = set()

    # ---------- 单局 ----------
    def _log_data(self, obj):
        """游戏实时数据抓取：技能档案 + 伤害弹道，追加写 logs/gamedata_*.jsonl"""
        if not getattr(self, "_dfn", None):
            return
        try:
            with open(self._dfn, "a", encoding="utf-8") as f:
                f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def run_battle(self, idx):
        log("=== 第 %d 局 ===" % idx)
        mode_lbl = "无敌" if self.god else ("限伤" if self.limit_dmg else "常规躲避")
        strat_lbl = "周成就优先" if self.active_skill_strategy == "weekly_achievement" else "默认策略"
        init_cfg_lbl = " · ".join((mode_lbl, strat_lbl))
        log_summary("第 %d 局对局开始（配置：%s）" % (idx, init_cfg_lbl))
        tsname = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        logfn = os.path.join(LOGDIR, "battle_%s.jsonl" % tsname)
        self._dfn = os.path.join(LOGDIR, "gamedata_%s.jsonl" % tsname)
        blog = []
        self._seen_popups = set()
        self._popup_clicks = {}
        self._last_settle_rewards = {}
        self._skill_archive = {}     # 技能档案：name/type -> {seen, picked, maxLevel}
        self._bmax = {"kills": 0, "gold": 0}   # 局内击杀/金币峰值（局末 hud 会清空）
        if self.god:
            try:
                self.page.evaluate(GOD_MODE_JS, {"god": True})
                log("无敌模式已开启（setInvincible 常驻，真实免伤）")
            except Exception as e:
                log("无敌注入失败:", str(e)[:80])
        self._god_injected = self.god
        if self.limit_dmg:
            try:
                self.page.evaluate(LIMIT_DAMAGE_JS, {"on": True})
                log("限伤模式已开启（每次受伤=总血量 5%~10%，低于 20% 立刻回满）")
            except Exception as e:
                log("限伤注入失败:", str(e)[:80])
        self._limit_injected = self.limit_dmg
        if not self.no_move:
            try:
                self.page.evaluate(MOVE_BOT_JS, {"god": bool(self.god or self.limit_dmg)})
                log("走位 bot 已注入（模式=%s）"
                    % ("无敌猎杀·不躲避" if (self.god or self.limit_dmg) else "常规躲避"))
            except Exception as e:
                log("注入 bot 失败:", e)
        t0 = time.time()
        last_dump = 0
        last_progress = time.time()
        last_timer = None
        end_reason = "timeout"
        while time.time() - t0 < 900:          # 单局上限 15 分钟
            if self._stop:
                end_reason = "user-stop"
                break
            # 运行中热切换无敌/限伤（GUI 按钮）：下个 tick 生效，避免跨线程调 Playwright
            if self.god != getattr(self, "_god_injected", None):
                self._god_injected = self.god
                try:
                    self.page.evaluate(GOD_MODE_JS, {"god": bool(self.god)})
                    if not self.no_move:
                        self.page.evaluate(MOVE_BOT_JS, {"god": bool(self.god or self.limit_dmg)})
                    log("模式切换 -> %s" % ("无敌猎杀·不躲避" if self.god else
                                          ("限伤·不躲避" if self.limit_dmg else "常规躲避")))
                except Exception as e:
                    log("切换失败:", str(e)[:80])
            if self.limit_dmg != getattr(self, "_limit_injected", None):
                self._limit_injected = self.limit_dmg
                try:
                    self.page.evaluate(LIMIT_DAMAGE_JS, {"on": bool(self.limit_dmg)})
                    log("限伤模式 -> %s" % ("开启" if self.limit_dmg else "关闭"))
                except Exception as e:
                    log("限伤切换失败:", str(e)[:80])
            # 限伤：每 tick 重新注入以绑定当前战局的 player 对象（原型补丁只需打一次）
            elif self.limit_dmg:
                try:
                    self.page.evaluate(LIMIT_DAMAGE_JS, {"on": True})
                except Exception:
                    pass
            time.sleep(1.0)
            try:
                st = self.page.evaluate(JS_SNAPSHOT)
                st["hud"] = self.page.evaluate(JS_HUD)
            except Exception as e:
                err_s = str(e)
                log("快照失败:", err_s[:80])
                if self.page.is_closed() or "closed" in err_s.lower():
                    end_reason = "browser-closed"
                    break
                continue
            now = time.time()
            if now - last_dump >= 5:
                last_dump = now
                try:
                    with open(logfn, "a", encoding="utf-8") as f:
                        f.write(json.dumps(st, ensure_ascii=False) + "\n")
                except Exception:
                    pass
                # ---- 实时数据抓取落盘（技能状态 + 敌弹道轨迹）----
                try:
                    sk = self.page.evaluate(JS_SKILLS_STATE)
                except Exception:
                    sk = None
                rec = {"ev": "state", "ts": now, "battleId": st.get("battleId"),
                       "minute": st.get("minute"),
                       "hud": st.get("hud"),
                       "threats": st.get("threats", []),
                       # 全量诊断字段（精英/经验/掉落/威胁类别/宝箱buff）
                       "threatSeen": st.get("threatSeen"),
                       "enemies": st.get("enemies"), "nearest": st.get("nearest"),
                       "nearestDrop": st.get("nearestDrop"), "pos": st.get("pos"),
                       "exp": st.get("exp"), "upgradeRoundId": st.get("upgradeRoundId"),
                       "eliteMode": st.get("eliteMode"), "eliteD": st.get("eliteD"),
                       "elites": st.get("elites"),
                       "chest": st.get("chest"), "buff": st.get("buff"),
                       "rare": st.get("rare"),
                       "dropTypes": st.get("dropTypes")}
                if sk:
                    self._last_skills = sk       # 局末搭配快照用
                    rec["skills"] = sk
                    for a in (sk.get("active") or []):
                        key = a.get("name") or ("type%d" % a.get("type"))
                        ar = self._get_skill_archive_entry(key, a.get("type"))
                        ar["maxLevel"] = max(ar["maxLevel"], a.get("level") or 0)
                        if a.get("level") not in ar["levels"]:
                            ar["levels"].append(a.get("level"))
                self._log_data(rec)
            if st.get("popups"):
                self.handle_popups(st["popups"], blog)
            else:
                try:
                    self.page.evaluate("() => { if (window.cc && cc.game && cc.game.isPaused && cc.game.isPaused()) cc.game.resume(); }")
                except Exception:
                    pass
            if not st.get("fight"):
                end_reason = "fight-gone"
                break
            # ⚠️ 绝技(finalSkillButton)消耗鱼翅，永不触碰
            # 卡死检测：计时器 90 秒不动且无弹窗 -> 暂停/继续唤醒
            timer = (st.get("hud") or {}).get("timer")
            if timer and timer == last_timer and not st.get("popups"):
                if now - last_progress > 90:
                    log("  计时器卡住（%s），尝试暂停/继续唤醒" % timer)
                    self.resume_battle()
                    blog.append({"ev": "stall_resume", "timer": timer, "ts": now})
                    last_progress = now
            else:
                last_progress = now
                last_timer = timer
            if int(now) % 30 == 0:
                hud = st.get("hud") or {}
                try:
                    if hud.get("kills"):
                        self._bmax["kills"] = max(self._bmax["kills"],
                                                  int(str(hud["kills"]).replace(",", "")))
                    if hud.get("gold"):
                        self._bmax["gold"] = max(self._bmax["gold"],
                                                 int(str(hud["gold"]).replace(",", "")))
                except Exception:
                    pass
                log("  局内 分钟=%s 击杀=%s 骑士币=%s 敌人=%s 最近=%s Boss=%s(%s) 箱=%s 稀有=%s 距=%s 血=%s 无敌=%s 限伤=%s 弹窗=%s" %
                    (hud.get("timer"), hud.get("kills"), hud.get("gold"),
                     st.get("enemies"), st.get("nearest"),
                     st.get("bosses"), st.get("bossD"), st.get("chest"),
                     st.get("rare"), st.get("nearestDrop"), st.get("hp"),
                     st.get("inv"),
                     (("%s次/回满%s/最低%s" % (st["limit"]["hits"], st["limit"]["refills"],
                                          round(st["limit"]["minRatio"], 2)))
                      if st.get("limit") and st["limit"].get("on") else "关"),
                     st.get("popups")))
        else:
            end_reason = "timeout"

        self.sh("battle_end_%d" % idx)
        log("本局结束（%s），用时 %.0f 秒；事件: %s" %
            (end_reason, time.time() - t0, [e["ev"] for e in blog]))
        with open(logfn, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "battle_end", "reason": end_reason, "events": blog,
                                "ts": time.time()}, ensure_ascii=False) + "\n")
        # 技能档案汇总（本局出现过的所有技能：出现/被选/最高级）
        arc = [{"skill": k, "type": v["type"], "seen": v["seen"],
                "picked": v["picked"], "maxLevel": v["maxLevel"],
                "levels": sorted(v["levels"]), "samples": v.get("samples") or []}
               for k, v in self._skill_archive.items()]
        self._log_data({"ev": "skill_archive", "battleId": st.get("battleId"),
                        "reason": end_reason, "archive": arc, "ts": time.time()})
        # 持久化所有可选取技能名称汇总至 logs/skills_catalog.json
        try:
            cat_path = os.path.join(LOGDIR, "skills_catalog.json")
            cat = {"updated_at": "", "skills": {}}
            if os.path.isfile(cat_path):
                with open(cat_path, "r", encoding="utf-8") as cf:
                    loaded = json.load(cf)
                    if isinstance(loaded, dict) and isinstance(loaded.get("skills"), dict):
                        cat = loaded
            sk_map = cat.setdefault("skills", {})
            for item in arc:
                sk = item["skill"]
                cur = sk_map.setdefault(sk, {"type": item["type"], "seen": 0, "picked": 0, "maxLevel": 0, "samples": []})
                if cur.get("type") is None and item["type"] is not None:
                    cur["type"] = item["type"]
                cur["seen"] = int(cur.get("seen") or 0) + int(item["seen"] or 0)
                cur["picked"] = int(cur.get("picked") or 0) + int(item["picked"] or 0)
                cur["maxLevel"] = max(int(cur.get("maxLevel") or 0), int(item["maxLevel"] or 0))
                smps = cur.setdefault("samples", [])
                for smp in item.get("samples") or []:
                    if smp not in smps and len(smps) < 5:
                        smps.append(smp)
            cat["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(cat_path, "w", encoding="utf-8") as cf:
                json.dump(cat, cf, ensure_ascii=False, indent=2)
        except Exception:
            pass
        # ---- 每局技能搭配记录：build + 结局，跨局累积到 logs/builds.jsonl ----
        last_skills = getattr(self, "_last_skills", None) or {}
        active_now = {(a.get("name") or ("type%d" % a.get("type"))): (a.get("level") or 0)
                      for a in (last_skills.get("active") or [])}
        kills = self._bmax["kills"] or (st.get("hud") or {}).get("kills") or ""
        gold = self._bmax["gold"] or (st.get("hud") or {}).get("gold") or ""
        hud_t = (st.get("hud") or {}).get("timer") or ""
        # 胜利判定：结算弹窗点到 collectButton「收下」= 通关奖励
        is_victory = any(e.get("ev") == "popup" and e.get("btn") == "collectButton"
                         for e in blog)
        build_rec = {
            "battleId": st.get("battleId"), "ts": time.time(),
            "duration": round(time.time() - t0), "end": end_reason,
            "victory": bool(is_victory), "stage": st.get("stage"),
            "kills": kills, "gold": gold, "finalTimer": hud_t,
            "build": active_now,
            "picks": [e.get("text", "") for e in blog if e.get("ev") == "levelup"],
        }
        try:
            with open(os.path.join(LOGDIR, "builds.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(build_rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        log("搭配存档: %s | %s 击杀=%s 骑士币=%s | %s" % (
            "胜" if is_victory else "败" if end_reason == "fight-gone" else end_reason,
            round(time.time() - t0), kills, gold,
            ", ".join("%s(%d)" % (k, v) for k, v in sorted(active_now.items(),
                                                           key=lambda x: -x[1]))[:160]))
        time.sleep(6)   # 等结算弹窗弹出
        # 清残留弹窗（点各弹窗主按钮直到清空）
        for _ in range(8):
            try:
                pops = self.page.evaluate(JS_ACTIVE_POPUPS)
            except Exception:
                break
            if not pops:
                break
            self.handle_popups(pops, blog)
            time.sleep(1.5)

        # Hook A：记录本局明细并累加对局结算奖励
        settle_rewards = dict(getattr(self, "_last_settle_rewards", None) or {})
        if not settle_rewards and gold:
            try:
                g_num = int(str(gold).replace(",", ""))
                if g_num > 0:
                    settle_rewards["局内骑士币"] = g_num
            except Exception:
                pass
        mode_lbl = "无敌" if self.god else ("限伤" if self.limit_dmg else "常规躲避")
        strat_lbl = "周成就优先" if self.active_skill_strategy == "weekly_achievement" else "默认策略"
        stage_lbl = ("第%s关" % st.get("stage")) if st.get("stage") else ""
        cfg_lbl = " · ".join(x for x in (mode_lbl, strat_lbl, stage_lbl) if x)
        record_battle_stats(
            uid=self.uid,
            nn=self.nn,
            start_ts=t0,
            duration_sec=time.time() - t0,
            config_label=cfg_lbl,
            rewards=settle_rewards,
            victory=is_victory,
        )
        rew_txt = format_rewards(settle_rewards) if settle_rewards else "无掉落"
        log_summary("第 %d 局对局结束（%s），获得奖励：%s" % (idx, "胜" if is_victory else "结束", rew_txt))

    # ---------- 主循环 ----------
    def _fetch_hero_list(self):
        """在首页静默查询英雄列表，返回 (main_hid, unlocked_heroes) 或 (None, [])。"""
        try:
            hcid = int(self.current_hcid or 4)
            res = self.page.evaluate("""async ({rid, hcid}) => {
              try {
                const r = await fetch(`/japi/revenuenc/web/acthero/hero/list?activityId=0&rid=${rid}&hcid=${hcid}`, {credentials: 'include'});
                const j = await r.json();
                if (!j || j.error !== 0 || !j.data) return {ok: false};
                const unlocked = [];
                for (const it of (j.data.list || [])) {
                  if (it && Number(it.unlockStatus) === 2 && it.hero && it.hero.hid) {
                    unlocked.push({
                      hid: Number(it.hero.hid),
                      hcid: Number(it.hero.hcid || it.hcid || 0),
                      level: Number(it.hero.level || 1),
                    });
                  }
                }
                return {ok: true, mainHid: Number(j.data.mainHid || 0), unlocked};
              } catch (e) {
                return {ok: false};
              }
            }""", {"rid": int(self.rid), "hcid": hcid})
            if res and res.get("ok"):
                return int(res.get("mainHid") or 0), res.get("unlocked") or []
        except Exception:
            pass
        return None, []

    def _switch_main_hero(self, hid):
        """在首页静默切换出战英雄，返回 True/False。"""
        try:
            res = self.page.evaluate("""async ({rid, hid}) => {
              try {
                const m = document.cookie.match(/(?:^|;\\s*)acf_ccn=([^;]+)/);
                const ctn = m ? decodeURIComponent(m[1]) : '';
                const body = new URLSearchParams({
                  ctn, activityId: '0', rid: String(rid), hid: String(hid),
                });
                const r = await fetch('/japi/revenuenc/web/acthero/hero/switchMain', {
                  method: 'POST',
                  credentials: 'include',
                  headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                  body: body.toString(),
                });
                const j = await r.json();
                return !!(j && j.error === 0);
              } catch (e) {
                return false;
              }
            }""", {"rid": int(self.rid), "hid": int(hid)})
            if res:
                self.current_hid = int(hid)
                return True
        except Exception:
            pass
        return False

    def ensure_hero_for_weekly_achievement(self):
        """英雄策略「成就优先」：优先静默切换到每周成就尚未完成的已解锁英雄。"""
        if self.hero_strategy != "achievement_priority":
            return False
        w_lst, _ = self._fetch_achievement_lists()
        main_hid, unlocked = self._fetch_hero_list()
        if w_lst is None or not unlocked:
            return False
        hero_prog = {}
        for it in w_lst:
            if int(it.get("bizType") or 0) == 311:
                hcid = int(it.get("id") or 0)
                dets = it.get("detail") or []
                cur = max((int(d.get("cur") or 0) for d in dets), default=0)
                target = max((int(d.get("curMax") or 0) for d in dets), default=0) or 30
                hero_prog[hcid] = (cur, target)
        unfinished = []
        for h in unlocked:
            cur, target = hero_prog.get(h["hcid"], (0, 30))
            if cur < target:
                unfinished.append((cur, target, h))
        if not unfinished:
            log("英雄成就策略：所有已解锁英雄本周成就均已完成，保持当前出战英雄")
            return False
        unfinished.sort(key=lambda x: (0 if x[0] > 0 else 1, x[1] - x[0], -x[2]["level"], x[2]["hcid"]))
        cur, target, best = unfinished[0]
        if main_hid and best["hid"] == main_hid:
            log("英雄成就策略：当前出战英雄 hcid=%d 本周成就 %d/%d（未完成），无需切换"
                % (best["hcid"], cur, target))
            return False
        if self._switch_main_hero(best["hid"]):
            self.current_hcid = best["hcid"]
            log("英雄切换[成就优先]: 切换至 hcid=%d (Lv.%d, 本周成就 %d/%d)"
                % (best["hcid"], best["level"], cur, target))
            log_summary("成就优先切换英雄：hcid=%d（本周 %d/%d）" % (best["hcid"], cur, target))
            self.open_panel()
            return True
        return False

    def run(self):
        self.start_browser()
        try:
            self.open_panel()
            self.dismiss_notice()
            if self.auto_claim_daily:
                self.claim_daily_tasks()
            if self.auto_claim_ach or self.skill_strategy == "weekly_achievement":
                self.claim_achievements(claim=self.auto_claim_ach)
            self._reset_play_cycle()
            idx = 0
            fail = 0
            no_fight_fail = 0
            while True:
                if self._stop or self._stop_after_round or self.page.is_closed():
                    log_summary("收到停止信号或浏览器已关闭，退出挂机")
                    break
                if self.rounds and idx >= self.rounds:
                    if self.round_mode == "custom":
                        log_summary("已完成自定义目标局数（%d 局），自动退出挂机" % self.rounds)
                    else:
                        log_summary("已完成 %d 局，退出挂机" % self.rounds)
                    break
                if self._should_rest():
                    self.rest_break()
                    continue
                if self.free_left is not None and self.free_left <= 0:
                    log_summary("每日体力已用完（剩余 0），自动结束挂机")
                    break
                pay_hit = self.detect_pay_modal()
                if pay_hit:
                    log_summary("检测到付费/购买体力窗口（%s），执行不碰付费兜底策略，自动退出挂机" % pay_hit)
                    self.sh("pay_modal_blocked")
                    break
                self.dismiss_notice()      # 公告浮层会盖住「开始游戏」，开下一把前先清掉
                if self.hero_strategy == "achievement_priority":
                    self.ensure_hero_for_weekly_achievement()
                    self.dismiss_notice()
                res = self.click_start()
                if res == "ok":
                    fail = 0
                elif isinstance(res, tuple) and res[0] == "cost":
                    log_summary("每日体力已用完（按钮提示需付费/兑换），自动结束挂机")
                    break
                else:
                    # 按钮未找到：公告浮层 / 战斗中接管 / 界面异常恢复 / 次数耗尽
                    if self.dismiss_notice():
                        continue                    # 关掉公告后立刻重试（不算失败）
                    if self.wait_fight(2):
                        log("检测到战斗进行中，接管")
                        idx += 1
                        self.run_battle(idx)
                        time.sleep(5)
                        continue
                    fail += 1
                    if fail == 5:
                        log("开始按钮多次未找到，重载面板恢复")
                        self.sh("start_fail_%d" % idx)
                        self.recover_home()
                    elif fail >= 12:
                        log_summary("连续 %d 次无法开始，判定异常，退出挂机" % fail)
                        break
                    time.sleep(8)
                    continue
                if not self.wait_fight(35):
                    pay_hit = getattr(self, "_last_pay_modal", None) or self.detect_pay_modal()
                    if pay_hit:
                        log_summary("检测到付费/购买体力窗口（%s），执行不碰付费兜底策略，自动退出挂机" % pay_hit)
                        self.sh("pay_modal_blocked")
                        break
                    no_fight_fail += 1
                    need_refresh = bool(getattr(self, "_last_refresh_hint", False))
                    if need_refresh:
                        log("检测到「请刷新直播间开始游戏」提示，重载面板恢复（第 %d 次）" % no_fight_fail)
                    else:
                        log("35 秒未进入战斗（弹窗拦截/体力不足/卡界面，第 %d 次），截图排查" % no_fight_fail)
                    self.sh("no_fight_%d" % idx)
                    try:
                        pops = self.page.evaluate(JS_ACTIVE_POPUPS)
                        if pops:
                            self.handle_popups(pops, [])
                    except Exception:
                        pass
                    if no_fight_fail >= 6:
                        log_summary("连续 %d 次无法进入战斗（可能体力耗尽或页面异常），自动停止" % no_fight_fail)
                        break
                    if need_refresh or no_fight_fail in (2, 4):
                        self.recover_home()
                    else:
                        time.sleep(6)
                    continue
                no_fight_fail = 0
                idx += 1
                self.run_battle(idx)
                time.sleep(5)
                if self.auto_claim_daily or self._manual_claim_pending:
                    self._manual_claim_pending = False
                    self.claim_daily_tasks()
                if self.auto_claim_ach or self._manual_claim_ach_pending:
                    self._manual_claim_ach_pending = False
                    self.claim_achievements(claim=True)
                if self.rounds and idx >= self.rounds:
                    continue                 # 已是最后一局，不必等待
                if self._stop:
                    break
                if self._stop_after_round:
                    log_summary("本局已完成并结算，按预约「本局完成后停止」退出挂机")
                    break
                if self._should_rest():
                    self.rest_break()
                    continue
                self.round_gap()             # 随机间隔（秒，未设置则立即开下一把）
                if self._stop or self._stop_after_round:
                    break
                if self._should_rest():
                    self.rest_break()
        except KeyboardInterrupt:
            log_summary("手动停止")
        except Exception as e:
            log_exc("挂机主循环异常", e)
            raise
        finally:
            self.stop()


def kill_stale_chrome():
    """按命令行精确匹配本 profile 的残留 chrome，避免 profile 被占用导致启动秒退"""
    import subprocess
    ps1 = os.path.join(tempfile.gettempdir(), "kill_mf_chrome.ps1")
    try:
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write("$p = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                    "Where-Object { $_.CommandLine -like '*%s*' };"
                    "if ($p) { $p | ForEach-Object { "
                    "Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }" % PROFILE)
        si = None
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = subprocess.SW_HIDE
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1],
            capture_output=True,
            timeout=30,
            creationflags=flags,
            startupinfo=si,
        )
    except Exception:
        pass


def open_login(timeout=900):
    """打开持久化浏览器到斗鱼首页供手动登录；用户关闭浏览器后返回。

    登录态保存在 PROFILE（chrome_profile），之后挂机自动复用。
    """
    if not CHROME:
        raise RuntimeError("未检测到 Chrome/Edge 浏览器，请先安装 Google Chrome")
    kill_stale_chrome()
    ensure_playwright_driver()
    pw = sync_playwright().start()
    ctx, exe = launch_persistent(pw, PROFILE, headless=False, viewport=(1360, 900), window_size=(1376, 980))
    log("登录窗口使用的浏览器: %s" % exe)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.douyu.com", timeout=60000)
        log("已打开登录窗口：请在浏览器里登录斗鱼，登录后直接关闭浏览器窗口即可")
        t0 = time.time()
        last_uid, last_nn = "", ""
        while time.time() - t0 < timeout:
            try:
                import urllib.parse
                cookies = ctx.cookies("https://www.douyu.com")
                ck_map = {c.get("name"): c.get("value") for c in (cookies or []) if c.get("name")}
                uid = str(ck_map.get("acf_uid") or "").strip()
                nn = urllib.parse.unquote(str(ck_map.get("acf_nickname") or ck_map.get("acf_username") or "")).strip()
                if uid and (uid != last_uid or nn != last_nn):
                    last_uid, last_nn = uid, nn
                    set_current_account(uid, nn)
                    try:
                        pinfo = page.evaluate("""() => fetch(
                            'https://www.douyu.com/japi/revenuenc/web/acthero/basics/panelInfo',
                            {credentials:'include'}
                        ).then(r => r.json()).catch(() => null)""")
                        avt = ((pinfo or {}).get("data") or {}).get("avt")
                        if avt:
                            fetch_and_save_avatar(uid, avt)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                # 等 context close 事件（用户关掉浏览器窗口即触发），3 秒一轮
                ctx.wait_for_event("close", timeout=3000)
                break
            except PWTimeoutError:
                continue                       # 还没关，继续等
            except Exception:
                break                          # 连接断了（浏览器被杀）
    finally:
        try:
            ctx.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass
    log("登录窗口已关闭，登录态已保存到 %s" % PROFILE)


def claim_daily_rewards_standalone(rid=DEFAULT_RID):
    """未启动挂机时独立执行一次每日奖励检测与领取（与自动领取共用同一套核心逻辑）"""
    kill_stale_chrome()
    b = MagicKnightBot(rid=rid, rounds=0, auto_claim_daily=True, auto_claim_ach=False)
    b.start_browser()
    try:
        b.open_panel()
        b.dismiss_notice()
        return b.claim_daily_tasks(timeout=15, manual=True)
    finally:
        b.stop()


def claim_achievement_rewards_standalone(rid=DEFAULT_RID):
    """未启动挂机时独立执行一次图鉴奖励检测与领取（与自动领取共用同一套核心逻辑）"""
    kill_stale_chrome()
    b = MagicKnightBot(rid=rid, rounds=0, auto_claim_daily=False, auto_claim_ach=True)
    b.start_browser()
    try:
        b.open_panel()
        b.dismiss_notice()
        return b.claim_achievements(claim=True, manual=True)
    finally:
        b.stop()


def get_login_account_info():
    """获取当前已登录斗鱼账号信息 {'uid': ..., 'nn': ..., 'avatar': ...}，未登录返回 None"""
    if not has_login():
        return None
    st = get_current_account_stats()
    uid = str(st.get("uid") or "").strip()
    nn = str(st.get("nn") or "").strip()
    if uid == "default":
        uid = ""
    if nn in ("default", "未登录账号"):
        nn = ""
    return {"uid": uid, "nn": nn, "avatar": get_avatar_path(uid)}


def has_login():
    """粗判：profile 里是否已存在斗鱼登录 cookie（acf_uid）。

    注意：Chrome 运行期间可能对 Cookies SQLite 加锁（PermissionError）或尚未将 WAL
    刷入主文件，因此需同时检查 `-wal`，并在文件被锁时结合已保存的有效账号兜底。
    """
    locked_cookie_file = False
    for base in (os.path.join(PROFILE, "Default", "Cookies"),
                 os.path.join(PROFILE, "Default", "Network", "Cookies")):
        for p in (base, base + "-wal"):
            if not os.path.isfile(p):
                continue
            try:
                with open(p, "rb") as f:
                    if b"acf_uid" in f.read():
                        return True
            except PermissionError:
                locked_cookie_file = True
            except OSError:
                locked_cookie_file = True
            except Exception:
                pass
    if locked_cookie_file:
        st = get_current_account_stats()
        uid = str(st.get("uid") or "").strip()
        if uid and uid != "default":
            return True
    return False


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rid", type=int, default=84452, help="斗鱼房间号")
    ap.add_argument("--rounds", type=int, default=0, help="局数上限，0=不限")
    ap.add_argument("--headless", action="store_true", help="无头模式")
    ap.add_argument("--no-move", action="store_true", help="只开局不走位")
    ap.add_argument("--god", action="store_true", help="无敌模式（setInvincible 常驻，真实免伤）")
    ap.add_argument("--limit-dmg", action="store_true",
                    help="限伤模式（每次受伤=总血量5%%~10%%，低于20%%立刻回满）")
    ap.add_argument("--strategy", choices=["default", "weekly_achievement"], default="default",
                    help="技能选择策略：default=默认策略，weekly_achievement=周成就优先")
    ap.add_argument("--hero-strategy", choices=["default", "achievement_priority"], default="default",
                    help="英雄选择策略：default=默认不切换，achievement_priority=成就优先切换未完成周成就英雄")
    ap.add_argument("--auto-claim-daily", action="store_true", help="自动领取每日任务奖励")
    ap.add_argument("--round-mode", choices=["unlimited_coin", "unlimited_free", "custom"],
                    default=None, help="局数模式：unlimited_coin / unlimited_free / custom")
    ap.add_argument("--gap-min", type=float, default=DEFAULT_GAP_MIN, help="两局之间随机等待下限（分钟），默认1")
    ap.add_argument("--gap-max", type=float, default=DEFAULT_GAP_MAX, help="两局之间随机等待上限（分钟），默认3")
    ap.add_argument("--play-min", type=float, default=DEFAULT_PLAY_MIN, help="连续对局时长下限（分钟），默认40")
    ap.add_argument("--play-max", type=float, default=DEFAULT_PLAY_MAX, help="连续对局时长上限（分钟），默认60")
    ap.add_argument("--rest-min", type=float, default=DEFAULT_REST_MIN, help="休息时长下限（分钟），默认5")
    ap.add_argument("--rest-max", type=float, default=DEFAULT_REST_MAX, help="休息时长上限（分钟），默认20")
    args = ap.parse_args()
    MagicKnightBot(rid=args.rid, rounds=args.rounds,
                   headless=args.headless, no_move=args.no_move,
                   god=args.god, gap_min=args.gap_min, gap_max=args.gap_max,
                   play_min=args.play_min, play_max=args.play_max,
                   rest_min=args.rest_min, rest_max=args.rest_max,
                   limit_dmg=args.limit_dmg, skill_strategy=args.strategy,
                   hero_strategy=args.hero_strategy,
                   auto_claim_daily=args.auto_claim_daily,
                   round_mode=args.round_mode).run()
