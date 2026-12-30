#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""魔法骑士 · 无头服务器 CLI & 24x7 守护进程（零第三方依赖，仅需 Python 3 + Chrome/Chromium）"""
import argparse
import datetime
import os
import signal
import sys
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import bot as botmod

_STOP_EVENT = threading.Event()
_ACTIVE_BOT = None


def _setup_logging(log_file=None):
    os.makedirs(botmod.LOGDIR, exist_ok=True)
    lf = log_file or os.path.join(botmod.LOGDIR, "server.log")

    def _sink(msg):
        try:
            print(msg, flush=True)
        except Exception:
            pass
        try:
            with open(lf, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass

    botmod.add_log_sink(_sink)
    botmod.add_summary_sink(lambda s: _sink("[摘要] " + s))


def _install_signal_handlers():
    def _on_sig(signum, _frame):
        botmod.log(f"[Server] 收到退出信号 ({signum})，正在停止挂机...")
        _STOP_EVENT.set()
        b = _ACTIVE_BOT
        if b is not None:
            try:
                b.request_stop()
            except Exception:
                pass

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_sig)
            except Exception:
                pass


def _build_bot_from_args(args):
    rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
    god = bool(args.god)
    limit_dmg = (not god) if (args.limit_dmg or not args.god) else False
    global_strat = args.global_strategy or botmod.get_saved_global_strategy()
    skill_strat = args.strategy or botmod.get_saved_skill_strategy()
    hero_strat = args.hero or botmod.get_saved_hero_strategy()
    if global_strat == "weekly_perm_optimal" and not args.strategy:
        skill_strat = "weekly_perm_optimal"
    if global_strat == "weekly_perm_optimal" and not args.hero:
        hero_strat = "achievement_priority"

    g_lo_s, g_hi_s = botmod.get_saved_gap()
    p_lo_s, p_hi_s = botmod.get_saved_play_duration()
    r_lo_s, r_hi_s = botmod.get_saved_rest_duration()

    return botmod.MagicKnightBot(
        rid=rid,
        rounds=int(args.rounds or 0),
        headless=True,
        god=god,
        limit_dmg=limit_dmg,
        global_strategy=global_strat,
        skill_strategy=skill_strat,
        hero_strategy=hero_strat,
        auto_claim_daily=botmod.get_saved_auto_claim_daily() if args.auto_claim_daily is None else args.auto_claim_daily,
        auto_claim_week_ach=botmod.get_saved_auto_claim_week_ach() if args.auto_claim_week is None else args.auto_claim_week,
        auto_claim_perm_ach=botmod.get_saved_auto_claim_perm_ach() if args.auto_claim_perm is None else args.auto_claim_perm,
        stamp_limit_enabled=(args.stamp_limit is not None and args.stamp_limit >= 0) or botmod.get_saved_stamp_limit_enabled(),
        stamp_limit_threshold=args.stamp_limit if (args.stamp_limit is not None and args.stamp_limit >= 0) else botmod.get_saved_stamp_limit_threshold(),
        gap_min=float(g_lo_s) if args.gap_min is None else args.gap_min,
        gap_max=float(g_hi_s) if args.gap_max is None else args.gap_max,
        play_min=float(p_lo_s) if args.play_min is None else args.play_min,
        play_max=float(p_hi_s) if args.play_max is None else args.play_max,
        rest_min=float(r_lo_s) if args.rest_min is None else args.rest_min,
        rest_max=float(r_hi_s) if args.rest_max is None else args.rest_max,
        round_mode="custom" if (args.rounds and args.rounds > 0) else "unlimited_free",
    )


def _run_once(args):
    global _ACTIVE_BOT
    if not botmod.CHROME:
        botmod.log("[Server] 错误：未找到 Chrome / Chromium，请先安装 google-chrome 或 chromium")
        return 1
    if not botmod.has_login():
        botmod.log("[Server] 错误：未检测到斗鱼登录态，请先从 Windows 复制 chrome_profile/ 或运行 --login-qr 扫码登录")
        return 1
    botmod.kill_stale_chrome()
    b = _build_bot_from_args(args)
    _ACTIVE_BOT = b
    try:
        b.run()
        return 0
    finally:
        _ACTIVE_BOT = None


def _check_can_start(args):
    rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
    free_left = botmod.query_free_left_http(rid=rid)
    if free_left is not None:
        return free_left > 0, f"服务端剩余免费体力 {free_left}"
    st = botmod.get_current_account_stats()
    cnt = int(st.get("battle_count") or 0)
    limit = int(getattr(botmod, "DEFAULT_DAILY_FREE_LIMIT", 10))
    return cnt < limit, f"今日已完成 {cnt}/{limit} 局（离线兜底）"


def _maybe_daemon_auto_sign(args, now, state):
    """daemon 模式下的独立自动签到调度（复用 douyu_sign 共享状态机，与桌面/Web 端行为一致）。"""
    if state.get("signing"):
        return
    if not botmod.get_saved_sign_enabled() or not botmod.has_login():
        return
    st = botmod.get_current_account_stats() or {}
    uid = str(st.get("uid") or "").strip()
    if not uid or uid == "default":
        return

    import douyu_sign
    today_key = now.strftime("%Y-%m-%d")
    opts = botmod.get_saved_sign_opts()
    mode, log_msg = douyu_sign.decide_auto_sign_action(
        uid, now, state,
        sign_enabled=True,
        has_login=True,
        sign_last_date=botmod.get_saved_sign_last_date(uid),
        watchpoints_enabled=bool(opts.get("watchpoints")),
        watchpoints_last_date=botmod.get_saved_watchpoints_last_date(uid),
    )
    if log_msg:
        botmod.log(f"[Daemon][每日签到] {log_msg}")
    if not mode:
        return

    state["signing"] = True
    rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
    ck = botmod.get_saved_douyu_cookie(uid)
    eff_opts = (
        {k: True for k in ("watchpoints", "leveltask") if opts.get(k)} or {"watchpoints": True}
        if mode == "watchpoints_late"
        else opts
    )

    def _run_sign():
        tag = "晚间观播积分补领" if mode == "watchpoints_late" else "每日签到"
        try:
            botmod.log(f"[Daemon][{tag}] 开始执行{'（静默，不推送）' if mode == 'watchpoints_late' else ''}…")
            res = douyu_sign.run_daily_sign(
                ck,
                opts=eff_opts,
                rid=rid,
                allow_follow=botmod.get_saved_sign_star_allow_follow(),
                pending_rids=botmod.get_saved_star_follow_pending(uid),
                save_pending_fn=lambda lst: botmod.save_star_follow_pending(uid, lst),
                log_fn=lambda msg, _k="info": botmod.log(msg),
            )
            _, retry_msg = douyu_sign.record_auto_sign_outcome(
                uid, today_key, now.hour, mode, res, state,
                auto=True,
                save_summary_fn=botmod.save_sign_last_summary,
                save_sign_date_fn=botmod.save_sign_last_date,
                save_watchpoints_date_fn=botmod.save_watchpoints_last_date,
            )
            if retry_msg:
                botmod.log(f"[Daemon][{tag}] {retry_msg}")
            botmod.log(f"[Daemon][{tag}] {res.get('message')}")
        except Exception as e:
            douyu_sign.record_auto_sign_outcome(uid, today_key, now.hour, mode, None, state, auto=True)
            botmod.log(f"[Daemon][{tag}] 执行异常: {e}")
        finally:
            state["signing"] = False

    threading.Thread(target=_run_sign, daemon=True).start()


def _cmd_daemon(args):
    sched_min = max(0, min(59, int(args.schedule_minute)))
    botmod.log(f"[Daemon] 无头守护进程已启动（每小时 :{sched_min:02d} 自动检查，无免费体力自动跳过）")
    last_slot = None
    sign_state = {}
    if args.run_now and not _STOP_EVENT.is_set():
        _maybe_daemon_auto_sign(args, datetime.datetime.now(), sign_state)
        ok, desc = _check_can_start(args)
        if not ok:
            botmod.log(f"[Daemon] {desc}，跳过立即开局")
        else:
            _run_once(args)

    while not _STOP_EVENT.is_set():
        now = datetime.datetime.now()
        _maybe_daemon_auto_sign(args, now, sign_state)
        slot = (now.strftime("%Y-%m-%d"), now.hour)
        if now.minute == sched_min and slot != last_slot:
            last_slot = slot
            if not botmod.has_login():
                botmod.log("[Daemon] 未检测到登录态，跳过本次定时检查")
            else:
                ok, desc = _check_can_start(args)
                if not ok:
                    botmod.log(f"[Daemon] 定时检查 ({now.strftime('%H:%M')}): {desc}，跳过")
                else:
                    botmod.log(f"[Daemon] 定时检查 ({now.strftime('%H:%M')}): {desc}，自动启动挂机")
                    try:
                        _run_once(args)
                    except Exception as e:
                        import notifier
                        botmod.log(f"[Daemon] 本轮挂机异常（下个检查点重试）: {e}")
                        desp = notifier.format_markdown_report(
                            heading="⚠️ 魔法骑士 · 守护进程异常",
                            summary="本轮挂机异常，将在下一个整点 `:05` 检查点自动重试。",
                            fields=[("时间", f"`{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`")],
                            error_text=str(e),
                        )
                        botmod._send_wechat(
                            "魔法骑士 · 守护进程异常",
                            desp,
                            options={"short": f"守护异常：{str(e)[:40]}"},
                            log_fn=botmod.log,
                            event="error",
                        )
        _STOP_EVENT.wait(15.0)
    botmod.log("[Daemon] 守护进程已退出")
    return 0


def _cmd_status(args):
    rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
    acc = botmod.get_login_account_info()
    st = botmod.get_current_account_stats()
    stamp = botmod.query_backpack_stamp_silent(rid=rid, allow_browser_fallback=False)
    free_left = botmod.query_free_left_http(rid=rid)
    print(f"Chrome   : {botmod.CHROME or '(未检测到)'}")
    print(f"DataDir  : {botmod.DATA_DIR}")
    print(f"Login    : {'已登录' if acc else '未登录'}" + (f" ({acc.get('nn') or ''} UID={acc.get('uid')})" if acc else ""))
    print(f"Stamina  : {free_left if free_left is not None else '未知（需刷新 Cookie）'}")
    print(f"Battles  : {st.get('battle_count', 0)} (日期 {st.get('date')})")
    print(f"Rewards  : {botmod.format_rewards(st.get('rewards_total'))}")
    print(f"Stamps   : {stamp if stamp is not None else '未知（需刷新 Cookie）'}")
    return 0


def _cmd_claim(args, execute=False):
    kind = args.claim if execute else args.preview_claim
    rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
    prev = botmod.preview_claimable_rewards(kind=kind, rid=rid, allow_browser_fallback=True)
    if not prev.get("ok"):
        print("查询失败:", prev.get("message"))
        return 1
    cnt = int(prev.get("count") or 0)
    if cnt == 0:
        print("当前无未领取的奖励。")
        return 0
    print(f"检测到 {cnt} 项可领取奖励，预计总计：{botmod.format_rewards(prev.get('total_rewards'))}")
    for it in prev.get("items") or []:
        print(f"  - {it.get('title')}：{botmod.format_rewards(it.get('rewards'))}")
    if not execute:
        return 0
    if not args.yes:
        ans = input("确认领取以上奖励？[y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("已取消。")
            return 0
    fn = botmod.claim_daily_rewards_standalone if kind == "daily" else botmod.claim_achievement_rewards_standalone
    claimed = fn(rid=rid)
    print(f"领取完成，共领取 {claimed} 项。")
    return 0


def _cmd_login_qr(args):
    if not botmod.CHROME:
        print("未检测到 Chrome/Chromium，请先安装。")
        return 1
    os.makedirs(botmod.LOGDIR, exist_ok=True)
    qr_path = os.path.join(botmod.LOGDIR, "login_qr.png")
    botmod.kill_stale_chrome()
    with botmod.sync_playwright() as pw:
        ctx, exe = botmod.launch_persistent(pw, botmod.PROFILE, headless=True)
        try:
            pg = ctx.pages[0] if ctx.pages else ctx.new_page()
            print(f"[LoginQR] 使用浏览器: {exe}")
            pg.goto("https://passport.douyu.com/member/login", wait_until="domcontentloaded", timeout=30000)
            time.sleep(2.5)
            pg.screenshot(path=qr_path)
            print(f"[LoginQR] 登录二维码截图已保存至: {qr_path}")
            print("[LoginQR] 请下载查看该图片并使用斗鱼 App 扫码登录（最多等待 180 秒）...")
            deadline = time.monotonic() + 180.0
            while time.monotonic() < deadline and not _STOP_EVENT.is_set():
                cks = ctx.cookies("https://www.douyu.com") or []
                ck_map = {c.get("name"): c.get("value") for c in cks if c.get("name")}
                uid = str(ck_map.get("acf_uid") or "").strip()
                if uid and uid.isdigit():
                    ck_hdr = "; ".join(f"{k}={v}" for k, v in ck_map.items())
                    botmod.save_douyu_cookie(uid, ck_hdr)
                    botmod.set_current_account(uid, ck_map.get("acf_nickname") or uid)
                    print(f"[LoginQR] 登录成功！UID={uid}，登录态已保存到 {botmod.PROFILE}")
                    return 0
                time.sleep(2.0)
            print("[LoginQR] 扫码超时，未检测到登录。")
            return 1
        finally:
            ctx.close()


def build_parser():
    ap = argparse.ArgumentParser(description="魔法骑士 · Linux 无头服务器挂机助手")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="立即无头运行一轮挂机")
    mode.add_argument("--daemon", action="store_true", help="24x7 无头守护模式（每小时 :05 检查，满 30 场跳过）")
    mode.add_argument("--status", action="store_true", help="查看当前账号、今日战绩与印章余额")
    mode.add_argument("--preview-claim", choices=["daily", "ach"], help="只读预览可领取的每日任务或成就奖励")
    mode.add_argument("--claim", choices=["daily", "ach"], help="预览并确认领取每日任务或成就奖励")
    mode.add_argument("--login-qr", action="store_true", help="无头服务器扫码登录（截图保存至 logs/login_qr.png）")
    mode.add_argument("--sign", action="store_true", help="执行一次斗鱼 7 大每日签到/领经验任务（纯 HTTP）")
    mode.add_argument("--qmx", action="store_true", help="执行一轮全明星推荐极轻量红包领取（默认单实例串行）")
    mode.add_argument("--web", action="store_true", help="启动 HTTP Web 控制台（复用 web/ 前端，支持公网账号密码认证）")

    ap.add_argument("--qmx-limit", type=int, default=0, help="--qmx 本轮最多领取个数（0=按日上限剩余额度）")

    ap.add_argument("--host", default="0.0.0.0", help="--web 监听地址（默认 0.0.0.0）")
    ap.add_argument("--port", type=int, default=8765, help="--web 监听端口（默认 8765）")
    ap.add_argument("--web-user", default=None, help="--web 登录账号（默认读取 MK_WEB_USER）")
    ap.add_argument("--web-pass", default=None, help="--web 登录密码（默认读取 MK_WEB_PASS）")
    ap.add_argument("--no-auth", action="store_true", help="允许无认证绑定（不推荐公网使用）")

    ap.add_argument("--rid", type=int, default=0, help="直播间号（默认读取配置或 84452）")
    ap.add_argument("--rounds", type=int, default=0, help="指定局数（0=耗尽免费体力）")
    ap.add_argument("--limit-dmg", action="store_true", help="限伤模式（默认）")
    ap.add_argument("--god", action="store_true", help="无敌模式")
    ap.add_argument("--global-strategy", choices=["default", "weekly_perm_optimal", "custom"], default=None)
    ap.add_argument("--strategy", choices=["default", "weekly_achievement", "weekly_perm_optimal"], default=None)
    ap.add_argument("--hero", choices=["default", "achievement_priority"], default=None)
    ap.add_argument("--auto-claim-daily", type=lambda v: v.lower() in ("1", "true", "yes"), default=None)
    ap.add_argument("--auto-claim-week", type=lambda v: v.lower() in ("1", "true", "yes"), default=None)
    ap.add_argument("--auto-claim-perm", type=lambda v: v.lower() in ("1", "true", "yes"), default=None)
    ap.add_argument("--stamp-limit", type=int, default=None, help="印章控领上限（>=0 启用）")
    ap.add_argument("--gap-min", type=float, default=None)
    ap.add_argument("--gap-max", type=float, default=None)
    ap.add_argument("--play-min", type=float, default=None)
    ap.add_argument("--play-max", type=float, default=None)
    ap.add_argument("--rest-min", type=float, default=None)
    ap.add_argument("--rest-max", type=float, default=None)
    ap.add_argument("--schedule-minute", type=int, default=5, help="daemon 模式每小时检查分钟（默认 5）")
    ap.add_argument("--run-now", action="store_true", help="daemon 启动时先立即跑一轮")
    ap.add_argument("--yes", "-y", action="store_true", help="--claim 时跳过交互确认")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    _install_signal_handlers()
    if args.status:
        return _cmd_status(args)
    if args.preview_claim:
        return _cmd_claim(args, execute=False)
    if args.claim:
        return _cmd_claim(args, execute=True)
    if args.login_qr:
        return _cmd_login_qr(args)
    if args.sign:
        import douyu_sign
        st = botmod.get_current_account_stats() or {}
        uid = str(st.get("uid") or "").strip()
        if uid == "default":
            uid = ""
        ck = botmod.get_saved_douyu_cookie(uid or None)
        rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
        res = douyu_sign.run_daily_sign(
            ck,
            opts=botmod.get_saved_sign_opts(),
            rid=rid,
            allow_follow=botmod.get_saved_sign_star_allow_follow(),
            pending_rids=botmod.get_saved_star_follow_pending(uid) if uid else [],
            save_pending_fn=(lambda lst: botmod.save_star_follow_pending(uid, lst)) if uid else None,
            log_fn=lambda msg, _k="info": print(msg, flush=True),
        )
        print(res.get("message") or "", flush=True)
        return 0 if res.get("ok") else 1
    if args.qmx:
        import qmx_redbag
        st = botmod.get_current_account_stats() or {}
        uid = str(st.get("uid") or "").strip()
        if uid == "default":
            uid = ""
        ck = botmod.get_saved_douyu_cookie(uid or None)
        rid = args.rid if args.rid else int(botmod.get_saved_rid() or botmod.DEFAULT_RID)
        res = qmx_redbag.run_qmx_session(
            ck,
            state=botmod.get_saved_qmx_state(uid) if uid else {},
            save_state_fn=(lambda s: botmod.save_qmx_state(uid, s)) if uid else None,
            anchor_rid=rid,
            max_claims_this_run=int(args.qmx_limit) if args.qmx_limit and args.qmx_limit > 0 else None,
            stop_event=_STOP_EVENT,
            log_fn=lambda msg, _k="info": print(msg, flush=True),
        )
        return 0 if res.get("ok") else 1
    if args.web:
        import web_server
        return web_server.serve_forever(
            host=args.host, port=args.port, user=args.web_user, password=args.web_pass, allow_no_auth=args.no_auth
        )
    _setup_logging()
    if args.daemon:
        return _cmd_daemon(args)
    return _run_once(args)


if __name__ == "__main__":
    sys.exit(main())
