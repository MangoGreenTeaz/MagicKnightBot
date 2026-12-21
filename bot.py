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
from notifier import send_wechat as _send_wechat, format_markdown_report as _format_md_report
from cdp_browser import sync_playwright, CDPTimeoutError as PWTimeoutError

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
_FALLBACK_DATA = (
    os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "MagicKnight")
    if sys.platform == "win32"
    else os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "MagicKnight")
)
DATA_DIR = APP_DIR if _writable(APP_DIR) else _FALLBACK_DATA
PROFILE = os.path.join(DATA_DIR, "chrome_profile")
LOGDIR = os.path.join(DATA_DIR, "logs")


def ensure_playwright_driver():
    """纯 Python CDP 引擎无需解压外部 Node.js/Playwright 驱动"""
    return
from storage import (  # noqa: F401
    CONFIG_FILE, STATS_FILE, AVATAR_DIR, DEFAULT_RID, DEFAULT_GLOBAL_STRATEGY, DEFAULT_SKILL_STRATEGY,
    DEFAULT_HERO_STRATEGY, DEFAULT_COMBAT_MODE, DEFAULT_AUTO_CLAIM_DAILY, DEFAULT_AUTO_CLAIM_WEEK_ACH,
    DEFAULT_AUTO_CLAIM_PERM_ACH, DEFAULT_AUTO_CLAIM_ACH, DEFAULT_HEADLESS_MODE, DEFAULT_SHOW_HEADER_STAMP,
    DEFAULT_MINIMIZE_TO_TRAY, DEFAULT_NOTIFY_ON_STOP, DEFAULT_NOTIFY_ENABLED, DEFAULT_NOTIFY_SENDKEY,
    DEFAULT_NOTIFY_ON_COMPLETE, DEFAULT_NOTIFY_ON_ERROR, DEFAULT_AUTO_SCHEDULE_ENABLED, DEFAULT_ROUND_MODE,
    DEFAULT_CUSTOM_ROUNDS, DEFAULT_GAP_MIN, DEFAULT_GAP_MAX, DEFAULT_PLAY_MIN, DEFAULT_PLAY_MAX,
    DEFAULT_REST_MIN, DEFAULT_REST_MAX, DEFAULT_THEME_MODE, DEFAULT_STAMP_LIMIT_ENABLED, DEFAULT_STAMP_LIMIT_THRESHOLD,
    _STATS_LOCK, REWARD_NAME_ALIASES, _norm_reward_num, normalize_reward_name, _today_str, _load_stats_raw,
    _save_stats_raw, _ensure_today_account, _merge_rewards, format_rewards, load_config, save_config, update_config,
    get_saved_rid, save_rid, get_saved_skill_strategy, save_skill_strategy, get_saved_global_strategy, save_global_strategy,
    get_saved_hero_strategy, save_hero_strategy, get_saved_combat_mode, save_combat_mode,
    get_saved_auto_claim_daily, save_auto_claim_daily, get_saved_auto_claim_week_ach, save_auto_claim_week_ach,
    get_saved_auto_claim_perm_ach, save_auto_claim_perm_ach, get_saved_auto_claim_ach, save_auto_claim_ach,
    get_saved_headless_mode, save_headless_mode, get_saved_show_header_stamp, save_show_header_stamp,
    get_saved_minimize_to_tray, save_minimize_to_tray, get_saved_notify_on_stop, save_notify_on_stop,
    get_saved_notify_enabled, save_notify_enabled, get_saved_notify_sendkey, save_notify_sendkey,
    get_saved_notify_on_complete, save_notify_on_complete, get_saved_notify_on_error, save_notify_on_error,
    get_saved_auto_schedule_enabled, save_auto_schedule_enabled, get_saved_gap, save_gap, _get_saved_range, _save_range,
    get_saved_play_duration, save_play_duration, get_saved_rest_duration, save_rest_duration,
    get_saved_round_mode, save_round_mode, get_saved_custom_rounds, save_custom_rounds, get_saved_theme_mode, save_theme_mode,
    get_saved_stamp_limit_enabled, save_stamp_limit_enabled, get_saved_stamp_limit_threshold, save_stamp_limit_threshold,
    get_saved_window_pos, save_window_pos, get_avatar_path, fetch_and_save_avatar, add_stats_sink, _notify_stats_changed,
    set_current_account, _build_stats_view, get_current_account_stats, get_available_stats_dates,
    get_account_stats_by_date, record_battle_stats, record_source_rewards, get_saved_stamp_balance, save_stamp_balance,
    get_saved_douyu_cookie, save_douyu_cookie,
)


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
    if sys.platform == "win32":
        for name in ("chrome", "msedge"):
            add(shutil.which(name), 0)
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable"):
            add(shutil.which(name), 0)
        for p in ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium",
                  "/usr/bin/chromium-browser", "/snap/bin/chromium", "/usr/bin/microsoft-edge"):
            add(p, 0)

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


def fit_desktop_viewport(page):
    """消除桌面端窄窗口下多余的横向滚动条，并返回页面与 Canvas 布局校验信息。"""
    try:
        return page.evaluate("""() => { const styleId = '__mk_desktop_fit__'; let st = document.getElementById(styleId); if (!st) { st = document.createElement('style'); st.id = styleId; st.textContent = [
'html, body { margin: 0 !important; padding: 0 !important;', '  width: 100% !important; max-width: 100% !important;', '  overflow-x: hidden !important; }', ].join('\\n');
(document.head || document.documentElement).appendChild(st); } const c = document.querySelector('canvas'); const r = c ? c.getBoundingClientRect() : null; return { innerWidth: window.innerWidth,
innerHeight: window.innerHeight, scrollWidth: document.documentElement.scrollWidth, dpr: window.devicePixelRatio,
canvas: r ? { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } : null, }; }""")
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
                vp = None if (no_viewport and not headless) else {"width": int(viewport[0]), "height": int(viewport[1])}
                ctx = pw.launch_persistent_context(
                    executable_path=exe,
                    user_data_dir=user_data_dir,
                    headless=headless,
                    viewport=vp,
                    device_scale_factor=device_scale_factor,
                    args=args,
                )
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
MOVE_BOT_JS = r"""(opt) => { if (window.__BOT__) clearInterval(window.__BOT__); const G = window.__BOT_STATE = {dir:{x:0,y:0}, smooth:{x:0,y:0}, battles:0, notes:[], bprev:{}, bullets:[], lastBulletScan:0, god: !!(opt && opt.god)};
const find = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return; for(const c of n.components) if(pred(c)) r.push(c); for(const ch of (n.children||[])) w(ch); };
const s=cc.director.getScene(); if(s) w(s); return r; }; const getFight = () => find(c=>c.__classname__==='fight')[0] || null; window.__BOT_HELPERS = {find, getFight};
const SKIP_CLS = {'enemy':1, 'player':1, 'fight':1, 'dropProp':1, 'gameAnimation':1, 'animExt':1, 'colliderExt':1, 'rvo':1}; const RE_CHEST  = /box|chest/i; const RE_MAGNET = /pickup|magnet/i;
const RE_HEAL   = /healpotion|heal_potion/i; const RE_RARE   = /firejet|fire_jet|chip|buff/i; window.__BOT__ = setInterval(() => { try {
const f = getFight(); if (!f) { G.dir.x=0; G.dir.y=0; G.smooth.x=0; G.smooth.y=0; G.fight=false; return; } G.fight = true; const now = Date.now(); const pp = f.player.node.worldPosition; const pUid2 = f.player.uid;
const scanBullets = !G.god && (now - G.lastBulletScan > 100 || !G.bullets); if (scanBullets) G.lastBulletScan = now; let popOpen = false; const enemies = []; const drops = []; const nextBullets = scanBullets ? [] : null;
const seenCls = G.threatSeen = G.threatSeen || {}; (function scanScene(n){ if (!n) return; if (n.name === 'popupParent') { for (const c of (n.children || [])) {
if (c.activeInHierarchy && c.name !== 'mask') { popOpen = true; break; } } return; } const comps = n.components; if (comps) { for (const c of comps) { const cls = c.__classname__; if (!cls) continue;
if (cls === 'enemy') { if (c.isInit && n.activeInHierarchy
&& !(c.state && c.state.lose)
&& !(c.data && typeof c.data.HP === 'number' && c.data.HP <= 0)) { enemies.push(c); } } else if (cls === 'dropProp') { if (c.isInit !== false) drops.push(c);
} else if (scanBullets && !SKIP_CLS[cls] && c.roleUid && c.roleUid !== pUid2 && n.activeInHierarchy) { seenCls[cls] = (seenCls[cls] || 0) + 1; const q = n.worldPosition;
nextBullets.push({uid:c.roleUid, cls:cls, x:q.x, y:q.y, node:n}); } } } const chs = n.children; if (chs) for (const ch of chs) scanScene(ch); })(cc.director.getScene()); if (nextBullets) G.bullets = nextBullets;
if (G.god) { G.bullets = []; G.threats = []; G.bprev = {}; } G.evBullets = G.bullets.length; const isBossLike = (e) => (e.data && (e.data.bossLevel || 0) > 0)
|| e.isChallengeBoss || !!e.finalBossDash; let bx=0, by=0, bThreat=0; if (!G.god) { const prevMap = G.bprev; G.threats = []; for (const b of G.bullets) { const dx = b.x-pp.x, dy = b.y-pp.y, d = Math.hypot(dx,dy)||1;
const pr = prevMap[b.uid]; let vx=0, vy=0; if (pr) { vx = (b.x-pr.x)/0.10; vy = (b.y-pr.y)/0.10; } G.threats.push({cls:b.cls, x:Math.round(b.x), y:Math.round(b.y), vx:Math.round(vx), vy:Math.round(vy), d:Math.round(d)});
if (d > 300) continue; const closing = (vx*dx + vy*dy)/d > 40 || !pr; if (!closing) continue; const w = (300-d)/300; const len = Math.hypot(vx,vy)||1; let tx=-vy/len, ty=vx/len; if (tx*dx + ty*dy < 0) { tx=-tx; ty=-ty; }
bx += tx * w * w * 2.6; by += ty * w * w * 2.6; if (d < 260) bThreat = Math.max(bThreat, (260-d)/260); } G.bprev = {}; for (const b of G.bullets) G.bprev[b.uid] = {x:b.x, y:b.y}; } let ex=0, ey=0, nearEnemy=1e9;
const elites = []; for (const e of enemies) { const p = e.node.worldPosition; const dx=pp.x-p.x, dy=pp.y-p.y, d=Math.hypot(dx,dy)||1; if (d < nearEnemy) nearEnemy = d; const isBoss = isBossLike(e);
const isChal = e.isChallengeBoss; if (isBoss) elites.push(e); if (G.god) continue; let k=0; if (isChal && d < 520) { k = 3.2 * (520-d)/520; } else if (!isBoss && d < 90) { k = 0.9 * (90-d)/90; } else continue;
ex += dx/d*k; ey += dy/d*k; } const dropTypes = G.dropTypes = G.dropTypes || {}; const DZ = 40; const nearMap = G.nearMap = G.nearMap || {}; const skipMap = G.skipMap = G.skipMap || {};
const reachable = (type, x, y, d) => { const k = type + ':' + Math.round(x/60) + ',' + Math.round(y/60); if (skipMap[k] && now < skipMap[k]) return false; if (d > 70) { delete nearMap[k]; return true; }
const s = nearMap[k] || (nearMap[k] = now); if (now - s > 900) { skipMap[k] = now + 3000; delete nearMap[k]; return false; } return true; }; let cd=1e9, cx=0, cy=0;                 // 宝箱
let md=1e9, mx=0, my=0;                 // 磁铁（全屏吸经验，高优）
let rd=1e9, rx=0, ry=0;                 // 其他稀有 buff（火喷/碎片等）
let ggD=1e9, ggx=0, ggy=0;              // 经验/金币
for (const dr of drops) { const p=dr.node.worldPosition; const ddx=p.x-pp.x, ddy=p.y-pp.y, d=Math.hypot(ddx,ddy); const t = String(dr.type || (dr.node && dr.node.name) || '?'); dropTypes[t] = (dropTypes[t]||0) + 1;
if (!(d > DZ)) continue; const ux = ddx/d, uy = ddy/d; if (RE_CHEST.test(t)) { if (reachable('chest', p.x, p.y, d) && d < cd) { cd=d; cx=ux; cy=uy; } } else if (RE_MAGNET.test(t)) {
if (reachable('magnet', p.x, p.y, d) && d < md) { md=d; mx=ux; my=uy; } } else if (RE_HEAL.test(t)) { if (!G.god && reachable('heal', p.x, p.y, d) && d < rd) { rd=d; rx=ux; ry=uy; } } else if (RE_RARE.test(t)) {
if (reachable('rare', p.x, p.y, d) && d < rd) { rd=d; rx=ux; ry=uy; } } else { if (reachable('exp', p.x, p.y, d) && d < ggD) { ggD=d; ggx=ux; ggy=uy; } } } G.chest = cd < 1e9 ? Math.round(cd) : 0;
G.rare  = Math.min(md, rd) < 1e9 ? Math.round(Math.min(md, rd)) : 0; G.buff  = G.rare; G.nearestDrop = ggD < 1e9 ? Math.round(ggD) : 0; if (Object.keys(skipMap).length > 300) {
for (const k in skipMap) if (skipMap[k] < now) delete skipMap[k]; } const hasChest = cd < 1e9, hasMagnet = md < 1e9, hasRare = rd < 1e9, hasExp = ggD < 1e9; const near = (d) => Math.min(1, d / 160);
const goalDir = (type, ux, uy, d) => { const gx0 = pp.x + ux*d, gy0 = pp.y + uy*d; const prev = G.goal; let g; if (prev && prev.type === type && now < prev.until
&& Math.hypot(prev.x - gx0, prev.y - gy0) < 240) g = prev; else { g = {type: type, x: gx0, y: gy0, until: now + 800}; G.goal = g; } const vx = g.x - pp.x, vy = g.y - pp.y, vd = Math.hypot(vx, vy) || 1;
return {ux: vx/vd, uy: vy/vd, d: vd}; }; let mdx=0, mdy=0, eliteMode=false, eliteD=1e9; if (!G.god && elites.length && !popOpen) { let e0=null, ed=1e9; for (const e of elites) { const p=e.node.worldPosition;
const d=Math.hypot(p.x-pp.x, p.y-pp.y)||1; if (d<ed) { ed=d; e0=p; } } if (e0) { eliteMode = true; eliteD = ed; const rx=pp.x-e0.x, ry=pp.y-e0.y; const rd0=Math.hypot(rx,ry)||1; const ux=rx/rd0, uy=ry/rd0;
const tx=-uy, tyy=ux; if (ed > 300)      { mdx = -ux*1.6 + tx*0.8; mdy = -uy*1.6 + tyy*0.8; } else if (ed < 170) { mdx = ux*1.8 + tx*0.6;  mdy = uy*1.8 + tyy*0.6; }
else               { mdx = tx*2.0 - ux*0.25; mdy = tyy*2.0 - uy*0.25; } if (bThreat > 0.42 || nearEnemy < 120) { mdx *= 0.3; mdy *= 0.3; } } } G.eliteMode = eliteMode; G.eliteD = Math.round(eliteD);
let dx=0, dy=0, closeDropD=1e9; if (popOpen) { dx=0; dy=0; } else if (G.god) { let bx2=0, by2=0, bd=1e9, bosses=0; for (const e of elites) { bosses++; const p = e.node.worldPosition;
const d = Math.hypot(p.x-pp.x, p.y-pp.y)||1; if (d < bd) { bd = d; bx2 = p.x; by2 = p.y; } } G.bosses = bosses; G.bossD = bd < 1e9 ? Math.round(bd) : 0; G.elites = bosses; if (bosses) {
const rx = pp.x-bx2, ry = pp.y-by2, rd0 = Math.hypot(rx,ry)||1; const ux = rx/rd0, uy = ry/rd0; if (bd > 240)      { dx = -ux*1.8 - uy*0.9; dy = -uy*1.8 + ux*0.9; }
else if (bd < 130) { dx =  ux*1.3 - uy*0.7; dy =  uy*1.3 + ux*0.7; } else               { dx = -uy*1.6 - ux*0.2; dy =  ux*1.6 - uy*0.2; } } const gW = bosses ? 1.0 : 2.8; let hunt = 'idle'; if (hasChest) {
const g = goalDir('chest', cx, cy, cd), k = 2.6*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'chest'; closeDropD = g.d; } else if (hasMagnet && md < 2200) {
const g = goalDir('magnet', mx, my, md), k = (bosses ? 2.0 : 2.8)*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'magnet'; closeDropD = g.d; } else if (hasRare && rd < (bosses ? 800 : 1600)) {
const g = goalDir('rare', rx, ry, rd), k = gW*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'rare'; closeDropD = g.d; } else if (hasExp && ggD < (bosses ? 500 : 4000)) {
const g = goalDir('exp', ggx, ggy, ggD), k = (bosses ? 0.8 : 2.8)*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'exp'; closeDropD = g.d; } if (bosses) hunt = 'boss+' + hunt;
G.hunt = {enemies: enemies.length, nearest: Math.round(nearEnemy), bosses: bosses, bossD: G.bossD, chest: G.chest, rare: G.rare, exp: G.nearestDrop, target: hunt}; } else if (bThreat > 0.42) {
dx = bx*1.1 + ex*0.3; dy = by*1.1 + ey*0.3; } else if (eliteMode) { dx = mdx + ex*0.2 + bx*0.3; dy = mdy + ey*0.2 + by*0.3; } else if (hasChest) { const g = goalDir('chest', cx, cy, cd); closeDropD = g.d;
dx = g.ux*3.0*near(g.d) + ex*0.3; dy = g.uy*3.0*near(g.d) + ey*0.3; } else if (hasMagnet && md < 2000) { const g = goalDir('magnet', mx, my, md); closeDropD = g.d; dx = g.ux*2.9*near(g.d) + ex*0.3 + bx*0.4;
dy = g.uy*2.9*near(g.d) + ey*0.3 + by*0.4; } else if (hasRare && rd < 1600) { const g = goalDir('rare', rx, ry, rd); closeDropD = g.d; dx = g.ux*2.6*near(g.d) + ex*0.3 + bx*0.5; dy = g.uy*2.6*near(g.d) + ey*0.3 + by*0.5;
} else if (hasExp && ggD < 1100) { const g = goalDir('exp', ggx, ggy, ggD); closeDropD = g.d; dx = g.ux*2.8*near(g.d) + ex*0.3 + bx*0.4; dy = g.uy*2.8*near(g.d) + ey*0.3 + by*0.4; } else { dx = ex + bx; dy = ey + by; }
const m = Math.hypot(dx, dy); if (m > 0.001 && !popOpen) { const tx = dx / m, ty = dy / m; const alpha = (!G.god && bThreat > 0.42) ? 0.65 : 0.38; const sx = G.smooth.x * (1 - alpha) + tx * alpha;
const sy = G.smooth.y * (1 - alpha) + ty * alpha; const sm = Math.hypot(sx, sy); if (sm > 0.001) { G.smooth.x = sx / sm; G.smooth.y = sy / sm; } else { G.smooth.x = tx; G.smooth.y = ty; } let speedScale = 1.0;
if (!G.bosses && bThreat <= 0.42 && closeDropD < 100) { speedScale = Math.max(0.35, Math.min(1.0, closeDropD / 95)); } G.dir.x = G.smooth.x * speedScale; G.dir.y = G.smooth.y * speedScale; } else { G.smooth.x *= 0.5;
G.smooth.y *= 0.5; if (Math.hypot(G.smooth.x, G.smooth.y) < 0.05) { G.smooth.x = 0; G.smooth.y = 0; } G.dir.x = 0; G.dir.y = 0; } if (f.keyboardInput) { f.keyboardInput.dir.x=G.dir.x; f.keyboardInput.dir.y=G.dir.y; }
G.enemies=enemies.length; G.nearest=Math.round(nearEnemy); G.minute=f.minute; G.battleId=f.launchData && f.launchData.battleId; G.leftReviveNum=f.launchData && f.launchData.leftReviveNum;
} catch(e) { G.err=String(e).slice(0,120); } }, 60); return 'ok'; }"""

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
LIMIT_DAMAGE_JS = r"""(opt) => { const o = opt || {}; const LO = 0.05, HI = 0.10, REFILL_BELOW = 0.20; const S = window.__LIMIT_DMG = window.__LIMIT_DMG ||
{on: false, hits: 0, refills: 0, minRatio: 1, player: null, log: [], err: null}; if (o.on === false) { S.on = false; S.player = null; return 'off'; } S.on = true; let fc = null; const w = n => { if (fc || !n) return;
for (const c of (n.components || [])) if (c.__classname__ === 'fight') { fc = c; return; } for (const ch of (n.children || [])) w(ch); }; const sc = cc.director.getScene(); if (sc) w(sc);
if (!fc || !fc.player) return 'no player'; S.player = fc.player; const seen = window.__LIMIT_PROTOS = window.__LIMIT_PROTOS || []; let patched = 0; const scan = n => { if (!n) return;
for (const c of (n.components || [])) { if (!c || typeof c.setHP !== 'function') continue; let pr = Object.getPrototypeOf(c), d = 0; while (pr && d < 6) { if (Object.prototype.hasOwnProperty.call(pr, 'setHP')) break;
pr = Object.getPrototypeOf(pr); d++; } if (!pr || seen.indexOf(pr) >= 0) continue; seen.push(pr); const orig = pr.setHP; pr.setHP = function (target, e, i) { const st = window.__LIMIT_DMG;
const self = st && st.on ? st.player : null; if (self && target === self && self.state && !self.state.lose
&& self.data && self.data.default) { let mode = i; if (!mode) mode = (this.group === target.group) ? '+' : '-'; if (mode === '-') { const max = self.data.default.HP; if (max > 0) {
const dmg = max * (LO + Math.random() * (HI - LO)); st.hits++; if (st.log.length < 60)
st.log.push({t: Date.now(), dmg: Math.round(dmg), hp0: Math.round(self.data.HP)}); const r = orig.call(this, target, Object.assign({}, e, {value: dmg}), '-'); const ratio = self.data.HP / max;
if (ratio < st.minRatio) st.minRatio = ratio; if (ratio < REFILL_BELOW) { orig.call(this, target, {value: max}, '+');   // 低于 20% 立刻回满
st.refills++; } return r; } } } return orig.apply(this, arguments); }; patched++; } for (const ch of (n.children || [])) scan(ch); }; scan(cc.director.getScene()); S.protos = seen.length;
S.playerCls = fc.player.__classname__ || '?'; return patched ? ('patched+' + patched) : 'on'; }"""

# 停服/活动公告浮层：它是**外层 H5 的 HTML 弹窗**（不是 Cocos 节点！），
# 所以 popupParent 那套完全看不到它 —— 它会盖住画布，导致「开始游戏」点不动、卡住不开下一把。
JS_NOTICE_INFO = r"""() => { const c = document.querySelector('div[class*="index-module_container"]'); if (!c) return null; const t = (c.innerText || ''); if (!/公告|停服|升级维护|亲爱的玩家/.test(t)) return null;
const b = c.querySelector('button[class*="index-module_close"]'); return {len: t.length, hasClose: !!b, head: t.slice(0, 60)}; }"""

JS_CLOSE_NOTICE = r"""() => { const c = document.querySelector('div[class*="index-module_container"]'); if (c) { const b = c.querySelector('button[class*="index-module_close"]')
|| [...c.querySelectorAll('button,div,span,i,a')].find(e => { const t = (e.innerText || '').trim(); return t === '关闭' || /^[×✕✖]$/.test(t); }); if (b) { try { b.click(); } catch (e) {} return 'clicked'; } }
for (const b of document.querySelectorAll('button,div,span,i,a')) { const t = (b.innerText || '').trim(); if (t !== '关闭' && !/^[×✕✖]$/.test(t)) continue; const r = b.getBoundingClientRect();
if (r.width < 10 || r.height < 10 || r.width > 160) continue; try { b.click(); } catch (e) {} return 'fallback'; } return 'none'; }"""

# 节点世界坐标 -> 页面 CSS 坐标（同时返回当前窗口宽高，便于判断是否超出可视区域）
JS_WORLD_TO_CSS = r"""(pos) => { const vis = cc.view.getVisibleSize(); const canvas = document.querySelector('canvas'); const r = canvas.getBoundingClientRect(); return [r.left + pos.x / vis.width * r.width,
r.top + (vis.height - pos.y) / vis.height * r.height, window.innerWidth || 0, window.innerHeight || 0]; }"""

# 兜底：当按钮坐标超出可视区域或常规鼠标点击无效时，直接触发 Cocos cc.Button 点击事件
JS_COCOS_BTN_CLICK = r"""(args) => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of (n.children||[])) w(c); })(s); if (!pp) return 'no-pp';
const pops = pp.children.filter(c=>c.activeInHierarchy); let node = pops.find(c=>c.name===args.popup) || pops[0]; if (!node) return 'no-pop'; let target = null; (function findBtn(n){ if (target) return;
if (n.name === args.btn && n.activeInHierarchy) { const btn = (n.components||[]).find(c=>c.__classname__==='cc.Button' || c instanceof cc.Button); if (btn) { target = {n, btn}; return; } }
for (const c of (n.children||[])) findBtn(c); })(node); if (!target) return 'no-btn'; const {n, btn} = target; if (btn.clickEvents && btn.clickEvents.length && cc.Component && cc.Component.EventHandler) {
cc.Component.EventHandler.emitEvents(btn.clickEvents, {target: n, currentTarget: n}); } if (typeof n.emit === 'function') n.emit('click', btn); return 'emitted'; }"""

# 列出弹窗内全部按钮（含文字），由 Python 决策，避免误点付费项
JS_POPUP_TARGET = r"""(args) => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return null;
const pops = pp.children.filter(c=>c.activeInHierarchy); if (!pops.length) return null; let node = pops.find(c=>c.name===args.popup); if (!node) node = pops[0]; if (args.child) {
const dig=(n,d)=>{ if(!n.children||!n.children.length) return null; for(const c of n.children){ if(c.name===args.child && c.activeInHierarchy) return c; const r=dig(c,d+1); if(r) return r; } return null; };
const ch = dig(node,0); if (ch) node = ch; const wp = node.worldPosition; return {buttons:[{name:node.name, wp:{x:wp.x,y:wp.y}, label:childLabel(node)}]}; } const buttons = []; function childLabel(n){ let s='';
(function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string; for(const c of (m.children||[])) w3(c);})(n); return s.trim(); } (function w2(n){
const hasBtn=(n.components||[]).some(c=>c.__classname__==='cc.Button' || c instanceof cc.Button); if (hasBtn && n.activeInHierarchy) { const wp=n.worldPosition;
buttons.push({name:n.name, wp:{x:wp.x,y:wp.y}, label:childLabel(n)}); } for(const c of (n.children||[])) w2(c); })(node); return {buttons: buttons}; }"""

JS_ACTIVE_POPUPS = r"""() => { const s = cc.director.getScene(); let pp=null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return [];
return pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name); }"""

# 战斗内关键节点世界坐标（stopBtn/finalSkillButton/击杀金币/计时）
JS_HUD = r"""() => { let fight=null;const w=n=>{if(fight)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fight=n;return;} for(const ch of(n.children||[]))w(ch);};w(cc.director.getScene()); if(!fight) return null;
const find=(name)=>{let r=null;(function w2(n){if(r)return;if(n.name===name){r=n;return;} for(const c of (n.children||[])) w2(c);})(fight);return r;}; const labelStr=(n)=>{ if(!n) return ''; let s='';
(function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string; for(const c of (m.children||[])) w3(c);})(n); return s.trim(); };
const wp=(n)=>{ if(!n) return null; const p=n.worldPosition; return {x:p.x,y:p.y}; }; return { stopBtn: wp(find('stopBtn')), finalSkillButton: wp(find('finalSkillButton')), finalSkillCount: labelStr(find('countBadge')),
kills: labelStr(find('killCount')), gold: labelStr(find('goldCount')), timer: labelStr(find('secondLabel')), level: labelStr(find('levelLabel')), }; }"""

JS_HAS_FIGHT = """() => { if (!window.cc || !cc.director.getScene) return false; let found = false; const w = (n) => { if (found || !n) return;
for (const c of (n.components || [])) if (c.__classname__ === 'fight') { found = true; return; } for (const ch of (n.children || [])) w(ch); }; const s = cc.director.getScene(); if (s) w(s); return found; }"""

# 技能实时状态（技能档案抓取）：已拥有技能 + 本轮候选
JS_SKILLS_STATE = r"""() => { let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);}; w(cc.director.getScene()); if(!fc) return null;
return {active: (fc.serverActiveSkills||[]).map(a=>({type:a.skillType, name:a.skillName||null, level:a.level, num:a.num, max:a.max})), choices: (fc.serverSkillChoices||[]).map(c=>({type:c.skillType, num:c.num}))}; }"""

# 升级弹窗三张候选卡的文字
JS_SKILL_CARDS = r"""() => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return null;
const pop = pp.children.find(c=>c.name==='fightUpLevel' && c.activeInHierarchy); if (!pop) return null; const textOf = (n) => { let t='';
(function w2(m){ for(const c of (m.components||[])) if(typeof c.string==='string') t+=c.string; for(const c of (m.children||[])) w2(c); })(n); return t.trim(); }; const bg = pop.getChildByName('bg');
const cards = bg && bg.getChildByName('cards'); if (!cards) return null; const badgeOf = (n) => { let badge = null, stars = 0; (function w3(m){ for (const c of (m.children||[])) { if (!c.activeInHierarchy) continue;
if (c.name === 'new' || c.name === 'statusNew') badge = badge || 'new'; else if (c.name === 'max' || c.name === 'statusMax') badge = 'max'; else if (/^star-?\d+$/.test(c.name)) stars++; w3(c); } })(n);
return {badge: badge, stars: stars}; }; const out = []; for (const card of ['skillCard0','skillCard1','skillCard2']) { const node = cards.getChildByName(card); if (node && node.activeInHierarchy) {
const wp = node.worldPosition; const b = badgeOf(node); out.push({idx: parseInt(card.slice(-1), 10), text: textOf(node), max: b.badge === 'max', badge: b.badge, stars: b.stars, wp: {x: wp.x, y: wp.y}}); } } return out; }"""

# 技能上下文：已有主动技能(名/等级) + 被动数量 + 本轮候选
# 用于把「卡片文本」映射到「该技能当前等级」——这是判定满级浪费/升6质变的关键
JS_CHOICES = r"""() => { let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);}; w(cc.director.getScene()); if(!fc) return null; const actives = (fc.serverActiveSkills||[]).map(a=>({
name: a.skillName || null, type: a.skillType, level: a.level || 0})); let passiveNum = 0; try { passiveNum = Object.keys(fc.player.passiveSkill||{}).length; } catch(e) {}
const chs = (fc.serverSkillChoices||[]).map(c => ({ type: c.skillType, num: c.num, have: actives.some(a=>a.type===c.skillType)})); return {choices: chs, actives: actives, passiveNum: passiveNum}; }"""

JS_SNAPSHOT = r"""() => { const G = window.__BOT_STATE || {}; const f = window.__BOT_HELPERS && __BOT_HELPERS.getFight(); const o = {ts: Date.now()/1000, enemies: G.enemies, nearest: G.nearest, nearestDrop: G.nearestDrop,
minute: G.minute, battleId: G.battleId, leftReviveNum: G.leftReviveNum, dir: G.dir, popups: [], fight: !!f, threats: (G.threats||[]).slice(0,20), threatSeen: G.threatSeen ? Object.assign({}, G.threatSeen) : {},
dropTypes: G.dropTypes ? Object.assign({}, G.dropTypes) : {}, eliteMode: !!G.eliteMode, eliteD: G.eliteD, elites: G.elites, chest: G.chest, buff: G.buff, rare: G.rare, bosses: G.bosses, bossD: G.bossD, hunt: G.hunt};
try { if (f) { const p = f.player.node.worldPosition; o.pos = [Math.round(p.x), Math.round(p.y)]; o.hp = f.player.data ? f.player.data.HP : null;
o.maxhp = (f.player.data && f.player.data.default) ? f.player.data.default.HP : null; try { o.inv = f.player.isInvincible ? f.player.isInvincible() : null; } catch(e) {}
if (window.__GOD) o.god = {on: window.__GOD.on, calls: window.__GOD.calls, hpMin: window.__GOD.hpMin, died: window.__GOD.diedTicks}; if (window.__LIMIT_DMG) o.limit = {on: window.__LIMIT_DMG.on,
hits: window.__LIMIT_DMG.hits, refills: window.__LIMIT_DMG.refills, minRatio: window.__LIMIT_DMG.minRatio, protos: window.__LIMIT_DMG.protos}; o.skills = f.activeSkills ? f.activeSkills.length : null;
o.stage = f.launchData ? f.launchData.stage : null; try { o.exp = f.expProgressBar ? Math.round((f.expProgressBar.progress || 0) * 100) : null; } catch(e) { o.exp = null; } try { o.upgradeRoundId = f.upgradeRoundId;
o.skillChoiceRoundId = f.skillChoiceRoundId; } catch(e) {} } const find2 = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return; for(const c of n.components) if(pred(c)) r.push(c);
for(const ch of (n.children||[])) w(ch); }; const s=cc.director.getScene(); if(s) w(s); return r; }; const bis = find2(c=>c.__classname__==='bulletItem'); const sis = find2(c=>c.__classname__==='stonyItem');
o.bullets = {bi: bis.length, si: sis.length}; if (bis.length || sis.length) { const it = (bis[0] || sis[0]); const ch=[]; let e=it.node; while(e && ch.length<5){ ch.push(e.name); e=e.parent; }
const fd={}; for(const k of Object.keys(it)){ if(k.startsWith('_')) continue; const v=it[k]; if(typeof v==='number'||typeof v==='boolean'||typeof v==='string') fd[k]=v; } const q=it.node.worldPosition;
o.bulletSample = {cls: it.__classname__, chain: ch.join('>'), pos:[Math.round(q.x),Math.round(q.y)], f: JSON.stringify(fd).slice(0,200)}; } const s = cc.director.getScene(); let pp=null;
(function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (pp) o.popups = pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name);
} catch(e) { o.err = String(e).slice(0,80); } return o; }"""

# 开始游戏按钮状态：免费 / 消耗体力 / 需付费或兑换（每日 30 体力用尽即止）
JS_START_INFO = r"""() => {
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
}"""

CLICK_START_JS = r"""() => { [...document.querySelectorAll('*')]
.filter(e=>e.scrollHeight>e.clientHeight+50 && e.clientHeight>200)
.forEach(e=>e.scrollTop=e.scrollHeight); const items = [...document.querySelectorAll('button,a')].filter(e=>
/Action-module_item/.test(e.className||'')); const btn = items.find(e => e.tagName === 'BUTTON') || (items.length ? items[items.length-1] : null); if (!btn) return 'nf'; btn.click(); return 'ok'; }"""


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


from strategy import StrategyMixin, set_loggers as _set_strategy_loggers
_set_strategy_loggers(log, log_summary)


class MagicKnightBot(StrategyMixin):
    def __init__(self, rid=84452, rounds=0, headless=False, no_move=False, god=False,
                 gap_min=DEFAULT_GAP_MIN, gap_max=DEFAULT_GAP_MAX,
                 play_min=DEFAULT_PLAY_MIN, play_max=DEFAULT_PLAY_MAX,
                 rest_min=DEFAULT_REST_MIN, rest_max=DEFAULT_REST_MAX,
                 limit_dmg=False, skill_strategy="default",
                 hero_strategy="default", global_strategy=None,
                 auto_claim_daily=True, auto_claim_ach=True,
                 auto_claim_week_ach=None, auto_claim_perm_ach=None, round_mode=None,
                 stamp_limit_enabled=DEFAULT_STAMP_LIMIT_ENABLED,
                 stamp_limit_threshold=DEFAULT_STAMP_LIMIT_THRESHOLD):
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
        self.global_strategy = global_strategy if global_strategy in ("default", "weekly_perm_optimal", "custom") else None
        if self.global_strategy == "weekly_perm_optimal":
            skill_strategy = "weekly_perm_optimal"
            hero_strategy = "achievement_priority"
        elif self.global_strategy == "default":
            skill_strategy = "default"
            hero_strategy = "default"
        self.skill_strategy = skill_strategy if skill_strategy in ("default", "weekly_achievement", "weekly_perm_optimal") else "default"
        self.active_skill_strategy = self.skill_strategy
        self.hero_strategy = hero_strategy if hero_strategy in ("default", "achievement_priority") else "default"
        self.current_hid = None
        self.current_hcid = None
        self.auto_claim_daily = bool(auto_claim_daily)
        self.auto_claim_week_ach = bool(auto_claim_ach) if auto_claim_week_ach is None else bool(auto_claim_week_ach)
        self.auto_claim_perm_ach = False if auto_claim_perm_ach is None else bool(auto_claim_perm_ach)
        self.auto_claim_ach = bool(self.auto_claim_week_ach or self.auto_claim_perm_ach)
        self._manual_claim_pending = False
        self._manual_claim_ach_pending = False
        self.weekly_skill_counts = {}   # {技能名: 本周累计达成次数}
        self.perm_skill_counts = {}     # {技能名: 永久累计达成次数}
        self.deferred_innate_skills = set()
        self._claim_lock = threading.Lock()
        self._cached_week_key = self._current_week_key()
        self._ach_fetch_fail_streak = 0
        self.stamp_limit_enabled = bool(stamp_limit_enabled)
        try:
            self.stamp_limit_threshold = max(0, int(float(stamp_limit_threshold if stamp_limit_threshold is not None else DEFAULT_STAMP_LIMIT_THRESHOLD)))
        except Exception:
            self.stamp_limit_threshold = DEFAULT_STAMP_LIMIT_THRESHOLD
        self._stamp_query_fail_streak = 0
        self._stamp_warn_active = False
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
        self._cycle_start_ts = time.monotonic()
        self._play_threshold_min = 0.0
        self._stop = False            # 强制停止：立即在所有检查点中止
        self._stop_after_round = False  # 本局完成后停止：对局中等待结算后退出，局间/休息立即退出
        self._skip_rest_event = threading.Event()
        self._stop_event = threading.Event()
        os.makedirs(LOGDIR, exist_ok=True)

    def skip_rest(self):
        """手动跳过当前防沉迷休息，立即唤醒休息等待进入下一局"""
        self._skip_rest_event.set()

    def request_stop(self):
        self._stop = True
        self._stop_event.set()
        self._skip_rest_event.set()

    def request_stop_after_round(self):
        self._stop_after_round = True
        self._stop_event.set()

    def _reset_play_cycle(self):
        """重置连续对局计时并随机生成本轮连续对局时长阈值（分钟）"""
        self._cycle_start_ts = time.monotonic()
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
        elapsed_min = (time.monotonic() - self._cycle_start_ts) / 60.0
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
        rest_s = max(1.0, rest_m * 60.0)
        total_sec = max(1, int(round(rest_s)))
        elapsed_min = (time.monotonic() - self._cycle_start_ts) / 60.0
        log_summary("触发定时休息：已连续对局 %.1f 分钟，进入休息 %.1f 分钟（%g~%g 分钟）"
                    % (elapsed_min, rest_m, r_lo, r_hi))
        log("进入定时休息：预计 %.1f 分钟（%g~%g 分钟）" % (rest_m, r_lo, r_hi))
        self._skip_rest_event.clear()
        nxt = time.monotonic() + rest_s
        skipped = False
        try:
            while True:
                if self._stop or self._stop_after_round:
                    log("休息期间收到停止信号，退出")
                    return
                left = nxt - time.monotonic()
                if left <= 0:
                    break
                sec_left = max(0, int(round(left)))
                mm, ss = divmod(sec_left, 60)
                emit_status("休息中 · 剩余 %02d:%02d|%d|%d" % (mm, ss, sec_left, total_sec))
                if self._skip_rest_event.wait(timeout=min(1.0, left)):
                    if self._stop or self._stop_after_round:
                        log("休息期间收到停止信号，退出")
                        return
                    skipped = True
                    break
        finally:
            emit_status("")
        if not self._stop:
            if skipped:
                log("用户手动跳过剩余休息，立即开始下一局")
                log_summary("用户手动跳过剩余休息，立即开始下一局")
            else:
                log("定时休息结束，恢复挂机对局")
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
        nxt = time.monotonic() + wait_s
        try:
            while True:
                left = nxt - time.monotonic()
                if left <= 0:
                    break
                if self._stop or self._stop_after_round:
                    log("等待期间收到停止信号，退出")
                    return
                if self._should_rest():
                    log("局间等待期间达到连续对局时长阈值，提前结束等待并进入休息")
                    return
                sec_left = max(0, int(round(left)))
                mm, ss = divmod(sec_left, 60)
                emit_status("局间等待 · 剩余 %d 分 %02d 秒" % (mm, ss))
                if self._stop_event.wait(timeout=min(1.0, left)):
                    log("等待期间收到停止信号，退出")
                    return
        finally:
            emit_status("")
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

    def _ensure_browser_login_cookies(self):
        """若浏览器内缺少 acf_uid 或与当前选中账号不一致（切换账号后常见），自动清旧并补注入新账号 Cookie。"""
        try:
            st = get_current_account_stats() or {}
            target_uid = str(st.get("uid") or "").strip()
            if target_uid == "default":
                target_uid = ""
            cur_cks = self.ctx.cookies("https://www.douyu.com") or []
            cur_uid = ""
            for c in cur_cks:
                if c.get("name") == "acf_uid" and c.get("value"):
                    cur_uid = str(c.get("value")).strip()
                    break
            if cur_uid and (not target_uid or cur_uid == target_uid):
                return
            saved_ck = get_saved_douyu_cookie(target_uid or None)
            if not saved_ck or "acf_uid=" not in saved_ck:
                return
            if cur_uid and target_uid and cur_uid != target_uid and hasattr(self.ctx, "clear_cookies"):
                self.ctx.clear_cookies()
            to_set = []
            for part in saved_ck.split(";"):
                k, sep, v = part.strip().partition("=")
                k = k.strip()
                if not sep or not k:
                    continue
                to_set.append({
                    "name": k,
                    "value": v.strip(),
                    "domain": ".douyu.com",
                    "path": "/",
                    "secure": True,
                })
            if to_set and hasattr(self.ctx, "add_cookies") and self.ctx.add_cookies(to_set):
                if cur_uid and target_uid and cur_uid != target_uid:
                    log("[Cookie同步] 检测到浏览器登录态(%s)与当前账号(%s)不一致，已清理旧 Cookie 并注入新账号 %d 项 Cookie" % (cur_uid, target_uid, len(to_set)))
                else:
                    log("[Cookie同步] 检测到浏览器内缺少登录态，已自动从本地缓存补注入 %d 项 Cookie" % len(to_set))
        except Exception:
            pass

    def open_panel(self):
        pg = self.page
        self._ensure_browser_login_cookies()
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
            try:
                diag = pg.evaluate("""() => {
                  const gl = (() => {
                    try {
                      const c = document.createElement('canvas');
                      return !!(c.getContext('webgl2') || c.getContext('webgl') || c.getContext('experimental-webgl'));
                    } catch (e) { return 'ERR:' + e.message; }
                  })();
                  const txt = ((document.body && document.body.innerText) || '').replace(/\\s+/g, ' ').slice(0, 140);
                  return {url: location.href, title: document.title, hasCC: !!window.cc, webgl: gl, body: txt};
                }""") or {}
                has_uid = any(c.get("name") == "acf_uid" and c.get("value") for c in (self.ctx.cookies("https://www.douyu.com") or []))
                log("[加载诊断] has_acf_uid=%s url=%s title=%s hasCC=%s webgl=%s body=%s" % (
                    has_uid, diag.get("url"), diag.get("title"), diag.get("hasCC"), diag.get("webgl"), diag.get("body"),
                ))
                os.makedirs(LOGDIR, exist_ok=True)
                pg.screenshot(path=os.path.join(LOGDIR, "open_panel_timeout.png"))
                log("[加载诊断] 已保存超时截图: %s" % os.path.join(LOGDIR, "open_panel_timeout.png"))
            except Exception as de:
                log("[加载诊断] 采集失败: %s" % de)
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
        self._sync_douyu_cookies()
        self.refresh_stamp_balance(silent=True)

    def _sync_douyu_cookies(self):
        """将当前浏览器的斗鱼 Cookie 缓存到本地，供待机纯 HTTP 静默查询使用"""
        if not self.uid or not getattr(self, "ctx", None):
            return
        try:
            cookies = self.ctx.cookies("https://www.douyu.com")
            ck_header = "; ".join(
                "%s=%s" % (c.get("name"), c.get("value"))
                for c in (cookies or [])
                if c.get("name")
            )
            if ck_header:
                save_douyu_cookie(self.uid, ck_header)
        except Exception:
            pass

    def refresh_stamp_balance(self, silent=True):
        """通过斗鱼背包静默接口查询当前持有的陪伴印章数量并持久化"""
        if not self.uid or not getattr(self, "page", None):
            return None
        try:
            res = self.page.evaluate(
                """async (rid) => { try { const r = await fetch(`/japi/prop/backpack/web/v5?rid=${rid}`, {credentials: 'include'}); const j = await r.json(); if (!j || j.error !== 0 || !j.data || !Array.isArray(j.data.list)) return null;
const it = j.data.list.find(x => x && (Number(x.id) === 3410 || x.name === '陪伴印章')); return it ? Number(it.count || 0) : 0; } catch (e) { return null; } }""",
                self.rid,
            )
            if res is not None:
                cnt = max(0, int(res))
                save_stamp_balance(self.uid, cnt)
                self._stamp_query_fail_streak = 0
                if getattr(self, "_stamp_warn_active", False):
                    self._stamp_warn_active = False
                    emit_status("__CLEAR_STAMP_WARN__")
                if not silent:
                    log("[背包余额] 陪伴印章: %d" % cnt)
                return cnt
        except Exception:
            pass
        return None

    @staticmethod
    def _is_sunday_utc8(now_ts=None):
        """判定当前（UTC+8）是否为周日"""
        ts = time.time() if now_ts is None else float(now_ts)
        dt = datetime.datetime.fromtimestamp(ts, datetime.timezone(datetime.timedelta(hours=8)))
        return dt.weekday() == 6

    def _query_stamp_with_retry(self, retry_interval=3.0, max_wait=30.0):
        """查询陪伴印章余额：失败时每 3 秒重试一次，超过 30 秒仍失败才放弃"""
        cnt = self.refresh_stamp_balance(silent=True)
        if cnt is not None:
            return cnt
        t0 = time.monotonic()
        while not self._stop:
            elapsed = time.monotonic() - t0
            rem = max_wait - elapsed
            if rem <= 0:
                break
            step = min(float(retry_interval), rem)
            end_sleep = time.monotonic() + step
            while not self._stop and time.monotonic() < end_sleep:
                time.sleep(min(0.25, max(0.0, end_sleep - time.monotonic())))
            if self._stop:
                return None
            cnt = self.refresh_stamp_balance(silent=True)
            if cnt is not None:
                return cnt
        if self._stop:
            return None
        self._stamp_query_fail_streak += 1
        if self._stamp_query_fail_streak > 3:
            self._stamp_warn_active = True
            log_summary("[印章控领] ⚠️ 连续 %d 次查询陪伴印章余额失败（已超 30 秒重试上限），本次暂不自动领取成就，请检查网络或登录状态"
                        % self._stamp_query_fail_streak)
        return None

    def _resolve_ach_claim_flags(self, want_week, want_perm, is_manual=False):
        """根据「按印章数动态控领」规则计算本次实际应领取的周成就/永久成就开关"""
        w = bool(want_week)
        p = bool(want_perm)
        if is_manual or not getattr(self, "stamp_limit_enabled", False) or (not w and not p):
            return w, p
        is_sunday = self._is_sunday_utc8()
        stamp_cnt = self._query_stamp_with_retry(retry_interval=3.0, max_wait=30.0)
        if stamp_cnt is None:
            eff_w = bool(w and is_sunday)
            eff_p = False
            if eff_w:
                log("[印章控领] 余额查询失败，今日为周日照常领取周成就，永久成就跳过等待下局重试")
            else:
                log("[印章控领] 余额查询失败，跳过本次成就领取（避免误领），下一局完成后重试")
            return eff_w, eff_p
        if stamp_cnt >= self.stamp_limit_threshold:
            eff_w = bool(w and is_sunday)
            eff_p = False
            if w and is_sunday:
                log("[印章控领] 当前印章 %d >= 阈值 %d，今日为周日：周成就照常全领，永久成就暂存"
                    % (stamp_cnt, self.stamp_limit_threshold))
            else:
                log("[印章控领] 当前印章 %d >= 阈值 %d，暂停自动领取周成就/永久成就"
                    % (stamp_cnt, self.stamp_limit_threshold))
            return eff_w, eff_p
        return w, p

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
            self.page.evaluate("""() => { for (const el of document.querySelectorAll('button,div,span,a')) { if ((el.innerText || '').trim() === '关闭') { el.click(); return true; } } return false; }""")
            time.sleep(0.4)
        except Exception:
            pass

    def _has_claimable_daily_rewards(self):
        """前置检测：查询 userTask/panelInfo 与红点状态，判断是否存在未领取的每日玩法奖励。
        返回 True(有或未知需检查) / False(明确无未领取奖励)。
        """
        try:
            res = self.page.evaluate("""async (rid) => { try { const r = await fetch(`/japi/revenuenc/web/acthero/userTask/panelInfo?rid=${rid}`, {credentials: 'include'}); const j = await r.json(); const data = (j && j.data) || {}; const lists = [];
if (data.accLoginTasks) lists.push(...Object.values(data.accLoginTasks)); if (Array.isArray(data.dayTasks)) lists.push(...data.dayTasks);
const claimable = lists.filter(t => t && t.taskStatus === 2 && t.taskType !== 2).length; return {ok: true, claimable, total: lists.length}; } catch (e) { return {ok: false, err: String(e).slice(0, 60)}; } }""", self.rid)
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
            res = self.page.evaluate("""async ({uid, rid, ctn}) => { try { const pr = await fetch(`/japi/revenuenc/web/acthero/userTask/panelInfo?rid=${rid}&uid=${uid}`, {credentials: 'include'}); const pj = await pr.json();
if (!pj || pj.error !== 0 || !pj.data) return {ok: false, reason: 'panel_err'}; const todoIds = []; const seen = new Set(); const scan = (obj) => { if (!obj || typeof obj !== 'object') return;
if (Array.isArray(obj)) { obj.forEach(scan); return; } if (obj.taskId !== undefined && Number(obj.taskStatus) === 2) { const tid = String(Math.round(Number(obj.taskId)));
const isPay = (Number(obj.type) === 2 || Number(obj.taskType) === 2) && Number(obj.total || 0) >= 1000; if (!isPay && !seen.has(tid)) { seen.add(tid); todoIds.push(tid); } return; }
for (const v of Object.values(obj)) scan(v); }; scan(pj.data); if (!todoIds.length) return {ok: true, claimed: 0, rewards: {}}; const rewards = {}; let claimed = 0; for (let idx = 0; idx < todoIds.length; idx++) {
const tid = todoIds[idx]; if (idx > 0) await new Promise(rs => setTimeout(rs, 60)); const body = `ctn=${encodeURIComponent(ctn)}&rid=${rid}&uid=${uid}&taskId=${tid}`;
const rr = await fetch('/japi/revenuenc/web/acthero/userTask/receiveAward', { method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body, }); const rj = await rr.json();
if (rj && rj.error === 0) { claimed += 1; const lst = (rj.data && Array.isArray(rj.data.list)) ? rj.data.list : (Array.isArray(rj.data) ? rj.data : []); for (const aw of lst) {
const nm = String(aw.awardName || '').trim(); const num = Math.round(Number(aw.awardNumShow || aw.awardNum || 0)); if (nm && num > 0) rewards[nm] = (rewards[nm] || 0) + num; } } } return {ok: true, claimed, rewards};
} catch (e) { return {ok: false, reason: String(e)}; } }""", {"uid": self.uid, "rid": self.rid, "ctn": ctn})
            if res and res.get("ok"):
                cnt = int(res.get("claimed") or 0)
                r_dict = {}
                _merge_rewards(r_dict, res.get("rewards"))
                if cnt > 0:
                    self.task_red_flag = 0
                    if r_dict:
                        record_source_rewards(self.uid, self.nn, "daily_task", r_dict, trigger="手动领奖" if manual else "自动领奖")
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
        with self._claim_lock:
            return self._claim_daily_tasks_impl(timeout=timeout, manual=manual)

    def _claim_daily_tasks_impl(self, timeout=15, manual=False):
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
                res = pg.evaluate("""() => { const SKIP = /鱼翅|充值|消费|送礼/; for (const btn of document.querySelectorAll('button')) { if (btn.disabled || btn.__botClaimed) continue; if ((btn.innerText || '').trim() !== '领取') continue;
let card = btn.parentElement; let head = ''; for (let i = 0; i < 6 && card; i++) { const txt = card.innerText || ''; if (/已过关|已登录|已达|已消费/.test(txt)) { head = txt.split('\\n')[0].trim(); break; }
card = card.parentElement; } if (SKIP.test(head)) continue; let nums = []; let rewardText = ''; let cardBox = btn.parentElement; for (let i = 0; i < 6 && cardBox; i++) { const t = cardBox.innerText || '';
if (/已过关|已登录|已达|已消费/.test(t)) break; cardBox = cardBox.parentElement; } if (cardBox) { const allBtns = [...cardBox.querySelectorAll('button')].filter(
x => /^(领取|已领取)$/.test((x.innerText || '').trim())
); const idx = allBtns.indexOf(btn); const segs = (cardBox.innerText || '').split(/\\b(?:已领取|领取)\\b/); if (idx >= 0 && idx + 1 < segs.length) { rewardText = segs[idx + 1] || '';
const lines = rewardText.split(/\\s+/).map(s => s.trim()).filter(Boolean); for (const s of lines) { if (/^\\d+$/.test(s)) nums.push(parseInt(s, 10)); } } } btn.__botClaimed = true;
btn.scrollIntoView({block: 'center', inline: 'center'}); btn.click(); return {head: head || '任务', nums: nums, rewardText: rewardText}; } return null; }""")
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
                    record_source_rewards(self.uid, self.nn, "daily_task", r_dict, trigger="手动领奖" if manual else "自动领奖")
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
        """在首页静默查询周成就与永久成就接口，不跳转成就页。支持部分接口容错，返回 (week_list|None, perm_list|None)。"""
        if not self.uid:
            return None, None
        try:
            res = self.page.evaluate("""async ({uid, rid}) => { const safeJson = async (url) => { try { const r = await fetch(url, {credentials: 'include'}); return await r.json(); } catch (e) { return null; } }; const [jw, jp] = await Promise.all([
safeJson(`/japi/revenuenc/web/acthero/collect/userListWeek?uid=${uid}&rid=${rid}`), safeJson(`/japi/revenuenc/web/acthero/collect/userList?uid=${uid}&rid=${rid}`), ]); const wOk = !!(jw && jw.error === 0);
const pOk = !!(jp && jp.error === 0); if (wOk || pOk) { return { ok: true, week: wOk ? (((jw.data || {}).list) || []) : null, perm: pOk ? (((jp.data || {}).list) || []) : null, }; } return {ok: false}; }""", {"uid": self.uid, "rid": self.rid})
            if res and res.get("ok"):
                return res.get("week"), res.get("perm")
        except Exception:
            pass
        return None, None

    def _claim_achievements_silent(self, w_pre, p_pre, manual=False):
        """在首页串行静默调用 userFetchAwardWeek / userFetchAward 领取所有可领成就（带退避重试），返回领取数量"""
        ctn = self._get_ctn()
        if not self.uid or not ctn:
            return None
        tasks = []
        for is_week, lst in ((True, w_pre or []), (False, p_pre or [])):
            for item in lst:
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
        check_stamp_limit = bool(not manual and getattr(self, "stamp_limit_enabled", False))
        stamp_thresh = int(getattr(self, "stamp_limit_threshold", DEFAULT_STAMP_LIMIT_THRESHOLD))
        allow_sunday_week = bool(self._is_sunday_utc8())
        try:
            res = self.page.evaluate("""async ({uid, rid, ctn, tasks, checkStampLimit, stampThreshold, allowSundayWeek}) => { const queryStamp = async () => { try { const br = await fetch(`/japi/prop/backpack/web/v5?rid=${rid}`, {credentials: 'include'});
const bj = await br.json(); if (!bj || bj.error !== 0 || !bj.data || !Array.isArray(bj.data.list)) return null; const it = bj.data.list.find(x => x && (Number(x.id) === 3410 || x.name === '陪伴印章'));
return it ? Number(it.count || 0) : 0; } catch (e) { return null; } }; try { let claimed = 0; const rewards = {}; let stoppedByLimit = false; let stopStamp = null; let limitExhausted = false;
for (let idx = 0; idx < tasks.length; idx++) { const t = tasks[idx]; const needLimit = checkStampLimit && !(t.week && allowSundayWeek); if (needLimit) { if (limitExhausted) continue; const curStamp = await queryStamp();
if (curStamp === null || curStamp >= stampThreshold) { stoppedByLimit = true; stopStamp = curStamp; limitExhausted = true; continue; } } if (idx > 0) await new Promise(rs => setTimeout(rs, 60)); const url = t.week
? '/japi/revenuenc/web/acthero/collect/userFetchAwardWeek'
: '/japi/revenuenc/web/acthero/collect/userFetchAward'; const body = `ctn=${encodeURIComponent(ctn)}&rid=${rid}&uid=${uid}&hs=${t.hs}&id=${t.id}&step=${t.step}`; for (let attempt = 0; attempt < 3; attempt++) {
if (attempt > 0) await new Promise(rs => setTimeout(rs, attempt === 1 ? 150 : 400)); try { const r = await fetch(url, { method: 'POST', credentials: 'include',
headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body, }); const j = await r.json(); if (j && j.error === 0) { claimed += 1; const lst = Array.isArray(j.data) ? j.data : ((j.data && j.data.list) || []);
for (const aw of lst) { const nm = String(aw.awardName || '').trim(); const num = Math.round(Number(aw.awardNumShow || aw.awardNum || 0)); if (nm && num > 0) rewards[nm] = (rewards[nm] || 0) + num; } break; }
} catch (err) {} } } return {ok: true, claimed, rewards, stoppedByLimit, stopStamp}; } catch (e) { return {ok: false, reason: String(e)}; } }""", {
                "uid": self.uid,
                "rid": self.rid,
                "ctn": ctn,
                "tasks": tasks,
                "checkStampLimit": check_stamp_limit,
                "stampThreshold": stamp_thresh,
                "allowSundayWeek": allow_sunday_week,
            })
            if res and res.get("ok"):
                cnt = int(res.get("claimed") or 0)
                if res.get("stoppedByLimit"):
                    st_val = res.get("stopStamp")
                    if st_val is not None:
                        save_stamp_balance(self.uid, int(st_val))
                        log("[印章控领] 逐条复检：当前印章 %d >= 阈值 %d，已暂停领取剩余成就"
                            % (int(st_val), stamp_thresh))
                    else:
                        log("[印章控领] 逐条复检：余额查询失败，已暂停领取剩余成就（下局重试）")
                r_dict = {}
                _merge_rewards(r_dict, res.get("rewards"))
                if cnt > 0 and r_dict:
                    record_source_rewards(self.uid, self.nn, "achievement", r_dict, trigger="手动领奖" if manual else "自动领奖")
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

    def claim_achievements(self, claim=True, manual=False, claim_week=None, claim_perm=None):
        """获取图鉴（成就墙：周成就 + 永久成就）进度信息，并按 claim_week / claim_perm 优先静默接口领取"""
        with self._claim_lock:
            return self._claim_achievements_impl(
                claim=claim, manual=manual, claim_week=claim_week, claim_perm=claim_perm
            )

    def _claim_achievements_impl(self, claim=True, manual=False, claim_week=None, claim_perm=None):
        if claim is False and claim_week is None and claim_perm is None:
            do_week, do_perm = False, False
        elif claim_week is not None or claim_perm is not None:
            do_week = bool(claim_week) if claim_week is not None else bool(claim)
            do_perm = bool(claim_perm) if claim_perm is not None else bool(claim)
        else:
            do_week = bool(claim)
            do_perm = bool(claim)
        any_claim = bool(do_week or do_perm)
        pg = self.page
        w_pre, p_pre = self._fetch_achievement_lists()
        if w_pre is not None or p_pre is not None:
            self._ach_fetch_fail_streak = 0
            wt, wp, wc = self._summarize_ach_list(w_pre)
            pt, pp, pc = self._summarize_ach_list(p_pre)
            wc_eff = wc if do_week else 0
            pc_eff = pc if do_perm else 0
            need_skill_map = (
                (self.skill_strategy == "weekly_achievement" and not self.weekly_skill_counts)
                or (self.skill_strategy == "weekly_perm_optimal"
                    and (not self.weekly_skill_counts or (p_pre is not None and not self.perm_skill_counts)))
            )
            if (not any_claim or (wc_eff == 0 and pc_eff == 0)) and not need_skill_map:
                log("成就检查(静默): 周成就 %d项(有进度%d/可领%d), 永久成就 %d项(有进度%d/可领%d), 无需跳转"
                    % (wt, wp, wc, pt, pp, pc))
                if self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal") and self.weekly_skill_counts:
                    self.active_skill_strategy = self.skill_strategy
                return 0
            if any_claim and (wc_eff > 0 or pc_eff > 0) and not need_skill_map:
                silent_cnt = self._claim_achievements_silent(
                    w_pre if do_week else None,
                    p_pre if do_perm else None,
                    manual=manual,
                )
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
                        clicked = pg.evaluate("""() => { const closeTexts = new Set(['关闭', '×', '✕', '✖', '确定']); for (const e of document.querySelectorAll('button,div,span,a,i')) { const txt = (e.innerText || '').trim(); const cls = String(e.className || '');
const aria = String(e.getAttribute && e.getAttribute('aria-label') || ''); if (closeTexts.has(txt) || /close/i.test(cls) || /close|关闭/i.test(aria)) { const r = e.getBoundingClientRect();
if (r.width > 0 && r.height > 0 && r.width < 120 && r.height < 120) { e.click(); return true; } } } return false; }""")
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
                            got = pg.evaluate("""() => { for (const btn of document.querySelectorAll('button')) { if (btn.disabled || btn.__botClaimed) continue; if ((btn.innerText || '').trim() !== '领取') continue; let boxText = ''; let p = btn.parentElement;
for (let i = 0; i < 3 && p; i++) { if ((p.innerText || '').includes('奖励')) { boxText = p.innerText; break; } p = p.parentElement; } btn.__botClaimed = true; btn.scrollIntoView({block: 'center'}); btn.click();
return boxText || 'ok'; } return null; }""")
                            if not got:
                                break
                            r_dict = {}
                            for m_r in re.finditer(r"([^\s:：x×\n]+)\s*[x×]\s*(\d+)", str(got)):
                                r_dict[m_r.group(1)] = r_dict.get(m_r.group(1), 0) + int(m_r.group(2))
                            if r_dict:
                                record_source_rewards(self.uid, self.nn, "achievement", r_dict, trigger="手动领奖" if manual else "自动领奖")
                                for k, v in r_dict.items():
                                    total_ach_rewards[k] = total_ach_rewards.get(k, 0) + v
                            claimed_cnt += 1
                            log("  自动领取[%s]成就奖励: %s (%s)" % (tab_name, c["text"], format_rewards(r_dict)))
                            time.sleep(0.6)
                    except Exception as ce:
                        log("  成就卡片处理跳过(%s): %s" % (c["text"], str(ce)[:60]))
                    finally:
                        close_ach_modal()

            def _scrape_skill_dom():
                smap = {}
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
                            smap[c["name"]] = c["cur"]
                        break
                    time.sleep(0.4)
                for a, b in (("立场", "力场"), ("回旋镖", "胡萝卜")):
                    if a in smap and b not in smap:
                        smap[b] = smap[a]
                    elif b in smap and a not in smap:
                        smap[a] = smap[b]
                return smap

            # 解析周成就页面 DOM 技能进度：{技能名: 本周累计次数}
            skill_map = _scrape_skill_dom()
            if skill_map:
                self.weekly_skill_counts = skill_map

            w_lst = week_data[-1] if week_data else []
            wt, wp, wc = summarize(w_lst)
            if not wt and skill_map:
                wt = len(skill_map)
                wp = sum(1 for v in skill_map.values() if v > 0)
            has_wk_dom = pg.evaluate(
                "() => !!document.querySelector('button[data-lighted=\"true\"]:not([data-received=\"true\"])')")
            if do_week and (has_wk_dom or wc > 0 or (not week_data and wp > 0)):
                claim_current_tab("周成就", w_lst)

            need_perm_dom = (self.skill_strategy == "weekly_perm_optimal" and not self.perm_skill_counts)
            if (do_perm or need_perm_dom) and not self._stop and not pg.is_closed():
                perm_tab = pg.locator("text=永久成就").first
                if perm_tab.count():
                    perm_tab.click(timeout=5000)
                    time.sleep(1.5)
                if need_perm_dom:
                    ps_map = _scrape_skill_dom()
                    if ps_map:
                        self.perm_skill_counts = ps_map
                p_lst = perm_data[-1] if perm_data else []
                pt, pp, pc = summarize(p_lst)
                if do_perm:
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
            if self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal"):
                if self.weekly_skill_counts:
                    self.active_skill_strategy = self.skill_strategy
                    under30 = sorted((k, v) for k, v in self.weekly_skill_counts.items() if v < 30)
                    if self.skill_strategy == "weekly_perm_optimal" and p_lst is not None:
                        under200 = sum(1 for v in self.perm_skill_counts.values() if v < 200)
                        log("成就双修策略就绪：周未满30技能 %d 个，永久未满200技能 %d 个"
                            % (len(under30), under200))
                    else:
                        log("周成就策略就绪：未满30次技能 %d 个（%s）"
                            % (len(under30), ", ".join("%s:%d" % (k, v) for k, v in under30[:8])))
                else:
                    self.active_skill_strategy = "default"
                    log("!! [警告] 周成就进度抓取失败，已安全降级为「默认策略」")
        except Exception as e:
            log_exc("成就检查异常", e)
            if self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal") and not self.weekly_skill_counts:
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

    def refresh_free_left(self, optimistic_dec=False):
        """静默刷新当前剩余体力（leftDayFreeGameNum），接口异常时可乐观扣减 1 次"""
        try:
            res = self.page.evaluate(
                """async (rid) => { try { const r = await fetch(`/japi/revenuenc/web/acthero/basics/panelInfo?rid=${rid}`, {credentials: 'include'}); const j = await r.json(); if (!j || j.error !== 0 || !j.data) return null;
const cg = j.data.curGameInfo || {}; return { free: cg.leftDayFreeGameNum !== undefined && cg.leftDayFreeGameNum !== null ? Number(cg.leftDayFreeGameNum) : null,
coin: j.data.coin !== undefined && j.data.coin !== null ? Number(j.data.coin) : null, }; } catch (e) { return null; } }""",
                self.rid,
            )
            if isinstance(res, dict):
                if res.get("free") is not None:
                    self.free_left = int(res["free"])
                if res.get("coin") is not None:
                    self.coin = int(res["coin"])
                return self.free_left
        except Exception:
            pass
        if optimistic_dec and isinstance(self.free_left, (int, float)) and self.free_left > 0:
            self.free_left = int(self.free_left) - 1
        return self.free_left
        return self.coin

    def detect_pay_modal(self):
        """检测页面是否弹出了购买体力/兑换/鱼翅付费窗口（命中则返回特征描述，否则 None）。"""
        try:
            return self.page.evaluate("""() => { const sels = [
'[class*="StaminaPurchaseModal"]', '[class*="CoinExchangeModal"]', '[class*="PayModal"]', '[class*="RechargeModal"]'
]; for (const s of sels) { for (const el of document.querySelectorAll(s)) { const st = getComputedStyle(el); if (st.display === 'none' || st.visibility === 'hidden') continue; const r = el.getBoundingClientRect();
if (r.width > 100 && r.height > 80) { const txt = (el.innerText || '').trim().replace(/\\s+/g, ' '); if (txt) return 'modal:' + txt.slice(0, 60); } } } const bodyTxt = (document.body && document.body.innerText) || '';
for (const kw of ['获取体力', '购买体力', '灵光短剑', '确认支付', '立即充值']) { if (bodyTxt.includes(kw)) return 'kw:' + kw; } return null; }""")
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
            nodes = self.page.evaluate("""() => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp||!n)return; if(n.name==='popupParent'){pp=n;return;} for(const c of (n.children||[]))w(c); })(s); if (!pp) return [];
const pop = pp.children.find(c => c.name === 'fightStop' && c.activeInHierarchy); if (!pop) return []; const out = []; (function walk(n, p, gp){ if (!n || !n.activeInHierarchy) return;
const pid = (p && (p.uuid || p._id || p.name)) ? String(p.uuid || p._id || p.name) : ''; const gpid = (gp && (gp.uuid || gp._id || gp.name)) ? String(gp.uuid || gp._id || gp.name) : '';
for (const c of (n.components||[])) { if (typeof c.string === 'string' && c.string.trim()) { let wx = 0, wy = 0; try { if (typeof n.convertToWorldSpaceAR === 'function' && window.cc && cc.v2) {
const wp = n.convertToWorldSpaceAR(cc.v2(0, 0)); wx = Number(wp.x || 0); wy = Number(wp.y || 0); } } catch(e) {} out.push({t: c.string.trim(), x: wx, y: wy, p: pid, gp: gpid}); } }
for (const ch of (n.children||[])) walk(ch, n, p); })(pop, null, null); return out; }""")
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

    def _strategy_display_label(self):
        if self.global_strategy == "weekly_perm_optimal":
            return "成就双修(全托管)"
        if self.active_skill_strategy == "weekly_perm_optimal":
            return "周成就+永久接力"
        if self.active_skill_strategy == "weekly_achievement":
            return "周成就优先"
        return "默认策略"

    def run_battle(self, idx):
        log("=== 第 %d 局 ===" % idx)
        mode_lbl = "无敌" if self.god else ("限伤" if self.limit_dmg else "常规躲避")
        strat_lbl = self._strategy_display_label()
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
        last_hud_ts = 0.0
        last_log_ts = 0.0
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
            if now - last_hud_ts >= 1.0:
                last_hud_ts = now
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
                emit_status("__HUD__|%s|%s|%s|%s|%s" % (
                    hud.get("timer") or "-",
                    hud.get("kills") if hud.get("kills") is not None else 0,
                    hud.get("gold") if hud.get("gold") is not None else 0,
                    st.get("hp") if st.get("hp") is not None else "-",
                    bool(st.get("inv")),
                ))
            if now - last_log_ts >= 30.0:
                last_log_ts = now
                hud = st.get("hud") or {}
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
        strat_lbl = self._strategy_display_label()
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
        self._apply_round_skill_increments()

    # ---------- 主循环 ----------
    def _fetch_hero_list(self):
        """在首页静默查询英雄列表，返回 (main_hid, unlocked_heroes) 或 (None, [])。"""
        try:
            hcid = int(self.current_hcid or 4)
            res = self.page.evaluate("""async ({rid, hcid}) => { try { const r = await fetch(`/japi/revenuenc/web/acthero/hero/list?activityId=0&rid=${rid}&hcid=${hcid}`, {credentials: 'include'}); const j = await r.json();
if (!j || j.error !== 0 || !j.data) return {ok: false}; const unlocked = []; for (const it of (j.data.list || [])) { if (it && Number(it.unlockStatus) === 2 && it.hero && it.hero.hid) { unlocked.push({
hid: Number(it.hero.hid), hcid: Number(it.hero.hcid || it.hcid || 0), level: Number(it.hero.level || 1), }); } } return {ok: true, mainHid: Number(j.data.mainHid || 0), unlocked}; } catch (e) { return {ok: false}; } }""", {"rid": int(self.rid), "hcid": hcid})
            if res and res.get("ok"):
                main_hid = int(res.get("mainHid") or 0)
                unlocked = res.get("unlocked") or []
                if main_hid:
                    self.current_hid = main_hid
                    for h in unlocked:
                        if h.get("hid") == main_hid and h.get("hcid"):
                            self.current_hcid = int(h["hcid"])
                            break
                return main_hid, unlocked
        except Exception:
            pass
        return None, []

    def _switch_main_hero(self, hid):
        """在首页静默切换出战英雄，返回 True/False。"""
        ctn = self._get_ctn()
        if not ctn:
            return False
        try:
            res = self.page.evaluate("""async ({rid, hid, ctn}) => { try { const body = new URLSearchParams({ ctn: String(ctn), activityId: '0', rid: String(rid), hid: String(hid), }); const r = await fetch('/japi/revenuenc/web/acthero/hero/switchMain', {
method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body.toString(), }); const j = await r.json(); return !!(j && j.error === 0); } catch (e) { return false; } }""", {"rid": int(self.rid), "hid": int(hid), "ctn": ctn})
            if res:
                self.current_hid = int(hid)
                return True
        except Exception:
            pass
        return False

    def _notify_md(self, title, heading, summary, round_idx=None, error_text="", event="complete", short=""):
        acc = f"{self.nn} (`{self.uid}`)" if (self.nn and self.uid) else (self.nn or (f"`{self.uid}`" if self.uid else "未知账号"))
        mode_lbl = "无敌" if getattr(self, "god", False) else ("限伤" if getattr(self, "limit_dmg", False) else "普通")
        strat_map = {"default": "默认", "weekly_achievement": "周成就优先", "weekly_perm_optimal": "成就双修"}
        strat_lbl = strat_map.get(getattr(self, "strategy", "default"), "默认")
        st = {}
        try:
            st = get_current_account_stats() or {}
        except Exception:
            pass
        stamp_txt = None
        try:
            bal = get_saved_stamp_balance()
            if bal and bal.get("count") is not None:
                stamp_txt = f"**{int(bal['count']):,}** 枚"
        except Exception:
            pass
        fields = [
            ("账号", acc),
            ("房间号", f"`{self.rid}`"),
            ("模式 / 策略", f"{mode_lbl} / {strat_lbl}"),
        ]
        if round_idx is not None:
            fields.append(("本轮完成", f"**{int(round_idx)}** 局"))
        if st.get("battle_count") is not None and event == "complete":
            fields.append(("今日场次", f"**{int(st['battle_count'])}** 场"))
        if stamp_txt:
            fields.append(("陪伴印章", stamp_txt))
        fields.append(("时间", f"`{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`"))
        desp = _format_md_report(
            heading=heading,
            summary=summary,
            fields=fields,
            rewards=st.get("rewards_total") if event == "complete" else None,
            error_text=error_text,
        )
        opts = {"short": short[:60]} if short else None
        _send_wechat(title, desp, options=opts, log_fn=log, event=event)

    def run(self):
        self.start_browser()
        try:
            self.open_panel()
            self.dismiss_notice()
            if self.auto_claim_daily:
                self.claim_daily_tasks()
            if self.auto_claim_week_ach or self.auto_claim_perm_ach or self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal"):
                eff_w, eff_p = self._resolve_ach_claim_flags(self.auto_claim_week_ach, self.auto_claim_perm_ach)
                if eff_w or eff_p or self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal"):
                    self.claim_achievements(
                        claim_week=eff_w,
                        claim_perm=eff_p,
                    )
            self.refresh_stamp_balance(silent=True)
            self._reset_play_cycle()
            idx = 0
            fail = 0
            no_fight_fail = 0
            while True:
                if self._stop or self._stop_after_round or self.page.is_closed():
                    log_summary("收到停止信号或浏览器已关闭，退出挂机")
                    break
                if self.rounds and idx >= self.rounds:
                    msg = ("已完成自定义目标局数（%d 局），自动退出挂机" % self.rounds) if self.round_mode == "custom" else ("已完成 %d 局，退出挂机" % self.rounds)
                    log_summary(msg)
                    self._notify_md(
                        "魔法骑士 · 挂机完成",
                        "✅ 魔法骑士 · 挂机完成",
                        msg,
                        round_idx=idx,
                        event="complete",
                        short=f"{self.nn or self.uid} 已完成 {idx} 局",
                    )
                    break
                if self._should_rest():
                    self.rest_break()
                    continue
                if self.free_left is not None and self.free_left <= 0:
                    msg = "每日体力已用完（剩余 0），自动结束挂机"
                    log_summary(msg)
                    self._notify_md(
                        "魔法骑士 · 体力耗尽",
                        "✅ 魔法骑士 · 体力耗尽",
                        f"本轮完成 **{idx}** 局，{msg}",
                        round_idx=idx,
                        event="complete",
                        short=f"体力耗尽，本轮完成 {idx} 局",
                    )
                    break
                pay_hit = self.detect_pay_modal()
                if pay_hit:
                    log_summary("检测到付费/购买体力窗口（%s），执行不碰付费兜底策略，自动退出挂机" % pay_hit)
                    self.sh("pay_modal_blocked")
                    break
                self.dismiss_notice()      # 公告浮层会盖住「开始游戏」，开下一把前先清掉
                rolled_over = self._check_week_rollover()
                if rolled_over or (
                    self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal")
                    and not self.weekly_skill_counts
                ):
                    eff_w, eff_p = self._resolve_ach_claim_flags(self.auto_claim_week_ach, self.auto_claim_perm_ach)
                    self.claim_achievements(
                        claim_week=eff_w,
                        claim_perm=eff_p,
                    )
                if self.effective_hero_strategy == "achievement_priority":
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
                        msg = "连续 %d 次无法开始，判定异常，退出挂机" % fail
                        log_summary(msg)
                        self._notify_md(
                            "魔法骑士 · 挂机异常停止",
                            "⚠️ 魔法骑士 · 挂机异常停止",
                            "连续失败次数过多，已自动停止当前任务。",
                            round_idx=idx,
                            error_text=msg,
                            event="error",
                            short="连续失败，挂机已异常停止",
                        )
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
                        msg = "连续 %d 次无法进入战斗（可能体力耗尽或页面异常），自动停止" % no_fight_fail
                        log_summary(msg)
                        self._notify_md(
                            "魔法骑士 · 挂机异常停止",
                            "⚠️ 魔法骑士 · 挂机异常停止",
                            "连续未进入战斗，已自动停止当前任务。",
                            round_idx=idx,
                            error_text=msg,
                            event="error",
                            short="未进入战斗，挂机已异常停止",
                        )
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
                if self.auto_claim_week_ach or self.auto_claim_perm_ach or self._manual_claim_ach_pending:
                    is_manual_pending = bool(self._manual_claim_ach_pending)
                    self._manual_claim_ach_pending = False
                    eff_w, eff_p = self._resolve_ach_claim_flags(
                        True if is_manual_pending else self.auto_claim_week_ach,
                        True if is_manual_pending else self.auto_claim_perm_ach,
                        is_manual=is_manual_pending,
                    )
                    if eff_w or eff_p or self.skill_strategy in ("weekly_achievement", "weekly_perm_optimal"):
                        self.claim_achievements(
                            claim=True if is_manual_pending else None,
                            claim_week=eff_w,
                            claim_perm=eff_p,
                        )
                self.refresh_stamp_balance(silent=True)
                self.refresh_free_left(optimistic_dec=True)
                if self.rounds and idx >= self.rounds:
                    continue                 # 已是最后一局，不必等待
                if self.free_left is not None and self.free_left <= 0:
                    msg = "每日体力已用完（剩余 0），自动结束挂机"
                    log_summary(msg)
                    self._notify_md(
                        "魔法骑士 · 体力耗尽",
                        "✅ 魔法骑士 · 体力耗尽",
                        f"本轮完成 **{idx}** 局，{msg}",
                        round_idx=idx,
                        event="complete",
                        short=f"体力耗尽，本轮完成 {idx} 局",
                    )
                    break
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
            self._notify_md(
                "魔法骑士 · 主循环报错",
                "⚠️ 魔法骑士 · 主循环报错",
                "挂机主循环发生未捕获异常，已停止运行。",
                error_text=str(e),
                event="error",
                short=f"报错：{str(e)[:40]}",
            )
            raise
        finally:
            self.stop()


def kill_stale_chrome():
    """按命令行精确匹配本 profile 的残留 chrome，避免 profile 被占用导致启动秒退"""
    if sys.platform != "win32":
        import signal
        prof_norm = os.path.abspath(PROFILE)
        try:
            for pid_str in os.listdir("/proc"):
                if not pid_str.isdigit():
                    continue
                pid = int(pid_str)
                if pid == os.getpid():
                    continue
                try:
                    with open(f"/proc/{pid}/cmdline", "rb") as f:
                        cmd = f.read().decode("utf-8", errors="ignore")
                    if prof_norm in cmd and any(k in cmd.lower() for k in ("chrome", "chromium", "msedge")):
                        os.kill(pid, signal.SIGTERM)
                except Exception:
                    pass
        except Exception:
            pass
        return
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
                    ck_header = "; ".join("%s=%s" % (k, v) for k, v in ck_map.items())
                    if ck_header:
                        save_douyu_cookie(uid, ck_header)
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
        if not CHROME:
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
            x = max(0, int(raw_clip["x"]) - pad)
            y = max(0, int(raw_clip["y"]) - pad)
            w = min(vw - x, int(raw_clip["width"]) + pad * 2)
            h = min(vh - y, int(raw_clip["height"]) + pad * 2)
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
            kill_stale_chrome()
            pw = sync_playwright().start()
            vw, vh = 1000, 720
            # 使用独立临时 profile 承载扫码页面：
            # 1) 切换账号时保证页面一定是未登录态，必然展示新二维码；
            # 2) 用户取消扫码时不会破坏原有账号的 chrome_profile 登录态。
            tmp_profile = tempfile.mkdtemp(prefix="mk_qr_login_")
            ctx, _exe = launch_persistent(pw, tmp_profile, headless=True, viewport=(vw, vh))
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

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
                    for rel in (
                        os.path.join("Default", "Cookies"),
                        os.path.join("Default", "Cookies-wal"),
                        os.path.join("Default", "Cookies-shm"),
                        os.path.join("Default", "Cookies-journal"),
                        os.path.join("Default", "Network", "Cookies"),
                        os.path.join("Default", "Network", "Cookies-wal"),
                        os.path.join("Default", "Network", "Cookies-shm"),
                        os.path.join("Default", "Network", "Cookies-journal"),
                    ):
                        fp = os.path.join(PROFILE, rel)
                        if os.path.isfile(fp):
                            try:
                                os.remove(fp)
                            except Exception:
                                pass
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


def _parse_rid(rid):
    if hasattr(rid, "get"):
        try:
            rid = rid.get()
        except Exception:
            rid = None
    s = str(rid or "").strip()
    return int(s) if s.isdigit() and int(s) > 0 else DEFAULT_RID


def fetch_backpack_stamp_http(rid=DEFAULT_RID, uid=None, timeout=15):
    """待机纯 HTTP 静默查询陪伴印章余额（复用缓存 Cookie，无需启动浏览器）"""
    import urllib.request
    ck = get_saved_douyu_cookie(uid)
    if not ck:
        return None
    rid_val = _parse_rid(rid)
    api_url = "https://www.douyu.com/japi/prop/backpack/web/v5?rid=%d" % rid_val
    panel_url = "https://www.douyu.com/pages/vibe-lab-act202608-game/home?rid=%d&isAnchorSide=0" % rid_val
    try:
        req = urllib.request.Request(
            api_url,
            headers={
                "Cookie": ck,
                "Referer": panel_url,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or data.get("error") != 0:
            return None
        lst = (data.get("data") or {}).get("list")
        if not isinstance(lst, list):
            return None
        for it in lst:
            if isinstance(it, dict) and (it.get("id") == 3410 or it.get("name") == "陪伴印章"):
                return max(0, int(it.get("count") or 0))
        return 0
    except Exception:
        return None


DEFAULT_DAILY_FREE_LIMIT = 10


def query_free_left_http(rid=DEFAULT_RID, uid=None, timeout=10):
    """纯 HTTP 静默查询服务端当日剩余免费体力（leftDayFreeGameNum），失败返回 None"""
    import urllib.parse
    import urllib.request
    rid_val = _parse_rid(rid)
    uid_s = str(uid or "").strip()
    if not uid_s:
        uid_s = str((get_login_account_info() or {}).get("uid") or "").strip()
    ck = get_saved_douyu_cookie(uid_s)
    if not ck or not uid_s:
        return None
    m = re.search(r"(?:^|;\s*)acf_ccn=([^;]+)", ck)
    ctn = m.group(1) if m else ""
    try:
        body = urllib.parse.urlencode({"rid": rid_val, "uid": uid_s, "ctn": ctn}).encode("utf-8")
        req = urllib.request.Request(
            "https://www.douyu.com/japi/revenuenc/web/acthero/basics/panelInfo",
            data=body,
            method="POST",
            headers={
                "Cookie": ck,
                "Referer": "https://www.douyu.com/pages/vibe-lab-act202608-game/home?rid=%d&isAnchorSide=0" % rid_val,
                "Origin": "https://www.douyu.com",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or data.get("error") != 0:
            return None
        cg = (data.get("data") or {}).get("curGameInfo") or {}
        raw = cg.get("leftDayFreeGameNum")
        return None if raw is None else max(0, int(float(raw)))
    except Exception:
        return None


def query_backpack_stamp_silent(rid=DEFAULT_RID, uid=None, allow_browser_fallback=False):
    """静默查询背包陪伴印章余额：优先纯 HTTP，必要时可退回无头 Chrome 刷新并缓存 Cookie"""
    rid_val = _parse_rid(rid)
    if not uid:
        acc = get_login_account_info()
        uid = (acc or {}).get("uid") or ""
    cnt = fetch_backpack_stamp_http(rid=rid_val, uid=uid)
    if cnt is not None:
        if uid:
            save_stamp_balance(uid, cnt)
        return cnt
    if not allow_browser_fallback or not has_login():
        return None
    try:
        ensure_playwright_driver()
        panel_url = "https://www.douyu.com/pages/vibe-lab-act202608-game/home?rid=%d&isAnchorSide=0" % rid_val
        with sync_playwright() as pw:
            ctx, _ = launch_persistent(pw, PROFILE, headless=True)
            try:
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                pg.goto(panel_url, wait_until="domcontentloaded", timeout=25000)
                cookies = ctx.cookies("https://www.douyu.com")
                ck_map = {c.get("name"): c.get("value") for c in (cookies or []) if c.get("name")}
                ck_uid = str(ck_map.get("acf_uid") or uid or "").strip()
                ck_header = "; ".join("%s=%s" % (k, v) for k, v in ck_map.items())
                if ck_uid and ck_header:
                    save_douyu_cookie(ck_uid, ck_header)
                res = pg.evaluate(
                    """async (r_id) => { try { const r = await fetch(`/japi/prop/backpack/web/v5?rid=${r_id}`, {credentials: 'include'}); const j = await r.json(); if (!j || j.error !== 0 || !j.data || !Array.isArray(j.data.list)) return null;
const it = j.data.list.find(x => x && (Number(x.id) === 3410 || x.name === '陪伴印章')); return it ? Number(it.count || 0) : 0; } catch (e) { return null; } }""",
                    rid_val,
                )
                if res is not None:
                    val = max(0, int(res))
                    if ck_uid:
                        save_stamp_balance(ck_uid, val)
                    return val
            finally:
                ctx.close()
    except Exception as e:
        log("[背包余额] 静默查询异常: %s" % str(e)[:120])
    return None


_DAILY_TASK_META = {
    62291: ("每周签到 1 天", {"骑士币": 500}), 62292: ("每周签到 2 天", {"骑士币": 500}),
    62293: ("每周签到 3 天", {"骑士币": 1000}), 62294: ("每周签到 4 天", {"骑士币": 1000}),
    62295: ("每周签到 5 天", {"骑士币": 1000, "陪伴印章": 10}),
    62296: ("每周签到 6 天", {"骑士币": 1500, "陪伴印章": 20}),
    62297: ("每周签到 7 天", {"骑士币": 1500, "陪伴印章": 30}),
    62298: ("每日开局 5 局", {"骑士币": 500}), 62299: ("每日开局 10 局", {"骑士币": 1000}),
    62300: ("每日开局 15 局", {"骑士币": 1500}),
    62305: ("每日过关 3 关", {"骑士币": 500, "陪伴印章": 20}),
    62306: ("每日过关 5 关", {"骑士币": 800, "陪伴印章": 50}),
    62307: ("每日过关 10 关", {"骑士币": 1200, "陪伴印章": 80}),
    62308: ("每日过关 15 关", {"骑士币": 1000, "陪伴印章": 100}),
    62309: ("每日过关 20 关", {"骑士币": 1500, "陪伴印章": 150}),
    62310: ("每日过关 30 关", {"骑士币": 2000, "陪伴印章": 200}),
    62311: ("每日过关 50 关", {"骑士币": 3000, "陪伴印章": 300}),
}
_ACH_STAMP_REWARD = {
    311: {3: 50, 10: 100, 15: 200, 30: 300},
    312: {3: 30, 10: 50, 20: 100, 30: 150},
    313: {30: 2000, 50: 5000, 100: 10000, 200: 20000},
    314: {30: 800, 50: 1500, 100: 3000, 200: 5000},
}


def _douyu_http_get_json(url, ck, rid, timeout=12):
    import urllib.request
    req = urllib.request.Request(url, headers={
        "Cookie": ck,
        "Referer": "https://www.douyu.com/pages/vibe-lab-act202608-game/home?rid=%d&isAnchorSide=0" % int(rid),
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def preview_claimable_rewards(kind="daily", rid=DEFAULT_RID, allow_browser_fallback=True):
    """领取前只读爬取当前可领取的任务或成就奖励明细（不执行实际领取）"""
    rid_val = _parse_rid(rid)
    acc = get_login_account_info() or {}
    uid = str(acc.get("uid") or "").strip()
    ck = get_saved_douyu_cookie(uid)
    if (not ck or not uid) and allow_browser_fallback and has_login():
        query_backpack_stamp_silent(rid=rid_val, uid=uid, allow_browser_fallback=True)
        acc = get_login_account_info() or {}
        uid = str(acc.get("uid") or "").strip()
        ck = get_saved_douyu_cookie(uid)
    if not ck or not uid:
        return {"ok": False, "message": "未获取到有效登录 Cookie，请先登录或开始一局后再试"}

    items, total = [], {}
    try:
        if kind == "daily":
            j = _douyu_http_get_json(
                "https://www.douyu.com/japi/revenuenc/web/acthero/userTask/panelInfo?rid=%d&uid=%s" % (rid_val, uid),
                ck, rid_val,
            )
            if not isinstance(j, dict) or j.get("error") != 0 or not j.get("data"):
                return {"ok": False, "message": "查询每日任务接口失败，请稍后重试"}
            seen = set()

            def _scan(obj):
                if isinstance(obj, list):
                    for x in obj:
                        _scan(x)
                elif isinstance(obj, dict):
                    if obj.get("taskId") is not None and int(float(obj.get("taskStatus") or 0)) == 2:
                        tid = int(round(float(obj["taskId"])))
                        t_type = int(float(obj.get("type") or obj.get("taskType") or 0))
                        is_pay = (t_type == 2 and float(obj.get("total") or 0) >= 1000)
                        if not is_pay and tid not in seen:
                            seen.add(tid)
                            title, r_dict = _DAILY_TASK_META.get(tid, (f"任务 #{tid}", {}))
                            items.append({"title": title, "rewards": dict(r_dict)})
                            _merge_rewards(total, r_dict)
                        return
                    for v in obj.values():
                        _scan(v)

            _scan(j["data"])
            return {"ok": True, "kind": "daily", "count": len(items), "items": items, "total_rewards": total}

        jw = _douyu_http_get_json(
            "https://www.douyu.com/japi/revenuenc/web/acthero/collect/userListWeek?rid=%d&uid=%s" % (rid_val, uid),
            ck, rid_val,
        )
        jp = _douyu_http_get_json(
            "https://www.douyu.com/japi/revenuenc/web/acthero/collect/userList?rid=%d&uid=%s" % (rid_val, uid),
            ck, rid_val,
        )
        w_lst = ((jw or {}).get("data") or {}).get("list") if isinstance(jw, dict) and jw.get("error") == 0 else []
        p_lst = ((jp or {}).get("data") or {}).get("list") if isinstance(jp, dict) and jp.get("error") == 0 else []
        if not isinstance(w_lst, list) and not isinstance(p_lst, list):
            return {"ok": False, "message": "查询成就接口失败，请稍后重试"}
        w_cnt = p_cnt = 0
        for tag, lst in (("周成就", w_lst or []), ("永久成就", p_lst or [])):
            for it in lst:
                bt = int(float(it.get("bizType") or 0))
                iid = int(float(it.get("id") or 0))
                kind_lbl = "英雄" if bt in (311, 313) else "技能"
                name_hint = StrategyMixin.HERO_INNATE_SKILL.get(iid, "") if bt in (311, 313) else ""
                sub = f"{kind_lbl} #{iid}" + (f"({name_hint})" if name_hint else "")
                for d in (it.get("detail") or []):
                    if int(float(d.get("claim") or 0)) > 0:
                        step = int(float(d.get("step") or 0))
                        amt = (_ACH_STAMP_REWARD.get(bt) or {}).get(step, 0)
                        r_dict = {"陪伴印章": amt} if amt > 0 else {}
                        items.append({"title": f"[{tag}] {sub} · {step}次", "rewards": r_dict})
                        _merge_rewards(total, r_dict)
                        if tag == "周成就":
                            w_cnt += 1
                        else:
                            p_cnt += 1
        return {
            "ok": True, "kind": "ach", "count": len(items),
            "week_count": w_cnt, "perm_count": p_cnt,
            "items": items, "total_rewards": total,
        }
    except Exception as e:
        return {"ok": False, "message": "查询可领奖励失败：%s" % str(e)[:100]}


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
    try:
        st = get_current_account_stats()
        uid = str(st.get("uid") or "").strip()
        if uid and uid != "default":
            ck = get_saved_douyu_cookie(uid) or ""
            if "acf_uid=" in ck and "acf_auth=" in ck:
                return True
    except Exception:
        pass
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
    ap.add_argument("--strategy", choices=["default", "weekly_achievement", "weekly_perm_optimal"], default="default",
                    help="技能选择策略：default=默认，weekly_achievement=周成就优先，weekly_perm_optimal=成就双修(全托管)")
    ap.add_argument("--hero-strategy", choices=["default", "achievement_priority"], default="default",
                    help="英雄选择策略：default=默认不切换，achievement_priority=成就优先切换未完成周成就英雄")
    ap.add_argument("--auto-claim-daily", action="store_true", help="自动领取每日任务奖励")
    ap.add_argument("--round-mode", choices=["unlimited_free", "custom"],
                    default=None, help="局数模式：unlimited_free（耗尽每日体力）/ custom（自定义局数）")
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
