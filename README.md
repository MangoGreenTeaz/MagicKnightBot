# ⚔️ MagicKnightBot

> 如果觉得好用，欢迎点击右上角 **Star** 支持一下 ⭐

斗鱼直播间 H5 小游戏「魔法骑士」自动化挂机工具，支持 Windows 与 Linux。

> ⚠️ 仅供学习交流使用。使用自动化工具可能触发平台风控，风险自负。

---

## ✨ 核心功能

- ⚡ **纯 Python CDP**：直连 Chrome / Chromium / Edge，免 Playwright / Node.js
- 🖥️ **桌面 & Web 控制台**：支持公网鉴权、防爆破与网页扫码登录
- 🎯 **战斗与策略**：限伤 / 无敌模式，智能选卡与换英雄（周成就自动接力永久）
- 🎁 **静默领奖**：自动/手动领取任务与成就，支持印章上限控领
- ✅ **每日签到**：支持自动签到、领积分与等级经验
- ⏰ **7×24 与推送**：每小时定时检测体力开局；支持 Server酱 / Qmsg / PushPlus（含精简/详细模式）
- 🛡️ **安全兜底**：严禁自动消耗鱼翅开局，体力耗尽或遇付费弹窗立即停止

---

## 🚀 快速开始

### 🪟 Windows

1. 到 [Releases](https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest) 下载最新 exe 文件
2. 双击运行，右上角扫码登录
3. 按需调整设置，点击「开始挂机」

> 需 Windows 10/11 x64 + Chrome 或 Edge。

---

### 🐧 Linux（Web 控制台）

需 `python3`（3.9+）与 `chromium` / `google-chrome`，无需桌面环境。

#### 手动部署

```bash
git clone https://github.com/MangoGreenTeaz/MagicKnightBot.git /opt/MagicKnightBot
cd /opt/MagicKnightBot
bash linux/install_linux.sh
cp .env.example .env && nano .env && chmod 600 .env
sudo cp linux/magicknightbot-web.service /etc/systemd/system/magicknightbot-web.service
sudo systemctl daemon-reload && sudo systemctl enable --now magicknightbot-web
```

放行 `TCP 8765` 后访问 `http://<服务器IP>:8765` 登录扫码即可。纯命令行模式见 [linux/README_LINUX.md](linux/README_LINUX.md)。

#### 交给 Agent 部署

> 请克隆 `https://github.com/MangoGreenTeaz/MagicKnightBot.git` 到 `/opt/MagicKnightBot`，按 `linux/DEPLOY_FOR_AGENT.md` 部署并启动 7×24 Web 服务（端口 `8765`）。`.env` 配置 `MK_WEB_USER=你的账号`、`MK_WEB_PASS=你的密码` 并执行 `chmod 600 .env`（推送密钥稍后在网页填写，不要回显密码）。卡住时停下来报错。

---

## 🙏 参考致谢

- [douyu-magic-knight](https://github.com/qlingzzmm01/douyu-magic-knight)
- [DouyuEx-RL](https://github.com/xayahcore/DouyuEx-RL)

---

## 📄 免责声明

本软件完全免费开源，仅供技术学习与交流，严禁倒卖或用于商业用途。
