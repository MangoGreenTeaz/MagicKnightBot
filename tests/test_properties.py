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
        self.assertEqual(acc["个人额外亲密度buff"], 30)
        self.assertIsInstance(acc["个人额外亲密度buff"], int)
        self.assertEqual(acc["骑士币"], 1000)

        acc2 = {}
        botmod._merge_rewards(acc2, {"个人额...": 0.4})
        botmod._merge_rewards(acc2, {"个人额外亲密度": 0.5})
        self.assertEqual(acc2["个人额外亲密度buff"], 0.9)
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
        b._update_deferred_innate_skills(unlocked, active_hcid=4, hero_prog=hero_prog)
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


if __name__ == "__main__":
    unittest.main()
