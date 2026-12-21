# ⚔️ MagicKnightBot

斗鱼直播间 H5 小游戏「魔法骑士」自动化挂机工具，支持 Windows 与 Linux。

> ⚠️ 仅供学习 Chrome DevTools Protocol (CDP) / Cocos 运行时分析使用。使用本工具可能违反平台用户协议，账号风险自负。

---

## ✨ 核心功能

- ⚡ **纯 Python CDP 引擎**：直连系统 Chrome / Chromium / Edge，免 Playwright / Node.js 驱动
- 🖥️ **桌面端 & Web 控制台**：离线网页界面、实时日志与战报；Linux 支持账号密码鉴权、防爆破限流与网页端扫码登录
- 🎯 **战斗模式**：支持「限伤模式（默认）」和「无敌模式」，自动走位拾取与清怪
- 🧠 **智能选卡与换英雄**：支持「默认 / 成就双修 / 自定义」，周成就 30 次满额后自动接力永久成就（`30→50→100→200`）
- 🎁 **静默领奖与印章控领**：自动/手动领取任务与成就（手动领前可预览明细）；陪伴印章达上限自动暂停领成就
- ⏰ **7×24 挂机与推送**：可配对局间隔、定时休息与每小时 `:05` 自动检查体力开局；支持 Server酱（微信）/ Qmsg酱（QQ）通知
- 🛡️ **安全兜底**：严禁自动消耗鱼翅开局，体力耗尽或遇付费弹窗立即停止

---

## 🚀 快速开始

### 🪟 Windows（免安装）

1. 到 [Releases](https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest) 下载 **`MagicKnightBot-v0.0.2-win64.exe`**（约 12 MB）
2. 双击运行 → 点击右上角账号区「扫码登录 / 切换账号」完成登录
3. 选择「耗尽体力」或「指定局数」，按需在「设置」中调整策略、节奏与消息推送
4. 点击「开始挂机」

> 💡 **运行要求**：Windows 10/11 x64 + Google Chrome 或 Microsoft Edge（自动探测），无需安装 Python。

---

### 🐧 Linux（无头服务器 + Web 控制台）

仅需服务器安装 `python3`（3.9+）与 `chromium` / `google-chrome`，**无需桌面环境、无需 Node.js、无需强制 `pip install`**。

#### 方式一：手动命令部署

```bash
# 1. 拉取仓库并进入目录
git clone https://github.com/MangoGreenTeaz/MagicKnightBot.git /opt/MagicKnightBot
cd /opt/MagicKnightBot

# 2. 检查环境并自动安装 Chromium
bash linux/install_linux.sh

# 3. 创建 .env 配置（公网启动 Web 控制台必须设置账号密码，推送密钥可选）
cp .env.example .env
nano .env
chmod 600 .env

# 4. 启动 Web 控制台（带 Basic Auth，默认监听 8765 端口）
sudo cp linux/magicknightbot-web.service /etc/systemd/system/magicknightbot-web.service
sudo systemctl daemon-reload
sudo systemctl enable --now magicknightbot-web

# 5. 检查状态（未认证访问应返回 401）
sudo systemctl status magicknightbot-web --no-pager
curl -s -o /dev/null -w "HTTP=%{http_code}\n" http://127.0.0.1:8765/
```

放行防火墙 / 云安全组 `TCP 8765` 后，浏览器访问 `http://<服务器IP>:8765`，使用 `.env` 中的账号密码登录，在网页右上角直接扫码登录并开启「静默后台挂机」+「定时自动挂机」即可 7×24 运行。

> 若只需纯命令行无头挂机，可运行 `python3 server_cli.py --daemon --limit-dmg --run-now`，详情见 [linux/README_LINUX.md](linux/README_LINUX.md)。

#### 方式二：交给服务器 Agent 自动部署

直接复制下面这段发给服务器上的 AI Agent（替换成你自己的 Web 账号密码，推送密钥可选）：

> 请帮我从 GitHub 克隆 `https://github.com/MangoGreenTeaz/MagicKnightBot.git` 到 `/opt/MagicKnightBot`，然后严格按照仓库里的 `linux/DEPLOY_FOR_AGENT.md` 一步步完成部署并启动 7×24 Web 服务（端口 `8765`）。`.env` 请帮我配置 `MK_WEB_USER=你的账号`、`MK_WEB_PASS=你的密码`（可选 `SERVERCHAN_SENDKEY=你的SendKey` 或 `QMSG_KEY=你的QmsgKey`）并执行 `chmod 600 .env`。如果任何一步失败或卡住，立刻停下来把步骤和报错告诉我；部署成功后告诉我访问地址，并注意不要把 `.env` 里的密码或密钥明文打印出来。

---

## 📄 免责声明

本项目仅用于技术学习。游戏会定时向服务器上报战况，使用自动化/无敌可能产生异常数据并触发平台风控。请自行评估风险，勿用于商业用途。
