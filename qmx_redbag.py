# -*- coding: utf-8 -*-
"""MagicKnightBot · 全明星推荐倒计时红包模块（独立可选，默认关闭）。

设计对齐 PRRR123/douyu-qmx-steady，并针对 2C2T Linux 做极轻量优化：
  1. 单实例极轻量无头 Chromium 连续 goto() 切房（160x160、禁 GPU、V8 堆限 160MB、
     屏蔽视频/图片/CSS/字体/埋点/动效 JS、rAF 降频 1 FPS），连续切满 8 次或结束即回收浏览器；
  2. 到点优先在页面内 fetch() 发 POST /redbag/snatch（保留浏览器原生 TLS/HTTP2 指纹），
     偶发网络异常时自动回退 Python urllib 兜底；
  3. 完整复刻风控与保护：短倒计时筛选(<=180s)、大额前三加权随机(65/25/10)、25 分钟避重、
     随机节奏(1.2~3.8s + 20~45s)、指数熔断(10m→30m→2h→6h)、每日上限(20次/12换房)、
     北京时间 00:30~07:00 夜间休眠、prizeList 精确统计(金币=9 / 星光棒=2)。
"""
import datetime
import json
import os
import random
import re
import threading
import time

import douyu_sign

SQUARE_URL = "https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/redbag/square/list?rid={rid}"
ROOM_URL = "https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/redbag/room/list?rid={rid}"
SNATCH_URL = "https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/redbag/snatch"

DEFAULT_MAX_WAIT_SEC = 180
DEFAULT_MAX_SUCCESS = 20
DEFAULT_MAX_SWITCHES = 15
DEFAULT_QUIET_START = "00:30"
DEFAULT_QUIET_END = "10:00"
DEFAULT_PROBE_LIMIT = 12
DEFAULT_RECENT_AVOID_SEC = 25 * 60
DEFAULT_RESTART_EVERY_SWITCHES = 8
RISK_COOLDOWNS_SEC = (10 * 60, 30 * 60, 2 * 3600, 6 * 3600)
RISK_KEYWORDS = ("操作频繁", "频繁", "安全验证", "验证码", "极验", "滑块", "账号异常", "风控", "异常")
DAILY_LIMIT_KEYWORDS = ("今日已达上限", "已达上限", "次数已满", "领取上限")

BLOCKED_RESOURCE_URLS = [
    "*.flv*", "*.m3u8*", "*.ts*", "*.xs*", "*.mp4*", "*.m4s*", "*.webm*", "*.mp3*",
    "*.webp*", "*.gif*", "*.svga*", "*.pag*", "*.png*", "*.jpg*", "*.jpeg*", "*.svg*", "*.ico*",
    "*.woff*", "*.woff2*", "*.ttf*", "*.otf*", "*.css*",
    "*open-tct.douyucdn.cn*", "*akm*.douyucdn*", "*douyucdn2.cn/live/*",
    "*gfs-op.douyucdn.cn*", "*sta-op.douyucdn.cn*", "*apic.douyucdn.cn*",
    "*hm.baidu.com*", "*google-analytics*", "*beacon*", "*sensors*",
    "*Effect*", "*Gift*Panel*", "*LuckyStar*", "*Barrage*", "*Danmaku*",
]

ULTRALIGHT_INIT_JS = r"""(() => {
  try {
    Object.defineProperty(document, 'hidden', { get: () => false, configurable: true });
    Object.defineProperty(document, 'webkitHidden', { get: () => false, configurable: true });
    Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
    Object.defineProperty(document, 'webkitVisibilityState', { get: () => 'visible', configurable: true });
    document.hasFocus = () => true;
    const origRAF = window.requestAnimationFrame;
    if (origRAF) {
      window.requestAnimationFrame = function(cb) {
        return window.setTimeout(() => cb(performance.now()), 1000);
      };
    }
    const injectNoAnim = () => {
      const st = document.createElement('style');
      st.textContent = '*,*::before,*::after{animation:none!important;transition:none!important;}';
      (document.head || document.documentElement).appendChild(st);
    };
    if (document.documentElement) injectNoAnim();
    else document.addEventListener('DOMContentLoaded', injectNoAnim, { once: true });
  } catch (e) {}
})();"""

ULTRALIGHT_CHROME_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-gpu",
    "--mute-audio",
    "--disable-extensions",
    "--disable-default-apps",
    "--disable-spell-checking",
    "--disable-notifications",
    "--disable-breakpad",
    "--disable-crash-reporter",
    "--disable-smooth-scrolling",
    "--renderer-process-limit=1",
    "--disable-site-isolation-trials",
    "--disk-cache-size=8388608",
    "--media-cache-size=1",
    "--disable-features=Translate,MediaRouter,OptimizationHints,AudioServiceOutOfProcess,BackForwardCache,SpareRendererForSitePerProcess",
    "--js-flags=--max-old-space-size=160",
    "--window-size=160,160",
]


def _bj_now(now=None):
    if now is not None:
        return now
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).replace(tzinfo=None)


def bj_today_str(now=None):
    return _bj_now(now).strftime("%Y-%m-%d")


def in_quiet_hours(now=None, start_hm=DEFAULT_QUIET_START, end_hm=DEFAULT_QUIET_END):
    cur = _bj_now(now)
    sh, sm = (int(x) for x in str(start_hm).split(":", 1))
    eh, em = (int(x) for x in str(end_hm).split(":", 1))
    m = cur.hour * 60 + cur.minute
    s = sh * 60 + sm
    e = eh * 60 + em
    if s <= e:
        return s <= m < e
    return m >= s or m < e


def seconds_until_quiet_end(now=None, start_hm=DEFAULT_QUIET_START, end_hm=DEFAULT_QUIET_END):
    """计算当前距离静默时段结束（默认北京时间 10:00）的剩余秒数；不在静默时段则返回 0。"""
    import math
    cur = _bj_now(now)
    if not in_quiet_hours(cur, start_hm=start_hm, end_hm=end_hm):
        return 0
    eh, em = (int(x) for x in str(end_hm).split(":", 1))
    target = cur.replace(hour=eh, minute=em, second=0, microsecond=0)
    if target <= cur:
        target = target + datetime.timedelta(days=1)
    return max(1, int(math.ceil((target - cur).total_seconds())))


def normalize_state(raw, today_str=None):
    today = today_str or bj_today_str()
    st = dict(raw) if isinstance(raw, dict) else {}
    if st.get("date") != today:
        return {
            "date": today,
            "ok": 0,
            "attempts": 0,
            "switches": 0,
            "coins": 0,
            "sticks": 0,
            "limit_hit": False,
            "risk_level": int(st.get("risk_level") or 0),
            "cooldown_until": float(st.get("cooldown_until") or 0.0),
            "recent_rooms": {},
            "last_reward": "",
        }
    st.setdefault("ok", 0)
    st.setdefault("attempts", 0)
    st.setdefault("switches", 0)
    st.setdefault("coins", 0)
    st.setdefault("sticks", 0)
    st.setdefault("limit_hit", False)
    st.setdefault("risk_level", 0)
    st.setdefault("cooldown_until", 0.0)
    if not isinstance(st.get("recent_rooms"), dict):
        st["recent_rooms"] = {}
    st.setdefault("last_reward", "")
    return st


def parse_snatch_reward(payload):
    """解析 /redbag/snatch 响应 -> (ok, coins, sticks, err_msg)。兼容 data 为 JSON 字符串。"""
    if not isinstance(payload, dict):
        return False, 0, 0, "无响应"
    raw_err = payload.get("error", -1)
    msg = str(payload.get("msg") or payload.get("message") or "").strip()
    try:
        err = int(raw_err) if raw_err is not None else -1
    except (TypeError, ValueError):
        return False, 0, 0, msg or str(raw_err)
    if err != 0:
        return False, 0, 0, msg or f"error={err}"
    data = payload.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            data = {}
    plist = data.get("prizeList") if isinstance(data, dict) else None
    coins = 0
    sticks = 0
    for it in (plist or []):
        if not isinstance(it, dict):
            continue
        pt = it.get("prizeType", it.get("ptype", it.get("type")))
        try:
            pt_i = int(pt)
            num = int(it.get("num") or 0)
        except Exception:
            continue
        if pt_i == 9:
            coins += max(0, num)
        elif pt_i == 2:
            sticks += max(0, num)
    return True, coins, sticks, ""


def classify_snatch_error(msg):
    """返回 'limit'（今日上限停手）| 'risk'（指数熔断）| 'wait'（稍等重试）| 'other'。"""
    s = str(msg or "")
    if any(k in s for k in DAILY_LIMIT_KEYWORDS):
        return "limit"
    if any(k in s for k in RISK_KEYWORDS):
        return "risk"
    if "稍等" in s or "未开始" in s:
        return "wait"
    return "other"


def apply_risk_cooldown(state, now_ts=None):
    ts = time.time() if now_ts is None else float(now_ts)
    lvl = int(state.get("risk_level") or 0)
    sec = RISK_COOLDOWNS_SEC[min(lvl, len(RISK_COOLDOWNS_SEC) - 1)]
    state["risk_level"] = min(lvl + 1, len(RISK_COOLDOWNS_SEC))
    state["cooldown_until"] = max(float(state.get("cooldown_until") or 0.0), ts + sec)
    return sec


def eligible_offers_for_room(bags, max_wait_sec=DEFAULT_MAX_WAIT_SEC):
    offers = []
    for bag in (bags or []):
        if not isinstance(bag, dict):
            continue
        if int(bag.get("status", -1)) != 0:
            continue
        ws_raw = bag.get("waitSec")
        if ws_raw is None:
            continue
        try:
            ws = max(0, int(ws_raw))
        except Exception:
            continue
        if ws > int(max_wait_sec) or not bag.get("id") or not bag.get("code"):
            continue
        coins = 0
        other = 0
        for p in (bag.get("prizeList") or []):
            if not isinstance(p, dict):
                continue
            try:
                num = max(0, int(p.get("num") or 0))
            except Exception:
                num = 0
            if int(p.get("ptype") or 0) == 9:
                coins += num
            else:
                other += num
        offers.append({
            "id": str(bag["id"]),
            "code": str(bag["code"]),
            "rbType": int(bag.get("rbType") or 0),
            "waitSec": ws,
            "coins": coins,
            "other": other,
        })
    offers.sort(key=lambda o: (o["waitSec"], -o["coins"], -o["other"]))
    return offers


def pick_best_room(candidates, prefer_big_reward=True, rng=None):
    """按斗鱼 QMX Steady 规则：大额开启时前三名按 65%/25%/10% 加权随机。"""
    if not candidates:
        return None
    r = rng or random
    if not prefer_big_reward or len(candidates) == 1:
        return r.choice(candidates)
    sorted_c = sorted(candidates, key=lambda c: (-int(c["coins"]), int(c["waitSec"]), -int(c.get("other") or 0)))
    top = sorted_c[:3]
    weights = [0.65, 0.25, 0.10][:len(top)]
    return r.choices(top, weights=weights, k=1)[0]


def discover_room_candidates(sess, anchor_rid=84452, max_wait_sec=DEFAULT_MAX_WAIT_SEC,
                             recent_rooms=None, now_ts=None, probe_limit=DEFAULT_PROBE_LIMIT,
                             stop_event=None):
    ts = time.time() if now_ts is None else float(now_ts)
    rec = recent_rooms if isinstance(recent_rooms, dict) else {}
    sq = sess.get_json(SQUARE_URL.format(rid=int(anchor_rid)))
    items = ((sq or {}).get("data") or {}).get("redBagList") if isinstance(sq, dict) else None
    out = []
    seen = set()
    probed = 0
    for it in (items or []):
        if stop_event is not None and stop_event.is_set():
            break
        if probed >= int(probe_limit):
            break
        rid = str((it or {}).get("rid") or (it or {}).get("rId") or "").strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        last_seen = float(rec.get(rid) or 0.0)
        if last_seen and (ts - last_seen) < DEFAULT_RECENT_AVOID_SEC:
            continue
        probed += 1
        rm = sess.get_json(ROOM_URL.format(rid=rid))
        bags = ((rm or {}).get("data") or {}).get("redBagList") if isinstance(rm, dict) else None
        offers = eligible_offers_for_room(bags, max_wait_sec=max_wait_sec)
        if offers:
            best = offers[0]
            out.append({
                "rid": rid,
                "id": best["id"],
                "code": best["code"],
                "waitSec": best["waitSec"],
                "coins": best["coins"],
                "other": best["other"],
            })
        if stop_event is not None:
            if stop_event.wait(0.12):
                break
        else:
            time.sleep(0.12)
    return out


def _snatch_via_page_or_http(page, sess, rid, bag_id, code):
    """优先在极轻量页面内 fetch（复用原生 TLS/HTTP2 指纹），异常时回退 Python urllib。"""
    if page is not None and not page.is_closed():
        try:
            res = page.evaluate(
                """async ({id, rid, code}) => {
                  const m = document.cookie.match(/(?:^|; )acf_ccn=([^;]*)/);
                  const ctn = m ? decodeURIComponent(m[1]) : '1';
                  const body = new URLSearchParams({ id: String(id), rid: String(rid), code: String(code), ctn });
                  const r = await fetch('/japi/livebiznc/web/anchorstardiscover/redbag/snatch', {
                    method: 'POST',
                    credentials: 'include',
                    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                    body: body.toString(),
                  });
                  return await r.json();
                }""",
                {"id": str(bag_id), "rid": str(rid), "code": str(code)},
            )
            if isinstance(res, dict):
                raw_err = res.get("error")
                raw_msg = str(res.get("msg") or res.get("message") or "")
                is_http_err = isinstance(raw_err, str) and raw_err.lower() in ("forbidden", "unauthorized", "bad request")
                is_not_login = ("请登录" in raw_msg) or ("未登录" in raw_msg)
                if not is_http_err and not is_not_login:
                    return res, "page_fetch"
        except Exception:
            pass
    res = sess.post_json(
        SNATCH_URL,
        data={"id": str(bag_id), "rid": str(rid), "code": str(code), "ctn": sess.ctn},
        headers={"Origin": "https://www.douyu.com", "Referer": f"https://www.douyu.com/{rid}"},
    )
    return res, "urllib"


def run_qmx_session(cookie_header, *, state=None, save_state_fn=None, opts=None,
                    anchor_rid=84452, max_claims_this_run=None, stop_event=None,
                    log_fn=None, on_hud_fn=None, profile_dir=None, chrome_exe=None):
    """执行一轮极轻量全明星红包领取（单实例连续切房，结束即回收浏览器）。"""
    def _log(msg, kind="info"):
        if callable(log_fn):
            try:
                log_fn(msg, kind)
            except Exception:
                pass

    cfg = opts if isinstance(opts, dict) else {}
    max_wait_sec = int(cfg.get("max_wait_sec") or DEFAULT_MAX_WAIT_SEC)
    max_success = int(cfg.get("max_success") or DEFAULT_MAX_SUCCESS)
    max_switches = int(cfg.get("max_switches") or DEFAULT_MAX_SWITCHES)
    prefer_big = bool(cfg.get("prefer_big_reward", True))
    quiet_enabled = bool(cfg.get("quiet_enabled", True))

    st = normalize_state(state)
    def _save():
        if callable(save_state_fn):
            try:
                save_state_fn(dict(st))
            except Exception:
                pass

    if quiet_enabled and in_quiet_hours():
        _log(f"[星荐红包] 北京时间 {DEFAULT_QUIET_START}~{DEFAULT_QUIET_END} 夜间休眠，跳过本轮", "dim")
        return {"ok": True, "skipped": True, "reason": "quiet", "state": st}
    if st.get("limit_hit"):
        _log("[星荐红包] 今日已达领取上限，跳过本轮", "dim")
        return {"ok": True, "skipped": True, "reason": "daily_limit", "state": st}
    now_ts = time.time()
    if float(st.get("cooldown_until") or 0.0) > now_ts:
        rem = int(float(st["cooldown_until"]) - now_ts)
        _log(f"[星荐红包] 处于风控冷却中（剩余 {rem // 60} 分 {rem % 60} 秒），跳过本轮", "warn")
        return {"ok": True, "skipped": True, "reason": "cooldown", "state": st}
    if int(st["ok"]) >= max_success:
        _log(f"[星荐红包] 今日已完成 {st['ok']}/{max_success} 次，跳过本轮", "dim")
        return {"ok": True, "skipped": True, "reason": "max_success", "state": st}
    if int(st["switches"]) >= max_switches:
        _log(f"[星荐红包] 今日换房已达上限 ({st['switches']}/{max_switches})，跳过本轮", "dim")
        return {"ok": True, "skipped": True, "reason": "max_switches", "state": st}
    if not cookie_header or "acf_uid=" not in str(cookie_header):
        _log("[星荐红包] 缺少斗鱼登录态 Cookie，跳过", "warn")
        return {"ok": False, "skipped": True, "reason": "no_cookie", "state": st}

    import bot as botmod
    exe = chrome_exe or botmod.CHROME
    prof = profile_dir or botmod.PROFILE
    if not exe:
        _log("[星荐红包] 未检测到 Chrome/Chromium，跳过", "warn")
        return {"ok": False, "skipped": True, "reason": "no_chrome", "state": st}

    sess = douyu_sign._SignSession(cookie_header)
    target_claims = int(max_claims_this_run) if max_claims_this_run else (max_success - int(st["ok"]))
    target_claims = max(1, min(target_claims, max_success - int(st["ok"])))
    claimed_now = 0
    switches_in_browser = 0
    pw = ctx = pg = None

    def _close_browser():
        nonlocal pw, ctx, pg, switches_in_browser
        switches_in_browser = 0
        if ctx is not None:
            try:
                ctx.close()
            except Exception:
                pass
            ctx = pg = None
        if pw is not None:
            try:
                pw.stop()
            except Exception:
                pass
            pw = None

    def _ensure_browser():
        nonlocal pw, ctx, pg
        if ctx is not None and pg is not None and not pg.is_closed():
            return pg
        _close_browser()
        botmod.kill_stale_chrome()
        pw = botmod.sync_playwright().start()
        args = list(ULTRALIGHT_CHROME_ARGS)
        if os.name != "nt":
            args.extend(["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = pw.launch_persistent_context(
            executable_path=exe,
            user_data_dir=prof,
            headless=True,
            viewport={"width": 160, "height": 160},
            device_scale_factor=1,
            args=args,
        )
        pg = ctx.pages[0] if ctx.pages else ctx.new_page()
        pg._send("Network.enable", {}, timeout=5.0)
        pg._send("Network.setBlockedURLs", {"urls": BLOCKED_RESOURCE_URLS}, timeout=5.0)
        ctx.add_init_script(ULTRALIGHT_INIT_JS)
        # 同步注入登录态 Cookie（网页扫码登录后 chrome_profile 已被清空，未注入会导致 page_fetch 返回「请登录」）
        try:
            target_uid = ""
            for part in str(cookie_header or "").split(";"):
                k, sep, v = part.strip().partition("=")
                if sep and k.strip() == "acf_uid" and v.strip():
                    target_uid = v.strip()
                    break
            cur_cks = ctx.cookies("https://www.douyu.com") or []
            cur_uid = ""
            for c in cur_cks:
                if c.get("name") == "acf_uid" and c.get("value"):
                    cur_uid = str(c.get("value")).strip()
                    break
            if (not cur_uid or (target_uid and cur_uid != target_uid)) and cookie_header and "acf_uid=" in str(cookie_header):
                if cur_uid and target_uid and cur_uid != target_uid and hasattr(ctx, "clear_cookies"):
                    ctx.clear_cookies()
                to_set = []
                for part in str(cookie_header).split(";"):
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
                if to_set and hasattr(ctx, "add_cookies") and ctx.add_cookies(to_set):
                    _log(f"[星荐红包] 已自动同步登录态 Cookie（{len(to_set)} 项）", "dim")
        except Exception:
            pass
        return pg

    def _stopped():
        return stop_event is not None and stop_event.is_set()

    try:
        while claimed_now < target_claims and int(st["ok"]) < max_success and not _stopped():
            if quiet_enabled and in_quiet_hours():
                _log("[星荐红包] 已进入夜间休眠时段，结束本轮", "dim")
                break
            if int(st["switches"]) >= max_switches:
                _log(f"[星荐红包] 今日换房已达上限 ({st['switches']}/{max_switches})，结束本轮", "dim")
                break

            cands = discover_room_candidates(
                sess, anchor_rid=anchor_rid, max_wait_sec=max_wait_sec,
                recent_rooms=st["recent_rooms"],
                stop_event=stop_event,
            )
            chosen = pick_best_room(cands, prefer_big_reward=prefer_big)
            if not chosen:
                _log(f"[星荐红包] 暂未筛选到等待 <= {max_wait_sec}s 的活跃红包房，结束本轮", "dim")
                break

            rid = chosen["rid"]
            ws = int(chosen["waitSec"])
            if switches_in_browser >= DEFAULT_RESTART_EVERY_SWITCHES:
                _close_browser()
            cur_pg = _ensure_browser()
            st["switches"] = int(st["switches"]) + 1
            switches_in_browser += 1
            st["recent_rooms"][rid] = time.time()
            # 清理 25 分钟以前的避重记录
            cutoff = time.time() - DEFAULT_RECENT_AVOID_SEC
            st["recent_rooms"] = {k: v for k, v in st["recent_rooms"].items() if float(v or 0) >= cutoff}
            _save()

            _log(f"[星荐红包] 切换至房间 {rid}（奖池金币 {chosen['coins']}，等待 {ws}s，换房 {st['switches']}/{max_switches}）", "sys")
            if on_hud_fn:
                try:
                    on_hud_fn({"active": True, "rid": rid, "wait_sec": ws, "ok": int(st["ok"]), "max_success": max_success, "phase": "loading"})
                except Exception:
                    pass
            cur_pg.goto(f"https://www.douyu.com/{rid}", wait_until="domcontentloaded", timeout=45000)

            wait_total = ws + random.uniform(1.2, 3.8)
            deadline = time.monotonic() + wait_total
            while time.monotonic() < deadline:
                if _stopped():
                    break
                rem = max(0, int(deadline - time.monotonic()))
                if on_hud_fn:
                    try:
                        on_hud_fn({"active": True, "rid": rid, "wait_sec": rem, "ok": int(st["ok"]), "max_success": max_success, "phase": "waiting"})
                    except Exception:
                        pass
                if stop_event is not None:
                    stop_event.wait(min(1.0, max(0.1, deadline - time.monotonic())))
                else:
                    time.sleep(min(1.0, max(0.1, deadline - time.monotonic())))
            if _stopped():
                break

            if on_hud_fn:
                try:
                    on_hud_fn({"active": True, "rid": rid, "wait_sec": 0, "ok": int(st["ok"]), "max_success": max_success, "phase": "snatching"})
                except Exception:
                    pass
            st["attempts"] = int(st["attempts"]) + 1
            raw_res, via = _snatch_via_page_or_http(cur_pg, sess, rid, chosen["id"], chosen["code"])
            ok, coins, sticks, err_msg = parse_snatch_reward(raw_res)
            if ok:
                claimed_now += 1
                st["ok"] = int(st["ok"]) + 1
                st["coins"] = int(st["coins"]) + coins
                st["sticks"] = int(st["sticks"]) + sticks
                st["risk_level"] = 0
                parts = []
                if coins > 0:
                    parts.append(f"金币 +{coins}")
                if sticks > 0:
                    parts.append(f"星光棒 +{sticks}")
                r_txt = " · ".join(parts) if parts else "已领取（明细未返回）"
                st["last_reward"] = r_txt
                _save()
                _log(f"[星荐红包] 领取成功({via})：{r_txt} | 今日 {st['ok']}/{max_success}（金币 {st['coins']}，星光棒 {st['sticks']}）", "win")
                if claimed_now < target_claims and not _stopped():
                    rest_s = random.uniform(20.0, 45.0)
                    if stop_event is not None:
                        stop_event.wait(rest_s)
                    else:
                        time.sleep(rest_s)
            else:
                kind = classify_snatch_error(err_msg)
                _log(f"[星荐红包] 领取未成功({via})：{err_msg}（类型={kind}）", "warn")
                if kind == "limit":
                    st["limit_hit"] = True
                    _save()
                    break
                if kind == "risk":
                    cd_s = apply_risk_cooldown(st)
                    _save()
                    _log(f"[星荐红包] 触发风控熔断，暂停 {cd_s // 60} 分钟", "warn")
                    break
                _save()
                if stop_event is not None:
                    stop_event.wait(random.uniform(15.0, 30.0))
                else:
                    time.sleep(random.uniform(15.0, 30.0))
    finally:
        _close_browser()
        _save()
        if on_hud_fn:
            try:
                on_hud_fn({"active": False, "rid": "", "wait_sec": 0, "ok": int(st["ok"]), "max_success": max_success, "phase": "idle"})
            except Exception:
                pass

    return {"ok": True, "claimed_now": claimed_now, "state": st}
