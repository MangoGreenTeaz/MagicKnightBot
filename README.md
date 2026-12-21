# 魔法骑士 · 自动挂机助手

斗鱼直播间 H5 小游戏「魔法骑士」自动化挂机工具，支持 **Windows 桌面版（免安装单文件 ~11 MB）** 与 **Linux 无头服务器版（零第三方依赖）**。

> 仅供学习 Chrome DevTools Protocol (CDP) / Cocos 运行时分析使用。使用本工具可能违反平台用户协议，账号风险自负。

---

## 核心功能

- **零 Playwright / 零 Node.js 纯 Python CDP 引擎**：基于 Python 标准库实现 RFC 6455 WebSocket + Chrome DevTools Protocol（[cdp_browser.py](cdp_browser.py)），直连系统 Chrome / Chromium / Edge，免解压驱动、免常驻 `node.exe`，单文件体积仅 **~11 MB**
- **现代桌面界面（Windows）**：基于 `pywebview`（Edge WebView2）+ 纯离线 HTML/CSS/JS（`web/`），内置游戏原生奖励图标与自定义圆角下拉菜单；支持三态动态控制台（待机 / 运行中 / 休息中 + 进度条与一键跳过休息）、1Hz 局内 HUD、4 分页统一设置弹窗与战报收益明细弹窗
- **战斗模式**：
  - **限伤模式（默认，`--limit-dmg`）**：单次受伤固定扣总血量 `5%~10%`，低于 `20%` 立刻回满
  - **无敌模式（`--god`）**：调用 `player.setInvincible()` 维持全程免伤；60ms EMA 平滑寻路自动拾取掉落物与清怪
- **全局策略与自动选卡/换英雄**：
  - **默认**：常规强度权重自动选卡，不切换英雄
  - **成就双修**：周成就 30 次优先 → 满额后无缝接力永久成就（`30→50→100→200`）；自动切换最优已解锁英雄、避让待出战英雄自带技能、支持周日永久冲刺与跨周自动重置
  - **自定义**：独立组合技能策略与英雄策略
- **静默领奖与印章动态控领**：
  - 自动/手动通过斗鱼接口静默领取每日任务、周成就与永久成就，绝不触碰鱼翅付费项目
  - **印章满额暂停领成就**：每次领奖前实时查询背包陪伴印章余额，达到上限阈值（默认 `2000`）自动暂停领取周/永久成就（周日周成就照常全领）
  - **手动领取前预览确认**：点击一键领奖先纯 HTTP 爬取可领明细与预计总计，确认后再执行领取
- **节奏控制与后台自动化**：
  - 独立开关控制「对局间隔」与「定时休息」（单调时钟防系统时间跳变，支持主页一键跳过休息）
  - 支持**静默后台挂机**（无头隐藏浏览器窗口）与**定时自动挂机**（每小时 `:05` 优先查询服务端剩余免费体力，无体力自动跳过）
  - 登录后每 10 分钟后台纯 HTTP 静默刷新陪伴印章余额
- **战绩统计与历史回溯**：按账号隔离持久化至 `daily_stats.json`（线程锁 + 原子替换 + 内存缓存），跨日自动归档至 `logs/stats_archive_*.jsonl`；支持按来源（全部 / 对局 / 每日任务 / 成就）拆分查看与历史日期切换
- **安全兜底**：严禁消耗骑士币/鱼翅开局；每日 30 次免费体力耗尽或遇到付费弹窗时立即停止（不再等待局间间隔）

---

## 快速开始（Windows 免安装）

1. 到 [Releases](../../releases) 下载 `魔法骑士挂机助手.exe`（约 11 MB）
2. 双击运行 → 点击右上角账号区「扫码登录 / 切换账号」完成登录（登录态与头像保存在本机）
3. 主界面选择「耗尽体力」或「指定局数」，点击「设置」按需调整策略、节奏与领奖规则
4. 点击「开始挂机」

**运行要求**：Windows 10/11 x64 + Google Chrome 或 Microsoft Edge（自动探测），无需安装 Python。

---

## Linux 无头服务器版（零第三方依赖）

仅需服务器安装 `python3`（3.9+）与 `chromium` / `google-chrome`，**无需 `pip install`、无需桌面环境、无需 Node.js**，仅部署 6 个纯标准库文件（`cdp_browser.py`、`notifier.py`、`storage.py`、`strategy.py`、`bot.py`、`server_cli.py`）即可 24×7 运行。

```bash
# 1. 环境检查 / 自动安装 chromium
bash linux/install_linux.sh

# 2. 登录（复制 Windows 的 chrome_profile/ 到同目录，或无头扫码生成 logs/login_qr.png）
python3 server_cli.py --login-qr

# 3. 查看状态 / 预览可领奖励
python3 server_cli.py --status
python3 server_cli.py --preview-claim ach

# 4. 立即无头挂机 / 24x7 定时守护（每小时 :05 检查剩余免费体力，无体力跳过）
python3 server_cli.py --run --limit-dmg
python3 server_cli.py --daemon --limit-dmg --global-strategy weekly_perm_optimal --run-now
```

完整 `systemd` 常驻与 `Docker` 部署方式见 [linux/README_LINUX.md](linux/README_LINUX.md)。

---

## Windows 命令行模式

```bash
魔法骑士挂机助手.exe --login                        # 打开浏览器手动登录
魔法骑士挂机助手.exe --run --limit-dmg --rounds 3   # 跑 3 局，限伤模式
魔法骑士挂机助手.exe --run --god --rounds 1         # 跑 1 局，无敌模式
魔法骑士挂机助手.exe --selftest                     # 自检（CDP / Chrome 可用性）
```

---

## 从源码运行、测试与打包

```bash
# Windows 桌面端仅需 pywebview（纯命令行/无头挂机零第三方依赖）
pip install pywebview pyinstaller

python knight_gui.py                               # 启动桌面图形界面
python server_cli.py --run --limit-dmg --rounds 1  # 无头命令行挂机
python -m unittest discover -s tests               # 运行 26 项属性测试与不变量验证
```

打包单文件 exe（产物位于 `魔法骑士自动挂机\魔法骑士挂机助手.exe`）：

```bash
python -m PyInstaller --noconfirm --distpath "魔法骑士自动挂机" --workpath "_build_tmp" knight_gui.spec
```

---

## 项目结构

```text
cdp_browser.py            纯 Python 标准库 CDP 引擎（RFC 6455 WebSocket + Chrome/Chromium 启动器）
bot.py                    核心挂机逻辑：Cocos JS 注入、静默领奖与预览、英雄切换、战绩记录
strategy.py               选卡评分、周/永久成就双修、英雄联动避让与跨周重置
storage.py                配置与战报持久化（线程安全原子落盘 + 内存缓存）
knight_gui.py             Windows 桌面 GUI 宿主（pywebview + 四队列异步桥接）
server_cli.py             Linux 无头服务器 CLI & 24x7 守护进程入口
game_data/                图标资产（icon.ico / logo.png / 奖励图标）与英雄/技能/任务/成就表
web/                      纯离线前端资源（index.html / styles.css / app.js）
linux/                    Linux 安装脚本、systemd 服务、Dockerfile 与部署文档
tests/test_properties.py  属性测试与隐式不变量验证套件（26 项测试）
knight_gui.spec           PyInstaller 单文件打包配置
```

---

## 原理简述

- 直接打开游戏面板页 `douyu.com/pages/vibe-lab-act202608-game/home?rid=<房间号>`，不依赖直播间入口
- 通过 CDP 注入 JS 读取 Cocos 运行时对象（`fight` / `player` / `enemy` / `dropProp`），直接写 `fight.keyboardInput.dir` 控制走位
- 无敌来自原型方法 `setInvincible(t)` → `state.invincibleUntil = max(...)`；限伤通过 hook 扣血逻辑将单次伤害收敛在总血量 `5%~10%` 并在 `<20%` 时回满
- 升级卡等级状态由卡片节点徽标（`new` / `max`）与星级节点（`star0..starN`）判定，支持 15/15 终极技能名称映射

---

## 数据目录

- **Windows**：默认位于程序同级目录（`chrome_profile/`、`config.json`、`daily_stats.json`、`logs/`）；目录不可写时回退到 `%LOCALAPPDATA%\DouyuMagicKnight`。
- **Linux**：默认位于程序同级目录；不可写时回退到 `~/.local/share/DouyuMagicKnight`。

## 免责声明

本项目仅用于技术学习。游戏会定时向服务器上报战况，使用自动化/无敌可能产生异常数据并触发平台风控。请自行评估风险，勿用于商业用途。
