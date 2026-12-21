# -*- coding: utf-8 -*-
"""Server酱（ServerChan）微信通知封装。

优先使用官方 serverchan-sdk（自动兼容 Turbo / SC3 / Max）；
若未安装 SDK（如 Linux 零依赖无头部署），自动回退至标准库 urllib 直调。
密钥从环境变量 SERVERCHAN_SENDKEY（或同目录 .env 文件）读取。
"""
import datetime
import json
import os
import re
import sys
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
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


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


def send_wechat(title, desp="", options=None, sendkey=None, log_fn=None, event=None, force=False):
    """发送 Server酱微信通知（未配置密钥或开关关闭时静默跳过，永不抛出异常）。"""
    if not force and event and not should_notify(event):
        return {"ok": False, "skipped": True, "message": f"已关闭 {event} 通知"}
    sk = str(sendkey if sendkey is not None else get_sendkey()).strip()
    if not sk or "xxxx" in sk:
        return {"ok": False, "skipped": True, "message": "未配置 SERVERCHAN_SENDKEY"}
    clean_title = re.sub(r"[\r\n]+", " ", str(title or "魔法骑士通知")).strip()[:120] or "魔法骑士通知"
    clean_desp = str(desp or "")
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
        return {"ok": ok, "skipped": False, "response": res}
    except Exception as e:
        if log_fn:
            log_fn(f"[Server酱] 推送异常: {e}")
        return {"ok": False, "skipped": False, "message": str(e)}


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
