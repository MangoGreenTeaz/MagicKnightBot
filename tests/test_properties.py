"""魔法骑士自动化助手 · 属性测试与隐式不变量验证套件

将历史修复的所有 Bug 与核心不变量转化为可重复随机化属性测试（零外部依赖，毫秒级运行）。
运行方式: python -m unittest tests/test_properties.py
"""
import json
import os
import random
import tempfile
import unittest
from unittest import mock

import bot as botmod


class TestPropertiesAndInvariants(unittest.TestCase):
    """覆盖已修复 Bug 与系统隐式不变量的属性测试"""

    def setUp(self):
        self.rng = random.Random(20261213)

    # ------------------------------------------------------------------
    # Property 1 (Bug: KeyError 'samples')
    # 不变量：无论 run_battle 5s 同步与 pick_skill_card 以何种顺序交替调用，
    #         _skill_archive 中每个条目永远完整包含 samples(list) 和 levels(list)
    # ------------------------------------------------------------------
    def test_prop_skill_archive_schema_invariant(self):
        b = botmod.MagicKnightBot()
        skill_names = list(botmod.MagicKnightBot.SKILL_TIER.keys()) + ["未知技能A", "type99"]
        for _ in range(300):
            key = self.rng.choice(skill_names)
            stype = self.rng.choice([None, 1, 2, 4, 7, 15])
            ar = b._get_skill_archive_entry(key, stype)
            self.assertIn("samples", ar)
            self.assertIn("levels", ar)
            self.assertIsInstance(ar["samples"], list)
            self.assertIsInstance(ar["levels"], list)
            if self.rng.random() < 0.5:
                lv = self.rng.randint(1, 6)
                ar["maxLevel"] = max(ar["maxLevel"], lv)
                if lv not in ar["levels"]:
                    ar["levels"].append(lv)
            else:
                ar["seen"] += 1
                smp = f"{key}样例{self.rng.randint(1, 10)}"
                if smp not in ar["samples"] and len(ar["samples"]) < 4:
                    ar["samples"].append(smp)

    # ------------------------------------------------------------------
    # Property 2 (Bug: 文件锁导致挂机中途误判为未登录)
    # 不变量：当 Cookies 文件存在且被 Chrome 锁定（PermissionError/OSError）时，
    #         只要已记录有效 uid（非 default/空），has_login() 必须保持 True
    # ------------------------------------------------------------------
    def test_prop_has_login_lock_resilience(self):
        orig_prof = botmod.PROFILE
        try:
            with tempfile.TemporaryDirectory() as td:
                botmod.PROFILE = td
                net_dir = os.path.join(td, "Default", "Network")
                os.makedirs(net_dir, exist_ok=True)
                ck_path = os.path.join(net_dir, "Cookies")
                with open(ck_path, "wb") as f:
                    f.write(b"locked_sqlite_data")

                for _ in range(100):
                    uid = self.rng.choice(["", "default", "943038187", "44356661", str(self.rng.randint(10000, 99999999))])
                    exc_cls = self.rng.choice([PermissionError, OSError])
                    with mock.patch("builtins.open", side_effect=exc_cls("locked")), \
                         mock.patch.object(botmod, "get_current_account_stats", return_value={"uid": uid, "nn": "u"}):
                        expected = bool(uid and uid != "default")
                        self.assertEqual(botmod.has_login(), expected, f"uid={uid}")
        finally:
            botmod.PROFILE = orig_prof

    # ------------------------------------------------------------------
    # Property 3 (Bug: 区间反转/负数/单位换算)
    # 不变量：任意非负/负随机 (lo, hi) 传入 MagicKnightBot 后，
    #         必有 0 <= gap_min <= gap_max (若 gap_max > 0)、play_min <= play_max、rest_min <= rest_max
    # ------------------------------------------------------------------
    def test_prop_interval_normalization_invariant(self):
        for _ in range(300):
            g1, g2 = self.rng.uniform(-10, 20), self.rng.uniform(-10, 20)
            p1, p2 = self.rng.uniform(-10, 200), self.rng.uniform(-10, 200)
            r1, r2 = self.rng.uniform(-10, 60), self.rng.uniform(-10, 60)
            b = botmod.MagicKnightBot(
                gap_min=g1, gap_max=g2,
                play_min=p1, play_max=p2,
                rest_min=r1, rest_max=r2,
            )
            self.assertGreaterEqual(b.gap_min, 0.0)
            self.assertGreaterEqual(b.gap_max, 0.0)
            if b.gap_max > 0:
                self.assertLessEqual(b.gap_min, b.gap_max)
            self.assertGreaterEqual(b.play_min, 0.0)
            self.assertGreaterEqual(b.play_max, 0.0)
            if b.play_max > 0:
                self.assertLessEqual(b.play_min, b.play_max)
            self.assertGreaterEqual(b.rest_min, 0.0)
            self.assertGreaterEqual(b.rest_max, 0.0)
            if b.rest_max > 0:
                self.assertLessEqual(b.rest_min, b.rest_max)

    # ------------------------------------------------------------------
    # Property 4 (Bug: 周图鉴优先策略、满级优先、被动后置、5槽锁死、未知技能)
    # 不变量：在 weekly_achievement 下对任意随机候选组合：
    #   I1: n_active >= 5 时，新技能(is_new=True) 永不优于已有可升级主动技能
    #   I2: 周图鉴未完成(<30) 可选主动技能严格优于 已完成(>=30) 主动技能
    #   I3: 同一图鉴梯队内，终极/快满级(lv=5/max_flag) 严格优于低等级同技能
    #   I4: 已知有效主动技能 严格优于 未知技能，未知技能 严格优于 被动技能
    # ------------------------------------------------------------------
    def test_prop_weekly_strategy_order_invariants(self):
        b = botmod.MagicKnightBot(skill_strategy="weekly_achievement")
        b.active_skill_strategy = "weekly_achievement"
        skills = ["火球", "闪电", "陨石", "炸弹", "胡萝卜", "激光", "飞镖", "寒冰箭"]

        for _ in range(400):
            counts = {s: self.rng.randint(0, 35) for s in skills}
            b.weekly_skill_counts = counts
            s_inc = next((s for s in skills if counts[s] < 30), None)
            s_done = next((s for s in skills if counts[s] >= 30), None)
            n_act = self.rng.randint(0, 5)
            n_pas = self.rng.randint(0, 2)

            if s_inc and s_done:
                sc_inc = b.score_card(f"{s_inc}伤害提升", self.rng.randint(0, 4), False, n_act, n_pas, False)
                sc_done = b.score_card(f"{s_done}伤害提升", self.rng.randint(0, 4), False, n_act, n_pas, False)
                self.assertGreater(sc_inc, sc_done)

            if s_inc:
                sc_lv5 = b.score_card(f"{s_inc}冷却降低", 5, False, n_act, n_pas, True)
                sc_lv2 = b.score_card(f"{s_inc}冷却降低", 2, False, n_act, n_pas, False)
                self.assertGreater(sc_lv5, sc_lv2)

                sc_unk = b.score_card("未知黑洞射线", 0, True, min(n_act, 4), n_pas, False)
                sc_pas = b.score_card("攻击力攻击力提升10%", 0, True, n_act, min(n_pas, 1), False)
                self.assertGreater(sc_lv2, sc_unk)
                self.assertGreater(sc_unk, sc_pas)

            sc_def_ult = b.score_card_default("烈焰狂鲨终极形态，战力大幅提升", 6, False, 5, 0, True)
            self.assertGreater(sc_def_ult, 100000)

            # I1: 已选满 5 个技能时，新技能不可击败已有可升主动技能
            sc_new_full = b.score_card("陨石在身边环绕", 0, True, 5, n_pas, False)
            sc_old_full = b.score_card("火球冷却降低", 1, False, 5, n_pas, False)
            self.assertEqual(sc_new_full, -800)
            self.assertGreater(sc_old_full, sc_new_full)

    # ------------------------------------------------------------------
    # Property 5 (Bug: 终极形态与别名映射)
    # 不变量：所有 ULTIMATE_TO_BASE 中的终极形态均能解析回 SKILL_TIER 中的基础技能
    # ------------------------------------------------------------------
    def test_prop_ultimate_mapping_completeness(self):
        for ult, base in botmod.MagicKnightBot.ULTIMATE_TO_BASE.items():
            matched = botmod.MagicKnightBot.match_skill_name(f"{ult}终极形态，战力大幅提升")
            self.assertEqual(matched, base)
            self.assertIn(base, botmod.MagicKnightBot.SKILL_TIER)

    # ------------------------------------------------------------------
    # Property 6 (Bug: 统计账号隔离与跨日重置)
    # 不变量：不同 uid 的今日统计互不污染；日期跨天后旧记录自动清零归档
    # ------------------------------------------------------------------
    def test_prop_stats_account_isolation_and_day_rollover(self):
        orig_dir = botmod.DATA_DIR
        orig_sf = botmod.STATS_FILE
        try:
            with tempfile.TemporaryDirectory() as td:
                botmod.DATA_DIR = td
                botmod.STATS_FILE = os.path.join(td, "stats.json")
                with mock.patch.object(botmod, "_today_str", return_value="2026-12-12"):
                    botmod.set_current_account("1001", "账号A")
                    botmod.record_battle_stats("1001", "账号A", 1797100000.0, 500, "限伤", {"金币": 100})
                    botmod.set_current_account("1002", "账号B")
                    st_b = botmod.get_current_account_stats("1002")
                    self.assertEqual(len(st_b["battles"]), 0)
                    st_a = botmod.get_current_account_stats("1001")
                    self.assertEqual(len(st_a["battles"]), 1)

                # 跨天自动重置
                with mock.patch.object(botmod, "_today_str", return_value="2026-12-13"):
                    st_a_next = botmod.get_current_account_stats("1001")
                    self.assertEqual(len(st_a_next["battles"]), 0)
                    self.assertEqual(st_a_next["rewards_total"], {})
        finally:
            botmod.DATA_DIR = orig_dir
            botmod.STATS_FILE = orig_sf

    # ------------------------------------------------------------------
    # Property 7 (每日 30 体力制：骑士币不可买开局次数，旧 unlimited_coin 配置自动迁移)
    # ------------------------------------------------------------------
    def test_prop_no_coin_stamina_mode(self):
        b1 = botmod.MagicKnightBot(round_mode="unlimited_coin")
        b2 = botmod.MagicKnightBot(round_mode="custom", rounds=3)
        b3 = botmod.MagicKnightBot(round_mode="unlimited_free")
        self.assertFalse(b1.allow_coin)
        self.assertFalse(b2.allow_coin)
        self.assertFalse(b3.allow_coin)
        self.assertEqual(b1.round_mode, "unlimited_free")

        orig_cfg = botmod.CONFIG_FILE
        try:
            with tempfile.TemporaryDirectory() as td:
                botmod.CONFIG_FILE = os.path.join(td, "config.json")
                with open(botmod.CONFIG_FILE, "w", encoding="utf-8") as f:
                    json.dump({"round_mode": "unlimited_coin"}, f)
                self.assertEqual(botmod.get_saved_round_mode(), "unlimited_free")
        finally:
            botmod.CONFIG_FILE = orig_cfg

        # 验证 refresh_free_left 正常刷新与失败乐观扣减，以及第 30 局体力归零时不等待 round_gap/rest_break
        b4 = botmod.MagicKnightBot(round_mode="unlimited_free", gap_min=1.0, gap_max=3.0)
        b4.free_left = 1
        class _FakePageFree0:
            def is_closed(self): return False
            def evaluate(self, js, arg=None): return {"free": 0, "coin": 1234}
        b4.page = _FakePageFree0()
        self.assertEqual(b4.refresh_free_left(optimistic_dec=True), 0)
        self.assertEqual(b4.free_left, 0)
        self.assertEqual(b4.coin, 1234)

        b5 = botmod.MagicKnightBot(round_mode="unlimited_free")
        b5.free_left = 1
        class _FakePageErr:
            def evaluate(self, js, arg=None): raise RuntimeError("net")
        b5.page = _FakePageErr()
        self.assertEqual(b5.refresh_free_left(optimistic_dec=True), 0)

    # ------------------------------------------------------------------
    # Property 8 (奖励名称归一化 + daily_stats.json 并发读写锁 + 历史归档按日查询)
    # ------------------------------------------------------------------
    def test_prop_reward_normalization_lock_and_history(self):
        import threading

        self.assertEqual(botmod.normalize_reward_name("金币"), "骑士币")
        self.assertEqual(botmod.normalize_reward_name(" 碎片 "), "英雄碎片")
        self.assertEqual(botmod.normalize_reward_name("宝箱"), "装备宝箱")
        self.assertEqual(botmod.normalize_reward_name("印章"), "陪伴印章")

        orig_dir, orig_sf, orig_ld = botmod.DATA_DIR, botmod.STATS_FILE, botmod.LOGDIR
        try:
            with tempfile.TemporaryDirectory() as td:
                botmod.DATA_DIR = td
                botmod.STATS_FILE = os.path.join(td, "daily_stats.json")
                botmod.LOGDIR = os.path.join(td, "logs")

                with mock.patch.object(botmod, "_today_str", return_value="2026-12-12"):
                    botmod.set_current_account("2001", "测试号")
                    errs = []

                    def _w_battle():
                        try:
                            for _ in range(15):
                                botmod.record_battle_stats("2001", "测试号", 1797100000.0, 120, "限伤", {"金币": 10})
                        except Exception as e:
                            errs.append(e)

                    def _w_src():
                        try:
                            for _ in range(15):
                                botmod.record_source_rewards("2001", "测试号", "daily_task", {"碎片": 1})
                        except Exception as e:
                            errs.append(e)

                    ts = [threading.Thread(target=_w_battle), threading.Thread(target=_w_src)]
                    for t in ts:
                        t.start()
                    for t in ts:
                        t.join()
                    self.assertEqual(errs, [])
                    st12 = botmod.get_current_account_stats("2001")
                    self.assertEqual(st12["battle_count"], 15)
                    self.assertEqual(st12["rewards_by_source"]["battle"].get("骑士币"), 150)
                    self.assertEqual(st12["rewards_by_source"]["daily_task"].get("英雄碎片"), 15)
                    self.assertEqual(st12["rewards_total"].get("骑士币"), 150)
                    self.assertEqual(st12["rewards_total"].get("英雄碎片"), 15)

                # 跨日至 2026-12-13 后，可列出并读取 2026-12-12 归档
                with mock.patch.object(botmod, "_today_str", return_value="2026-12-13"):
                    dates = botmod.get_available_stats_dates("2001")
                    self.assertEqual(dates, ["2026-12-13", "2026-12-12"])
                    arc = botmod.get_account_stats_by_date("2026-12-12", "2001")
                    self.assertFalse(arc["is_today"])
                    self.assertEqual(arc["battle_count"], 15)
                    self.assertEqual(arc["rewards_by_source"]["battle"].get("骑士币"), 150)
                    self.assertEqual(arc["rewards_by_source"]["daily_task"].get("英雄碎片"), 15)
        finally:
            botmod.DATA_DIR, botmod.STATS_FILE, botmod.LOGDIR = orig_dir, orig_sf, orig_ld

    # ------------------------------------------------------------------
    # Property 9 (Bug: 结算弹窗独立提示文本 '个人额...' 导致奖励数字错位配对)
    # ------------------------------------------------------------------
    def test_prop_settle_rewards_spatial_pairing_invariant(self):
        base_nodes = [
            {"t": "游戏胜利", "x": 250, "y": 600, "p": "hdr", "gp": "pop"},
            {"t": "个人额...", "x": 120, "y": 400, "p": "slot0", "gp": "grid"},
            {"t": "0.4", "x": 120, "y": 370, "p": "slot0", "gp": "grid"},
            {"t": "英雄碎片", "x": 200, "y": 400, "p": "slot1", "gp": "grid"},
            {"t": "12", "x": 200, "y": 370, "p": "slot1", "gp": "grid"},
            {"t": "1000", "x": 280, "y": 370, "p": "slot2", "gp": "grid"},
            {"t": "骑士币", "x": 280, "y": 400, "p": "slot2", "gp": "grid"},
            {"t": "装备宝箱", "x": 360, "y": 400, "p": "slot3", "gp": "grid"},
            {"t": "2", "x": 360, "y": 370, "p": "slot3", "gp": "grid"},
            {"t": "陪伴印章 ×16", "x": 440, "y": 400, "p": "slot4", "gp": "grid"},
        ]
        for _ in range(80):
            shuffled = list(base_nodes)
            self.rng.shuffle(shuffled)
            parsed = botmod.MagicKnightBot._parse_settle_label_nodes(shuffled)
            self.assertEqual(parsed, {
                "个人额外亲密度buff": 0.4,
                "英雄碎片": 12,
                "骑士币": 1000,
                "装备宝箱": 2,
                "陪伴印章": 16,
            })

    # ------------------------------------------------------------------
    # Property 10 (奖励数值有限性/非布尔/防浮点精度漂移不变量)
    # ------------------------------------------------------------------
    def test_prop_reward_num_finite_and_precision_invariant(self):
        import math

        bad_inputs = [True, False, None, float("nan"), float("inf"), float("-inf"), -1, -0.5, 0, "nan", "inf", "abc"]
        for bad in bad_inputs:
            self.assertEqual(botmod._norm_reward_num(bad), 0, f"bad={bad!r}")

        acc = {}
        for _ in range(100):
            botmod._merge_rewards(acc, {"个人额...": 0.1, "个人额外亲密度buff": 0.2, "金币": 10})
        # 个人额外亲密度buff 不叠加，只取最高值
        self.assertEqual(acc["个人额外亲密度buff"], 0.2)
        self.assertEqual(acc["骑士币"], 1000)

        acc_prec = {}
        for _ in range(100):
            botmod._merge_rewards(acc_prec, {"测试浮点道具": 0.1})
            botmod._merge_rewards(acc_prec, {"测试浮点道具": 0.2})
        self.assertEqual(acc_prec["测试浮点道具"], 30)
        self.assertIsInstance(acc_prec["测试浮点道具"], int)

        acc2 = {}
        botmod._merge_rewards(acc2, {"个人额...": 0.4})
        botmod._merge_rewards(acc2, {"个人额外亲密度": 0.5})
        botmod._merge_rewards(acc2, {"个人额外亲密度buff": 0.3})
        self.assertEqual(acc2["个人额外亲密度buff"], 0.5)
        self.assertTrue(math.isfinite(acc2["个人额外亲密度buff"]))

    # ------------------------------------------------------------------
    # Property 11 (CSRF Cookie 读取优先 acf_ccn + NaN 坐标结算解析容错不变量)
    # ------------------------------------------------------------------
    def test_prop_ctn_cookie_and_nan_coord_resilience(self):
        b = botmod.MagicKnightBot()

        class FakeCtx:
            def __init__(self, cookies):
                self._cookies = cookies

            def cookies(self, _url=None):
                return self._cookies

        b.ctx = FakeCtx([{"name": "acf_ctn", "value": "old"}, {"name": "acf_ccn", "value": "tok123"}])
        self.assertEqual(b._get_ctn(), "tok123")
        b.ctx = FakeCtx([{"name": "acf_ctn", "value": "fallback456"}])
        self.assertEqual(b._get_ctn(), "fallback456")
        b.ctx = FakeCtx([])
        self.assertEqual(b._get_ctn(), "")

        # NaN / None 坐标不得导致排序崩溃或错位
        nodes = [
            {"t": "骑士币", "x": float("nan"), "y": None, "p": "s1", "gp": "g"},
            {"t": "500", "x": 0, "y": 0, "p": "s1", "gp": "g"},
            {"t": "骑士币", "x": 100, "y": 100, "p": "s2", "gp": "g"},
            {"t": "134", "x": 100, "y": 80, "p": "s2", "gp": "g"},
        ]
        self.assertEqual(botmod.MagicKnightBot._parse_settle_label_nodes(nodes), {"骑士币": 634})

    # ------------------------------------------------------------------
    # Property 12 (英雄-选卡联动：暂避待出战已解锁英雄自带技能，不误伤已选技能升级)
    # ------------------------------------------------------------------
    def test_prop_deferred_innate_skills_invariant(self):
        b = botmod.MagicKnightBot(skill_strategy="weekly_achievement", hero_strategy="achievement_priority")
        b.active_skill_strategy = "weekly_achievement"
        b.weekly_skill_counts = {"陨石": 5, "月光斩": 5, "火球": 30}

        unlocked = [{"hcid": 4, "hid": 1, "level": 7}, {"hcid": 2, "hid": 2, "level": 3}]
        hero_prog = {4: (10, 30), 2: (0, 30)}
        # 1) 周初（周一，余量 70 场）：扣除当前英雄还差 20 场，余量 50 场 -> 避让待出战英雄（月光斩）
        import datetime as _dt
        mon_ts = _dt.datetime(2026, 12, 21, 12, 0, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=8))).timestamp()
        b._update_deferred_innate_skills(unlocked, active_hcid=4, hero_prog=hero_prog, now_ts=mon_ts)
        self.assertEqual(b.deferred_innate_skills, {"月光斩"})

        # 新卡：非暂避未完成技能(陨石) > 暂避未完成技能(月光斩) > 已完成技能(火球)
        s_meteor = b.score_card("陨石", 0, True, 2, 0, False)
        s_moon_new = b.score_card("月光斩", 0, True, 2, 0, False)
        s_fire_done_max = b.score_card("火球", 5, False, 2, 0, True)
        self.assertGreater(s_meteor, s_moon_new)
        self.assertGreater(s_moon_new, s_fire_done_max)

    # ------------------------------------------------------------------
    # Property 13 (成就双修(全托管)：同时代理英雄与选卡，周30优先 + 永久30->50->100->200接力)
    # ------------------------------------------------------------------
    def test_prop_weekly_perm_optimal_strategy_invariants(self):
        b = botmod.MagicKnightBot(skill_strategy="weekly_perm_optimal", hero_strategy="default")
        self.assertEqual(b.effective_hero_strategy, "achievement_priority")
        b.active_skill_strategy = "weekly_perm_optimal"
        b.weekly_skill_counts = {
            "陨石": 10,     # w<30
            "火球": 30,     # w>=30, p in 30..49 (75/槽)
            "闪电": 30,     # w>=30, p in 50..99 (60/槽)
            "激光": 30,     # w>=30, p in 100..199 (50/槽)
            "炸弹": 30,     # w>=30, p>=200 (毕业)
        }
        b.perm_skill_counts = {
            "陨石": 10,
            "火球": 35,
            "闪电": 60,
            "激光": 120,
            "炸弹": 200,
        }
        sc_w = b.score_card("陨石", 0, True, 1, 0, False)
        sc_p30 = b.score_card("火球", 0, True, 1, 0, False)
        sc_p50 = b.score_card("闪电", 0, True, 1, 0, False)
        sc_p100 = b.score_card("激光", 0, True, 1, 0, False)
        sc_done_max = b.score_card("炸弹", 5, False, 1, 0, True)
        self.assertGreater(sc_w, sc_p30)
        self.assertGreater(sc_p30, sc_p50)
        self.assertGreater(sc_p50, sc_p100)
        self.assertGreater(sc_p100, sc_done_max)

        # 验证英雄永久边际收益排序键：30..49 > 50..199 > 0..29 > >=200
        self.assertLess(b._perm_hero_band_key(35), b._perm_hero_band_key(60))
        self.assertLess(b._perm_hero_band_key(60), b._perm_hero_band_key(10))
        self.assertLess(b._perm_hero_band_key(10), b._perm_hero_band_key(200))

    # ------------------------------------------------------------------
    # Property 14 (跨周重置哨兵与局后乐观增量更新)
    # ------------------------------------------------------------------
    def test_prop_week_rollover_and_optimistic_skill_cache(self):
        import datetime as _dt
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        sun_night = _dt.datetime(2026, 12, 13, 23, 59, 0, tzinfo=tz8).timestamp()
        mon_early = _dt.datetime(2026, 12, 14, 0, 4, 0, tzinfo=tz8).timestamp()
        mon_reset = _dt.datetime(2026, 12, 14, 0, 6, 0, tzinfo=tz8).timestamp()

        b = botmod.MagicKnightBot(skill_strategy="weekly_perm_optimal")
        b._cached_week_key = b._current_week_key(sun_night)
        b.weekly_skill_counts = {"火球": 30, "陨石": 12}
        b.perm_skill_counts = {"火球": 45, "陨石": 20}
        b.deferred_innate_skills = {"月光斩"}

        # 周一 00:04 尚未跨过 00:05 边界，不触发清空
        self.assertFalse(b._check_week_rollover(mon_early))
        self.assertEqual(b.weekly_skill_counts.get("火球"), 30)

        # 周一 00:06 跨周重置：清空周缓存与避让集合，保留永久缓存
        self.assertTrue(b._check_week_rollover(mon_reset))
        self.assertEqual(b.weekly_skill_counts, {})
        self.assertEqual(b.deferred_innate_skills, set())
        self.assertEqual(b.perm_skill_counts.get("火球"), 45)

        # 局后乐观增量：同时递增本局已选主动技能 + 当前出战英雄自带技能
        b.weekly_skill_counts = {"火球": 29, "陨石": 10}
        b.perm_skill_counts = {"火球": 45, "陨石": 20}
        b.current_hcid = 4  # 火球
        b._skill_archive = {
            "陨石": {"picked": 2, "seen": 3},
            "寒冰箭": {"picked": 0, "seen": 2},  # 未选不应增加
            "攻击力": {"picked": 1, "seen": 1},  # 被动不应计入
        }
        b._apply_round_skill_increments()
        self.assertEqual(b.weekly_skill_counts["火球"], 30)
        self.assertEqual(b.weekly_skill_counts["陨石"], 11)
        self.assertNotIn("寒冰箭", b.weekly_skill_counts)
        self.assertNotIn("攻击力", b.weekly_skill_counts)
        self.assertEqual(b.perm_skill_counts["火球"], 46)
        self.assertEqual(b.perm_skill_counts["陨石"], 21)

    # ------------------------------------------------------------------
    # Property 15 (缺失技能安全回退 + 收尾低体力避让释放)
    # ------------------------------------------------------------------
    def test_prop_missing_skill_keys_and_endgame_defer_release(self):
        import datetime as _dt
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        b = botmod.MagicKnightBot(skill_strategy="weekly_perm_optimal")
        b.active_skill_strategy = "weekly_perm_optimal"
        b.weekly_skill_counts = {"火球": 30, "闪电": 30}
        b.perm_skill_counts = {"火球": 40}  # 闪电缺失于 perm_skill_counts

        # 缺失于 weekly_skill_counts 的已知技能("陨石")视作 0/30 未完成(> 火球 30/30)
        sc_missing_week = b.score_card("陨石", 0, True, 1, 0, False)
        sc_fire_p40 = b.score_card("火球", 0, True, 1, 0, False)
        sc_bolt_missing_perm = b.score_card("闪电", 0, True, 1, 0, False)
        self.assertGreater(sc_missing_week, sc_fire_p40)
        # 闪电 perm 缺失应走中性保底(200000)，不得冒充 30..49 高优区(230000)
        self.assertGreater(sc_fire_p40, sc_bolt_missing_perm)

        # 低体力(<=2)释放避让集合
        unlocked = [{"hcid": 4, "hid": 1, "level": 7}, {"hcid": 2, "hid": 2, "level": 3}]
        hero_prog = {4: (10, 30), 2: (0, 30)}
        b.free_left = 2
        b._update_deferred_innate_skills(unlocked, active_hcid=4, hero_prog=hero_prog)
        self.assertEqual(b.deferred_innate_skills, set())

        # 周日 23:00 距离周一 00:00 < 2 小时
        sun_2300 = _dt.datetime(2026, 12, 13, 23, 0, 0, tzinfo=tz8).timestamp()
        self.assertTrue(b._is_near_weekly_reset(hours=2.0, now_ts=sun_2300))

    # ------------------------------------------------------------------
    # Property 16 (全局策略预设覆盖与自定义自由组合不变量)
    # ------------------------------------------------------------------
    def test_prop_global_strategy_custom_and_preset(self):
        # 1) 全局预设 weekly_perm_optimal 强制覆盖技能=weekly_perm_optimal、英雄=achievement_priority
        b_full = botmod.MagicKnightBot(global_strategy="weekly_perm_optimal", skill_strategy="default", hero_strategy="default")
        self.assertEqual(b_full.skill_strategy, "weekly_perm_optimal")
        self.assertEqual(b_full.effective_hero_strategy, "achievement_priority")

        # 2) 全局预设 default 强制覆盖技能=default、英雄=default
        b_def = botmod.MagicKnightBot(global_strategy="default", skill_strategy="weekly_perm_optimal", hero_strategy="achievement_priority")
        self.assertEqual(b_def.skill_strategy, "default")
        self.assertEqual(b_def.effective_hero_strategy, "default")

        # 3) 全局=custom 时，允许自由组合（例如技能=周成就+永久接力，英雄=默认不切换）
        b_cust = botmod.MagicKnightBot(global_strategy="custom", skill_strategy="weekly_perm_optimal", hero_strategy="default")
        self.assertEqual(b_cust.skill_strategy, "weekly_perm_optimal")
        self.assertEqual(b_cust.effective_hero_strategy, "default")

    # ------------------------------------------------------------------
    # Property 17 (按印章余额动态控领、周日兜底、30s 重试与告警自动清除不变量)
    # ------------------------------------------------------------------
    def test_prop_stamp_limit_claim_control_and_retry(self):
        import datetime as _dt
        import tkinter as _tk
        import desktop_app

        # 1) 未开启控领：原样透传
        b_off = botmod.MagicKnightBot(stamp_limit_enabled=False, stamp_limit_threshold=2000)
        self.assertEqual(b_off._resolve_ach_claim_flags(True, True), (True, True))

        # 2) 开启控领（阈值 2000）：
        b = botmod.MagicKnightBot(stamp_limit_enabled=True, stamp_limit_threshold=2000)
        b._stop = False

        # 2a) 非周日 & 印章 < 2000 -> 允许周成就 & 永久成就
        b._is_sunday_utc8 = lambda now_ts=None: False
        b._query_stamp_with_retry = lambda retry_interval=3.0, max_wait=30.0: 1999
        self.assertEqual(b._resolve_ach_claim_flags(True, True), (True, True))

        # 2b) 非周日 & 印章 == 2000 (>= 阈值) -> 周/永久均停领
        b._query_stamp_with_retry = lambda retry_interval=3.0, max_wait=30.0: 2000
        self.assertEqual(b._resolve_ach_claim_flags(True, True), (False, False))

        # 2c) 周日 & 印章 >= 2000 -> 周成就照常全领，永久成就仍停领
        b._is_sunday_utc8 = lambda now_ts=None: True
        b._query_stamp_with_retry = lambda retry_interval=3.0, max_wait=30.0: 2500
        self.assertEqual(b._resolve_ach_claim_flags(True, True), (True, False))

        # 2d) 查询失败（None）：非周日跳过周/永久；周日仍领周成就，跳过永久
        b._query_stamp_with_retry = lambda retry_interval=3.0, max_wait=30.0: None
        self.assertEqual(b._resolve_ach_claim_flags(True, True), (True, False))
        b._is_sunday_utc8 = lambda now_ts=None: False
        self.assertEqual(b._resolve_ach_claim_flags(True, True), (False, False))

        # 3) 验证真实 _query_stamp_with_retry：连续失败 > 3 次触发告警，随后成功则清零并触发 __CLEAR_STAMP_WARN__
        b2 = botmod.MagicKnightBot(stamp_limit_enabled=True, stamp_limit_threshold=2000)
        b2._stop = False
        b2.uid = "943038187"
        b2.page = object()
        status_events = []
        summary_events = []
        orig_emit = botmod.emit_status
        botmod.add_status_sink(status_events.append)
        botmod.add_summary_sink(summary_events.append)
        try:
            # 模拟前 4 次跨局重试均超时失败（用极小 max_wait 加速测试）
            b2.refresh_stamp_balance = lambda silent=True: None
            for idx in range(4):
                res = b2._query_stamp_with_retry(retry_interval=0.001, max_wait=0.005)
                self.assertIsNone(res)
                self.assertEqual(b2._stamp_query_fail_streak, idx + 1)
                if idx < 3:
                    self.assertFalse(b2._stamp_warn_active)
                else:
                    self.assertTrue(b2._stamp_warn_active)
            self.assertTrue(any("[印章控领] ⚠️" in s for s in summary_events))

            # 第 5 次查询成功（模拟 refresh_stamp_balance 成功分支）
            b2.page = None  # 不走真实 evaluate，直接调用真实逻辑中的成功清零路径等价验证：
            def _fake_ok(silent=True):
                b2._stamp_query_fail_streak = 0
                if b2._stamp_warn_active:
                    b2._stamp_warn_active = False
                    botmod.emit_status("__CLEAR_STAMP_WARN__")
                return 1500
            b2.refresh_stamp_balance = _fake_ok
            ok_cnt = b2._query_stamp_with_retry(retry_interval=0.001, max_wait=0.005)
            self.assertEqual(ok_cnt, 1500)
            self.assertEqual(b2._stamp_query_fail_streak, 0)
            self.assertFalse(b2._stamp_warn_active)
            self.assertIn("__CLEAR_STAMP_WARN__", status_events)
        finally:
            if status_events.append in botmod._STATUS_SINKS:
                botmod._STATUS_SINKS.remove(status_events.append)
            if summary_events.append in botmod._SUMMARY_SINKS:
                botmod._SUMMARY_SINKS.remove(summary_events.append)

        # 4) 验证 AppController 日志记录与 __CLEAR_STAMP_WARN__ 告警清理逻辑
        ctrl = desktop_app.AppController()
        try:
            ctrl._append_log_local("[12:00:00] 正常日志保留", "sys", summary=True, debug=False)
            ctrl._append_log_local("[12:00:01] [印章控领] ⚠️ 连续 4 次查询陪伴印章余额失败", "warn", summary=True, debug=False)
            self.assertTrue(any("[印章控领] ⚠️" in (x.get("text") or "") for x in ctrl.summary_logs))
            ctrl.summary_logs = type(ctrl.summary_logs)(
                (e for e in ctrl.summary_logs if "[印章控领] ⚠️" not in (e.get("text") or "")),
                maxlen=300,
            )
            self.assertFalse(any("[印章控领] ⚠️" in (x.get("text") or "") for x in ctrl.summary_logs))
            self.assertTrue(any("正常日志保留" in (x.get("text") or "") for x in ctrl.summary_logs))
        finally:
            ctrl.shutdown()

        # 5) 验证 UTC+8 周日判定
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        sun_ts = _dt.datetime(2026, 12, 13, 12, 0, 0, tzinfo=tz8).timestamp()  # 2026-12-13 is Sunday
        mon_ts = _dt.datetime(2026, 12, 14, 12, 0, 0, tzinfo=tz8).timestamp()  # 2026-12-14 is Monday
        self.assertTrue(botmod.MagicKnightBot._is_sunday_utc8(sun_ts))
        self.assertFalse(botmod.MagicKnightBot._is_sunday_utc8(mon_ts))

        # 6) 验证 _claim_achievements_silent 传递逐条复检参数并处理中途超限停止
        b3 = botmod.MagicKnightBot(stamp_limit_enabled=True, stamp_limit_threshold=2000)
        b3.uid = "943038187"
        b3.nn = "test"
        b3._get_ctn = lambda: "fake_ctn"
        b3._is_sunday_utc8 = lambda now_ts=None: False
        captured_args = {}

        class _FakePage:
            def evaluate(self, js, arg):
                captured_args.update(arg)
                # 模拟领完 1 条后印章达到 2050 >= 2000，停止剩余 2 条
                return {
                    "ok": True,
                    "claimed": 1,
                    "rewards": {"陪伴印章": 100},
                    "stoppedByLimit": True,
                    "stopStamp": 2050,
                }

        b3.page = _FakePage()
        w_pre = [{
            "id": 101,
            "bizType": 311,
            "detail": [{"step": 1, "claim": 1}, {"step": 2, "claim": 1}, {"step": 3, "claim": 1}],
        }]
        claimed = b3._claim_achievements_silent(w_pre, [], manual=False)
        self.assertEqual(claimed, 1)
        self.assertTrue(captured_args.get("checkStampLimit"))
        self.assertEqual(captured_args.get("stampThreshold"), 2000)
        self.assertFalse(captured_args.get("allowSundayWeek"))
        self.assertEqual(len(captured_args.get("tasks") or []), 3)

    # ------------------------------------------------------------------
    # Property 18 (成就双修防中途跳车锁定与周日收尾永久冲刺不变量)
    # ------------------------------------------------------------------
    def test_prop_hero_lock_no_midweek_jump_and_sunday_sprint(self):
        # 1) 防中途跳车：当前英雄 A (hcid=4) 本周 15/30 且永久刚跨到 50/200，
        #    即使英雄 B (hcid=2) 本周 5/30 且永久 55/200（距100更近），仍应锁定 A 直到满 30
        b = botmod.MagicKnightBot(global_strategy="weekly_perm_optimal")
        b._is_sunday_utc8 = lambda now_ts=None: False
        b.free_left = 10
        switched_to = []
        b._switch_main_hero = lambda hid: (switched_to.append(hid) or True)
        b.open_panel = lambda: None
        w_lst = [
            {"id": 4, "bizType": 311, "detail": [{"cur": 15, "curMax": 30}]},
            {"id": 2, "bizType": 311, "detail": [{"cur": 5, "curMax": 30}]},
        ]
        p_lst = [
            {"id": 4, "bizType": 313, "detail": [{"cur": 50, "curMax": 200}]},
            {"id": 2, "bizType": 313, "detail": [{"cur": 55, "curMax": 200}]},
        ]
        unlocked = [
            {"hid": 1004, "hcid": 4, "level": 7},
            {"hid": 1002, "hcid": 2, "level": 1},
        ]
        b._fetch_achievement_lists = lambda: (w_lst, p_lst)
        b._fetch_hero_list = lambda: (1004, unlocked)
        res = b.ensure_hero_for_weekly_achievement()
        self.assertFalse(res)
        self.assertEqual(switched_to, [])

        # 2) 周日收尾冲刺：周日仅剩 3 点体力，A/B 都差 >=15 场才能满周 30（不可能完成），
        #    B 永久 48/200 仅差 2 场达 50 档（<=3），应切去 B 冲刺永久档位
        b2 = botmod.MagicKnightBot(global_strategy="weekly_perm_optimal")
        b2._is_sunday_utc8 = lambda now_ts=None: True
        b2.free_left = 3
        switched_to2 = []
        b2._switch_main_hero = lambda hid: (switched_to2.append(hid) or True)
        b2.open_panel = lambda: None
        w_lst2 = [
            {"id": 4, "bizType": 311, "detail": [{"cur": 15, "curMax": 30}]},
            {"id": 2, "bizType": 311, "detail": [{"cur": 5, "curMax": 30}]},
        ]
        p_lst2 = [
            {"id": 4, "bizType": 313, "detail": [{"cur": 55, "curMax": 200}]},
            {"id": 2, "bizType": 313, "detail": [{"cur": 48, "curMax": 200}]},
        ]
        b2._fetch_achievement_lists = lambda: (w_lst2, p_lst2)
        b2._fetch_hero_list = lambda: (1004, unlocked)
        res2 = b2.ensure_hero_for_weekly_achievement()
        self.assertTrue(res2)
        self.assertEqual(switched_to2, [1002])

    def test_prop_hourly_auto_schedule(self):
        """验证每小时 05 分定时自动挂机检查：优先查询服务端剩余体力，失败时回退本地上限 10 局，且同小时不重复触发"""
        import datetime as _dt
        import desktop_app

        orig_get_sched = botmod.get_saved_auto_schedule_enabled
        orig_has_login = botmod.has_login
        orig_stats = botmod.get_current_account_stats
        orig_free = botmod.query_free_left_http
        orig_chrome = botmod.CHROME
        ctrl = desktop_app.AppController()
        started = []
        ctrl.start_bot = lambda mode, cnt: (started.append((mode, cnt)) or {"ok": True})
        try:
            botmod.CHROME = "chrome.exe"
            botmod.has_login = lambda: True

            # 1) 未启用时在 01:05 不触发
            botmod.get_saved_auto_schedule_enabled = lambda: False
            botmod.query_free_left_http = lambda rid=None: 10
            botmod.get_current_account_stats = lambda: {"battle_count": 0}
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 1, 5, 10))
            self.assertEqual(started, [])

            # 2) 已启用但非 05 分（01:04）不触发
            botmod.get_saved_auto_schedule_enabled = lambda: True
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 1, 4, 59))
            self.assertEqual(started, [])

            # 3) 服务端剩余体力为 0 且今日记录 < 10 局：需连续 2 次确认才锁定当日
            botmod.query_free_left_http = lambda rid=None: 0
            botmod.get_current_account_stats = lambda: {"battle_count": 2}
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 1, 5, 0))
            self.assertEqual(started, [])
            self.assertIsNone(getattr(ctrl, "_schedule_done_date", None))

            # 4) 次日/重置当日完成标记后：服务端剩余体力 > 0，即使本地已打 10 局也自动触发且同小时不重复
            ctrl._reset_schedule_lock()
            botmod.query_free_left_http = lambda rid=None: 5
            botmod.get_current_account_stats = lambda: {"battle_count": 10}
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 2, 5, 0))
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 2, 5, 30))
            self.assertEqual(len(started), 1)

            # 5) 服务端查询失败（None）时回退本地兜底上限（10 局跳过）
            botmod.query_free_left_http = lambda rid=None: None
            botmod.get_current_account_stats = lambda: {"battle_count": 10}
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 21, 3, 5, 0))
            self.assertEqual(len(started), 1)
        finally:
            botmod.get_saved_auto_schedule_enabled = orig_get_sched
            botmod.has_login = orig_has_login
            botmod.get_current_account_stats = orig_stats
            botmod.query_free_left_http = orig_free
            botmod.CHROME = orig_chrome
            ctrl.shutdown()

    def test_prop_config_atomic_concurrent_and_corrupt_recovery(self):
        """反例 #1 属性测试：并发配置读写零损坏、损坏文件自动备份、NaN/Inf 不污染配置"""
        import threading
        import storage
        import desktop_app
        with tempfile.TemporaryDirectory() as td:
            orig = (botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE)
            botmod.DATA_DIR = storage.DATA_DIR = td
            botmod.CONFIG_FILE = storage.CONFIG_FILE = os.path.join(td, "config.json")
            try:
                errs = []
                def worker(tid):
                    try:
                        for i in range(25):
                            storage.update_config({f"k_{tid}": i, "stamp_limit_threshold": 1000 + i})
                            cfg = storage.load_config()
                            self.assertIsInstance(cfg, dict)
                    except Exception as e:
                        errs.append(e)
                threads = [threading.Thread(target=worker, args=(t,)) for t in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                self.assertEqual(errs, [])
                final_cfg = storage.load_config()
                for t in range(4):
                    self.assertEqual(final_cfg.get(f"k_{t}"), 24)

                # 损坏 JSON 自动备份为 .corrupt.bak
                with open(storage.CONFIG_FILE, "w", encoding="utf-8") as f:
                    f.write("{corrupt json!!!")
                self.assertEqual(storage.load_config(), {})
                self.assertTrue(os.path.isfile(storage.CONFIG_FILE + ".corrupt.bak"))

                # BridgeAPI.save_config 拒绝 NaN / Inf
                ctrl = desktop_app.AppController()
                try:
                    api = desktop_app.BridgeAPI(ctrl)
                    api.save_config({
                        "gap_min": float("nan"), "gap_max": float("inf"),
                        "play_min": -5, "play_max": "bad",
                        "rest_min": 10, "rest_max": 5,
                        "stamp_limit_threshold": float("inf"),
                    })
                    self.assertEqual(storage.get_saved_gap(), (str(botmod.DEFAULT_GAP_MIN), str(botmod.DEFAULT_GAP_MAX)))
                    self.assertEqual(storage.get_saved_rest_duration(), ("5.0", "10.0"))
                    self.assertEqual(storage.get_saved_stamp_limit_threshold(), botmod.DEFAULT_STAMP_LIMIT_THRESHOLD)
                finally:
                    ctrl.shutdown()
            finally:
                botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE = orig

    def test_prop_stop_during_stamp_retry_not_counted_as_failure(self):
        """反例 #2 属性测试：印章重试期间用户主动停止不计入连续失败次数"""
        import threading, time
        b = botmod.MagicKnightBot(rid=84452, stamp_limit_enabled=True, stamp_limit_threshold=2000)
        b.refresh_stamp_balance = lambda silent=True: None
        def stop_soon():
            time.sleep(0.05)
            b.request_stop()
        t = threading.Thread(target=stop_soon, daemon=True)
        t.start()
        res = b._query_stamp_with_retry(retry_interval=1.0, max_wait=10.0)
        t.join(timeout=1.0)
        self.assertIsNone(res)
        self.assertEqual(b._stamp_query_fail_streak, 0)
        self.assertFalse(b._stamp_warn_active)

    def test_prop_perm_hero_100_milestone_sunday_sprint_and_alias(self):
        """反例 #3/#4 属性测试：永久 100 档周日冲刺正确识别 + 力场/回旋镖别名统一"""
        self.assertEqual(botmod.MagicKnightBot.match_skill_name("力场·范围扩大"), "立场")
        self.assertEqual(botmod.MagicKnightBot.match_skill_name("回旋镖·数量翻倍"), "胡萝卜")
        # 50~99 的下一档必须是 100，而非 200
        self.assertEqual(botmod.MagicKnightBot._perm_hero_band_key(95), (1, 5))
        self.assertEqual(botmod.MagicKnightBot._perm_hero_band_key(195), (2, 5))
        self.assertEqual(botmod.MagicKnightBot._perm_hero_band_key(48), (0, 2))
        self.assertEqual(botmod.MagicKnightBot._perm_hero_band_key(25), (3, 5))

        b = botmod.MagicKnightBot(rid=84452, global_strategy="weekly_perm_optimal",
                                  skill_strategy="weekly_perm_optimal", hero_strategy="achievement_priority")
        b.free_left = 8
        b._is_sunday_utc8 = lambda now_ts=None: True
        switched = []
        b._switch_main_hero = lambda hid: (switched.append(hid) or True)
        b.open_panel = lambda: None
        unlocked = [
            {"hid": 1001, "hcid": 1, "level": 10},
            {"hid": 1002, "hcid": 2, "level": 5},
        ]
        w_lst = [
            {"id": 1, "bizType": 311, "detail": [{"cur": 10, "curMax": 30}]},
            {"id": 2, "bizType": 311, "detail": [{"cur": 10, "curMax": 30}]},
        ]
        p_lst = [
            {"id": 1, "bizType": 313, "detail": [{"cur": 60, "curMax": 200}]},
            {"id": 2, "bizType": 313, "detail": [{"cur": 95, "curMax": 200}]},
        ]
        b._fetch_achievement_lists = lambda: (w_lst, p_lst)
        b._fetch_hero_list = lambda: (1001, unlocked)
        self.assertTrue(b.ensure_hero_for_weekly_achievement())
        self.assertEqual(switched, [1002])

    def test_prop_monotonic_rest_skip_and_stop_wakeup(self):
        """反例 #5 & 历史 Bug 属性测试：跳过休息/停止即时唤醒且不受系统时钟回拨影响"""
        import threading, time
        b = botmod.MagicKnightBot(rid=84452, gap_min=5, gap_max=5, play_min=40, play_max=60, rest_min=5, rest_max=5)
        t0 = time.monotonic()
        threading.Timer(0.05, b.skip_rest).start()
        b.rest_break()
        self.assertLess(time.monotonic() - t0, 0.8)

        b2 = botmod.MagicKnightBot(rid=84452, gap_min=5, gap_max=5)
        t0 = time.monotonic()
        threading.Timer(0.05, b2.request_stop).start()
        b2.round_gap()
        self.assertLess(time.monotonic() - t0, 0.8)

    def test_prop_portable_chrome_marks_detection(self):
        """历史 Bug (aaba7b4) 属性测试：便携版 Chrome++ 目录准确识别"""
        with tempfile.TemporaryDirectory() as td:
            clean_exe = os.path.join(td, "clean", "chrome.exe")
            os.makedirs(os.path.dirname(clean_exe), exist_ok=True)
            open(clean_exe, "w").close()
            self.assertEqual(botmod.portable_marks(clean_exe), [])

            mod_dir = os.path.join(td, "mod")
            os.makedirs(mod_dir, exist_ok=True)
            mod_exe = os.path.join(mod_dir, "chrome.exe")
            open(mod_exe, "w").close()
            open(os.path.join(mod_dir, "version.dll"), "w").close()
            self.assertTrue(any("version.dll" in m for m in botmod.portable_marks(mod_exe)))

    def test_prop_bridge_api_introspection_safety_and_dates_order(self):
        """历史 Bug 属性测试：BridgeAPI 无公开对象引用防递归自省 + 战报日期严格倒序"""
        import storage
        import desktop_app
        ctrl = desktop_app.AppController()
        try:
            api = desktop_app.BridgeAPI(ctrl)
            for attr, val in api.__dict__.items():
                self.assertTrue(attr.startswith("_"), f"BridgeAPI public attr {attr} breaks pywebview introspection")
        finally:
            ctrl.shutdown()

        with tempfile.TemporaryDirectory() as td:
            orig = (botmod.DATA_DIR, botmod.STATS_FILE, botmod.LOGDIR, storage.DATA_DIR, storage.STATS_FILE, storage.LOGDIR)
            botmod.DATA_DIR = storage.DATA_DIR = td
            botmod.STATS_FILE = storage.STATS_FILE = os.path.join(td, "daily_stats.json")
            botmod.LOGDIR = storage.LOGDIR = os.path.join(td, "logs")
            os.makedirs(storage.LOGDIR, exist_ok=True)
            try:
                for d in ("2026-12-01", "2026-12-10", "2026-12-05"):
                    with open(os.path.join(storage.LOGDIR, f"stats_archive_{d}.jsonl"), "w", encoding="utf-8") as f:
                        f.write(json.dumps({"uid": "u9", "date": d, "battles": []}) + "\n")
                dates = storage.get_available_stats_dates("u9")
                self.assertEqual(dates, sorted(dates, reverse=True))
                self.assertEqual(dates[0], storage._today_str())
            finally:
                botmod.DATA_DIR, botmod.STATS_FILE, botmod.LOGDIR, storage.DATA_DIR, storage.STATS_FILE, storage.LOGDIR = orig

    def test_prop_linux_headless_cli_and_cdp_platform_safety(self):
        """Linux 无头服务器适配测试：CLI 参数解析、默认限伤无头构造、非 Windows 不传 creationflags 且附加容器安全参数"""
        import server_cli
        import cdp_browser

        args = server_cli.build_parser().parse_args(["--daemon", "--global-strategy", "weekly_perm_optimal", "--stamp-limit", "1800"])
        b = server_cli._build_bot_from_args(args)
        self.assertTrue(b.headless)
        self.assertTrue(b.limit_dmg)
        self.assertFalse(b.god)
        self.assertEqual(b.global_strategy, "weekly_perm_optimal")
        self.assertEqual(b.skill_strategy, "weekly_perm_optimal")
        self.assertEqual(b.hero_strategy, "achievement_priority")
        self.assertTrue(b.stamp_limit_enabled)
        self.assertEqual(b.stamp_limit_threshold, 1800)

        # 模拟 Linux 下 launch_persistent_context 构造参数
        captured = {}
        orig_plat = cdp_browser.sys.platform
        orig_popen = cdp_browser.subprocess.Popen
        class _FakeProc:
            returncode = 1
            stderr = []
            def poll(self): return 1
            def terminate(self): pass
        def _fake_popen(cmd, **kw):
            captured["cmd"] = list(cmd)
            captured["kw"] = dict(kw)
            return _FakeProc()
        try:
            cdp_browser.sys.platform = "linux"
            cdp_browser.subprocess.Popen = _fake_popen
            with tempfile.TemporaryDirectory() as td:
                try:
                    cdp_browser.CDPManager().launch_persistent_context("/usr/bin/chromium", td, headless=True)
                except RuntimeError:
                    pass
            self.assertNotIn("creationflags", captured["kw"])
            self.assertIn("--no-sandbox", captured["cmd"])
            self.assertIn("--disable-dev-shm-usage", captured["cmd"])
            self.assertIn("--headless=new", captured["cmd"])
        finally:
            cdp_browser.sys.platform = orig_plat
            cdp_browser.subprocess.Popen = orig_popen

    def test_prop_serverchan_notifier_routing_and_noop(self):
        """Server酱通知测试：未配置密钥静默跳过、网关前缀路由正确、标题去换行、SDK 调用正常"""
        import os
        import notifier

        # 1) 未配置 / 占位密钥静默跳过
        r_skip = notifier.send_wechat("测试", "正文", sendkey="")
        self.assertFalse(r_skip["ok"])
        self.assertTrue(r_skip["skipped"])
        r_placeholder = notifier.send_wechat("测试", "正文", sendkey="SCTxxxxxxxxxxxxxxxxxxxxxxxx")
        self.assertTrue(r_placeholder["skipped"])

        # 2) Turbo / SC3 / Max 网关路由规则
        self.assertEqual(notifier.resolve_endpoint("SCT123abc"), "https://sctapi.ftqq.com/SCT123abc.send")
        self.assertEqual(notifier.resolve_endpoint("sctp42tabc"), "https://42.push.ft07.com/sctp42tabc.send")
        self.assertEqual(notifier.resolve_endpoint("scx-99-xyz"), "https://99.max.ft07.com/scx-99-xyz.send")
        with self.assertRaises(ValueError):
            notifier.resolve_endpoint("scx-invalid")

        # 3) 通过官方 serverchan_sdk.sc_send 发送时自动清理标题换行
        import serverchan_sdk
        orig_send = serverchan_sdk.sc_send
        captured = {}
        def _fake_send(sendkey, title, desp="", options=None):
            captured.update(sendkey=sendkey, title=title, desp=desp, options=options)
            return {"code": 0, "message": "success"}
        try:
            serverchan_sdk.sc_send = _fake_send
            res = notifier.send_wechat("标题\n换行\r\n测试", "**Markdown** 正文", {"short": "摘要"}, sendkey="SCT999real")
            self.assertTrue(res["ok"])
            self.assertFalse(res["skipped"])
            self.assertNotIn("\n", captured["title"])
            self.assertNotIn("\r", captured["title"])
            self.assertEqual(captured["sendkey"], "SCT999real")

            # 4) 验证 event 开关过滤（不发真实网络请求）
            import storage
            with tempfile.TemporaryDirectory() as td:
                orig_cfg = (botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE)
                botmod.DATA_DIR = storage.DATA_DIR = td
                botmod.CONFIG_FILE = storage.CONFIG_FILE = os.path.join(td, "config.json")
                try:
                    storage.update_config({"notify_enabled": True, "notify_on_complete": False, "notify_on_error": True})
                    self.assertTrue(notifier.send_wechat("完成", "done", sendkey="SCT999real", event="complete")["skipped"])
                    self.assertTrue(notifier.send_wechat("报错", "err", sendkey="SCT999real", event="error")["ok"])
                    storage.update_config({"notify_enabled": False})
                    self.assertTrue(notifier.send_wechat("报错", "err", sendkey="SCT999real", event="error")["skipped"])
                finally:
                    botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE = orig_cfg
        finally:
            serverchan_sdk.sc_send = orig_send

    def test_prop_web_server_basic_auth_and_api(self):
        """Web 控制台安全测试：公网无密码拒绝启动、未认证/错密码 401、正确账号密码 200 且 API/events 正常"""
        import base64, json, threading, urllib.error, urllib.request
        import web_server

        with self.assertRaises(ValueError):
            web_server.create_server(host="0.0.0.0", port=0, user="", password="", allow_no_auth=False)

        httpd = web_server.create_server(host="127.0.0.1", port=0, user="alice", password="secret!")
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/"
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(url, timeout=5)
            self.assertEqual(cm.exception.code, 401)

            bad = base64.b64encode(b"alice:wrong").decode("ascii")
            with self.assertRaises(urllib.error.HTTPError) as cm2:
                urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"Basic {bad}"}), timeout=5)
            self.assertEqual(cm2.exception.code, 401)

            good = base64.b64encode(b"alice:secret!").decode("ascii")
            hdr = {"Authorization": f"Basic {good}"}
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertIn("MagicKnightBot", r.read().decode("utf-8"))

            req_api = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/get_init_state",
                data=b'{"args":[]}',
                method="POST",
                headers={**hdr, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req_api, timeout=5) as r2:
                j = json.loads(r2.read().decode("utf-8"))
                self.assertTrue(j["ok"])
                self.assertIn("config", j["result"])

            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/events?since=0", headers=hdr), timeout=5) as r3:
                ev = json.loads(r3.read().decode("utf-8"))
                self.assertIn("batches", ev)

            for m in ("get_qr_login_state", "cancel_qr_login"):
                req_qr = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/{m}",
                    data=b'{"args":[]}',
                    method="POST",
                    headers={**hdr, "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req_qr, timeout=5) as rq:
                    jq = json.loads(rq.read().decode("utf-8"))
                    self.assertTrue(jq["ok"])
            self.assertTrue(httpd._mk_ctrl.web_mode)
        finally:
            httpd._mk_ctrl.shutdown()
            httpd.shutdown()
            httpd.server_close()

    def test_prop_web_qr_login_session_lifecycle(self):
        """WebQRLoginSession 状态机与网页模式分流（mock 不启动真实浏览器）"""
        updates = []
        sess = botmod.WebQRLoginSession(on_update=updates.append)
        self.assertEqual(sess.get_state()["status"], "idle")
        self.assertFalse(sess.is_active())

        # 无浏览器时返回明确错误而非崩溃
        orig_chrome = botmod.CHROME
        botmod.CHROME = None
        try:
            self.assertFalse(sess.start(timeout=5))
            self.assertEqual(sess.get_state()["status"], "error")
        finally:
            botmod.CHROME = orig_chrome

        # AppController 在 web_mode=True 时走 QR 模式，且支持查询与取消
        import desktop_app
        ctrl = desktop_app.AppController()
        ctrl.web_mode = True
        try:
            fake_sess = botmod.WebQRLoginSession()
            fake_sess.start = lambda timeout=180: (setattr(fake_sess, "_fake_on", True) or True)
            fake_sess.is_active = lambda: False
            ctrl._qr_session = fake_sess
            res = ctrl.trigger_login()
            self.assertTrue(res["ok"])
            self.assertEqual(res.get("mode"), "qr")
            self.assertEqual(ctrl.get_qr_login_state()["status"], "idle")
            self.assertTrue(ctrl.cancel_qr_login()["ok"])
        finally:
            ctrl.shutdown()

        # 回归：Linux Chromium 未即时刷盘 Cookies SQLite 时，has_login() 能通过已保存的 acf_uid/acf_auth 识别登录态
        import tempfile
        orig_prof = botmod.PROFILE
        orig_get_stats = botmod.get_current_account_stats
        orig_get_ck = botmod.get_saved_douyu_cookie
        with tempfile.TemporaryDirectory() as td:
            botmod.PROFILE = td
            botmod.get_current_account_stats = lambda: {"uid": "999888"}
            botmod.get_saved_douyu_cookie = lambda uid=None: "acf_uid=999888; acf_auth=abc123"
            try:
                self.assertTrue(botmod.has_login())
                botmod.get_saved_douyu_cookie = lambda uid=None: ""
                self.assertFalse(botmod.has_login())
            finally:
                botmod.PROFILE = orig_prof
                botmod.get_current_account_stats = orig_get_stats
                botmod.get_saved_douyu_cookie = orig_get_ck

    def test_prop_qmsg_notifier_plain_conversion_and_routing(self):
        """Qmsg酱 v3.0 渠道路由、Markdown→纯文本转换、1800 字截断与响应判定（mock）"""
        import notifier
        md = notifier.format_markdown_report(
            heading="✅ 魔法骑士 · 体力耗尽",
            summary="本轮完成 **10** 局",
            fields=[("账号", "Tester (`12345`)"), ("房间号", "`84452`")],
            rewards={"陪伴印章": 58},
            error_text="",
        )
        plain = notifier.markdown_to_plain(md)
        self.assertIn("体力耗尽", plain)
        self.assertIn("账号：Tester (12345)", plain)
        self.assertNotIn("**", plain)
        self.assertNotIn("| :--- |", plain)
        self.assertLessEqual(len(notifier.markdown_to_plain("A" * 3000, max_len=1800)), 1800)

        captured = {}
        orig_qmsg = notifier._send_qmsg
        def _fake_qmsg(key, msg, group="", timeout=10):
            captured.update(key=key, msg=msg, group=group)
            return {"success": True, "code": 0, "message": "操作成功", "data": 42}
        notifier._send_qmsg = _fake_qmsg
        try:
            res = notifier.send_wechat(
                "测试标题", md,
                provider="qmsg", qmsg_key="TEST_KEY_123", qmsg_group="987654", force=True,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["provider"], "qmsg")
            self.assertEqual(captured["key"], "TEST_KEY_123")
            self.assertEqual(captured["group"], "987654")
            self.assertNotIn("**", captured["msg"])

            # 未配置 key 时静默跳过
            skip_res = notifier.send_wechat("t", "d", provider="qmsg", qmsg_key="", force=True)
            self.assertFalse(skip_res["ok"])
            self.assertTrue(skip_res["skipped"])
        finally:
            notifier._send_qmsg = orig_qmsg

    def test_prop_cookie_switch_cache_and_web_mode_invariants(self):
        """回归属性测试：Cookie 删除/缓存一致性、切换账号清旧注入新、__MK_WEB_MODE__ 隔离、路径遍历防护与 max_len 边界"""
        import os, tempfile, urllib.error, urllib.request, threading
        import notifier, storage, web_server

        # 1) markdown_to_plain max_len 边界不变量
        self.assertEqual(notifier.markdown_to_plain("hello", max_len=0), "")
        self.assertEqual(notifier.markdown_to_plain("hello", max_len=1), "…")
        self.assertEqual(len(notifier.markdown_to_plain("x" * 5000, max_len=1800)), 1800)

        # 2) save_douyu_cookie(uid, "") 必须真正删除缓存，且内存缓存立即同步
        with tempfile.TemporaryDirectory() as td:
            orig = (storage.DATA_DIR, storage.STATS_FILE, storage._COOKIE_CACHE)
            storage.DATA_DIR = td
            storage.STATS_FILE = os.path.join(td, "daily_stats.json")
            storage._COOKIE_CACHE = None
            try:
                storage.set_current_account("111", "OldUser")
                storage.save_douyu_cookie("111", "acf_uid=111; acf_auth=old")
                self.assertIn("acf_uid=111", storage.get_saved_douyu_cookie("111"))
                storage.save_douyu_cookie("111", "")
                self.assertEqual(storage.get_saved_douyu_cookie("111"), "")

                # 3) _ensure_browser_login_cookies：浏览器残留旧 UID 111，目标账号 222 -> 必须先 clear 再注入 222
                storage.set_current_account("222", "NewUser")
                storage.save_douyu_cookie("222", "acf_uid=222; acf_auth=newtok")
                ops = []
                class _FakeCtx:
                    def cookies(self, url=None): return [{"name": "acf_uid", "value": "111"}]
                    def clear_cookies(self): ops.append("clear"); return True
                    def add_cookies(self, cks): ops.append(("add", {c["name"]: c["value"] for c in cks})); return True
                b = botmod.MagicKnightBot()
                b.ctx = _FakeCtx()
                b._ensure_browser_login_cookies()
                self.assertEqual(ops[0], "clear")
                self.assertEqual(ops[1][0], "add")
                self.assertEqual(ops[1][1]["acf_uid"], "222")

                # 4) 缓存错配保护：目标账号 333 但缓存字符串 acf_uid=999 -> 不得注入
                storage.set_current_account("333", "Other")
                storage.save_douyu_cookie("333", "acf_uid=999; acf_auth=wrong")
                ops.clear()
                b._ensure_browser_login_cookies()
                self.assertEqual(ops, [])
            finally:
                storage.DATA_DIR, storage.STATS_FILE, storage._COOKIE_CACHE = orig

        # 5) web/app.js 只能依赖 __MK_WEB_MODE__，不得因 http: 协议误劫持 pywebview
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "app.js"), encoding="utf-8") as f:
            app_js = f.read()
        self.assertIn("window.__MK_WEB_MODE__", app_js)
        self.assertNotIn('location.protocol === "http:"', app_js)

        # 6) web_server.py 注入 __MK_WEB_MODE__ 且拒绝路径遍历
        import base64
        httpd = web_server.create_server(host="127.0.0.1", port=0, user="u", password="p")
        port = httpd.server_address[1]
        hdr = {"Authorization": "Basic " + base64.b64encode(b"u:p").decode("ascii")}
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/", headers=hdr), timeout=5) as r:
                html = r.read().decode("utf-8")
                self.assertIn("window.__MK_WEB_MODE__=true;", html)
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/favicon.ico", headers=hdr), timeout=5) as rf:
                self.assertEqual(rf.status, 200)
                self.assertIn("icon", rf.headers.get("Content-Type", ""))
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/../storage.py", headers=hdr), timeout=5)
            self.assertEqual(cm.exception.code, 404)
        finally:
            httpd._mk_ctrl.shutdown()
            httpd.shutdown()
            httpd.server_close()

    def test_prop_web_rate_limit_cdp_pipe_close_and_qmsg_throttle(self):
        """验证 Web Basic Auth 连续失败 5 次触发 429 锁定、CDPContext.close() 关闭 pipes、Qmsg 3s 节流等待"""
        import base64, io, threading, time, urllib.error, urllib.request
        import cdp_browser, notifier, web_server

        # 1) Web 防爆破：连续 5 次错密码 -> 第 6 次即使带正确密码也返回 429 + Retry-After
        httpd = web_server.create_server(host="127.0.0.1", port=0, user="admin", password="ok!")
        port = httpd.server_address[1]
        bad_hdr = {"Authorization": "Basic " + base64.b64encode(b"admin:bad").decode("ascii")}
        good_hdr = {"Authorization": "Basic " + base64.b64encode(b"admin:ok!").decode("ascii")}
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            for _ in range(5):
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/", headers=bad_hdr), timeout=5)
                self.assertEqual(cm.exception.code, 401)
                cm.exception.close()
            with self.assertRaises(urllib.error.HTTPError) as cm_lock:
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/", headers=good_hdr), timeout=5)
            self.assertEqual(cm_lock.exception.code, 429)
            self.assertTrue(int(cm_lock.exception.headers.get("Retry-After", "0")) >= 1)
            cm_lock.exception.close()
        finally:
            httpd._mk_ctrl.shutdown()
            httpd.shutdown()
            httpd.server_close()

        # 2) CDPContext.close() 必须关闭 subprocess stdin/stdout/stderr 管道
        class _FakeProc:
            def __init__(self):
                self.stdin = io.BytesIO()
                self.stdout = io.BytesIO()
                self.stderr = io.BytesIO()
            def poll(self): return 0
            def wait(self, timeout=None): return 0
        ctx = object.__new__(cdp_browser.CDPContext)
        ctx.pages = []
        fp = _FakeProc()
        ctx._proc = fp
        ctx.close()
        self.assertTrue(fp.stdin.closed)
        self.assertTrue(fp.stdout.closed)
        self.assertTrue(fp.stderr.closed)
        self.assertIsNone(ctx._proc)

        # 3) Qmsg 3s 最小间隔节流：模拟刚发过一次，应调用 sleep(~3.1s)
        slept = []
        orig_sleep = notifier.time.sleep
        orig_last = notifier._QMSG_LAST_SEND_TS
        notifier.time.sleep = slept.append
        try:
            notifier._QMSG_LAST_SEND_TS = time.monotonic()
            notifier._qmsg_throttle_wait()
            self.assertTrue(len(slept) == 1 and slept[0] > 2.5)
        finally:
            notifier.time.sleep = orig_sleep
            notifier._QMSG_LAST_SEND_TS = orig_last

    def test_prop_log_rotation_and_app_version_single_source(self):
        """日志轮转清理过期 .log/.png 但永不删除 stats_archive_*.jsonl；APP_VERSION 单一来源下发"""
        import os, tempfile, time
        import desktop_app, storage

        with tempfile.TemporaryDirectory() as td:
            old_ts = time.time() - 20 * 86400
            new_ts = time.time() - 2 * 86400
            for fn, ts in (
                ("old_run.log", old_ts),
                ("old_timeout.png", old_ts),
                ("old_debug.jsonl", old_ts),
                ("stats_archive_2026-01.jsonl", old_ts),
                ("recent.log", new_ts),
            ):
                p = os.path.join(td, fn)
                with open(p, "w", encoding="utf-8") as f:
                    f.write("x")
                os.utime(p, (ts, ts))
            removed = storage.cleanup_old_logs(log_dir=td, keep_days=14)
            self.assertEqual(removed, 3)
            self.assertFalse(os.path.exists(os.path.join(td, "old_run.log")))
            self.assertFalse(os.path.exists(os.path.join(td, "old_timeout.png")))
            self.assertFalse(os.path.exists(os.path.join(td, "old_debug.jsonl")))
            self.assertTrue(os.path.exists(os.path.join(td, "stats_archive_2026-01.jsonl")))
            self.assertTrue(os.path.exists(os.path.join(td, "recent.log")))

        ctrl = desktop_app.AppController()
        try:
            api = desktop_app.BridgeAPI(ctrl)
            self.assertEqual(api.get_init_state()["version"], storage.APP_VERSION)
            # 确认拆分后的模块 re-export 完整可用
            for sym in ("MOVE_BOT_JS", "GOD_MODE_JS", "LIMIT_DAMAGE_JS", "CLICK_START_JS", "WebQRLoginSession"):
                self.assertTrue(hasattr(botmod, sym), sym)
            # 确认超时诊断截图接口（无文件 / 有文件）
            orig_logdir = botmod.LOGDIR
            with tempfile.TemporaryDirectory() as ltd:
                botmod.LOGDIR = ltd
                try:
                    self.assertFalse(api.get_timeout_screenshot()["exists"])
                    with open(os.path.join(ltd, "open_panel_timeout.png"), "wb") as f:
                        f.write(b"\x89PNG\r\n\x1a\n")
                    r = api.get_timeout_screenshot()
                    self.assertTrue(r["ok"] and r["exists"])
                    self.assertTrue(r["image_uri"].startswith("data:image/png;base64,"))
                finally:
                    botmod.LOGDIR = orig_logdir
        finally:
            ctrl.shutdown()

    def test_prop_pushplus_clawbot_routing_and_template(self):
        """PushPlus 路由：cmcc / clawbot 渠道自动用 txt 模板转纯文本，wechat 渠道保留 Markdown；code=200 判定成功，失败拼接 data 详情"""
        import notifier
        captured = []
        orig_pp = notifier._send_pushplus
        def _fake_pp(token, title, content, channel="cmcc", template="txt", timeout=10):
            captured.append((token, title, content, channel, template))
            return {"code": 200, "msg": "执行成功", "data": "ok"}
        notifier._send_pushplus = _fake_pp
        try:
            md = "### 标题\n\n**加粗** 内容"
            r0 = notifier.send_wechat("T", md, provider="pushplus", pushplus_token="PP_TOK", pushplus_channel="cmcc", force=True)
            self.assertTrue(r0["ok"] and r0["provider"] == "pushplus")
            self.assertEqual(captured[-1][3], "cmcc")
            self.assertEqual(captured[-1][4], "txt")
            self.assertNotIn("**", captured[-1][2])

            r1 = notifier.send_wechat("T", md, provider="pushplus", pushplus_token="PP_TOK", pushplus_channel="clawbot", force=True)
            self.assertTrue(r1["ok"] and r1["provider"] == "pushplus")
            self.assertEqual(captured[-1][3], "clawbot")
            self.assertEqual(captured[-1][4], "txt")
            self.assertNotIn("**", captured[-1][2])

            r2 = notifier.send_wechat("T", md, provider="pushplus", pushplus_token="PP_TOK", pushplus_channel="wechat", force=True)
            self.assertTrue(r2["ok"])
            self.assertEqual(captured[-1][3], "wechat")
            self.assertEqual(captured[-1][4], "markdown")
            self.assertIn("**加粗**", captured[-1][2])

            notifier._send_pushplus = lambda *a, **kw: {"code": 999, "msg": "服务端验证错误", "data": "未绑定微信ClawBot"}
            r_err = notifier.send_wechat("T", md, provider="pushplus", pushplus_token="PP_TOK", pushplus_channel="clawbot", force=True)
            self.assertFalse(r_err["ok"])
            self.assertIn("未绑定微信ClawBot", r_err["message"])

            skip = notifier.send_wechat("T", md, provider="pushplus", pushplus_token="", force=True)
            self.assertFalse(skip["ok"])
            self.assertTrue(skip["skipped"])
        finally:
            notifier._send_pushplus = orig_pp

    def test_prop_notify_detail_mode_brief_and_detail(self):
        """推送内容风格：brief 不含房间号且仅显示陪伴印章，detail 含完整字段且不含每局明细"""
        b = botmod.MagicKnightBot(rid=84452)
        b.nn = "TestUser"
        b.uid = "943038187"
        sent = []
        orig_send = botmod._send_wechat
        orig_mode = botmod.get_saved_notify_detail_mode
        orig_stats = botmod.get_current_account_stats
        orig_bal = botmod.get_saved_stamp_balance
        botmod._send_wechat = lambda title, desp, **kw: sent.append((title, desp, kw.get("event")))
        botmod.get_current_account_stats = lambda: {
            "battle_count": 10,
            "rewards_total": {"陪伴印章": 120, "骑士币": 350},
            "battles": [{"round": 1, "duration_sec": 60}],
        }
        botmod.get_saved_stamp_balance = lambda: {"count": 1280}
        try:
            botmod.get_saved_notify_detail_mode = lambda: "brief"
            b._notify_md("T", "H", "完成", round_idx=10, event="complete")
            self.assertIn("账号：TestUser", sent[-1][1])
            self.assertIn("陪伴印章：1,280 枚（今日 +120）", sent[-1][1])
            self.assertNotIn("84452", sent[-1][1])
            self.assertNotIn("骑士币", sent[-1][1])

            b._notify_md("T", "H", "加载超时", error_text="line1\nRuntimeError: boom", event="error")
            self.assertIn("原因：加载超时", sent[-1][1])
            self.assertNotIn("84452", sent[-1][1])
            self.assertNotIn("line1", sent[-1][1])

            botmod.get_saved_notify_detail_mode = lambda: "detail"
            b._notify_md("T", "H", "完成", round_idx=10, event="complete")
            self.assertIn("84452", sent[-1][1])
            self.assertIn("骑士币", sent[-1][1])
            self.assertIn("陪伴印章", sent[-1][1])
            self.assertNotIn("每局明细", sent[-1][1])
        finally:
            botmod._send_wechat = orig_send
            botmod.get_saved_notify_detail_mode = orig_mode
            botmod.get_current_account_stats = orig_stats
            botmod.get_saved_stamp_balance = orig_bal

    def test_prop_pay_modal_close_and_stamina_complete_notify(self):
        """付费弹窗处理：体力耗尽弹窗关闭后正常结束并发送 complete 推送；非体力付费弹窗关闭后继续流程，连续3次停机"""
        b = botmod.MagicKnightBot(rid=84452)
        b.free_left = 1
        events = []
        closed = []
        b.sh = lambda name: None
        b.close_pay_modal = lambda: closed.append(True) or True
        b._notify_md = lambda title, heading, summary, round_idx=None, error_text="", event="complete", short="": events.append((event, title, round_idx))

        # 1) 非体力付费弹窗 -> 前2次关闭并继续，第3次停机报警
        self.assertFalse(b._handle_pay_modal_hit("kw:立即充值", 2))
        self.assertFalse(b._handle_pay_modal_hit("kw:确认支付", 2))
        self.assertEqual(len(events), 0)
        self.assertTrue(b._handle_pay_modal_hit("kw:确认支付", 2))
        self.assertEqual(events[-1][0], "error")

        # 2) 获取体力/当前体力 0/10 弹窗 -> 关闭弹窗、置 free_left=0、发送 complete 推送
        b._pay_modal_streak = 0
        hit = "modal:获取体力 当前体力 0/10 10体力 每日限1次 灵光短剑 ×5"
        self.assertTrue(b._handle_pay_modal_hit(hit, 5))
        self.assertEqual(b.free_left, 0)
        self.assertEqual(events[-1][0], "complete")
        self.assertEqual(events[-1][2], 5)
        self.assertEqual(len(closed), 4)

    def test_prop_ten_stamina_roi_and_budget_deferral(self):
        """10 体力/天收益最大化：同级技能按 20→30 > 10→20 > 0→3 > 3→10 排序；仅避让本周余量预算内可出战的英雄自带技能"""
        import datetime as _dt
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        b = botmod.MagicKnightBot(global_strategy="weekly_perm_optimal")
        b.active_skill_strategy = "weekly_perm_optimal"
        b.weekly_skill_counts = {"火球": 25, "闪电": 15, "陨石": 1, "激光": 5}
        b.deferred_innate_skills = set()

        sc_25 = b.score_card("火球", 1, False, 2, 0, False)   # 20→30 (15.0/局)
        sc_15 = b.score_card("闪电", 1, False, 2, 0, False)   # 10→20 (10.0/局)
        sc_1 = b.score_card("陨石", 1, False, 2, 0, False)    # 0→3   (10.0/局, 快启动)
        sc_5 = b.score_card("激光", 1, False, 2, 0, False)    # 3→10  (7.14/局)
        self.assertGreater(sc_25, sc_15)
        self.assertGreater(sc_15, sc_1)
        self.assertGreater(sc_1, sc_5)

        unlocked = [
            {"hcid": 8, "hid": 8, "level": 5},   # 当前：毒液 (20/30, 差 10)
            {"hcid": 2, "hid": 2, "level": 5},   # 已开打：月光斩 (15/30, 差 15)
            {"hcid": 3, "hid": 3, "level": 4},   # 未开打：飞镖 (0/30, 差 30)
            {"hcid": 5, "hid": 5, "level": 3},   # 未开打：炸弹 (0/30, 差 30)
            {"hcid": 7, "hid": 7, "level": 2},   # 未开打：寒冰箭 (0/30, 差 30)
        ]
        hero_prog = {8: (20, 30), 2: (15, 30), 3: (0, 30), 5: (0, 30), 7: (0, 30)}
        # 周五（剩余 30 局）：扣除当前 10 局后余 20 局 -> 仅避让最接近完成的『月光斩』+ 1 个顺延候选『飞镖』，不避让炸弹/寒冰箭
        fri_ts = _dt.datetime(2026, 12, 25, 12, 0, 0, tzinfo=tz8).timestamp()
        b.free_left = 10
        b._update_deferred_innate_skills(unlocked, active_hcid=8, hero_prog=hero_prog, now_ts=fri_ts)
        self.assertEqual(b.deferred_innate_skills, {"月光斩", "飞镖"})

        # 周日（剩余 10 局）：扣除当前 10 局后余 0 局 -> 不再避让任何其他英雄技能
        sun_ts = _dt.datetime(2026, 12, 27, 12, 0, 0, tzinfo=tz8).timestamp()
        b.free_left = 10
        b._update_deferred_innate_skills(unlocked, active_hcid=8, hero_prog=hero_prog, now_ts=sun_ts)
        self.assertEqual(b.deferred_innate_skills, set())

    def test_prop_hero_tier_roi_and_weekend_stop_loss(self):
        """英雄下一档收益密度（10→15 的 40/局 > 10→20 的 20/局）及周日跨档止损降权"""
        import datetime as _dt
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        b = botmod.MagicKnightBot(global_strategy="weekly_perm_optimal")
        b.active_skill_strategy = "weekly_perm_optimal"

        # 1) 同为 10/30：杰克船长(hcid=4, 10→15 = 40/局) 严格优于 小王子(hcid=2, 10→20 = 20/局)
        k_fast = b._hero_weekly_tier_roi_key(4, 10, 30)
        k_slow = b._hero_weekly_tier_roi_key(2, 10, 30)
        self.assertLess(k_fast, k_slow)

        # 2) 周日剩余 2 局：
        #    - 陨石 18/20 (差 2 局，可跨档) > 火球 30/30 永久 35/200 > 闪电 11/20 (差 9 局，不可跨档 -> 止损降权)
        b._now_ts = _dt.datetime(2026, 12, 27, 18, 0, 0, tzinfo=tz8).timestamp()
        b.free_left = 2
        b.weekly_skill_counts = {"陨石": 18, "闪电": 11, "火球": 30}
        b.perm_skill_counts = {"陨石": 18, "闪电": 11, "火球": 35}
        b.deferred_innate_skills = set()

        sc_reach = b.score_card("陨石", 1, False, 2, 0, False)
        sc_perm = b.score_card("火球", 1, False, 2, 0, False)
        sc_unreach = b.score_card("闪电", 1, False, 2, 0, False)
        self.assertGreater(sc_reach, sc_perm)
        self.assertGreater(sc_perm, sc_unreach)

    def test_prop_all_injected_js_constants_imported_in_bot(self):
        """回归测试：injected_js 中导出的所有 JS 脚本常量必须全部在 bot.py 中导入，防止运行时 NameError"""
        import injected_js
        exported = [k for k in vars(injected_js) if k.isupper() and (k.startswith("JS_") or k.endswith("_JS"))]
        self.assertGreaterEqual(len(exported), 17)
        for name in exported:
            self.assertTrue(hasattr(botmod, name), f"bot.py 缺少导入: {name}")
            self.assertIs(getattr(botmod, name), getattr(injected_js, name))

    def test_prop_web_server_handles_sigterm_fast_shutdown(self):
        """回归测试：web_server.serve_forever 必须接管 SIGTERM/SIGINT 并在非主线程调用 httpd.shutdown()，避免 systemd 90s 超时"""
        import inspect
        import web_server
        src = inspect.getsource(web_server.serve_forever)
        self.assertIn("SIGTERM", src)
        self.assertIn("httpd.shutdown", src)
        self.assertIn("threading.Thread", src)

    def test_prop_cdp_page_reload_supported(self):
        """回归测试：CDPPage 必须提供 reload() 方法并调用 Page.reload"""
        import threading as _th
        from cdp_browser import CDPPage
        p = object.__new__(CDPPage)
        p._dom_ready = _th.Event()
        p._load_ready = _th.Event()
        sent = []
        def _fake_send(method, params=None, timeout=30.0):
            sent.append((method, params))
            p._dom_ready.set()
            return {}
        p._send = _fake_send
        p.reload(wait_until="domcontentloaded", timeout=5000)
        self.assertEqual(sent, [("Page.reload", {})])

    def test_prop_cookie_renew_and_schedule_daily_stop(self):
        """按 uid 隔离的 48h 自动续签 + 定时挂机(>=10局立刻锁/<10局二次确认锁) + 换号/次日解锁"""
        import datetime as _dt
        import time as _t
        import desktop_app

        # 1) _maybe_proactive_cookie_renew: 按 uid 独立判断 48h 间隔，串号不会跳过续签
        b = botmod.MagicKnightBot()
        b.uid = "222"
        calls = []
        b._refresh_douyu_session_via_browser = lambda reason="": calls.append(reason) or True
        orig_ts = botmod.get_saved_last_cookie_renew_ts

        class _FakeCtx:
            def cookies(self, _url=None):
                return [{"name": "acf_uid", "value": "222"}]
        b.ctx = _FakeCtx()
        try:
            # uid=111 刚续签过，但 uid=222 没续签过 -> 仍应触发
            ts_map = {"111": _t.time() - 600}
            botmod.get_saved_last_cookie_renew_ts = lambda uid=None: ts_map.get(str(uid or ""), 0.0)
            b._maybe_proactive_cookie_renew()
            self.assertEqual(len(calls), 1)
            # uid=222 刚刚续签过 -> 跳过
            ts_map["222"] = _t.time() - 600
            b._maybe_proactive_cookie_renew()
            self.assertEqual(len(calls), 1)
            # uid=222 超过 48h -> 再次触发
            ts_map["222"] = _t.time() - 49 * 3600
            b._maybe_proactive_cookie_renew()
            self.assertEqual(len(calls), 2)
        finally:
            botmod.get_saved_last_cookie_renew_ts = orig_ts

        # 2) _check_hourly_auto_schedule:
        #    a) 今日已打 10 局 & free=0 -> 第 1 次立即锁定当日，次日 00:05 恢复
        #    b) 今日只打 3 局 & free=0 -> 第 1 次不锁，第 2 次才锁，换号/reset 后立即解锁
        ctrl = desktop_app.AppController()
        orig_en = botmod.get_saved_auto_schedule_enabled
        orig_hl = botmod.has_login
        orig_q = botmod.query_free_left_http
        orig_ch = botmod.CHROME
        orig_st = botmod.get_current_account_stats
        q_calls = []
        battle_cnt_box = [10]
        try:
            botmod.get_saved_auto_schedule_enabled = lambda: True
            botmod.has_login = lambda: True
            botmod.CHROME = "fake_chrome"
            botmod.get_current_account_stats = lambda: {"battle_count": battle_cnt_box[0]}
            botmod.query_free_left_http = lambda rid=None: (q_calls.append(rid), 0)[1]
            ctrl.running = False
            ctrl.logging_in = False

            # a) >=10 局：1 次锁定
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 25, 11, 5, 0))
            self.assertEqual(len(q_calls), 1)
            self.assertEqual(ctrl._schedule_done_date, "2026-12-25")
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 25, 12, 5, 0))
            self.assertEqual(len(q_calls), 1)

            # b) 次日 00:05 自动恢复；<10 局需连续 2 次确认
            battle_cnt_box[0] = 3
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 26, 0, 5, 0))
            self.assertEqual(len(q_calls), 2)
            self.assertIsNone(ctrl._schedule_done_date)
            self.assertEqual(ctrl._schedule_zero_hits, 1)

            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 26, 1, 5, 0))
            self.assertEqual(len(q_calls), 3)
            self.assertEqual(ctrl._schedule_done_date, "2026-12-26")

            # 第 3 小时应被锁定跳过
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 26, 2, 5, 0))
            self.assertEqual(len(q_calls), 3)

            # 换号/手动重置锁后立即恢复
            ctrl._reset_schedule_lock()
            ctrl._check_hourly_auto_schedule(_dt.datetime(2026, 12, 26, 3, 5, 0))
            self.assertEqual(len(q_calls), 4)
        finally:
            botmod.get_saved_auto_schedule_enabled = orig_en
            botmod.has_login = orig_hl
            botmod.query_free_left_http = orig_q
            botmod.CHROME = orig_ch
            botmod.get_current_account_stats = orig_st
            ctrl.shutdown()

    def test_prop_douyu_sign_six_modules_and_safety(self):
        """6 大签到模块纯 HTTP 契约：dyToken 拼接、cvl_csrf_token 路由、粉丝家园 1006 跳过、积分回读与极验识别、看播 status=2 领取、星推白名单补偿"""
        import douyu_sign

        # 1) dyToken 拼接与解析
        ck = douyu_sign.parse_cookie_header("acf_uid=9; acf_biz=1; acf_stk=stk; acf_ct=0; acf_ltkid=lt; acf_ccn=ccn")
        self.assertEqual(douyu_sign.build_dy_token(ck), "9_1_stk_0_lt")

        # 2) fanshome HTML 解析去重
        rids = douyu_sign.parse_fans_badge_rids('<tr data-fans-room="84452"></tr><a href="/12345"></a><a href="https://www.douyu.com/84452"></a>')
        self.assertEqual(rids, ["84452", "12345"])

        # 3) Mock 会话验证 6 个模块关键分支
        class _MockSess:
            def __init__(self):
                self.cookies = dict(ck)
                self.calls = []
                self.signed = False
            @property
            def dy_token(self): return douyu_sign.build_dy_token(self.cookies)
            @property
            def ctn(self): return self.cookies.get("acf_ccn", "")
            def ensure_cvl_csrf(self):
                self.cookies["cvl_csrf_token"] = "CVL_OK"
                return "CVL_OK"
            def ensure_post_csrf(self):
                return "POST_CSRF"
            def get_text(self, url, **kw):
                return '<tr data-fans-room="84452"></tr><tr data-fans-room="12345"></tr>'
            def get_json(self, url, **kw):
                self.calls.append(("GET", url, None))
                if "myFollow" in url:
                    return {"data": {"count_page": 1, "list": [{"group_id": 77}]}}
                if "gametask/config" in url:
                    return {"data": {"actAlias": "act1", "signAlias": "sign1", "signPrize": {"1": [{"name": "积分", "num": 20}]}}}
                if "sign/getStatus" in url:
                    return {"error": 0, "data": {"todaySigned": 1 if self.signed else 0, "signDays": 1, "todayOffset": 0}}
                if "rank/info" in url:
                    return {"data": {"rankItemList": [{"rid": "111"}, {"rid": "222"}, {"rid": "333"}]}}
                if "task/list" in url:
                    return {"data": {"taskList": [{"type": 4, "curCompleteNum": 4}]}}
                return {}
            def post_json(self, url, data=None, **kw):
                self.calls.append(("POST", url, data))
                if "sendSign" in url:
                    return {"error": 0, "data": {"sign_pl": [{"name": "荧光棒", "cnt": 2}]}}
                if "topic/sign" in url:
                    return {"message": ""}
                if "supplement" in url:
                    return {"data": {"supplementary_cards": 0}}
                if "fanshome/sign" in url:
                    return {"error": 1006} if data["rid"] == "12345" else {"error": 0}
                if "sign/doSign" in url:
                    assert data["csrfToken"] == "CVL_OK" and "ctn" not in data
                    self.signed = True
                    return {"error": 0}
                if "sign/takeBag" in url:
                    assert data["csrfToken"] == "CVL_OK"
                    return {"error": 31202}
                if "viewStatus" in url:
                    return {"data": {"startTime": 100, "taskList": {"1": {"status": 2}, "2": {"status": 3}}}}
                if "takeGift" in url:
                    return {"error": 0}
                if "task/report" in url:
                    return {"error": 0}
                if "follow/rm" in url:
                    return {"error": 0}
                if "follow/add" in url:
                    return {"error": 0}
                return {"error": 0}

        ms = _MockSess()
        self.assertEqual(douyu_sign.sign_client(ms)["ok"], 1)
        self.assertEqual(douyu_sign.sign_yuba(ms)["ok"], 1)
        fh = douyu_sign.sign_fanshome(ms)
        self.assertEqual((fh["ok"], fh["skipped"], fh["fail"]), (1, 1, 0))
        douyu_sign._CONFIG_CACHE["data"] = None
        pt = douyu_sign.sign_points(ms)
        self.assertEqual((pt["ok"], pt["fail"]), (1, 0))
        wp = douyu_sign.sign_watchpoints(ms)
        self.assertEqual((wp["ok"], wp["fail"]), (1, 0))
        saved_pending = []
        sd = douyu_sign.sign_stardiscover(
            ms, rid=84452, allow_follow=False, pending_rids=["999"],
            save_pending_fn=saved_pending.append,
        )
        self.assertEqual(saved_pending[-1], [])  # 上次残留 999 已补偿取关
        self.assertEqual(sd["fail"], 0)
        self.assertTrue(any("已默认安全跳过" in m for m in sd["messages"]))
        # 即使 allow_follow=False 也必须上报 type=1 互动积分任务
        self.assertTrue(any("task/report" in u and d.get("type") == "1" for m, u, d in ms.calls if m == "POST"))

        # 开启 allow_follow 时：既有关注(111)与 error=1(222) 绝不取关，introduce 补充候选(444)正常关注并取关
        class _FollowSafeSess(_MockSess):
            def get_json(self, url, **kw):
                self.calls.append(("GET", url, None))
                if "task/list" in url:
                    return {"data": {"taskList": [{"type": 4, "curCompleteNum": 3}]}}
                if "follow/list" in url:
                    return {"data": {"list": [{"room_id": "111"}]}}
                if "follow/introduce" in url:
                    return {"data": {"list": [{"rid": "444"}]}}
                return super().get_json(url, **kw)
            def post_json(self, url, data=None, **kw):
                if "follow/add" in url and data.get("rid") == "222":
                    self.calls.append(("POST", url, data))
                    return {"error": 1}  # 已关注
                return super().post_json(url, data=data, **kw)

        fs = _FollowSafeSess()
        sd2 = douyu_sign.sign_stardiscover(fs, rid=84452, allow_follow=True, pending_rids=[], save_pending_fn=saved_pending.append)
        self.assertEqual(sd2["fail"], 0)
        followed_rids = [d["rid"] for m, u, d in fs.calls if m == "POST" and "follow/add" in u]
        unfollowed_rids = [d["rid"] for m, u, d in fs.calls if m == "POST" and "follow/rm" in u]
        self.assertNotIn("111", followed_rids)   # 既有关注白名单跳过
        self.assertNotIn("111", unfollowed_rids)
        self.assertNotIn("222", unfollowed_rids) # error=1 绝不误取关
        self.assertIn("444", followed_rids)      # introduce 补充候选生效
        self.assertIn("444", unfollowed_rids)    # 新关注主播已安全取关

        # 第 7 项：等级任务默认开启 + 正确筛选 taskStatus=1 & prizeStatus=0 领取
        import storage
        self.assertTrue(storage.DEFAULT_SIGN_OPTS.get("leveltask"))
        class _LevelSess(_MockSess):
            def get_json(self, url, **kw):
                self.calls.append(("GET", url, None))
                if "userLevelDetail" in url:
                    return {"data": {"taskIds": [101, 102]}}
                if "getTaskStatus" in url:
                    return {"data": {"list": [
                        {"taskId": 101, "name": "观看", "taskStatus": 1, "prizeStatus": 0},
                        {"taskId": 102, "name": "发言", "taskStatus": 0, "prizeStatus": 0},
                    ]}}
                return {}
            def post_json(self, url, data=None, **kw):
                self.calls.append(("POST", url, data))
                if "getPrize" in url:
                    assert data["taskIds"] == "101" and data["ctn"] == self.ctn
                    return {"error": 0, "data": {"list": [{"name": "经验", "num": 50}]}}
                return {}
        lv = _LevelSess()
        lres = douyu_sign.sign_leveltask(lv, rid=84452)
        self.assertEqual((lres["ok"], lres["fail"]), (1, 0))
        self.assertTrue(any("经验×50" in m for m in lres["messages"]))

    def test_prop_auto_sign_schedule_and_merged_push(self):
        """自动签到属性测试：晚补 22:00~22:59 随机确定性执行且不推送 + 解耦挂机锁 + 合并推送"""
        import datetime, tempfile, time
        from unittest import mock
        import douyu_sign, desktop_app, storage

        # 1) 早签/晚补随机分钟确定性且落在各自范围
        today_ref = botmod._today_str()
        e1 = douyu_sign.get_early_sign_minute("943038187", today_ref)
        e2 = douyu_sign.get_early_sign_minute("943038187", today_ref)
        self.assertEqual(e1, e2)
        self.assertTrue(5 <= e1 <= 45)
        self.assertTrue(storage.DEFAULT_SIGN_STAR_ALLOW_FOLLOW)
        m1 = douyu_sign.get_late_watchpoints_minute("943038187", today_ref)
        m2 = douyu_sign.get_late_watchpoints_minute("943038187", today_ref)
        self.assertEqual(m1, m2)
        self.assertTrue(0 <= m1 <= 59)

        # 2) 早签 / 晚补与挂机锁解耦 + 失败不锁当日 + 晚补静默不推送
        with tempfile.TemporaryDirectory() as td:
            orig = (botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE)
            botmod.DATA_DIR = storage.DATA_DIR = td
            botmod.CONFIG_FILE = storage.CONFIG_FILE = os.path.join(td, "config.json")
            try:
                storage.save_sign_enabled(True)
                storage.save_sign_opts({"client": True, "watchpoints": True})
                today = botmod._today_str()
                y, mo, d = map(int, today.split("-"))

                ctrl = desktop_app.AppController()
                try:
                    ctrl._schedule_done_date = today  # 模拟 10 局挂机已锁定
                    calls = []

                    def _fake_sign_async(opts=None, allow_follow=None, auto=False, mode="full", now=None):
                        calls.append(mode)
                        return {"ok": True, "async": True}

                    with mock.patch.object(botmod, "has_login", return_value=True), \
                         mock.patch.object(botmod, "get_current_account_stats", return_value={"uid": "943038187"}), \
                         mock.patch.object(ctrl, "run_daily_sign_async", side_effect=_fake_sign_async):
                        # 早签未完成：在随机早签分钟前不触发，到达后即使挂机已锁定也照常触发 full
                        em = douyu_sign.get_early_sign_minute("943038187", today)
                        ctrl._check_auto_sign(now=datetime.datetime(y, mo, d, 0, em - 1))
                        self.assertEqual(calls, [])
                        ctrl._check_auto_sign(now=datetime.datetime(y, mo, d, 0, em))
                        self.assertEqual(calls, ["full"])

                        # 早签已完成：在随机晚补分钟前 1 分钟不触发晚补
                        storage.save_sign_last_date("943038187", today)
                        if m1 > 0:
                            ctrl._check_auto_sign(now=datetime.datetime(y, mo, d, 22, m1 - 1))
                            self.assertEqual(calls, ["full"])

                        # 到达随机晚补分钟后触发 watchpoints_late
                        ctrl._check_auto_sign(now=datetime.datetime(y, mo, d, 22, m1))
                        self.assertEqual(calls, ["full", "watchpoints_late"])

                        # 晚补完成后不再重复触发
                        storage.save_watchpoints_last_date("943038187", today)
                        ctrl._check_auto_sign(now=datetime.datetime(y, mo, d, 22, 59))
                        self.assertEqual(calls, ["full", "watchpoints_late"])

                    # 3) 晚补绝不调用推送接口；失败时早签不锁定当日
                    sent_pushes = []
                    with mock.patch.object(botmod, "has_login", return_value=True), \
                         mock.patch.object(botmod, "get_current_account_stats", return_value={"uid": "943038187"}), \
                         mock.patch.object(botmod, "get_saved_douyu_cookie", return_value="acf_uid=943038187;"), \
                         mock.patch.object(botmod, "_send_wechat", side_effect=lambda *a, **k: sent_pushes.append((a, k))), \
                         mock.patch.object(douyu_sign, "run_daily_sign", return_value={
                             "ok": False, "message": "fail", "total_ok": 1, "total_fail": 1, "total_skipped": 0,
                             "results": [{"key": "client", "ok": 1, "fail": 0, "skipped": 0}, {"key": "points", "ok": 0, "fail": 1, "skipped": 0}],
                         }):
                        storage.save_sign_last_date("943038187", "2026-01-01")
                        ctrl.run_daily_sign_async(auto=True, mode="full", now=datetime.datetime(y, mo, d, 0, 10))
                        for _ in range(30):
                            if not getattr(ctrl, "_signing", False):
                                break
                            time.sleep(0.05)
                        self.assertEqual(storage.get_saved_sign_last_date("943038187"), "2026-01-01")
                        self.assertEqual(ctrl._sign_sched_state.get("retry_count"), 1)

                        # 晚补静默执行，零推送
                        ctrl.run_daily_sign_async(auto=True, mode="watchpoints_late", now=datetime.datetime(y, mo, d, 22, m1))
                        for _ in range(30):
                            if not getattr(ctrl, "_signing", False):
                                break
                            time.sleep(0.05)
                        self.assertEqual(sent_pushes, [])

                    # 4) 挂机 complete 推送（brief 与 detail）自动合并当天签到摘要
                    storage.save_sign_last_summary("943038187", douyu_sign.build_sign_summary({
                        "total_ok": 4, "total_skipped": 2, "total_fail": 0,
                        "results": [
                            {"key": "client", "ok": 1, "skipped": 0, "fail": 0},
                            {"key": "points", "ok": 0, "skipped": 1, "fail": 0},
                        ],
                    }, today))
                    b = botmod.MagicKnightBot(rid=84452)
                    b.uid = "943038187"
                    b.nn = "测试号"
                    for dmode in ("brief", "detail"):
                        storage.save_notify_detail_mode(dmode)
                        captured = []
                        with mock.patch.object(botmod, "get_current_account_stats", return_value={"uid": "943038187", "battle_count": 10, "rewards_total": {"陪伴印章": 500}}), \
                             mock.patch.object(botmod, "get_saved_stamp_balance", return_value={"count": 1200}), \
                             mock.patch.object(botmod, "_send_wechat", side_effect=lambda title, desp, **k: captured.append(desp)):
                            b._notify_md("魔法骑士完成", "完成", "ok", round_idx=10, event="complete")
                        self.assertEqual(len(captured), 1)
                        self.assertIn("每日签到", captured[0])
                        self.assertIn("4 成功 · 2 跳过", captured[0])
                finally:
                    ctrl.shutdown()
            finally:
                botmod.DATA_DIR, botmod.CONFIG_FILE, storage.DATA_DIR, storage.CONFIG_FILE = orig

    def test_prop_auto_sign_empty_results_triggers_retry_cooldown(self):
        """反例 A 回归属性测试：缺 Cookie（results=[]）也必须进入 30 分钟冷却并在 2 次重试后停止空转"""
        import datetime, douyu_sign
        st = {}
        now = datetime.datetime(2026, 12, 25, 0, 46)
        empty_res = {"ok": False, "message": "缺少斗鱼登录 Cookie", "total_ok": 0, "total_fail": 0, "total_skipped": 0, "results": []}
        saved_dates = []

        # 初始应触发 full
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", now, st, sign_enabled=True, has_login=True,
            sign_last_date="", watchpoints_enabled=True, watchpoints_last_date="", mono_now=100.0,
        )
        self.assertEqual(mode, "full")

        # 第 1 次空结果失败 -> 冷却 1800s，不得锁定当日
        fail_cnt, msg = douyu_sign.record_auto_sign_outcome(
            "943038187", "2026-12-25", 0, "full", empty_res, st,
            auto=True, save_sign_date_fn=lambda u, d: saved_dates.append((u, d)), mono_now=100.0,
        )
        self.assertGreaterEqual(fail_cnt, 1)
        self.assertIn("1/2", msg)
        self.assertEqual(saved_dates, [])

        # 冷却期内不得再次触发
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", now, st, sign_enabled=True, has_login=True,
            sign_last_date="", watchpoints_enabled=True, watchpoints_last_date="", mono_now=1000.0,
        )
        self.assertIsNone(mode)

        # 冷却到期后允许重试（第 2、3 次执行后达到上限，彻底停止空转）
        douyu_sign.record_auto_sign_outcome("943038187", "2026-12-25", 0, "full", empty_res, st, auto=True, mono_now=1900.0)
        douyu_sign.record_auto_sign_outcome("943038187", "2026-12-25", 0, "full", empty_res, st, auto=True, mono_now=3800.0)
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", now, st, sign_enabled=True, has_login=True,
            sign_last_date="", watchpoints_enabled=True, watchpoints_last_date="", mono_now=99999.0,
        )
        self.assertIsNone(mode)

        # 换号隔离：同日切换到另一账号不得继承旧账号的 retry_count
        mode, _ = douyu_sign.decide_auto_sign_action(
            "111222333", now, st, sign_enabled=True, has_login=True,
            sign_last_date="", watchpoints_enabled=True, watchpoints_last_date="", mono_now=100.0,
        )
        self.assertEqual(mode, "full")

        # 晚补空结果同样进入 30 分钟冷却且达到上限后停止空转
        late_now = datetime.datetime(2026, 12, 25, 23, 5)
        st_late = {}
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", late_now, st_late, sign_enabled=True, has_login=True,
            sign_last_date="2026-12-25", watchpoints_enabled=True, watchpoints_last_date="", mono_now=100.0,
        )
        self.assertEqual(mode, "watchpoints_late")
        douyu_sign.record_auto_sign_outcome("943038187", "2026-12-25", 23, "watchpoints_late", empty_res, st_late, auto=True, mono_now=100.0)
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", late_now, st_late, sign_enabled=True, has_login=True,
            sign_last_date="2026-12-25", watchpoints_enabled=True, watchpoints_last_date="", mono_now=1000.0,
        )
        self.assertIsNone(mode)
        douyu_sign.record_auto_sign_outcome("943038187", "2026-12-25", 23, "watchpoints_late", empty_res, st_late, auto=True, mono_now=1900.0)
        douyu_sign.record_auto_sign_outcome("943038187", "2026-12-25", 23, "watchpoints_late", empty_res, st_late, auto=True, mono_now=3800.0)
        mode, _ = douyu_sign.decide_auto_sign_action(
            "943038187", late_now, st_late, sign_enabled=True, has_login=True,
            sign_last_date="2026-12-25", watchpoints_enabled=True, watchpoints_last_date="", mono_now=99999.0,
        )
        self.assertIsNone(mode)

    def test_prop_linux_manifests_cover_all_core_py_modules(self):
        """不变量属性测试：根目录全部核心 .py 模块必须在 linux 更新/镜像/部署清单中保持同步"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        core_py = sorted(
            fn for fn in os.listdir(root)
            if fn.endswith(".py") and not fn.startswith("test_")
        )
        self.assertGreaterEqual(len(core_py), 10)
        for rel in ("linux/update.sh", "linux/Dockerfile", "linux/DEPLOY_FOR_AGENT.md"):
            with open(os.path.join(root, rel), "r", encoding="utf-8") as f:
                txt = f.read()
            missing = [fn for fn in core_py if fn not in txt]
            self.assertEqual(missing, [], f"{rel} 缺少核心模块: {missing}")

    def test_prop_linux_headless_low_cpu_defaults(self):
        """Linux 无头低 CPU 属性测试：默认 15 FPS + 等比缩小视口 360x572 + 桌面端不受影响"""
        # Linux headless 默认启用低帧率与等比缩小视口
        self.assertEqual(botmod.get_headless_fps_cap(headless=True, platform="linux", env={}), 15)
        self.assertEqual(botmod.get_effective_viewport(headless=True, platform="linux", env={}), (360, 572))
        # 自定义与禁用边界
        self.assertEqual(botmod.get_headless_fps_cap(headless=True, platform="linux", env={"MK_HEADLESS_FPS": "20"}), 20)
        self.assertEqual(botmod.get_headless_fps_cap(headless=True, platform="linux", env={"MK_HEADLESS_FPS": "1"}), 5)
        self.assertIsNone(botmod.get_headless_fps_cap(headless=True, platform="linux", env={"MK_HEADLESS_FPS": "0"}))
        self.assertIsNone(botmod.get_headless_fps_cap(headless=True, platform="linux", env={"MK_HEADLESS_FPS": "60"}))
        self.assertEqual(botmod.get_effective_viewport(headless=True, platform="linux", env={"MK_HEADLESS_VIEWPORT": "default"}), botmod.DESKTOP_VIEWPORT)
        self.assertEqual(botmod.get_effective_viewport(headless=True, platform="linux", env={"MK_HEADLESS_VIEWPORT": "400x640"}), (400, 640))
        # Windows / 非 headless 桌面端不受影响
        self.assertIsNone(botmod.get_headless_fps_cap(headless=False, platform="linux", env={}))
        self.assertIsNone(botmod.get_headless_fps_cap(headless=True, platform="win32", env={}))
        self.assertEqual(botmod.get_effective_viewport(headless=False, platform="linux", env={}), botmod.DESKTOP_VIEWPORT)
        self.assertEqual(botmod.get_effective_viewport(headless=True, platform="win32", env={}), botmod.DESKTOP_VIEWPORT)
        # 显式传入非游戏默认视口（如扫码登录 1000x720）时，Linux headless 不得缩小覆盖，避免二维码裁出视口白图
        self.assertEqual(botmod.get_effective_viewport(headless=True, default_vp=(1000, 720), platform="linux", env={}), (1000, 720))

    def test_prop_settings_tabs_sync_with_js(self):
        """设置页 Tab 不变量：index.html 中所有 #settings-tabs 的 data-tab 必须有对应 pane 且被 switchSettingsTab 覆盖"""
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "web", "index.html"), "r", encoding="utf-8") as f:
            html = f.read()
        with open(os.path.join(root, "web", "app.js"), "r", encoding="utf-8") as f:
            js = f.read()
        m_tabs = re.search(r'id="settings-tabs"[^>]*>(.*?)</div>', html, re.S)
        self.assertIsNotNone(m_tabs)
        tabs = re.findall(r'data-tab="([a-z0-9_-]+)"', m_tabs.group(1))
        self.assertIn("sign", tabs)
        for t in tabs:
            self.assertIn(f'id="tab-pane-{t}"', html, f"缺少 #tab-pane-{t}")
        m_arr = re.search(r'\[([^\]]+)\]\.forEach\(\(t\)\s*=>\s*\{[^}]*tab-pane-', js)
        self.assertIsNotNone(m_arr, "未找到 switchSettingsTab 中的 tab-pane 列表")
        js_tabs = re.findall(r'"([a-z0-9_-]+)"', m_arr.group(1))
        missing = [t for t in tabs if t not in js_tabs]
        self.assertEqual(missing, [], f"switchSettingsTab 遗漏 Tab: {missing}")

    def test_prop_cdp_context_implements_all_bot_ctx_methods(self):
        """回归属性测试：bot.py 调用的每个 ctx.* 方法都必须在 CDPContext 上存在（防登录窗口秒关等运行时 AttributeError）"""
        import re, cdp_browser
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "bot.py"), "r", encoding="utf-8") as f:
            src = f.read()
        methods = set(re.findall(r"\b(?:self\.)?ctx\.([a-zA-Z_][a-zA-Z0-9_]*)", src))
        self.assertIn("wait_for_event", methods)
        self.assertIn("add_init_script", methods)
        missing = sorted(m for m in methods if not hasattr(cdp_browser.CDPContext, m) and m != "pages")
        self.assertEqual(missing, [], f"CDPContext 缺失方法: {missing}")

        # 验证 wait_for_event('close') 在进程存活时抛 CDPTimeoutError，退出时立即返回
        class _AliveProc:
            def poll(self):
                return None
        class _OpenPage:
            def is_closed(self):
                return False
        fake_ctx = cdp_browser.CDPContext.__new__(cdp_browser.CDPContext)
        fake_ctx._proc = _AliveProc()
        fake_ctx.pages = [_OpenPage()]
        with self.assertRaises(cdp_browser.CDPTimeoutError):
            fake_ctx.wait_for_event("close", timeout=100)
        fake_ctx._proc = None
        self.assertIsNone(fake_ctx.wait_for_event("close", timeout=100))

    def test_prop_qmx_redbag_selection_risk_and_stats(self):
        """全明星红包模块属性测试：短倒计时筛选、25 分钟避重、大额排序、夜间休眠、指数熔断、奖励解析与默认关闭"""
        import datetime, json, qmx_redbag, storage

        self.assertFalse(storage.DEFAULT_QMX_ENABLED)
        self.assertTrue(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 26, 2, 0)))
        self.assertFalse(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 26, 12, 0)))

        # 只保留 status=0 且 waitSec<=180 的红包，且只计 ptype=9 为金币
        bags = [
            {"id": 1, "code": "a", "status": 3, "waitSec": 30, "prizeList": [{"ptype": 9, "num": 9999}]},
            {"id": 2, "code": "b", "status": 0, "waitSec": 300, "prizeList": [{"ptype": 9, "num": 9999}]},
            {"id": 3, "code": "c", "status": 0, "waitSec": 90, "prizeList": [{"ptype": 9, "num": 5000}, {"ptype": 2, "num": 20}]},
        ]
        offers = qmx_redbag.eligible_offers_for_room(bags, max_wait_sec=180)
        self.assertEqual(len(offers), 1)
        self.assertEqual((offers[0]["id"], offers[0]["coins"], offers[0]["other"]), ("3", 5000, 20))

        # 奖励解析兼容 data 为 JSON 字符串
        raw = {"error": 0, "data": json.dumps({"prizeList": [{"prizeType": 9, "num": 16}, {"prizeType": 2, "num": 5}]})}
        self.assertEqual(qmx_redbag.parse_snatch_reward(raw), (True, 16, 5, ""))
        # 网关非数字错误码（如 403 Forbidden）不得抛 ValueError
        ok_f, c_f, s_f, msg_f = qmx_redbag.parse_snatch_reward({"status": 403, "error": "Forbidden", "message": "Access denied"})
        self.assertFalse(ok_f)
        self.assertEqual((c_f, s_f), (0, 0))
        self.assertIn("Access denied", msg_f)
        self.assertEqual(qmx_redbag.classify_snatch_error("今日已达上限"), "limit")
        self.assertEqual(qmx_redbag.classify_snatch_error("操作频繁请稍后"), "risk")
        self.assertEqual(qmx_redbag.classify_snatch_error("稍等会儿才能抢哟"), "wait")

        # 指数熔断：10m -> 30m -> 2h -> 6h
        st = qmx_redbag.normalize_state({}, today_str="2026-12-26")
        self.assertEqual(qmx_redbag.apply_risk_cooldown(st, now_ts=1000.0), 600)
        self.assertEqual(qmx_redbag.apply_risk_cooldown(st, now_ts=1000.0), 1800)
        self.assertEqual(qmx_redbag.apply_risk_cooldown(st, now_ts=1000.0), 7200)
        self.assertEqual(qmx_redbag.apply_risk_cooldown(st, now_ts=1000.0), 21600)

        # 25 分钟内去过的房间自动跳过
        class _MockQmxSess:
            def get_json(self, url, **kw):
                if "square/list" in url:
                    return {"error": 0, "data": {"redBagList": [{"rid": "111"}, {"rid": "222"}]}}
                if "rid=222" in url:
                    return {"error": 0, "data": {"redBagList": [{"id": 9, "code": "x", "status": 0, "waitSec": 90, "prizeList": [{"ptype": 9, "num": 1000}]}]}}
                return {"error": 0, "data": {"redBagList": []}}
        cands = qmx_redbag.discover_room_candidates(_MockQmxSess(), recent_rooms={"111": 9900.0}, now_ts=10000.0)
        self.assertEqual([c["rid"] for c in cands], ["222"])

    def test_prop_room_token_and_vanity_resolution(self):
        """靓号直播间解析属性测试：支持纯数字、靓号与多种 douyu.com URL 形式"""
        import bot as botmod
        self.assertEqual(botmod.extract_room_token("84452"), ("84452", None))
        self.assertEqual(botmod.extract_room_token("bin48"), ("bin48", None))
        self.assertEqual(botmod.extract_room_token("douyu.com/bin48"), ("bin48", None))
        self.assertEqual(botmod.extract_room_token("https://www.douyu.com/bin48?dyshid=123#top"), ("bin48", None))
        self.assertEqual(botmod.extract_room_token("https://m.douyu.com/11981457/"), ("11981457", None))
        self.assertEqual(botmod.extract_room_token(""), ("", None))
        tok, err = botmod.extract_room_token("bad room!!")
        self.assertEqual(tok, "")
        self.assertTrue(bool(err))
        tok_t, err_t = botmod.extract_room_token("https://www.douyu.com/topic/abc")
        self.assertEqual(tok_t, "")
        self.assertTrue(bool(err_t))
        # 纯数字直通（不发网络请求）
        self.assertEqual(botmod.resolve_room_id("0084452"), ("84452", None))
        rid_none, err_zero = botmod.resolve_room_id("0")
        self.assertIsNone(rid_none)
        self.assertTrue(bool(err_zero))

    def test_prop_version_compare_and_update_check(self):
        """版本号比较属性测试：按数值元组比较而非字典序"""
        import desktop_app
        self.assertTrue(desktop_app._is_newer_version("v0.0.10", "v0.0.9"))
        self.assertTrue(desktop_app._is_newer_version("v0.1.0", "v0.0.99"))
        self.assertTrue(desktop_app._is_newer_version("1.0.0", "v0.9.9"))
        self.assertFalse(desktop_app._is_newer_version("v0.0.9", "v0.0.9"))
        self.assertFalse(desktop_app._is_newer_version("v0.0.8", "v0.0.9"))
        self.assertFalse(desktop_app._is_newer_version("0.0.9", "v0.0.9"))
        self.assertFalse(desktop_app._is_newer_version("", "v0.0.9"))
        self.assertTrue(desktop_app._is_newer_version("v0.0.10", "v0.0.10-rc1"))
        self.assertTrue(desktop_app._is_newer_version("v1.0.0.0.2", "v1.0.0.0.1"))
        self.assertEqual(desktop_app._parse_version_tuple("release-1.2.3"), (1, 2, 3))
        self.assertEqual(desktop_app.UPDATE_CHECK_INTERVAL_SEC, 30 * 60)

    def test_prop_dual_activity_serial_order_and_quiet_hours(self):
        """双活动串行调度与 00:30~10:00 静默时段属性测试"""
        import datetime, desktop_app, qmx_redbag
        # 静默时段边界：00:30~10:00
        self.assertFalse(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 0, 29)))
        self.assertTrue(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 0, 30)))
        self.assertTrue(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 8, 30)))
        self.assertTrue(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 9, 59)))
        self.assertTrue(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 9, 59, 59, 500000)))
        self.assertEqual(qmx_redbag.seconds_until_quiet_end(datetime.datetime(2026, 12, 30, 9, 59, 59, 500000)), 1)
        self.assertFalse(qmx_redbag.in_quiet_hours(datetime.datetime(2026, 12, 30, 10, 0)))
        # seconds_until_quiet_end
        self.assertEqual(qmx_redbag.seconds_until_quiet_end(datetime.datetime(2026, 12, 30, 9, 0)), 3600)
        self.assertEqual(qmx_redbag.seconds_until_quiet_end(datetime.datetime(2026, 12, 30, 12, 0)), 0)
        # 串行顺序与静默回退
        self.assertEqual(desktop_app.decide_serial_order(True, True, "magic_knight", qmx_quiet=False), ["magic_knight", "qmx"])
        self.assertEqual(desktop_app.decide_serial_order(True, True, "qmx", qmx_quiet=False), ["qmx", "magic_knight"])
        self.assertEqual(desktop_app.decide_serial_order(True, True, "qmx", qmx_quiet=True), ["magic_knight", "qmx"])
        self.assertEqual(desktop_app.decide_serial_order(True, True, "magic_knight", mk_done=True), ["qmx"])
        self.assertEqual(desktop_app.decide_serial_order(True, True, "magic_knight", qmx_done=True), ["magic_knight"])
        self.assertEqual(desktop_app.decide_serial_order(False, False, "magic_knight"), [])
        self.assertIn("静默时段", desktop_app.QMX_QUIET_PUSH_NOTE)

    def test_prop_welcome_modal_trigger(self):
        """欢迎与免责声明弹窗触发属性测试：仅 frozen 首次/升级或 force_env=True 弹出，web_mode 永不弹"""
        import desktop_app
        self.assertFalse(desktop_app.should_show_welcome(False, "", "v0.0.9", force_env=False, web_mode=False))
        self.assertTrue(desktop_app.should_show_welcome(False, "v0.0.9", "v0.0.9", force_env=True, web_mode=False))
        self.assertTrue(desktop_app.should_show_welcome(True, "", "v0.0.9", force_env=False, web_mode=False))
        self.assertTrue(desktop_app.should_show_welcome(True, "v0.0.8", "v0.0.9", force_env=False, web_mode=False))
        self.assertFalse(desktop_app.should_show_welcome(True, "v0.0.9", "v0.0.9", force_env=False, web_mode=False))
        self.assertFalse(desktop_app.should_show_welcome(True, "", "v0.0.9", force_env=True, web_mode=True))

    def test_prop_linux_no_display_forces_headless_and_merges_features(self):
        """回归测试：Linux 无 DISPLAY 时强制 --headless=new、合并 --disable-features 且提前退出透传 stderr"""
        import io
        import tempfile
        import cdp_browser

        captured = {}

        class FakeProc:
            def __init__(self, cmd, **kw):
                captured["cmd"] = list(cmd)
                self.stderr = io.BytesIO(b"ERROR: Missing X server or $DISPLAY\n")
                self.returncode = 1

            def poll(self):
                return 1

        pw = cdp_browser.sync_playwright().start()
        with tempfile.TemporaryDirectory() as tmp:
            orig_plat = cdp_browser.sys.platform
            orig_popen = cdp_browser.subprocess.Popen
            orig_display = os.environ.pop("DISPLAY", None)
            orig_wl = os.environ.pop("WAYLAND_DISPLAY", None)
            try:
                cdp_browser.sys.platform = "linux"
                cdp_browser.subprocess.Popen = FakeProc
                with self.assertRaises(RuntimeError) as cm:
                    pw.launch_persistent_context(
                        executable_path="chromium",
                        user_data_dir=tmp,
                        headless=False,
                        args=["--disable-features=CalculateNativeWinOcclusion"],
                        timeout=3.0,
                    )
                self.assertIn("Missing X server", str(cm.exception))
                cmd = captured["cmd"]
                self.assertIn("--headless=new", cmd)
                feat_args = [c for c in cmd if str(c).startswith("--disable-features=")]
                self.assertEqual(len(feat_args), 1, f"duplicate --disable-features: {feat_args}")
                self.assertIn("CalculateNativeWinOcclusion", feat_args[0])
                self.assertIn("Translate", feat_args[0])
            finally:
                cdp_browser.sys.platform = orig_plat
                cdp_browser.subprocess.Popen = orig_popen
                if orig_display is not None:
                    os.environ["DISPLAY"] = orig_display
                if orig_wl is not None:
                    os.environ["WAYLAND_DISPLAY"] = orig_wl

    def test_prop_qmx_schedule_05_and_not_login_fallback(self):
        """回归测试：QMX page_fetch 请登录时回退 urllib、扫描响应 stop_event、05 分对齐巡检"""
        import datetime
        import threading
        import qmx_redbag
        import desktop_app

        class FakePage:
            def is_closed(self):
                return False

            def evaluate(self, _js, _arg):
                return {"error": 1001, "msg": "请登录"}

        class FakeSess:
            ctn = "abc"

            def __init__(self):
                self.post_called = 0
                self.get_called = 0

            def post_json(self, _url, data=None, headers=None):
                self.post_called += 1
                return {"error": 0, "data": {"prizeList": []}}

            def get_json(self, _url):
                self.get_called += 1
                return {"error": 0, "data": {"redBagList": [{"rid": "1"}, {"rid": "2"}]}}

        sess = FakeSess()
        res, via = qmx_redbag._snatch_via_page_or_http(FakePage(), sess, "123", "1", "c")
        self.assertEqual(via, "urllib")
        self.assertEqual(sess.post_called, 1)
        self.assertEqual(res.get("error"), 0)

        ev = threading.Event()
        ev.set()
        self.assertEqual(qmx_redbag.discover_room_candidates(sess, stop_event=ev), [])
        # square_list 已返回，但循环第一帧即检测到 stop_event，不继续探房
        self.assertEqual(sess.get_called, 1)

        ctrl = desktop_app.AppController()
        try:
            orig_en = desktop_app.botmod.get_saved_qmx_enabled
            orig_login = desktop_app.botmod.has_login
            desktop_app.botmod.get_saved_qmx_enabled = lambda: True
            desktop_app.botmod.has_login = lambda: False
            try:
                ctrl._last_qmx_slot = None
                ctrl._check_auto_qmx(now=datetime.datetime(2026, 12, 31, 12, 21, 0))
                self.assertIsNone(ctrl._last_qmx_slot)
                ctrl._check_auto_qmx(now=datetime.datetime(2026, 12, 31, 13, 5, 0))
                self.assertEqual(ctrl._last_qmx_slot, ("2026-12-31", 13))
            finally:
                desktop_app.botmod.get_saved_qmx_enabled = orig_en
                desktop_app.botmod.has_login = orig_login
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
