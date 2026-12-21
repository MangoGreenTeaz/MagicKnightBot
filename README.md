# MagicKnightBot

斗鱼直播间 H5 小游戏「魔法骑士」自动化挂机工具，支持 **Windows 桌面版（免安装单文件 ~12 MB）** 与 **Linux 无头服务器版（带公网鉴权 Web 控制台，零第三方依赖）**。

> 仅供学习 Chrome DevTools Protocol (CDP) / Cocos 运行时分析使用。使用本工具可能违反平台用户协议，账号风险自负。

---

## 核心功能

- **零 Playwright / 零 Node.js 纯 Python CDP 引擎**：基于 Python 标准库直连系统 Chrome / Chromium / Edge，免解压驱动、免常驻 `node.exe`
- **现代桌面界面 & Web 控制台**：基于纯离线 HTML/CSS/JS（`web/`），支持三态动态控制台（待机 / 运行中 / 休息中 + 进度条与一键跳过休息）、1Hz 局内 HUD、统一设置弹窗与战报收益明细弹窗；Linux 端内置 HTTP Basic Auth 公网访问与**网页端直接扫码登录**
- **战斗模式**：
  - **限伤模式（默认）**：单次受伤固定扣总血量 `5%~10%`，低于 `20%` 立刻回满
  - **无敌模式**：全程免伤，自动寻路拾取掉落物与清怪
- **全局策略与自动选卡 / 换英雄**：
  - **默认**：常规强度权重自动选卡，不切换英雄
  - **成就双修**：周成就 30 次优先 → 满额后无缝接力永久成就（`30→50→100→200`）；自动切换最优已解锁英雄、避让待出战英雄自带技能、支持周日永久冲刺与跨周自动重置
  - **自定义**：独立组合技能策略与英雄策略
- **静默领奖与印章动态控领**：
  - 自动/手动静默领取每日任务、周成就与永久成就，绝不触碰鱼翅付费项目
  - 领奖前实时查询背包陪伴印章余额，达到上限阈值（默认 `2000`）自动暂停领取周/永久成就（周日周成就照常全领）
  - 手动领取前先纯 HTTP 爬取可领明细与预计总计，确认后再执行领取
- **节奏控制与 7×24 自动化**：
  - 独立开关控制「对局间隔」与「定时休息」（支持主页一键跳过休息）
  - 支持**静默后台挂机**与**定时自动挂机**（每小时 `:05` 优先查询服务端剩余免费体力，无体力自动跳过）
  - 支持 **Server酱微信推送（Markdown 格式）**：挂机完成 / 体力耗尽 / 异常报错自动发送结构化报表
- **战绩统计与安全兜底**：按账号隔离持久化并支持按来源/历史日期查看；严禁消耗骑士币/鱼翅开局，体力耗尽或遇付费弹窗立即停止

---

## 快速开始

### Windows（免安装）

1. 到 [Releases](https://github.com/MangoGreenTeaz/douyu-magic-knight/releases/latest) 下载 **`MagicKnightBot-v0.0.1-win64.exe`**（约 12 MB）
2. 双击运行 → 点击右上角账号区「扫码登录 / 切换账号」完成登录
3. 选择「耗尽体力」或「指定局数」，按需在「设置」中调整策略、节奏与微信推送
4. 点击「开始挂机」

> **运行要求**：Windows 10/11 x64 + Google Chrome 或 Microsoft Edge（自动探测），无需安装 Python。

---

### Linux（无头服务器 + Web 控制台）

仅需服务器安装 `python3`（3.9+）与 `chromium` / `google-chrome`，**无需桌面环境、无需 Node.js、无需强制 `pip install`**。

#### 方式一：手动命令部署

```bash
# 1. 拉取仓库并进入目录
git clone https://github.com/MangoGreenTeaz/douyu-magic-knight.git /opt/douyu-magic-knight
cd /opt/douyu-magic-knight

# 2. 检查环境并自动安装 Chromium
bash linux/install_linux.sh

# 3. 创建 .env 配置（公网启动 Web 控制台必须设置账号密码，Server酱密钥可选）
cp .env.example .env
nano .env
chmod 600 .env

# 4. 启动 Web 控制台（带 Basic Auth，默认监听 8765 端口）
sudo cp linux/magic-knight-web.service /etc/systemd/system/magic-knight-web.service
sudo systemctl daemon-reload
sudo systemctl enable --now magic-knight-web

# 5. 检查状态（未认证访问应返回 401）
sudo systemctl status magic-knight-web --no-pager
curl -s -o /dev/null -w "HTTP=%{http_code}\n" http://127.0.0.1:8765/
```

放行防火墙 / 云安全组 `TCP 8765` 后，浏览器访问 `http://<服务器IP>:8765`，使用 `.env` 中的账号密码登录，在网页右上角直接扫码登录并开启「静默后台挂机」+「定时自动挂机」即可 7×24 运行。

> 若只需纯命令行无头挂机，可运行 `python3 server_cli.py --daemon --limit-dmg --run-now`，详情见 [linux/README_LINUX.md](linux/README_LINUX.md)。

#### 方式二：交给服务器 Agent 自动部署

直接复制下面这段发给服务器上的 AI Agent（替换成你自己的 Web 账号密码，Server酱密钥可选）：

> 请帮我从 GitHub 克隆 `https://github.com/MangoGreenTeaz/douyu-magic-knight.git` 到 `/opt/douyu-magic-knight`，然后严格按照仓库里的 `linux/DEPLOY_FOR_AGENT.md` 一步步完成部署并启动 7×24 Web 服务（端口 `8765`）。`.env` 请帮我配置 `MK_WEB_USER=你的账号`、`MK_WEB_PASS=你的密码`（可选 `SERVERCHAN_SENDKEY=你的SendKey`）并执行 `chmod 600 .env`。如果任何一步失败或卡住，立刻停下来把步骤和报错告诉我；部署成功后告诉我访问地址，并注意不要把 `.env` 里的密码或密钥明文打印出来。

---

## 免责声明

本项目仅用于技术学习。游戏会定时向服务器上报战况，使用自动化/无敌可能产生异常数据并触发平台风控。请自行评估风险，勿用于商业用途。
