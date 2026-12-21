# -*- coding: utf-8 -*-
"""消息通知封装（支持 Server酱微信 / Qmsg酱 QQ，纯标准库 urllib 兜底）。

- Server酱：优先使用官方 serverchan-sdk（兼容 Turbo / SC3 / Max），未安装时回退 urllib。
- Qmsg酱 v3.0：POST https://qmsg.zendee.cn/v3/send/{key}（form: msg, optional group），
  自动将 Markdown 转为纯文本并限制在 1800 字符内；每日 500 条，限流 1 条/3 秒。
"""
import datetime
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
_ENV_LOADED = False


def _load_dotenv_once():
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    env_path = os.path.join(ROOT, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


def get_provider():
    try:
        import storage
        return storage.get_saved_notify_provider()
    except Exception:
        return "serverchan"


def get_sendkey():
    try:
        import storage
        cfg_sk = storage.get_saved_notify_sendkey()
        if cfg_sk:
            return cfg_sk
    except Exception:
        pass
    _load_dotenv_once()
    return str(os.environ.get("SERVERCHAN_SENDKEY") or "").strip()


def get_qmsg_key():
    try:
        import storage
        cfg_k = storage.get_saved_notify_qmsg_key()
        if cfg_k:
            return cfg_k
    except Exception:
        pass
    _load_dotenv_once()
    return str(os.environ.get("QMSG_KEY") or "").strip()


def get_qmsg_group():
    try:
        import storage
        cfg_g = storage.get_saved_notify_qmsg_group()
        if cfg_g:
            return cfg_g
    except Exception:
        pass
    _load_dotenv_once()
    return str(os.environ.get("QMSG_GROUP") or "").strip()


def get_pushplus_token():
    try:
        import storage
        cfg_t = storage.get_saved_notify_pushplus_token()
        if cfg_t:
            return cfg_t
    except Exception:
        pass
    _load_dotenv_once()
    return str(os.environ.get("PUSHPLUS_TOKEN") or "").strip()


def get_pushplus_channel():
    try:
        import storage
        return storage.get_saved_notify_pushplus_channel()
    except Exception:
        pass
    _load_dotenv_once()
    return str(os.environ.get("PUSHPLUS_CHANNEL") or "cmcc").strip() or "cmcc"


def should_notify(event="complete"):
    try:
        import storage
        if not storage.get_saved_notify_enabled():
            return False
        if event == "complete":
            return bool(storage.get_saved_notify_on_complete())
        if event == "error":
            return bool(storage.get_saved_notify_on_error())
    except Exception:
        pass
    return True


def resolve_endpoint(sendkey):
    """按官方规则根据 SendKey 前缀路由 Turbo / SC3 / Max 网关"""
    sk = str(sendkey or "").strip()
    if sk.startswith("scx-"):
        m = re.match(r"^scx-([1-9][0-9]{0,19})-", sk)
        if not m:
            raise ValueError("Invalid Max SendKey format (expected scx-<uid>-...)")
        return f"https://{m.group(1)}.max.ft07.com/{sk}.send"
    if sk.startswith("sctp"):
        m = re.match(r"^sctp(\d+)t", sk)
        if not m:
            raise ValueError("Invalid SC3 SendKey format (expected sctp<uid>t...)")
        return f"https://{m.group(1)}.push.ft07.com/{sk}.send"
    return f"https://sctapi.ftqq.com/{sk}.send"


def _send_via_urllib(sendkey, title, desp="", options=None, timeout=10):
    url = resolve_endpoint(sendkey)
    payload = {"title": title, "desp": desp}
    if options:
        payload.update(options)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json;charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return json.loads(raw)
        except Exception:
            return {"success": False, "code": e.code, "message": raw or str(e)}


def format_markdown_report(heading, summary="", fields=None, rewards=None, error_text=""):
    """生成适合手机微信（Server酱）渲染的简洁 Markdown 正文。"""
    lines = [f"### {heading}", ""]
    if summary:
        lines.extend([f"> {summary}", ""])
    rows = [(k, v) for k, v in (fields or []) if v not in (None, "")]
    if rows:
        lines.extend(["| 项目 | 内容 |", "| :--- | :--- |"])
        for k, v in rows:
            val = str(v).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {k} | {val} |")
        lines.append("")
    if isinstance(rewards, dict):
        pos = [(k, v) for k, v in rewards.items() if isinstance(v, (int, float)) and v > 0]
        if pos:
            lines.append("#### 今日累计收益")
            for k, v in pos:
                fmt_v = f"{int(v):,}" if float(v).is_integer() else f"{float(v):,.2f}".rstrip("0").rstrip(".")
                lines.append(f"- {k}：**+{fmt_v}**")
            lines.append("")
    if error_text:
        err = str(error_text).strip().replace("```", "'''")[:1200]
        lines.extend(["#### 异常详情", "```text", err, "```", ""])
    return "\n".join(lines).strip()


_RE_MD_SEP = re.compile(r"^\|[\s:\-\|]+\|$")
_RE_MD_HDR = re.compile(r"^#{1,6}\s+")
_RE_MD_QUOTE = re.compile(r"^>\s*")


def markdown_to_plain(md_text, max_len=1800):
    """将 Markdown 通知正文转换为适合 QQ（Qmsg酱）阅读的纯文本，并限制在 max_len 字符内。"""
    if max_len <= 0:
        return ""
    out = []
    in_code = False
    for raw in str(md_text or "").splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            out.append(line)
            continue
        s = line.strip()
        if not s:
            if out and out[-1] != "":
                out.append("")
            continue
        if _RE_MD_SEP.match(s):
            continue
        if s[0] == "|" and s[-1] == "|":
            cells = [c.strip().replace("\\|", "|") for c in s[1:-1].split("|")]
            if len(cells) == 2 and cells[0] == "项目" and cells[1] == "内容":
                continue
            s = "：".join(cells)
        else:
            s = _RE_MD_QUOTE.sub("", _RE_MD_HDR.sub("", s))
        if "**" in s:
            s = s.replace("**", "")
        if "`" in s:
            s = s.replace("`", "")
        out.append(s)
    text = "\n".join(out).strip()
    if len(text) > max_len:
        return "…" if max_len == 1 else (text[: max_len - 1].rstrip() + "…")
    return text


_QMSG_LOCK = threading.Lock()
_QMSG_LAST_SEND_TS = 0.0
_QMSG_MIN_INTERVAL_SEC = 3.1


def _qmsg_throttle_wait():
    """Qmsg v3.0 限制同一 Key 每 3 秒最多 1 次，串行等待避免连续报错丢通知。"""
    global _QMSG_LAST_SEND_TS
    with _QMSG_LOCK:
        now = time.monotonic()
        wait_s = _QMSG_MIN_INTERVAL_SEC - (now - _QMSG_LAST_SEND_TS)
        if _QMSG_LAST_SEND_TS > 0 and wait_s > 0:
            time.sleep(wait_s)
        _QMSG_LAST_SEND_TS = time.monotonic()


def _send_qmsg(key, msg, group="", timeout=10):
    _qmsg_throttle_wait()
    url = f"https://qmsg.zendee.cn/v3/send/{urllib.parse.quote(str(key).strip(), safe='')}"
    form = {"msg": str(msg)[:1800]}
    grp = str(group or "").strip()
    if grp:
        form["group"] = grp
    data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return json.loads(raw)
        except Exception:
            return {"success": False, "code": e.code, "message": raw or str(e)}


def _send_pushplus(token, title, content, channel="cmcc", template="txt", timeout=10):
    url = "https://www.pushplus.plus/send"
    payload = {
        "token": str(token).strip(),
        "title": str(title),
        "content": str(content),
        "template": str(template or "txt"),
        "channel": str(channel or "cmcc"),
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return json.loads(raw)
        except Exception:
            return {"code": e.code, "msg": raw or str(e)}


def send_wechat(title, desp="", options=None, sendkey=None, log_fn=None, event=None, force=False,
                provider=None, qmsg_key=None, qmsg_group=None, pushplus_token=None, pushplus_channel=None):
    """按当前推送渠道发送通知（Server酱微信 / Qmsg酱 QQ / PushPlus ClawBot）；未配置或开关关闭时静默跳过，永不抛出异常。"""
    if not force and event and not should_notify(event):
        return {"ok": False, "skipped": True, "message": f"已关闭 {event} 通知"}
    prov = str(provider if provider is not None else get_provider()).strip().lower()
    if prov not in ("serverchan", "qmsg", "pushplus"):
        prov = "serverchan"
    clean_title = re.sub(r"[\r\n]+", " ", str(title or "MagicKnightBot 通知")).strip()[:120] or "MagicKnightBot 通知"
    clean_desp = str(desp or "")

    if prov == "pushplus":
        tok = str(pushplus_token if pushplus_token is not None else get_pushplus_token()).strip()
        ch = str(pushplus_channel if pushplus_channel is not None else get_pushplus_channel()).strip() or "cmcc"
        if not tok or "xxxx" in tok:
            return {"ok": False, "skipped": True, "provider": "pushplus", "message": "未配置 PushPlus Token（PUSHPLUS_TOKEN）"}
        # 官方文档建议 cmcc（中国移动新消息 ClawBot）与 clawbot（微信 ClawBot）均使用 txt 模板以展示完整正文
        ch_low = ch.lower()
        use_txt = ch_low in ("cmcc", "clawbot") or "clawbot" in ch_low
        tpl = "txt" if use_txt else "markdown"
        body = markdown_to_plain(clean_desp, max_len=3000) if use_txt else clean_desp
        if not body:
            body = clean_title
        try:
            res = _send_pushplus(tok, clean_title, body, channel=ch, template=tpl)
            ok = isinstance(res, dict) and int(res.get("code", -1)) == 200
            if not ok and log_fn:
                log_fn(f"[PushPlus] 推送失败: {res}")
            msg = ""
            if isinstance(res, dict):
                msg = str(res.get("msg") or "").strip()
                detail = res.get("data")
                if not ok and isinstance(detail, str) and detail.strip() and detail.strip() not in msg:
                    msg = f"{msg}：{detail.strip()}" if msg else detail.strip()
            return {
                "ok": ok, "skipped": False, "provider": "pushplus",
                "response": res, "message": msg,
            }
        except Exception as e:
            if log_fn:
                log_fn(f"[PushPlus] 推送异常: {e}")
            return {"ok": False, "skipped": False, "provider": "pushplus", "message": str(e)}

    if prov == "qmsg":
        qk = str(qmsg_key if qmsg_key is not None else get_qmsg_key()).strip()
        qg = str(qmsg_group if qmsg_group is not None else get_qmsg_group()).strip()
        if not qk or "xxxx" in qk:
            return {"ok": False, "skipped": True, "message": "未配置 Qmsg API Key（QMSG_KEY）"}
        body_plain = markdown_to_plain(clean_desp, max_len=1800)
        if not body_plain:
            body_plain = clean_title
        try:
            res = _send_qmsg(qk, body_plain, group=qg)
            ok = isinstance(res, dict) and (bool(res.get("success")) or int(res.get("code", -1)) == 0)
            if not ok and log_fn:
                log_fn(f"[Qmsg酱] 推送失败: {res}")
            return {"ok": ok, "skipped": False, "provider": "qmsg", "response": res, "message": (res.get("message") if isinstance(res, dict) else "")}
        except Exception as e:
            if log_fn:
                log_fn(f"[Qmsg酱] 推送异常: {e}")
            return {"ok": False, "skipped": False, "provider": "qmsg", "message": str(e)}

    sk = str(sendkey if sendkey is not None else get_sendkey()).strip()
    if not sk or "xxxx" in sk:
        return {"ok": False, "skipped": True, "message": "未配置 SERVERCHAN_SENDKEY"}
    opts = dict(options) if options else {}
    try:
        try:
            from serverchan_sdk import sc_send
            res = sc_send(sendkey=sk, title=clean_title, desp=clean_desp, options=opts)
        except ImportError:
            res = _send_via_urllib(sk, clean_title, clean_desp, options=opts)
        ok = isinstance(res, dict) and int(res.get("code", -1)) == 0
        if not ok and log_fn:
            log_fn(f"[Server酱] 推送失败: {res}")
        return {"ok": ok, "skipped": False, "provider": "serverchan", "response": res}
    except Exception as e:
        if log_fn:
            log_fn(f"[Server酱] 推送异常: {e}")
        return {"ok": False, "skipped": False, "provider": "serverchan", "message": str(e)}


if __name__ == "__main__":
    if "--test" in sys.argv:
        r = send_wechat(
            "魔法骑士 · Server酱推送测试",
            "这是一条测试通知。\n\n如果你在微信里收到此消息，说明 **Server酱** 已成功接入！",
            options={"short": "魔法骑士推送测试成功"},
        )
        print(json.dumps(r, ensure_ascii=False, indent=2))
        sys.exit(0 if r.get("ok") else 1)
    print("用法: python notifier.py --test")
