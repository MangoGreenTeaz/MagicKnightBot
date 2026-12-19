# -*- coding: utf-8 -*-
"""魔法骑士 · 局内选卡与英雄调度策略模块（StrategyMixin）"""
import datetime
import functools
import time

MAX_SKILL_LEVEL = 6
MAX_ACTIVE_NUM = 5
MAX_PASSIVE_NUM = 2

_log_fn = print
_summary_fn = print


def set_loggers(log_fn, summary_fn):
    global _log_fn, _summary_fn
    _log_fn, _summary_fn = log_fn, summary_fn


def log(*a):
    _log_fn(*a)


def log_summary(*a):
    _summary_fn(*a)


_SKILL_TIER = {
    "闪电": 95, "炸弹": 95, "胡萝卜": 95, "回旋镖": 95, "激光": 95, "陨石": 95,
    "龙卷风": 92, "魔法球": 92, "飞镖": 92, "寒冰箭": 90,
    "火球": 86, "剑": 86, "月光斩": 86, "毒液": 84, "立场": 84, "力场": 84,
    "反射粒子": 84, "宝石": 82,
}
_ULTIMATE_TO_BASE = {
    "烈焰狂鲨": "火球", "毁灭流星": "陨石", "震天爆弹": "炸弹", "银月裂空": "月光斩",
    "水晶射线": "激光", "手里剑": "飞镖", "九天奔雷": "闪电", "极致璀璨": "反射粒子",
    "六脉神剑": "剑", "金胡萝卜": "胡萝卜", "绝对冰破": "寒冰箭", "剧毒腐蚀": "毒液",
    "无尽": "立场", "元气弹": "魔法球", "暴风吞噬": "龙卷风",
}
_SKILL_PREFIXES = tuple(
    (k, "胡萝卜" if k == "回旋镖" else ("立场" if k == "力场" else k))
    for k in sorted(_SKILL_TIER, key=len, reverse=True)
)
_ULT_PREFIXES = tuple(sorted(_ULTIMATE_TO_BASE.items(), key=lambda kv: len(kv[0]), reverse=True))
_PASSIVE_KEYWORDS = ("攻击力", "生命值上限", "移动速度", "移速", "经验拾取范围", "拾取范围", "速度提升")
_SKILL_BLACKLIST = ("经验拾取范围", "拾取范围", "移动速度", "移速", "速度提升")
_UPGRADE_BONUS = (
    ("终极形态", 40), ("数量翻倍", 30), ("增加数量", 26), ("数量提升", 26), ("数量", 22),
    ("冷却降低", 18), ("冷却小幅降低", 10), ("伤害提升", 16), ("伤害大幅提升", 22),
    ("穿透", 14), ("区域扩大", 12), ("范围扩大", 12), ("长度升级", 14), ("格挡子弹", 10), ("环绕", 10),
)
_TZ8 = datetime.timezone(datetime.timedelta(hours=8))


@functools.lru_cache(maxsize=512)
def _match_skill_cached(text):
    for prefix, canonical in _SKILL_PREFIXES:
        if text.startswith(prefix):
            return canonical
    for ult, base in _ULT_PREFIXES:
        if text.startswith(ult):
            return base
    return None


@functools.lru_cache(maxsize=512)
def _is_passive_cached(text):
    return _match_skill_cached(text) is None and any(k in text for k in _PASSIVE_KEYWORDS)


@functools.lru_cache(maxsize=512)
def _upgrade_bonus_cached(text):
    for kw, sc in _UPGRADE_BONUS:
        if kw in text:
            return sc
    return 0


class StrategyMixin:
    """封装局内选卡评分、周/永久成就双修调度、英雄联动避让与跨周重置逻辑"""

    SKILL_TIER = _SKILL_TIER
    HERO_INNATE_SKILL = {
        1: "剑", 2: "月光斩", 3: "飞镖", 4: "火球", 5: "炸弹", 6: "胡萝卜", 7: "寒冰箭",
        8: "毒液", 9: "闪电", 10: "魔法球", 11: "反射粒子", 12: "激光", 13: "龙卷风",
    }
    ULTIMATE_TO_BASE = _ULTIMATE_TO_BASE
    UPGRADE_BONUS = _UPGRADE_BONUS
    PASSIVE_ATK = "攻击力"
    PASSIVE_HP = ("生命值上限",)
    PASSIVE_KEYWORDS = _PASSIVE_KEYWORDS
    SKILL_BLACKLIST = _SKILL_BLACKLIST

    @classmethod
    def match_skill_name(cls, text):
        return _match_skill_cached(text)

    @classmethod
    def is_passive_card(cls, text):
        return _is_passive_cached(text)

    def score_card_default(self, text, level, is_new, n_active, n_passive, max_flag):
        name = _match_skill_cached(text)
        if name is None and any(k in text for k in ("攻击力", "生命值上限", "移速", "拾取范围")):
            if any(w in text for w in _SKILL_BLACKLIST):
                return -100
            if n_passive >= MAX_PASSIVE_NUM:
                return -800
            return 60 if self.PASSIVE_ATK in text else (8 if "生命值上限" in text else -50)
        if any(w in text for w in _SKILL_BLACKLIST):
            return -100
        if level >= MAX_SKILL_LEVEL and not max_flag:
            return -900
        tier = _SKILL_TIER.get(name, 70)
        if max_flag:
            return 100000 + tier
        if level == MAX_SKILL_LEVEL - 1:
            return 10000 + tier
        if is_new:
            return -800 if n_active >= MAX_ACTIVE_NUM else tier + 25 + _upgrade_bonus_cached(text)
        return tier * 0.55 + level * 14 + _upgrade_bonus_cached(text)

    def score_card(self, text, level, is_new, n_active, n_passive, max_flag):
        base = self.score_card_default(text, level, is_new, n_active, n_passive, max_flag)
        strat = self.active_skill_strategy
        w_counts = self.weekly_skill_counts
        if strat not in ("weekly_achievement", "weekly_perm_optimal") or not w_counts:
            return base
        name = _match_skill_cached(text)
        is_ult = ("终极形态" in text) or bool(max_flag)
        if level >= MAX_SKILL_LEVEL and not is_ult:
            return -900
        if name is not None and is_new and n_active >= MAX_ACTIVE_NUM:
            return -800
        if _is_passive_cached(text):
            if n_passive >= MAX_PASSIVE_NUM:
                return -800
            return 60 if self.PASSIVE_ATK in text else (30 if "生命值上限" in text else 10)
        if name is None:
            return -800 if (is_new and n_active >= MAX_ACTIVE_NUM) else 400

        near_max_bonus = 60000 if (is_ult or level >= MAX_SKILL_LEVEL - 1) else max(0, level) * 8000
        cnt = w_counts.get(name, 0)
        is_inc = cnt < 30
        is_def = bool(is_new and is_inc and name in getattr(self, "deferred_innate_skills", ()))

        if strat == "weekly_perm_optimal":
            p_cnt = self.perm_skill_counts.get(name) if self.perm_skill_counts else None
            if is_inc:
                tier_base, gap_bonus = (300000 if is_def else 400000), (30 - cnt) * 100
            elif p_cnt is None:
                tier_base, gap_bonus = 200000, 0
            elif p_cnt < 200:
                if p_cnt < 30:
                    tier_base, gap_bonus = 205000, p_cnt * 50
                elif p_cnt < 50:
                    tier_base, gap_bonus = 230000, (p_cnt - 30) * 100
                elif p_cnt < 100:
                    tier_base, gap_bonus = 220000, (p_cnt - 50) * 50
                else:
                    tier_base, gap_bonus = 210000, (p_cnt - 100) * 20
            else:
                tier_base, gap_bonus = 10000, 0
            return tier_base + near_max_bonus + gap_bonus + max(0, base * 0.2)

        tier_base = (120000 if is_def else 200000) if is_inc else 10000
        gap_bonus = (30 - cnt) * 100 if is_inc else 0
        return tier_base + near_max_bonus + gap_bonus + max(0, base * 0.2)

    @staticmethod
    def _current_week_key(now_ts=None):
        dt = datetime.datetime.fromtimestamp(time.time() if now_ts is None else float(now_ts), tz=_TZ8)
        iso = (dt - datetime.timedelta(minutes=5)).isocalendar()
        return (int(iso[0]), int(iso[1]))

    @staticmethod
    def _is_near_weekly_reset(hours=2.0, now_ts=None):
        dt = datetime.datetime.fromtimestamp(time.time() if now_ts is None else float(now_ts), tz=_TZ8)
        days = (7 - dt.weekday()) % 7 or 7
        next_mon = (dt + datetime.timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
        return 0 <= (next_mon - dt).total_seconds() < float(hours) * 3600.0

    def _check_week_rollover(self, now_ts=None):
        cur_wk = self._current_week_key(now_ts=now_ts)
        if cur_wk != getattr(self, "_cached_week_key", None):
            self._cached_week_key = cur_wk
            self.weekly_skill_counts = {}
            self.deferred_innate_skills = set()
            log("检测到跨周重置（%s-W%02d），已清空本周技能缓存并准备重新同步" % cur_wk)
            return True
        return False

    @property
    def effective_hero_strategy(self):
        if self.global_strategy == "custom":
            return self.hero_strategy
        if self.global_strategy == "weekly_perm_optimal":
            return "achievement_priority"
        if self.global_strategy == "default":
            return self.hero_strategy
        return "achievement_priority" if self.skill_strategy == "weekly_perm_optimal" else self.hero_strategy

    def _apply_round_skill_increments(self):
        picked = {k for k, v in (getattr(self, "_skill_archive", None) or {}).items()
                  if (v.get("picked") or 0) > 0 and (k in _SKILL_TIER or k == "胡萝卜")}
        innate = self.HERO_INNATE_SKILL.get(self.current_hcid)
        if innate:
            picked.add(innate)
        for cache in (self.weekly_skill_counts, self.perm_skill_counts):
            if cache:
                for nm in picked:
                    cache[nm] = int(cache.get(nm, 0)) + 1

    def _update_deferred_innate_skills(self, unlocked, active_hcid, hero_prog):
        if self.effective_hero_strategy != "achievement_priority":
            self.deferred_innate_skills = set()
            return
        free_left = getattr(self, "free_left", None)
        if (free_left is not None and free_left <= 2) or self._is_near_weekly_reset(hours=2.0):
            if getattr(self, "deferred_innate_skills", None):
                log("选卡避让[收尾释放]: 剩余体力(%s)或临近周重置，解除自带技能避让" % free_left)
            self.deferred_innate_skills = set()
            return
        self.deferred_innate_skills = {
            self.HERO_INNATE_SKILL[h["hcid"]] for h in (unlocked or [])
            if h.get("hcid") in self.HERO_INNATE_SKILL and h.get("hcid") != active_hcid
            and hero_prog.get(h["hcid"], (0, 30))[0] < hero_prog.get(h["hcid"], (0, 30))[1]
        }
        if self.deferred_innate_skills:
            log("选卡避让[英雄联动]: 暂避待出战已解锁英雄自带技能 %s" % sorted(self.deferred_innate_skills))

    @staticmethod
    def _perm_hero_band_key(p_cur):
        if 30 <= p_cur < 50:
            return (0, 50 - p_cur)
        if 50 <= p_cur < 100:
            return (1, 100 - p_cur)
        if 100 <= p_cur < 200:
            return (2, 200 - p_cur)
        if p_cur < 30:
            return (3, 30 - p_cur)
        return (4, 0)

    def _apply_hero_choice(self, best, main_hid, unlocked, hero_prog, keep_msg, switch_log, switch_summary):
        if main_hid and best["hid"] == main_hid:
            self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
            log(keep_msg)
            return False
        if self._switch_main_hero(best["hid"]):
            self.current_hcid = best["hcid"]
            self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
            log(switch_log)
            log_summary(switch_summary)
            self.open_panel()
            return True
        self._update_deferred_innate_skills(unlocked, self.current_hcid, hero_prog)
        return False

    def ensure_hero_for_weekly_achievement(self):
        if self.effective_hero_strategy != "achievement_priority":
            self.deferred_innate_skills = set()
            return False
        w_lst, p_lst = self._fetch_achievement_lists()
        main_hid, unlocked = self._fetch_hero_list()
        if w_lst is None or not unlocked:
            return False
        hero_prog = {
            int(it.get("id") or 0): (
                max((int(d.get("cur") or 0) for d in (it.get("detail") or [])), default=0),
                max((int(d.get("curMax") or 0) for d in (it.get("detail") or [])), default=0) or 30,
            )
            for it in w_lst if int(it.get("bizType") or 0) == 311
        }
        perm_prog = {
            int(it.get("id") or 0): max((int(d.get("cur") or 0) for d in (it.get("detail") or [])), default=0)
            for it in (p_lst or []) if int(it.get("bizType") or 0) == 313
        }

        if (self.skill_strategy == "weekly_perm_optimal" or getattr(self, "active_skill_strategy", "") == "weekly_perm_optimal") and p_lst is not None:
            phase_a, phase_b, phase_c = [], [], []
            for h in unlocked:
                w_cur, w_target = hero_prog.get(h["hcid"], (0, 30))
                p_cur = perm_prog.get(h["hcid"], w_cur)
                if w_cur < w_target and p_cur < 200:
                    phase_a.append((w_cur, w_target, p_cur, h))
                elif p_cur < 200:
                    phase_b.append((w_cur, w_target, p_cur, h))
                elif w_cur < w_target:
                    phase_c.append((w_cur, w_target, p_cur, h))

            free_left = getattr(self, "free_left", None)
            if hasattr(self, "_is_sunday_utc8") and self._is_sunday_utc8() and isinstance(free_left, int) and free_left > 0:
                if not any((wt - wc) <= free_left for wc, wt, _, _ in (phase_a + phase_c)):
                    sprint = [
                        (gap, wc, wt, pc, h)
                        for wc, wt, pc, h in (phase_a + phase_b)
                        for _, gap in (self._perm_hero_band_key(pc),) if 0 < gap <= free_left
                    ]
                    if sprint:
                        sprint.sort(key=lambda x: (x[0], -x[4]["level"], x[4]["hcid"]))
                        _, _, _, p_cur, best = sprint[0]
                        return self._apply_hero_choice(
                            best, main_hid, unlocked, hero_prog,
                            "成就双修[周日冲刺]: 当前 hcid=%d 距永久下一档仅差 <= %d 场，继续出战" % (best["hcid"], free_left),
                            "英雄切换[周日冲刺]: 切换至 hcid=%d (Lv.%d, 永久%d/200, 剩余体力%d)" % (best["hcid"], best["level"], p_cur, free_left),
                            "周日永久冲刺切换英雄：hcid=%d（永久%d/200）" % (best["hcid"], p_cur),
                        )

            if phase_a:
                cur_in_a = next((x for x in phase_a if main_hid and x[3]["hid"] == main_hid and x[0] > 0), None)
                if cur_in_a is None:
                    phase_a.sort(key=lambda x: (0 if x[0] > 0 else 1, self._perm_hero_band_key(x[2]), x[1] - x[0], -x[3]["level"], x[3]["hcid"]))
                    cur_in_a = phase_a[0]
                cur, target, p_cur, best = cur_in_a
            elif phase_b:
                phase_b.sort(key=lambda x: (self._perm_hero_band_key(x[2]), -x[3]["level"], x[3]["hcid"]))
                cur, target, p_cur, best = phase_b[0]
            elif phase_c:
                phase_c.sort(key=lambda x: (0 if x[0] > 0 else 1, x[1] - x[0], -x[3]["level"], x[3]["hcid"]))
                cur, target, p_cur, best = phase_c[0]
            else:
                self.deferred_innate_skills = set()
                log("成就双修策略：所有已解锁英雄周成就与永久成就均已满额，保持当前出战英雄")
                return False
            return self._apply_hero_choice(
                best, main_hid, unlocked, hero_prog,
                "成就双修[英雄]: 当前 hcid=%d 周%d/%d · 永久%d/200，无需切换" % (best["hcid"], cur, target, p_cur),
                "英雄切换[成就双修]: 切换至 hcid=%d (Lv.%d, 周%d/%d · 永久%d/200)" % (best["hcid"], best["level"], cur, target, p_cur),
                "成就双修切换英雄：hcid=%d（周%d/%d·永久%d/200）" % (best["hcid"], cur, target, p_cur),
            )

        unfinished = [(cur, target, h) for h in unlocked for cur, target in (hero_prog.get(h["hcid"], (0, 30)),) if cur < target]
        if not unfinished:
            self.deferred_innate_skills = set()
            log("英雄成就策略：所有已解锁英雄本周成就均已完成，保持当前出战英雄")
            return False
        unfinished.sort(key=lambda x: (0 if x[0] > 0 else 1, x[1] - x[0], -x[2]["level"], x[2]["hcid"]))
        cur, target, best = unfinished[0]
        return self._apply_hero_choice(
            best, main_hid, unlocked, hero_prog,
            "英雄成就策略：当前出战英雄 hcid=%d 本周成就 %d/%d（未完成），无需切换" % (best["hcid"], cur, target),
            "英雄切换[成就优先]: 切换至 hcid=%d (Lv.%d, 本周成就 %d/%d)" % (best["hcid"], best["level"], cur, target),
            "成就优先切换英雄：hcid=%d（本周 %d/%d）" % (best["hcid"], cur, target),
        )
