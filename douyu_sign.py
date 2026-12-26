# -*- coding: utf-8 -*-
"""魔法骑士 · 斗鱼 6 大每日签到模块（纯 Python 标准库 urllib，零第三方依赖）。

参考源码：DouyuEx-RL (src/packages/Sign/*)
支持模块：
  1. client       客户端模拟签到       POST apiv2.douyucdn.cn/h5nc/sign/sendSign
  2. yuba         关注鱼吧签到         GET myFollow + POST fastSign + POST topic/sign (+ supplement)
  3. fanshome     粉丝家园签到         GET getFansBadgeList + POST fanshome/sign (1006=非粉丝跳过)
  4. points       活动中心签到领积分   GET gametask/config + carnivalApi getStatus/doSign/takeBag (cvl_csrf_token)
  5. watchpoints  看直播领积分         POST gametask/viewStatus + takeGift (status: 1未看/2可领/3已领)
  6. stardiscover 星推日常任务         task/report (type 6 & 5) + 可选关注/取关白名单补偿（默认关）+ 弹幕安全跳过
"""
import html as _html
import http.cookiejar
import json
import random
import re
import string
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SIGN_KEYS = ("client", "yuba", "fanshome", "points", "watchpoints", "stardiscover", "leveltask")
SIGN_LABELS = {
    "client": "客户端模拟签到",
    "yuba": "关注鱼吧签到",
    "fanshome": "粉丝家园签到",
    "points": "活动中心签到领积分",
    "watchpoints": "看直播领积分",
    "stardiscover": "星推日常任务",
    "leveltask": "等级任务领经验",
}
SIGN_POINTS_BENIGN_CODES = frozenset((31202, 31200, 31000, 31203, 31204))
WATCH_STATUS_UNWATCHED = 1
WATCH_STATUS_WATCHED = 2
WATCH_STATUS_CLAIMED = 3
WATCH_MAX_CLAIMS_PER_RUN = 10
YUBA_MAX_RETRIES = 3
YUBA_PAGE_LIMIT = 30
STAR_UNFOLLOW_ATTEMPTS = 3

_CONFIG_CACHE = {"at": 0.0, "data": None}
_CONFIG_TTL_SEC = 300.0


def parse_cookie_header(cookie_header):
    """把 'k1=v1; k2=v2' 解析为 dict（保留原始值，去除首尾空白）。"""
    out = {}
    for part in str(cookie_header or "").split(";"):
        k, sep, v = part.strip().partition("=")
        k = k.strip()
        if sep and k:
            out[k] = v.strip()
    return out


def format_cookie_header(cookie_map):
    return "; ".join(f"{k}={v}" for k, v in (cookie_map or {}).items() if k)


def build_dy_token(cookie_map):
    """与 DouyuEx-RL src/common.js:291 完全一致：acf_uid_acf_biz_acf_stk_acf_ct_acf_ltkid"""
    parts = [str(cookie_map.get(k) or "") for k in ("acf_uid", "acf_biz", "acf_stk", "acf_ct", "acf_ltkid")]
    return "_".join(parts)


class _SignSession:
    """轻量 HTTP 会话：手动维护 Cookie dict，自动合并 Set-Cookie，兼容 Python 3.9+。"""

    def __init__(self, cookie_header="", timeout=15):
        self.cookies = parse_cookie_header(cookie_header)
        self.timeout = timeout

    def _merge_set_cookies(self, headers):
        if not headers:
            return
        raw_list = headers.get_all("Set-Cookie") or []
        for raw in raw_list:
            first = str(raw).split(";", 1)[0]
            k, sep, v = first.partition("=")
            k = k.strip()
            if sep and k:
                val = v.strip()
                if val.lower() == "deleted":
                    self.cookies.pop(k, None)
                else:
                    self.cookies[k] = val

    def request(self, method, url, data=None, headers=None, expect_json=True, timeout=None):
        hdrs = {
            "User-Agent": DEFAULT_UA,
            "Accept": "application/json, text/plain, */*" if expect_json else "text/html, */*",
        }
        ck_hdr = format_cookie_header(self.cookies)
        if ck_hdr:
            hdrs["Cookie"] = ck_hdr
        if headers:
            hdrs.update(headers)
        body_bytes = None
        if data is not None:
            if isinstance(data, dict):
                body_bytes = urllib.parse.urlencode(data).encode("utf-8")
            elif isinstance(data, str):
                body_bytes = data.encode("utf-8")
            else:
                body_bytes = data
            hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")

        req = urllib.request.Request(url, data=body_bytes, method=method.upper(), headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                self._merge_set_cookies(resp.headers)
                raw = resp.read().decode("utf-8", "ignore")
                if not expect_json:
                    return raw
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            try:
                self._merge_set_cookies(e.headers)
                raw = e.read().decode("utf-8", "ignore")
                if expect_json and raw.strip():
                    return json.loads(raw)
            except Exception:
                pass
            return None
        except Exception:
            return None

    def get_json(self, url, headers=None, timeout=None):
        return self.request("GET", url, headers=headers, expect_json=True, timeout=timeout)

    def post_json(self, url, data=None, headers=None, timeout=None):
        return self.request("POST", url, data=data, headers=headers, expect_json=True, timeout=timeout)

    def get_text(self, url, headers=None, timeout=None):
        return self.request("GET", url, headers=headers, expect_json=False, timeout=timeout)

    @property
    def dy_token(self):
        return build_dy_token(self.cookies)

    @property
    def ctn(self):
        return str(self.cookies.get("acf_ccn") or "").strip()

    def ensure_cvl_csrf(self):
        """carnivalApi 命名空间必须带 csrfToken=cvl_csrf_token，缺失时先种下。"""
        tok = str(self.cookies.get("cvl_csrf_token") or "").strip()
        if tok:
            return tok
        self.post_json(
            "https://www.douyu.com/japi/carnival/nc/common/generateCsrf",
            data="",
            headers={
                "Origin": "https://www.douyu.com",
                "Referer": "https://www.douyu.com/pages/ord-task-center",
            },
        )
        return str(self.cookies.get("cvl_csrf_token") or "").strip()

    def ensure_post_csrf(self):
        tok = str(self.cookies.get("post-csrfToken") or "").strip()
        if not tok:
            tok = "".join(random.choices(string.ascii_lowercase + string.digits, k=11))
            self.cookies["post-csrfToken"] = tok
        return tok


def _mk_res(key):
    return {
        "key": key,
        "name": SIGN_LABELS.get(key, key),
        "ok": 0,
        "fail": 0,
        "skipped": 0,
        "messages": [],
    }


def _emit(res, log_fn, msg, kind="info"):
    res["messages"].append(msg)
    if callable(log_fn):
        try:
            log_fn(msg, kind)
        except Exception:
            pass


def _is_login_error(resp):
    if not isinstance(resp, dict):
        return False
    code = resp.get("error")
    if code is not None:
        try:
            if int(code) in (300, 1006900016):
                return True
        except Exception:
            pass
    msg = str(resp.get("msg") or resp.get("message") or "")
    return "登录" in msg


def _is_verify_error(resp):
    if not isinstance(resp, dict):
        return False
    blob = f"{resp.get('msg') or ''} {resp.get('message') or ''} {resp.get('data') or ''}"
    return bool(re.search(r"验证|极验|滑块", blob))


def _api_err_text(resp, fallback="请求失败"):
    if not isinstance(resp, dict):
        return fallback
    if _is_login_error(resp):
        return "未登录（请先扫码登录或刷新登录态）"
    if _is_verify_error(resp):
        return "需要滑块验证，请手动到斗鱼「任务中心」完成一次"
    msg = str(resp.get("msg") or resp.get("message") or "").strip()
    if msg:
        return msg
    return f"错误码 {resp.get('error')}" if resp.get("error") is not None else fallback


# -------------------- 1. 客户端模拟签到 --------------------
def sign_client(sess, log_fn=None):
    res = _mk_res("client")
    tok = sess.dy_token
    if not sess.cookies.get("acf_uid"):
        res["fail"] = 1
        _emit(res, log_fn, "【客户端签到】缺少 acf_uid，请先登录", "warn")
        return res
    r = sess.post_json("https://apiv2.douyucdn.cn/h5nc/sign/sendSign", data={"token": tok})
    if not isinstance(r, dict):
        res["fail"] = 1
        _emit(res, log_fn, "【客户端签到】请求失败或超时", "warn")
        return res
    data = r.get("data")
    if isinstance(data, dict) and data.get("sign_pl"):
        items = ", ".join(f"{it.get('cnt', 1)}个{it.get('name', '奖励')}" for it in data["sign_pl"])
        res["ok"] = 1
        _emit(res, log_fn, f"【客户端签到】获得: {items}", "win")
    elif data == [] or "已签" in str(r.get("msg") or ""):
        res["skipped"] = 1
        _emit(res, log_fn, "【客户端签到】今日已签到", "dim")
    elif int(r.get("error") or 0) == 0:
        res["ok"] = 1
        _emit(res, log_fn, "【客户端签到】打卡成功", "win")
    else:
        res["fail"] = 1
        _emit(res, log_fn, f"【客户端签到】失败：{_api_err_text(r)}", "warn")
    return res


# -------------------- 2. 关注鱼吧签到 --------------------
def sign_yuba(sess, log_fn=None):
    res = _mk_res("yuba")
    tok = sess.dy_token
    pc_hdr = {"dy-client": "pc", "dy-token": tok}
    app_hdr = {"client": "android", "token": tok}

    first = sess.get_json(f"https://yuba.douyu.com/wbapi/web/group/myFollow?page=1&limit={YUBA_PAGE_LIMIT}", headers=pc_hdr)
    if not isinstance(first, dict) or not isinstance(first.get("data"), dict):
        res["fail"] = 1
        _emit(res, log_fn, "【鱼吧签到】获取关注鱼吧列表失败（登录态失效或网络异常）", "warn")
        return res
    fd = first["data"]
    yuba_list = list(fd.get("list") or [])
    total_pages = int(fd.get("count_page") or 1)
    for pg in range(2, min(total_pages + 1, 20)):
        nxt = sess.get_json(f"https://yuba.douyu.com/wbapi/web/group/myFollow?page={pg}&limit={YUBA_PAGE_LIMIT}", headers=pc_hdr)
        if isinstance(nxt, dict) and isinstance(nxt.get("data"), dict):
            yuba_list.extend(nxt["data"].get("list") or [])
    if not yuba_list:
        res["skipped"] = 1
        _emit(res, log_fn, "【鱼吧签到】暂无可签到的关注鱼吧", "dim")
        return res

    # 顺带尝试一次安卓端极速签到（失败不影响逐个签到）
    sess.post_json("https://mapi-yuba.douyu.com/wb/v3/fastSign", data="", headers=app_hdr)

    for item in yuba_list:
        gid = item.get("group_id")
        if not gid:
            continue
        hdr = dict(pc_hdr, Referer=f"https://yuba.douyu.com/group/{gid}")
        signed_ok = False
        already = False
        for attempt in range(YUBA_MAX_RETRIES):
            r = sess.post_json("https://yuba.douyu.com/ybapi/topic/sign", data={"group_id": str(gid)}, headers=hdr)
            if not isinstance(r, dict):
                break
            msg = "" if r.get("message") is None else str(r.get("message"))
            if msg == "签到失败":
                if attempt + 1 < YUBA_MAX_RETRIES:
                    time.sleep(1.5)
                    continue
                break
            if msg == "":
                signed_ok = True
            else:
                already = True
            break
        if signed_ok:
            res["ok"] += 1
        elif already:
            res["skipped"] += 1
        else:
            res["fail"] += 1

        # 有补签卡时顺带补签
        sup = sess.post_json("https://mapi-yuba.douyu.com/wb/v3/supplement", data={"group_id": str(gid)}, headers=app_hdr)
        if isinstance(sup, dict) and isinstance(sup.get("data"), dict):
            extra = int(sup["data"].get("supplementary_cards") or 0)
            for _ in range(min(extra, 5)):
                sess.post_json("https://mapi-yuba.douyu.com/wb/v3/supplement", data={"group_id": str(gid)}, headers=app_hdr)

    kind = "warn" if res["fail"] > 0 else ("win" if res["ok"] > 0 else "dim")
    _emit(
        res, log_fn,
        f"【鱼吧签到】成功 {res['ok']} 个，已签到 {res['skipped']} 个"
        + (f"，失败 {res['fail']} 个" if res["fail"] > 0 else ""),
        kind,
    )
    return res


# -------------------- 3. 粉丝家园签到 --------------------
def parse_fans_badge_rids(html_text):
    """从 /member/cp/getFansBadgeList 返回的 HTML 提取所有粉丝牌房间号（去重保序）。"""
    text = str(html_text or "")
    rids = []
    seen = set()
    # 优先匹配表格行内的 data-fans-room / 链接 /<rid>
    for pat in (
        r'data-fans-room=["\'](\d+)["\']',
        r'href=["\']https?://(?:www\.)?douyu\.com/(\d{3,10})["\']',
        r'href=["\']/(\d{3,10})["\']',
    ):
        for m in re.finditer(pat, text):
            rid = m.group(1)
            if rid not in seen:
                seen.add(rid)
                rids.append(rid)
    return rids


def sign_fanshome(sess, log_fn=None):
    res = _mk_res("fanshome")
    page_html = sess.get_text("https://www.douyu.com/member/cp/getFansBadgeList")
    if not page_html:
        res["fail"] = 1
        _emit(res, log_fn, "【粉丝家园】获取粉丝牌列表失败", "warn")
        return res
    rids = parse_fans_badge_rids(page_html)
    if not rids:
        res["skipped"] = 1
        _emit(res, log_fn, "【粉丝家园】未检测到粉丝牌房间，已跳过", "dim")
        return res
    ctn = sess.ctn
    for rid in rids:
        r = sess.post_json(
            "https://www.douyu.com/japi/interactnc/web/fanshome/sign",
            data={"ctn": ctn, "rid": rid},
            headers={"Referer": f"https://www.douyu.com/{rid}"},
        )
        if isinstance(r, dict) and int(r.get("error", -1)) == 0:
            res["ok"] += 1
        elif isinstance(r, dict) and int(r.get("error", -1)) == 1006:
            # 1006 = 非房间粉丝用户，非故障，记 skipped
            res["skipped"] += 1
        else:
            res["fail"] += 1
    kind = "warn" if res["fail"] > 0 else ("win" if res["ok"] > 0 else "dim")
    _emit(
        res, log_fn,
        f"【粉丝家园】成功 {res['ok']} 个，跳过 {res['skipped']} 个"
        + (f"，失败 {res['fail']} 个" if res["fail"] > 0 else ""),
        kind,
    )
    return res


# -------------------- 活动中心配置（points 与 watchpoints 共享） --------------------
def fetch_gametask_config(sess, force=False):
    now = time.monotonic()
    if not force and _CONFIG_CACHE["data"] and (now - _CONFIG_CACHE["at"]) < _CONFIG_TTL_SEC:
        return _CONFIG_CACHE["data"]
    r = sess.get_json("https://www.douyu.com/wgapi/activity/gametask/config")
    data = r.get("data") if (isinstance(r, dict) and isinstance(r.get("data"), dict)) else None
    if data and (data.get("signAlias") or data.get("actAlias")):
        _CONFIG_CACHE["at"] = now
        _CONFIG_CACHE["data"] = data
    return data


def _in_period(cfg):
    if not isinstance(cfg, dict):
        return False, "拿不到活动配置"
    now = int(time.time())
    if cfg.get("startTime") and now < int(cfg["startTime"]):
        return False, "活动尚未开始"
    if cfg.get("endTime") and now > int(cfg["endTime"]):
        return False, "活动已结束"
    return True, ""


def _points_prize_text(cfg, offset):
    try:
        table = (cfg or {}).get("signPrize") or {}
        day = table.get(str(int(offset or 0) + 1)) or []
        return "、".join(f"{it.get('name', '奖励')}x{it.get('num', 1)}" for it in day)
    except Exception:
        return ""


# -------------------- 4. 活动中心签到领积分 --------------------
def sign_points(sess, log_fn=None):
    res = _mk_res("points")
    cfg = fetch_gametask_config(sess, force=True)
    if not cfg or not cfg.get("signAlias"):
        res["skipped"] = 1
        _emit(res, log_fn, "【积分签到】拿不到活动配置（可能活动已下线），已跳过", "dim")
        return res
    ok_p, why = _in_period(cfg)
    if not ok_p:
        res["skipped"] = 1
        _emit(res, log_fn, f"【积分签到】{why}，已跳过", "dim")
        return res

    sign_alias = str(cfg["signAlias"])
    st0 = sess.get_json(f"https://www.douyu.com/japi/carnivalApi/nc/sign/getStatus?signAlias={urllib.parse.quote(sign_alias)}")
    if not isinstance(st0, dict) or int(st0.get("error", -1)) != 0:
        res["fail"] = 1
        _emit(res, log_fn, f"【积分签到】状态查询失败：{_api_err_text(st0, '接口无响应')}", "warn")
        return res
    d = st0.get("data") or {}
    if int(d.get("todaySigned") or 0) != 0:
        res["skipped"] = 1
        _emit(res, log_fn, f"【积分签到】今日已签到（已连签 {d.get('signDays', '?')} 天）", "dim")
    else:
        csrf_tok = sess.ensure_cvl_csrf()
        cvl_hdr = {
            "Origin": "https://www.douyu.com",
            "Referer": "https://www.douyu.com/pages/ord-task-center",
        }
        r = sess.post_json(
            "https://www.douyu.com/japi/carnivalApi/sign/doSign",
            data={"csrfToken": csrf_tok, "signAlias": sign_alias, "useJiYan": "true"},
            headers=cvl_hdr,
        )
        # 回读服务端真实状态确认
        st1 = sess.get_json(f"https://www.douyu.com/japi/carnivalApi/nc/sign/getStatus?signAlias={urllib.parse.quote(sign_alias)}")
        d1 = st1.get("data") if (isinstance(st1, dict) and int(st1.get("error", -1)) == 0 and isinstance(st1.get("data"), dict)) else None
        if d1 and int(d1.get("todaySigned") or 0) != 0:
            d = d1
            prize = _points_prize_text(cfg, d1.get("todayOffset"))
            res["ok"] = 1
            _emit(res, log_fn, f"【积分签到】签到成功（已连签 {d1.get('signDays', '?')} 天）" + (f"，获得 {prize}" if prize else ""), "win")
        else:
            res["fail"] = 1
            _emit(res, log_fn, f"【积分签到】签到失败：{_api_err_text(r, '状态回读仍未签到')}", "warn")
            return res

    offset = d.get("todayOffset")
    if offset is None:
        return res
    csrf_tok = sess.ensure_cvl_csrf()
    bag = sess.post_json(
        "https://www.douyu.com/japi/carnivalApi/sign/takeBag",
        data={"csrfToken": csrf_tok, "signAlias": sign_alias, "offset": str(offset), "useJiYan": "true"},
        headers={
            "Origin": "https://www.douyu.com",
            "Referer": "https://www.douyu.com/pages/ord-task-center",
        },
    )
    if isinstance(bag, dict) and int(bag.get("error", -1)) == 0:
        res["ok"] += 1
        _emit(res, log_fn, "【积分签到】签到礼包已领取", "win")
    elif isinstance(bag, dict) and int(bag.get("error", -1)) in SIGN_POINTS_BENIGN_CODES:
        _emit(res, log_fn, "【积分签到】今日没有新的签到礼包", "dim")
    else:
        _emit(res, log_fn, f"【积分签到】礼包领取失败：{_api_err_text(bag, '接口无响应')}", "warn")
    return res


# -------------------- 5. 看直播领积分 --------------------
def sign_watchpoints(sess, log_fn=None):
    res = _mk_res("watchpoints")
    cfg = fetch_gametask_config(sess, force=False)
    if not cfg or not cfg.get("actAlias"):
        res["skipped"] = 1
        _emit(res, log_fn, "【看播积分】拿不到活动配置，已跳过", "dim")
        return res
    ok_p, why = _in_period(cfg)
    if not ok_p:
        res["skipped"] = 1
        _emit(res, log_fn, f"【看播积分】{why}，已跳过", "dim")
        return res

    act_alias = str(cfg["actAlias"])
    ctn = sess.ctn
    st = sess.post_json(
        "https://www.douyu.com/wgapi/activitync/gametask/viewStatus",
        data={"ctn": ctn, "actAlias": act_alias},
    )
    if _is_login_error(st):
        res["fail"] = 1
        _emit(res, log_fn, "【看播积分】未登录，跳过领取", "warn")
        return res
    data = st.get("data") if isinstance(st, dict) else None
    tlist = data.get("taskList") if isinstance(data, dict) else None
    if not isinstance(tlist, dict) or not tlist:
        res["skipped"] = 1
        _emit(res, log_fn, "【看播积分】暂无可查询的看播档位", "dim")
        return res

    start_time = str(data.get("startTime") or "")
    claimable = [str(tid) for tid, info in tlist.items() if isinstance(info, dict) and int(info.get("status") or 0) == WATCH_STATUS_WATCHED]
    claimed_cnt = sum(1 for info in tlist.values() if isinstance(info, dict) and int(info.get("status") or 0) == WATCH_STATUS_CLAIMED)
    if not claimable:
        res["skipped"] = 1
        _emit(res, log_fn, f"【看播积分】暂无可领档位（已领 {claimed_cnt}/{len(tlist)} 档）", "dim")
        return res

    got = 0
    for tid in claimable[:WATCH_MAX_CLAIMS_PER_RUN]:
        r = sess.post_json(
            "https://www.douyu.com/wgapi/activitync/gametask/takeGift",
            data={"ctn": ctn, "id": tid, "actAlias": act_alias, "startTime": start_time},
        )
        if isinstance(r, dict) and int(r.get("error", -1)) == 0:
            got += 1
        else:
            res["fail"] += 1
    if got > 0:
        # 回读确认
        st2 = sess.post_json(
            "https://www.douyu.com/wgapi/activitync/gametask/viewStatus",
            data={"ctn": ctn, "actAlias": act_alias},
        )
        tlist2 = (st2.get("data") or {}).get("taskList") if isinstance(st2, dict) else None
        done_now = sum(1 for info in (tlist2 or {}).values() if isinstance(info, dict) and int(info.get("status") or 0) == WATCH_STATUS_CLAIMED)
        res["ok"] = got
        _emit(res, log_fn, f"【看播积分】已领取 {got} 档积分（当前已领 {done_now}/{len(tlist)} 档）", "win")
    elif res["fail"] > 0:
        _emit(res, log_fn, f"【看播积分】{res['fail']} 档领取失败", "warn")
    return res


# -------------------- 6. 星推日常任务 --------------------
def sign_stardiscover(sess, rid=84452, allow_follow=False, pending_rids=None,
                      save_pending_fn=None, log_fn=None):
    res = _mk_res("stardiscover")
    query_rid = str(rid or "9999")
    csrf = sess.ensure_post_csrf()
    ctn = sess.ctn or "1"

    def _report(r_id, t_type):
        return sess.post_json(
            "https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/user/task/report",
            data={"ctn": ctn, "type": str(t_type), "rid": str(r_id)},
            headers={"dy-csrf-token": csrf},
        )

    def _follow(r_id):
        return sess.post_json(
            "https://www.douyu.com/wgapi/livenc/liveweb/follow/add",
            data={"rid": str(r_id), "ctn": sess.ctn},
        )

    def _unfollow(r_id):
        return sess.post_json(
            "https://www.douyu.com/wgapi/livenc/liveweb/follow/rm",
            data={"rid": str(r_id), "ctn": sess.ctn},
        )

    pending = [str(x) for x in (pending_rids or []) if str(x).strip()]
    owned = set(pending)

    def _persist_pending():
        if callable(save_pending_fn):
            try:
                save_pending_fn(sorted(owned))
            except Exception:
                pass

    def _try_unfollow(target_rid):
        if target_rid not in owned:
            return False
        for _ in range(STAR_UNFOLLOW_ATTEMPTS):
            rm = _unfollow(target_rid)
            if isinstance(rm, dict) and (int(rm.get("error", -1)) == 0 or int(rm.get("code", -1)) == 0):
                owned.discard(target_rid)
                _persist_pending()
                return True
            time.sleep(0.4)
        return False

    # (0) 先行补偿上次残留未取关白名单
    if pending:
        cleaned = sum(1 for x in list(pending) if _try_unfollow(x))
        _emit(res, log_fn, f"【星推关注】已补偿取关上次残留 {cleaned}/{len(pending)} 个主播", "win" if cleaned == len(pending) else "warn")

    # (1) 任务6：每日活动页打卡
    r6 = _report(query_rid, 6)
    if isinstance(r6, dict) and int(r6.get("error", -1)) == 0:
        res["ok"] += 1
        _emit(res, log_fn, "【星推任务】已完成每日活动页打卡 (+10金币)", "win")
    else:
        res["fail"] += 1
        _emit(res, log_fn, f"【星推任务】活动页打卡未成功：{_api_err_text(r6, '接口无响应')}", "warn")

    # (2) 拉取星推榜单
    rank_res = sess.get_json(f"https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/rank/info?rid={query_rid}&type=5&track=3")
    rank_items = ((rank_res or {}).get("data") or {}).get("rankItemList") if isinstance(rank_res, dict) else None
    star_rids = [str(it.get("rid") or it.get("rId") or "") for it in (rank_items or []) if (it.get("rid") or it.get("rId"))]

    # (3) 任务5：3 个星推直播间打卡
    sign_rids = star_rids[:3]
    s5_ok = 0
    s5_skip = 0
    s5_fail = 0
    for srid in sign_rids:
        r5 = _report(srid, 5)
        if isinstance(r5, dict) and int(r5.get("error", -1)) == 0:
            s5_ok += 1
        elif isinstance(r5, dict) and any(w in str(r5.get("msg") or "") for w in ("已", "完成", "重复")):
            s5_skip += 1
        else:
            s5_fail += 1
        time.sleep(0.2)
    if sign_rids:
        res["ok"] += s5_ok
        res["skipped"] += s5_skip
        res["fail"] += s5_fail
        msg5 = f"【星推签到】完成 {s5_ok} 个" + (f"，已打卡 {s5_skip} 个" if s5_skip else "") + (f"，失败 {s5_fail} 个" if s5_fail else "") + f"（共 {len(sign_rids)} 个）"
        _emit(
            res, log_fn, msg5,
            "win" if (s5_fail == 0 and s5_ok > 0) else ("dim" if s5_fail == 0 else "warn"),
        )
    else:
        res["skipped"] += 1
        _emit(res, log_fn, "【星推签到】榜单为空（活动可能未开），跳过直播间打卡", "dim")

    # (4) 任务7：口令弹幕默认安全跳过
    res["skipped"] += 1
    _emit(res, log_fn, "【星推弹幕】纯 HTTP 模式已默认安全跳过（避免打扰主播）", "dim")

    # (5) 任务4：关注 5 名新主播（先拉既有关注白名单，绝不误取关用户原本关注的主播）
    if not allow_follow:
        _emit(res, log_fn, "【星推关注】已关闭（可在设置 → 每日签到中开启）", "dim")
    else:
        task_res = sess.get_json(f"https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/user/task/list?rid={query_rid}")
        tlist = ((task_res or {}).get("data") or {}).get("taskList") if isinstance(task_res, dict) else None
        t4 = next((t for t in (tlist or []) if int(t.get("type") or 0) == 4), None)
        completed = int((t4 or {}).get("curCompleteNum") or 0)
        target = 5
        if completed >= target:
            _emit(res, log_fn, f"【星推关注】今日关注任务已达成 ({completed}/{target})", "dim")
        else:
            existing_follows = set()
            follow_list_res = sess.get_json("https://www.douyu.com/wgapi/livenc/liveweb/follow/list?page=1428")
            fl_data = ((follow_list_res or {}).get("data") or {}).get("list") if isinstance(follow_list_res, dict) else None
            for it in (fl_data or []):
                fr = str((it or {}).get("room_id") or "").strip()
                if fr:
                    existing_follows.add(fr)

            processed = {query_rid}
            cand_queue = [r for r in star_rids if r and r not in existing_follows and r not in processed and r not in owned]
            src_idx = 0

            def _pull_more_candidates():
                nonlocal src_idx
                src_rid = star_rids[src_idx] if src_idx < len(star_rids) else query_rid
                src_idx += 1
                intro_res = sess.get_json(f"https://www.douyu.com/japi/livebiznc/web/anchorstardiscover/user/task/follow/introduce?rid={src_rid}")
                intro_list = ((intro_res or {}).get("data") or {}).get("list") if isinstance(intro_res, dict) else None
                for it in (intro_list or []):
                    cr = str((it or {}).get("rid") or (it or {}).get("rId") or "").strip()
                    if cr and cr not in existing_follows and cr not in processed and cr not in owned and cr not in cand_queue:
                        cand_queue.append(cr)

            _pull_more_candidates()
            followed_now = []
            follow_fail = 0
            attempts = 0
            while completed < target and attempts < 25:
                attempts += 1
                if not cand_queue:
                    if src_idx < len(star_rids) + 3:
                        _pull_more_candidates()
                    if not cand_queue:
                        break
                cand = cand_queue.pop(0)
                if not cand or cand in processed or cand in existing_follows or cand in owned:
                    continue
                processed.add(cand)
                fa = _follow(cand)
                err_code = None
                if isinstance(fa, dict):
                    if fa.get("error") is not None:
                        err_code = int(fa.get("error"))
                    elif fa.get("code") is not None:
                        err_code = int(fa.get("code"))
                if err_code == 0:
                    owned.add(cand)
                    _persist_pending()
                    followed_now.append(cand)
                    completed += 1
                    res["ok"] += 1
                elif err_code == 1:
                    # 1 = 早已关注，加入白名单保护，绝不取关
                    existing_follows.add(cand)
                else:
                    follow_fail += 1
                time.sleep(0.35)

            if followed_now:
                time.sleep(0.6)
                unfollowed = sum(1 for x in followed_now if _try_unfollow(x))
                if unfollowed < len(followed_now):
                    res["fail"] += (len(followed_now) - unfollowed)
                    _emit(res, log_fn, f"【星推关注】已关注 {len(followed_now)} 位，取关成功 {unfollowed}/{len(followed_now)}，其余已记入待取关白名单", "warn")
                else:
                    _emit(res, log_fn, f"【星推关注】已完成关注并全部安全取关 ({unfollowed}/{len(followed_now)})", "win")
            elif follow_fail > 0:
                res["fail"] += follow_fail
                _emit(res, log_fn, f"【星推关注】关注失败 {follow_fail} 次（当前进度 {completed}/{target}）", "warn")
            else:
                _emit(res, log_fn, f"【星推关注】暂无可新增关注候选主播（当前进度 {completed}/{target}）", "dim")

    # (6) 互动积分任务上报 (type=1，前 3 个星推直播间)
    act_rids = star_rids[:3]
    act_ok = 0
    act_fail = 0
    for srid in act_rids:
        r1 = _report(srid, 1)
        if isinstance(r1, dict) and int(r1.get("error", -1)) == 0:
            act_ok += 1
        else:
            act_fail += 1
        time.sleep(0.15)
    if act_rids:
        res["ok"] += act_ok
        res["fail"] += act_fail
        _emit(
            res, log_fn,
            f"【星推互动】完成 {act_ok} 个" + (f"，失败 {act_fail} 个" if act_fail else "") + f"（共 {len(act_rids)} 个）",
            "win" if act_fail == 0 else "warn",
        )
    return res


def sign_leveltask(sess, rid=84452, log_fn=None):
    """7. 个人等级任务自动领取（对齐 DouyuEx-RL LevelTask.js）。"""
    res = _mk_res("leveltask")
    query_rid = str(int(rid)) if str(rid or "").isdigit() and int(rid) > 0 else "84452"
    detail = sess.get_json(f"https://www.douyu.com/japi/interactnc/web/userLevel/userLevelDetail?rid={query_rid}")
    task_ids = ((detail or {}).get("data") or {}).get("taskIds") if isinstance(detail, dict) else None
    if not isinstance(task_ids, list) or not task_ids:
        res["skipped"] = 1
        _emit(res, log_fn, "【等级任务】暂未获取到任务列表，已跳过", "dim")
        return res
    ids_str = ",".join(str(x) for x in task_ids if str(x).strip())
    if not ids_str:
        res["skipped"] = 1
        _emit(res, log_fn, "【等级任务】任务列表为空，已跳过", "dim")
        return res
    status_res = sess.get_json(f"https://www.douyu.com/japi/tasksys/userLevelTask/getTaskStatus?taskIds={ids_str}")
    tlist = ((status_res or {}).get("data") or {}).get("list") if isinstance(status_res, dict) else None
    if not isinstance(tlist, list):
        res["fail"] = 1
        _emit(res, log_fn, f"【等级任务】获取任务状态失败：{_api_err_text(status_res, '接口无响应')}", "warn")
        return res

    claimable = [
        t for t in tlist
        if isinstance(t, dict) and int(t.get("taskStatus") or 0) == 1 and int(t.get("prizeStatus") or 0) == 0
    ]
    if not claimable:
        res["skipped"] = 1
        _emit(res, log_fn, f"【等级任务】暂无可领取的等级任务奖励（共检查 {len(tlist)} 项）", "dim")
        return res

    ctn = sess.ctn
    prize_texts = []
    for t in claimable:
        tid = t.get("taskId")
        tname = str(t.get("name") or tid)
        ret = sess.post_json(
            "https://www.douyu.com/japi/tasksys/userLevelTask/getPrize",
            data={"ctn": ctn, "taskIds": str(tid), "roomId": query_rid},
            headers={"Referer": f"https://www.douyu.com/{query_rid}"},
        )
        plist = ((ret or {}).get("data") or {}).get("list") if isinstance(ret, dict) else None
        if isinstance(ret, dict) and int(ret.get("error", -1)) == 0 and isinstance(plist, list):
            res["ok"] += 1
            for p in plist:
                if isinstance(p, dict):
                    prize_texts.append(f"{p.get('name', '奖励')}×{p.get('num', 1)}")
        else:
            res["fail"] += 1
            _emit(res, log_fn, f"【等级任务】{tname} 领取失败：{_api_err_text(ret, '接口无响应')}", "warn")
        time.sleep(0.2)

    if res["ok"] > 0:
        detail_txt = f"（{'、'.join(prize_texts[:6])}）" if prize_texts else ""
        _emit(res, log_fn, f"【等级任务】成功领取 {res['ok']} 项{detail_txt}", "win")
    return res


def run_daily_sign(cookie_header, opts=None, rid=84452, allow_follow=False,
                   pending_rids=None, save_pending_fn=None, log_fn=None):
    """按配置顺序执行选中的 6 大签到模块，返回汇总报告 dict。"""
    if not cookie_header or "acf_uid=" not in str(cookie_header):
        return {
            "ok": False,
            "message": "缺少斗鱼登录 Cookie，请先扫码登录或启动一次挂机刷新登录态",
            "total_ok": 0,
            "total_fail": 0,
            "total_skipped": 0,
            "results": [],
        }
    enabled_opts = dict(opts or {k: True for k in SIGN_KEYS})
    sess = _SignSession(cookie_header)
    results = []
    for key in SIGN_KEYS:
        if not enabled_opts.get(key):
            continue
        try:
            if key == "client":
                r = sign_client(sess, log_fn=log_fn)
            elif key == "yuba":
                r = sign_yuba(sess, log_fn=log_fn)
            elif key == "fanshome":
                r = sign_fanshome(sess, log_fn=log_fn)
            elif key == "points":
                r = sign_points(sess, log_fn=log_fn)
            elif key == "watchpoints":
                r = sign_watchpoints(sess, log_fn=log_fn)
            elif key == "stardiscover":
                r = sign_stardiscover(
                    sess, rid=rid, allow_follow=bool(allow_follow),
                    pending_rids=pending_rids, save_pending_fn=save_pending_fn, log_fn=log_fn,
                )
            elif key == "leveltask":
                r = sign_leveltask(sess, rid=rid, log_fn=log_fn)
            else:
                continue
        except Exception as e:
            r = _mk_res(key)
            r["fail"] = 1
            _emit(r, log_fn, f"【{SIGN_LABELS.get(key, key)}】执行异常: {e}", "warn")
        results.append(r)

    total_ok = sum(r["ok"] for r in results)
    total_fail = sum(r["fail"] for r in results)
    total_skipped = sum(r["skipped"] for r in results)
    summary = f"签到完成：成功 {total_ok}，跳过 {total_skipped}" + (f"，失败 {total_fail}" if total_fail > 0 else "")
    return {
        "ok": total_fail == 0,
        "message": summary,
        "total_ok": total_ok,
        "total_fail": total_fail,
        "total_skipped": total_skipped,
        "results": results,
    }


def get_early_sign_minute(uid, date_str):
    """返回指定账号在当天 00:05~00:45 之间的确定性随机分钟（重启不漂移）。"""
    import hashlib
    seed = f"{str(uid or '').strip()}:{str(date_str or '').strip()}:mk_early_sign".encode("utf-8")
    digest = hashlib.sha256(seed).digest()
    return 5 + (int.from_bytes(digest[:4], "big") % 41)


def get_late_watchpoints_minute(uid, date_str):
    """返回指定账号在当天 22:00~22:59 之间的确定性随机分钟（重启不漂移）。"""
    import hashlib
    seed = f"{str(uid or '').strip()}:{str(date_str or '').strip()}:mk_late_watchpoints".encode("utf-8")
    digest = hashlib.sha256(seed).digest()
    return int.from_bytes(digest[:4], "big") % 60


def build_sign_summary(res, date_str):
    """将 run_daily_sign 返回值转为可持久化与合并推送的摘要 dict。"""
    if not isinstance(res, dict):
        return {}
    ok = int(res.get("total_ok") or 0)
    skip = int(res.get("total_skipped") or 0)
    fail = int(res.get("total_fail") or 0)
    parts = [f"{ok} 成功", f"{skip} 跳过"]
    if fail > 0:
        parts.append(f"{fail} 失败")
    detail_items = []
    for r in (res.get("results") or []):
        lbl = SIGN_LABELS.get(r.get("key"), str(r.get("key") or ""))
        if r.get("fail", 0) > 0:
            detail_items.append(f"{lbl}失败")
        elif r.get("ok", 0) > 0:
            detail_items.append(f"{lbl}成功")
        else:
            detail_items.append(f"{lbl}跳过")
    return {
        "date": str(date_str or "").strip(),
        "ok": ok,
        "skip": skip,
        "fail": fail,
        "summary": " · ".join(parts),
        "detail": " / ".join(detail_items),
    }


def decide_auto_sign_action(uid, now, state, *, sign_enabled, has_login, sign_last_date,
                            watchpoints_enabled, watchpoints_last_date, mono_now=None):
    """共享自动签到状态机（desktop_app 与 server_cli --daemon 共用，避免双份逻辑漂移）。
    返回 (mode, late_log_msg):
      - mode: None | "full" | "watchpoints_late"
      - late_log_msg: 当日首次排期晚补时的提示文案（否则 None）
    """
    if not sign_enabled or not has_login:
        return None, None
    uk = str(uid or "").strip()
    if not uk or uk == "default":
        return None, None
    today_key = now.strftime("%Y-%m-%d")
    if state.get("retry_date") != today_key or state.get("retry_uid") != uk:
        state["retry_date"] = today_key
        state["retry_uid"] = uk
        state["retry_count"] = 0
        state["next_retry_ts"] = 0.0
        state["late_retry_count"] = 0
        state["late_next_retry_ts"] = 0.0

    cur_mono = time.monotonic() if mono_now is None else float(mono_now)
    # 1) 早签分支：当天尚未全成功时，到达 00:05~00:45 随机分钟（或启动已过该时间）后触发全量签到
    if str(sign_last_date or "").strip() != today_key:
        early_min = get_early_sign_minute(uk, today_key)
        log_msg = None
        early_log_key = ("early", uk, today_key)
        if now.hour == 0 and now.minute < early_min:
            if state.get("early_logged_key") != early_log_key:
                state["early_logged_key"] = early_log_key
                log_msg = f"今日自动早签已排期：00:{early_min:02d} 随机执行"
            return None, log_msg
        retries = int(state.get("retry_count") or 0)
        next_ts = float(state.get("next_retry_ts") or 0.0)
        if retries == 0 or (retries <= 2 and cur_mono >= next_ts):
            return "full", None
        return None, None

    # 2) 晚补分支：22:00~22:59 随机分钟静默补领观播积分 watchpoints（绝不推送）
    if not watchpoints_enabled or str(watchpoints_last_date or "").strip() == today_key:
        return None, None
    target_min = get_late_watchpoints_minute(uk, today_key)
    log_msg = None
    log_key = (uk, today_key)
    if state.get("late_logged_key") != log_key and now.hour < 23:
        state["late_logged_key"] = log_key
        log_msg = f"今日观播积分晚补已排期：22:{target_min:02d} 随机静默执行（不推送）"
    if now.hour > 22 or (now.hour == 22 and now.minute >= target_min):
        l_retries = int(state.get("late_retry_count") or 0)
        l_next = float(state.get("late_next_retry_ts") or 0.0)
        if l_retries == 0 or (l_retries <= 2 and cur_mono >= l_next):
            return "watchpoints_late", log_msg
    return None, log_msg


def record_auto_sign_outcome(uid, today_key, hour, mode, res, state, *, auto=True,
                             save_summary_fn=None, save_sign_date_fn=None,
                             save_watchpoints_date_fn=None, mono_now=None):
    """统一处理自动签到结果落账与重试冷却。
    修复反例：
      1) 即使 results 为空（如缺 Cookie 提前返回），只要失败也必须递增 retry_count 并进入 30 分钟冷却。
      2) 晚补模式（watchpoints_late）遇空结果/异常同样进入 30 分钟冷却，避免 22:xx~23:59 无限空转。
    返回 (fail_cnt, retry_msg)。
    """
    uk = str(uid or "").strip()
    if uk == "default":
        uk = ""
    has_results = bool(isinstance(res, dict) and res.get("results"))
    if mode == "watchpoints_late":
        if has_results:
            if uk and save_watchpoints_date_fn is not None:
                save_watchpoints_date_fn(uk, today_key)
            state["late_retry_count"] = 0
            state["late_next_retry_ts"] = 0.0
            return int((res or {}).get("total_fail") or 0), None
        if auto:
            cur_mono = time.monotonic() if mono_now is None else float(mono_now)
            state["retry_date"] = today_key
            if uk:
                state["retry_uid"] = uk
            lcnt = int(state.get("late_retry_count") or 0) + 1
            state["late_retry_count"] = lcnt
            state["late_next_retry_ts"] = cur_mono + 1800.0
            if lcnt <= 2:
                return 1, f"晚间观播积分补领失败（无结果/登录态缺失），将在 30 分钟后静默重试（第 {lcnt}/2 次）"
            return 1, "晚间观播积分补领连续失败，今日不再自动重试"
        return 1, None
    ok = bool(isinstance(res, dict) and res.get("ok") and has_results)
    fail_cnt = int((res or {}).get("total_fail") or 0)
    if not has_results and not ok:
        fail_cnt = max(fail_cnt, 1)

    if uk and has_results and save_summary_fn is not None:
        save_summary_fn(uk, build_sign_summary(res, today_key))

    if ok:
        if uk and save_sign_date_fn is not None:
            save_sign_date_fn(uk, today_key)
        state["retry_count"] = 0
        state["next_retry_ts"] = 0.0
        if int(hour) >= 22 and uk and save_watchpoints_date_fn is not None:
            save_watchpoints_date_fn(uk, today_key)
        return 0, None

    if auto:
        cur_mono = time.monotonic() if mono_now is None else float(mono_now)
        state["retry_date"] = today_key
        cnt = int(state.get("retry_count") or 0) + 1
        state["retry_count"] = cnt
        state["next_retry_ts"] = cur_mono + 1800.0
        if cnt <= 2:
            return fail_cnt, f"检测到 {fail_cnt} 项失败（或登录态缺失），将在 30 分钟后自动重试（第 {cnt}/2 次）"
        return fail_cnt, f"连续重试后仍有 {fail_cnt} 项失败，今日不再自动重试"
    return fail_cnt, None
