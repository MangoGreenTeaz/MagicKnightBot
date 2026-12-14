# -*- coding: utf-8 -*-
"""魔法骑士 · 局内选卡与英雄调度策略模块（StrategyMixin）"""
import datetime
import time

MAX_SKILL_LEVEL = 6
MAX_ACTIVE_NUM = 5
MAX_PASSIVE_NUM = 2

_log_fn = print
_summary_fn = print


def set_loggers(log_fn, summary_fn):
    global _log_fn, _summary_fn
    _log_fn = log_fn
    _summary_fn = summary_fn


def log(*a):
    _log_fn(*a)


def log_summary(*a):
    _summary_fn(*a)


class StrategyMixin:
    """封装局内选卡评分、周/永久成就双修调度、英雄联动避让与跨周重置逻辑"""

    SKILL_TIER = {
        "闪电": 95, "炸弹": 95, "胡萝卜": 95, "回旋镖": 95, "激光": 95, "陨石": 95,
        "龙卷风": 92, "魔法球": 92, "飞镖": 92, "寒冰箭": 90,
        "火球": 86, "剑": 86, "月光斩": 86, "毒液": 84, "立场": 84, "力场": 84,
        "反射粒子": 84, "宝石": 82,
    }
    # 13 位英雄 hcid -> 自带技能名（用于在「英雄成就优先」下暂避待出战已解锁英雄的自带技能）
    HERO_INNATE_SKILL = {
        1: "剑", 2: "月光斩", 3: "飞镖", 4: "火球", 5: "炸弹",
        6: "胡萝卜", 7: "寒冰箭", 8: "毒液", 9: "闪电", 10: "魔法球",
        11: "反射粒子", 12: "激光", 13: "龙卷风",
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
        "暴风吞噬": "龙卷风",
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

    @classmethod
    def match_skill_name(cls, text):
        """卡片文本 -> 技能中文名（支持基础技能名与终极形态映射）"""
        best = None
        for name in cls.SKILL_TIER:
            if text.startswith(name) and (best is None or len(name) > len(best)):
                best = name
        if best is not None:
            return "胡萝卜" if best == "回旋镖" else best
        best_ult = None
        for ult_name, base_name in cls.ULTIMATE_TO_BASE.items():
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
        """技能选卡策略分发：default / weekly_achievement / weekly_perm_optimal（周常+永久双修）"""
        base = self.score_card_default(text, level, is_new, n_active, n_passive, max_flag)
        if self.active_skill_strategy not in ("weekly_achievement", "weekly_perm_optimal") or not self.weekly_skill_counts:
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

        if is_ult or level >= MAX_SKILL_LEVEL - 1:
            near_max_bonus = 60000
        else:
            near_max_bonus = max(0, level) * 8000

        cnt = self.weekly_skill_counts.get(name)
        if cnt is None and self.weekly_skill_counts:
            cnt = 0
        is_incomplete = (cnt is not None and cnt < 30)
        is_deferred = bool(is_new and is_incomplete and name in getattr(self, "deferred_innate_skills", ()))

        if self.active_skill_strategy == "weekly_perm_optimal":
            p_cnt = self.perm_skill_counts.get(name) if self.perm_skill_counts else None
            is_p_inc = (p_cnt is not None and p_cnt < 200)
            if is_incomplete:
                tier_base = 300000 if is_deferred else 400000
                gap_bonus = (30 - cnt) * 100
            elif p_cnt is None:
                tier_base = 200000
                gap_bonus = 0
            elif is_p_inc:
                # 周成就已满 30 后接力永久成就（30->50: 75/槽 > 50->100: 60/槽 > 100->200: 50/槽 > 0->30: 26.7/槽）
                if 30 <= p_cnt < 50:
                    tier_base = 230000
                    gap_bonus = (p_cnt - 30) * 100
                elif 50 <= p_cnt < 100:
                    tier_base = 220000
                    gap_bonus = (p_cnt - 50) * 50
                elif 100 <= p_cnt < 200:
                    tier_base = 210000
                    gap_bonus = (p_cnt - 100) * 20
                else:
                    tier_base = 205000
                    gap_bonus = p_cnt * 50
            else:
                tier_base = 10000
                gap_bonus = 0
            return tier_base + near_max_bonus + gap_bonus + max(0, base * 0.2)

        # weekly_achievement
        tier_base = (120000 if is_deferred else 200000) if is_incomplete else 10000
        gap_bonus = (30 - cnt) * 100 if is_incomplete else 0
        return tier_base + near_max_bonus + gap_bonus + max(0, base * 0.2)


    @staticmethod
    def _current_week_key(now_ts=None):
        """返回北京时间（UTC+8，周一 00:05 边界）所属自然周 (iso_year, iso_week)"""
        tz = datetime.timezone(datetime.timedelta(hours=8))
        ts = time.time() if now_ts is None else float(now_ts)
        dt = datetime.datetime.fromtimestamp(ts, tz=tz) - datetime.timedelta(minutes=5)
        iso = dt.isocalendar()
        return (int(iso[0]), int(iso[1]))

    @staticmethod
    def _is_near_weekly_reset(hours=2.0, now_ts=None):
        """判断当前是否距离北京时间下周一 00:00 重置不足 hours 小时"""
        tz = datetime.timezone(datetime.timedelta(hours=8))
        ts = time.time() if now_ts is None else float(now_ts)
        dt = datetime.datetime.fromtimestamp(ts, tz=tz)
        days_ahead = (7 - dt.weekday()) % 7
        if days_ahead == 0:
            days_ahead = 7
        next_mon = (dt + datetime.timedelta(days=days_ahead)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        rem_sec = (next_mon - dt).total_seconds()
        return 0 <= rem_sec < float(hours) * 3600.0

    def _check_week_rollover(self, now_ts=None):
        """跨周重置哨兵：检测到跨过周一 00:05 时清空本周技能缓存与避让集合"""
        cur_wk = self._current_week_key(now_ts=now_ts)
        if cur_wk != getattr(self, "_cached_week_key", None):
            self._cached_week_key = cur_wk
            self.weekly_skill_counts = {}
            self.deferred_innate_skills = set()
            log("检测到跨周重置（%s-W%02d），已清空本周技能缓存并准备重新同步" % (cur_wk[0], cur_wk[1]))
            return True
        return False

    @property
    def effective_hero_strategy(self):
        """当全局策略为「成就双修(全托管)」时自动接管英雄选择；全局为「自定义」时尊重用户自由选择的英雄策略"""
        if self.global_strategy == "custom":
            return self.hero_strategy
        if self.global_strategy == "weekly_perm_optimal":
            return "achievement_priority"
        if self.global_strategy == "default":
            return self.hero_strategy
        if self.skill_strategy == "weekly_perm_optimal":
            return "achievement_priority"
        return self.hero_strategy


    def _apply_round_skill_increments(self):
        """局后乐观更新本地周/永久技能次数缓存，防止长挂机下选卡依据陈旧缓存决策"""
        picked = {
            k for k, v in (getattr(self, "_skill_archive", None) or {}).items()
            if (v.get("picked") or 0) > 0 and (k in self.SKILL_TIER or k == "胡萝卜")
        }
        innate = self.HERO_INNATE_SKILL.get(self.current_hcid)
        if innate:
            picked.add(innate)
        if not picked:
            return
        if self.weekly_skill_counts:
            for nm in picked:
                self.weekly_skill_counts[nm] = int(self.weekly_skill_counts.get(nm, 0)) + 1
        if self.perm_skill_counts:
            for nm in picked:
                self.perm_skill_counts[nm] = int(self.perm_skill_counts.get(nm, 0)) + 1


    def _update_deferred_innate_skills(self, unlocked, active_hcid, hero_prog):
        """在「英雄成就优先」或「成就双修(全托管)」模式下，记录其余已解锁且本周成就未满的英雄自带技能以供局内选卡避让"""
        if self.effective_hero_strategy != "achievement_priority":
            self.deferred_innate_skills = set()
            return
        # 当日剩余体力 <= 2 或临近周一 00:00 重置 (<2h) 时释放避让，最大化当前局收益
        free_left = getattr(self, "free_left", None)
        if (free_left is not None and free_left <= 2) or self._is_near_weekly_reset(hours=2.0):
            if getattr(self, "deferred_innate_skills", None):
                log("选卡避让[收尾释放]: 剩余体力(%s)或临近周重置，解除自带技能避让" % free_left)
            self.deferred_innate_skills = set()
            return
        self.deferred_innate_skills = {
            self.HERO_INNATE_SKILL[h["hcid"]]
            for h in (unlocked or [])
            if h.get("hcid") in self.HERO_INNATE_SKILL
            and h.get("hcid") != active_hcid
            and hero_prog.get(h["hcid"], (0, 30))[0] < hero_prog.get(h["hcid"], (0, 30))[1]
        }
        if self.deferred_innate_skills:
            log("选卡避让[英雄联动]: 暂避待出战已解锁英雄自带技能 %s" % sorted(self.deferred_innate_skills))

    @staticmethod
    def _perm_hero_band_key(p_cur):
        """永久英雄边际收益排序键：30~49 (250/局) > 50~199 (200/局) > 0~29 (66.7/局) > >=200 (0)"""
        if 30 <= p_cur < 50:
            return (0, 50 - p_cur)
        if 50 <= p_cur < 200:
            return (1, 200 - p_cur)
        if p_cur < 30:
            return (2, 30 - p_cur)
        return (3, 0)

    def ensure_hero_for_weekly_achievement(self):
        """英雄策略「成就优先」或「成就双修(全托管)」：静默切换最优未完成英雄。"""
        if self.effective_hero_strategy != "achievement_priority":
            self.deferred_innate_skills = set()
            return False
        w_lst, p_lst = self._fetch_achievement_lists()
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
        perm_prog = {}
        for it in (p_lst or []):
            if int(it.get("bizType") or 0) == 313:
                hcid = int(it.get("id") or 0)
                dets = it.get("detail") or []
                p_cur = max((int(d.get("cur") or 0) for d in dets), default=0)
                perm_prog[hcid] = p_cur

        if self.skill_strategy == "weekly_perm_optimal" and p_lst is not None:
            # 1) 优先 周未满30 且 永久未满200；2) 若已解锁英雄本周全满30，集中推永久未满200；3) 若永久全满200，退回补周未满30
            phase_a = []
            phase_b = []
            phase_c = []
            for h in unlocked:
                w_cur, w_target = hero_prog.get(h["hcid"], (0, 30))
                p_cur = perm_prog.get(h["hcid"], w_cur)
                if w_cur < w_target and p_cur < 200:
                    phase_a.append((w_cur, w_target, p_cur, h))
                elif p_cur < 200:
                    phase_b.append((w_cur, w_target, p_cur, h))
                elif w_cur < w_target:
                    phase_c.append((w_cur, w_target, p_cur, h))
            if phase_a:
                phase_a.sort(key=lambda x: (0 if x[0] > 0 else 1, self._perm_hero_band_key(x[2]), x[1] - x[0], -x[3]["level"], x[3]["hcid"]))
                cur, target, p_cur, best = phase_a[0]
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
            if main_hid and best["hid"] == main_hid:
                self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
                log("成就双修[英雄]: 当前 hcid=%d 周%d/%d · 永久%d/200，无需切换"
                    % (best["hcid"], cur, target, p_cur))
                return False
            if self._switch_main_hero(best["hid"]):
                self.current_hcid = best["hcid"]
                self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
                log("英雄切换[成就双修]: 切换至 hcid=%d (Lv.%d, 周%d/%d · 永久%d/200)"
                    % (best["hcid"], best["level"], cur, target, p_cur))
                log_summary("成就双修切换英雄：hcid=%d（周%d/%d·永久%d/200）" % (best["hcid"], cur, target, p_cur))
                self.open_panel()
                return True
            self._update_deferred_innate_skills(unlocked, self.current_hcid, hero_prog)
            return False

        unfinished = []
        for h in unlocked:
            cur, target = hero_prog.get(h["hcid"], (0, 30))
            if cur < target:
                unfinished.append((cur, target, h))
        if not unfinished:
            self.deferred_innate_skills = set()
            log("英雄成就策略：所有已解锁英雄本周成就均已完成，保持当前出战英雄")
            return False
        unfinished.sort(key=lambda x: (0 if x[0] > 0 else 1, x[1] - x[0], -x[2]["level"], x[2]["hcid"]))
        cur, target, best = unfinished[0]
        if main_hid and best["hid"] == main_hid:
            self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
            log("英雄成就策略：当前出战英雄 hcid=%d 本周成就 %d/%d（未完成），无需切换"
                % (best["hcid"], cur, target))
            return False
        if self._switch_main_hero(best["hid"]):
            self.current_hcid = best["hcid"]
            self._update_deferred_innate_skills(unlocked, best["hcid"], hero_prog)
            log("英雄切换[成就优先]: 切换至 hcid=%d (Lv.%d, 本周成就 %d/%d)"
                % (best["hcid"], best["level"], cur, target))
            log_summary("成就优先切换英雄：hcid=%d（本周 %d/%d）" % (best["hcid"], cur, target))
            self.open_panel()
            return True
        self._update_deferred_innate_skills(unlocked, self.current_hcid, hero_prog)
        return False

