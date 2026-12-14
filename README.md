# 魔法骑士 · 自动挂机助手

斗鱼直播间 H5 小游戏「魔法骑士」的自动化挂机工具。Windows 桌面 GUI + 免安装单文件 exe。

> 仅供学习 Playwright / Cocos 运行时分析使用。使用本工具可能违反平台用户协议，账号风险自负。

## 功能

- **商业浅色桌面界面**：基于 `tkinter` + `Pillow` 4 倍超采样（`LANCZOS`）抗锯齿渲染（圆形头像、在线状态点、`?` 提示图标与复选框）；极简通栏控制台（`开始挂机` / `本局后停` / `强制停止`、运行态呼吸灯与计时器、策略摘要胶囊）；深色终端实时日志与「进阶设置」「详细日志」「今日对局明细」弹窗
- **战斗模式**：
  - **限伤模式（默认，`--limit-dmg`）**：每次受伤仅扣总血量 `5%~10%`，低于 `20%` 立刻回满，兼顾效率与自然掉血轨迹
  - **无敌模式（`--god`）**：调用游戏内 `player.setInvincible()` 维持无敌状态，真实免伤；主动寻敌/Boss 与吸经验
- **自动选卡与英雄策略**：
  - **技能选卡**：支持 `默认策略` 与 `周成就优先`（优先补齐未满 `30` 次周成就的技能、快满级优先、5 主动槽满后锁定升级已有技能、被动后置）
  - **英雄策略**：支持 `默认（不切换）` 与 `成就优先`（开局前静默切换至本周成就未满 `30` 次的已解锁英雄）
- **主页接口静默领奖**：在游戏主页通过斗鱼接口顺序静默检测并领取「每日任务奖励」与「周/永久成就奖励」（无需跳转成就页或开关弹窗），异常时自动回退 DOM 点击，绝不触碰鱼翅付费项目
- **防沉迷与节奏控制**：支持自定义局间随机间隔（默认 `1~3` 分钟）、连续对局时长与定时休息倒计时（默认每打 `40~60` 分钟休息 `5~20` 分钟，等待当前局结算后再进入休息）
- **战绩统计与历史回溯**：按账号与日期持久化到 `daily_stats.json`（带线程锁与原子写入），跨日自动归档至 `logs/stats_archive_*.jsonl`；支持主界面收益增量角标、对局明细按来源（对局/任务/成就）拆分、历史日期切换及小数奖励（如 `个人额外亲密度buff`）精确提取
- **安全与窗口适配**：桌面固定 `516×890`（`dpr=1`）无白边适配，每日 30 体力耗尽或遇到付费弹窗时自动停止

## 快速开始（免安装）

1. 到 [Releases](../../releases) 下载 `魔法骑士挂机助手.exe`
2. 双击运行 → 点击右上角「登录斗鱼」完成登录（登录态与头像保存在本机）
3. 主界面选择「挂机局数」（默认不限局数、仅用免费体力），点击策略胶囊或右上角菜单「进阶设置」可调整模式、选卡/英雄策略、房间号（默认 `84452`）与防沉迷参数
4. 点击「开始挂机」

**运行要求**：Windows 10/11 x64 + Google Chrome 或 Microsoft Edge（程序自动查找）。无需安装 Python。

## 命令行模式

```
魔法骑士挂机助手.exe --login                                   # 打开浏览器手动登录
魔法骑士挂机助手.exe --run --limit-dmg --rounds 3             # 跑 3 局，限伤模式
魔法骑士挂机助手.exe --run --god --rounds 1                   # 跑 1 局，无敌模式
魔法骑士挂机助手.exe --run --limit-dmg --strategy weekly_achievement --hero-strategy achievement_priority
魔法骑士挂机助手.exe --selftest                                # 自检（driver / Chrome 可用性）
```

窗口程序没有控制台，日志写入 exe 同级目录的 `run.log`。

## 从源码运行与测试

```bash
pip install -r requirements.txt
python -m playwright install   # 仅首次；本工具优先使用系统 Chrome
python knight_gui.py           # 启动桌面图形界面
python bot.py --limit-dmg --rounds 3   # 命令行直接挂机
python -m unittest tests/test_properties.py   # 运行 11 项属性测试与不变量验证
```

需要系统 Python 3.11+（推荐 Python 3.14 完整版，自带 `tkinter`）。

## 打包

```bat
打包exe.bat
```

产物：`魔法骑士自动挂机\魔法骑士挂机助手.exe`。[knight_gui.spec](knight_gui.spec) 会自动将精简后的 Playwright driver 打包为 LZMA 极限压缩包 `driver.tar.xz` 并内嵌 `Pillow` 与图标资源。

## 项目结构

```
bot.py                    核心：Playwright 驱动、Cocos JS 注入、静默领奖、英雄切换与战绩归档
knight_gui.py             桌面 GUI（tkinter + Pillow 4x 超采样渲染）与 CLI 入口
knight_gui.spec           PyInstaller 单文件打包配置
requirements.txt          Python 依赖（playwright / Pillow）
tests/test_properties.py  核心属性测试与隐式不变量验证套件（11 项测试）
打包exe.bat               一键打包脚本
启动桌面助手.bat           优先运行 exe，否则从源码启动
```

## 原理简述

- 直接打开游戏面板页 `douyu.com/pages/vibe-lab-act202608-game/home?rid=<房间号>`，不依赖直播间入口
- 注入 JS 读取 Cocos 运行时对象（`fight` / `player` / `enemy` / `dropProp`），直接写 `fight.keyboardInput.dir` 控制走位，不模拟键盘
- 无敌来自逆向出的原型方法：`setInvincible(t)` → `state.invincibleUntil = max(...)`，而 `setHP()` 在减血分支首行判定 `isInvincible()` 直接返回 0
- 升级卡等级状态靠卡片节点判定，**不是**靠名字：徽标节点为 `new` / `max`，星星节点为 `star0..starN`

## 数据目录

默认存在 exe 同级：`chrome_profile/`（登录态）、`logs/`（每局战报 jsonl + 异常截图）。
exe 所在目录不可写（如装在 `Program Files`）时自动回退到 `%LOCALAPPDATA%\MagicKnight`。

## 免责声明

本项目仅用于技术学习。游戏每 10 秒向服务器上报战况，使用自动化/无敌会产生异常数据，可能导致成绩无效或账号风控。请自行评估风险，勿用于商业用途。
