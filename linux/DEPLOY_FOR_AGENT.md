# 魔法骑士 · Linux Web 控制台部署指南（面向服务器 Agent）

> **重要执行原则**
> - 请按顺序逐步执行以下 **6 个步骤**，每步做完后校验输出。
> - **一旦某一步失败或卡住**（例如：缺少 `sudo` 权限、包管理器安装 Chromium 失败、端口 `8765` 被占用、防火墙无法自动放行、云厂商安全组需用户控制台操作等），**立即停止后续步骤**，向用户汇报：
>   1. 卡在第几步；
>   2. 执行的命令与关键报错原文；
>   3. 需要用户介入的操作建议。
> - **安全要求**：若从 GitHub 克隆部署，仓库本身不包含 `.env`；请按 `.env.example` 创建 `.env` 并执行 `chmod 600 .env`，**严禁在输出、日志或回复中回显 `.env` 中的密码或推送密钥明文**。
> - **防卡死要求**：所有 `systemctl` / `journalctl` / `git` 命令务必加 **`--no-pager`**（或先执行 `export PAGER=cat SYSTEMD_PAGER=cat GIT_PAGER=cat`），避免触发 `less` 分页器卡住等待按 `q`。

---

## 目标架构
- 入口：`python3 server_cli.py --web --host 0.0.0.0 --port 8765`
- 鉴权：HTTP Basic Auth（自动从 `.env` 读取 `MK_WEB_USER` / `MK_WEB_PASS`）
- 通知：支持 Server酱（微信）/ Qmsg酱（QQ）/ PushPlus（中国移动 `cmcc` 新消息 ClawBot、微信 `clawbot`、微信公众号 `wechat`），内置标准库 `urllib` 兜底，无须强制安装第三方 pip 包
- 登录态：不包含 `chrome_profile/`，部署后由用户在网页右上角点击「扫码登录 / 切换账号」直接通过浏览器端口完成扫码授权
- 7×24 运行：通过 `systemd` 常驻 Web 服务，用户在网页中勾选「定时自动挂机」并点击「开始挂机」后，每小时 `:05` 自动查询服务端剩余体力并开局

---

## 已部署环境：文件差异处理清单（更新必读）

当服务器目录**已经部署过**，对比 GitHub 最新 `main` 分支发现文件不一致或有多余文件时，**严格按以下 4 类规则处理**：

| 级别 | 含义 | 处理动作 |
| :---: | --- | --- |
| **1. 必须一致** | 运行代码、前端与资产 | **先备份至 `backup_<时间戳>/`，再用仓库最新文件强制覆盖** |
| **2. 必须保留** | 登录态、配置与数据 | **严禁覆盖、严禁删除**（即使仓库中没有或内容不同） |
| **3. 可有可无** | 缓存、文档与近期备份 | 不要求与仓库一致，保留即可（可按需精简旧备份） |
| **4. 必须删除** | 废弃残留与未知散落文件 | 确认新服务正常启动后**删除**（疑似用户私货先列表确认） |

### 1. 必须与仓库完全一致（强制覆盖）
- **核心 Python 代码**：`bot.py`、`injected_js.py`、`qr_login.py`、`cdp_browser.py`、`storage.py`、`strategy.py`、`notifier.py`、`douyu_sign.py`、`qmx_redbag.py`、`desktop_app.py`、`web_server.py`、`server_cli.py`
- **前端静态资源**：`web/`（整个目录镜像同步：`index.html`、`styles.css`、`app.js`）
- **资源与模板**：`game_data/`（整个目录镜像同步）、`linux/`（`install_linux.sh`、`update.sh`、`magicknightbot-web.service`、`magicknightbot.service`、`DEPLOY_FOR_AGENT.md`、`README_LINUX.md`、`Dockerfile`）、`requirements.txt`、`.env.example`
- **systemd 服务文件**：`/etc/systemd/system/magicknightbot-web.service`（更新后同步实际安装路径，执行 `sudo -n systemctl daemon-reload`）

### 2. 必须保留备份（严禁覆盖、严禁删除）
- `.env`（Web 账号密码与推送密钥，权限保持 `600`，**严禁打印内容**）
- `config.json`（用户在网页或桌面保存的所有配置）
- `daily_stats.json`（今日及历史战报数据）
- `chrome_profile/`（斗鱼登录态 Cookie 与 Chromium 用户目录）
- `avatars/`（缓存的账号头像）
- `logs/`（运行日志、`stats_archive_*.jsonl` 历史归档与超时截图）

### 3. 可有可无（不强制一致，按需清理）
- `backup_*/`（**建议只保留最近 1~2 份**，更早的历史备份确认稳定后可删）
- `__pycache__/`（Python 自动生成的字节码缓存）
- `README.md`、`tests/`、`MagicKnightBot.spec`（文档、单测与 Windows 打包配置，Linux 运行期不依赖）

### 4. 其余不一致或废弃残留（必须删除）
只要**不在第 1、2、3 类白名单内**，一律视为历史残留或临时垃圾，在核验新服务正常后清理：
- **已改名废弃的旧文件**：`knight_gui.py`、`knight_gui.spec`、根目录旧 `DEPLOY_FOR_AGENT.md`（现已统一移至 `linux/DEPLOY_FOR_AGENT.md`）
- **已废弃的旧 systemd 单元**：`/etc/systemd/system/magic-knight-web.service`、`/etc/systemd/system/magic-knight.service`（先确认 `magicknightbot-web.service` 已正常接管，再 `disable --now` 并删除）
- **临时与散落备份文件**：`/tmp/mk_update*`、`/tmp/mk_patch*`、根目录散落的 `*.bak*` / `*.pyc` / 已部署完毕的安装压缩包（如 `*.tar.gz`）
- **未知多余代码文件**：仓库中已不存在、且不在第 2/3 类中的旧 `.py` / `.sh` / `.html` / `.js` / `.css`（若不确定是否为用户自建脚本，先列出文件名向用户确认后再删）

### 已部署环境标准更新流程
1. 将最新 `main` 浅克隆至 `/tmp/mk_update_new`（或直接运行 `bash linux/update.sh`）。
2. 将当前 **第 1 类** 文件备份到 `backup_$(date +%Y%m%d_%H%M%S)/`。
3. 用 `/tmp/mk_update_new` 中的 **第 1 类** 文件强制覆盖（跳过 **第 2 类**，严禁动 `.env`、`config.json`、`daily_stats.json`、`chrome_profile/`、`avatars/`、`logs/`）。
4. 同步 `/etc/systemd/system/magicknightbot-web.service`（注意保留实际 `WorkingDirectory` / `ExecStart` 路径）并执行 `sudo -n systemctl daemon-reload`。
5. 执行 `python3 -m py_compile` 校验全部第 1 类 `.py` 文件；通过后执行 `sudo -n systemctl restart magicknightbot-web.service`。
6. 验证 `systemctl is-active magicknightbot-web.service` 为 `active`，且 `curl -s --max-time 5 -o /dev/null -w 'HTTP_CODE=%{http_code}\n' http://127.0.0.1:8765/` 返回 `401`。
7. 按 **第 4 类** 规则清理残留旧文件与 `/tmp/mk_update_new`（**第 2 类** 务必保留并 `ls -la` 核验存在，不要读 `.env` 内容）。

---

## Step 1：确认目录、Python 版本与 `.env` 权限

1. 将项目克隆或解压到目标目录（推荐 `/opt/MagicKnightBot` 或 `/opt/douyu-magic-knight`；如无 `/opt` 写权限，可使用 `~/MagicKnightBot` 并同步修改 Step 4 的 `WorkingDirectory` 和 `ExecStart`）：
   ```bash
   # GitHub 全新部署示例：
   # git clone https://github.com/MangoGreenTeaz/MagicKnightBot.git /opt/MagicKnightBot
   # cd /opt/MagicKnightBot
   pwd
   ls -la
   ```
   确认包含以下关键文件与目录：
   - `server_cli.py`, `web_server.py`, `desktop_app.py`, `bot.py`, `injected_js.py`, `qr_login.py`, `cdp_browser.py`, `storage.py`, `strategy.py`, `notifier.py`, `douyu_sign.py`, `qmx_redbag.py`
   - `web/` (`index.html`, `styles.css`, `app.js`)
   - `game_data/` (`logo.png`, `icon.ico`, `icons/`, 技能/英雄数据)
   - `linux/` (`magicknightbot-web.service`, `install_linux.sh`, `update.sh`)
   - `.env.example`（若尚无 `.env`，执行 `cp .env.example .env` 并写入 `MK_WEB_USER` / `MK_WEB_PASS`）

2. 检查 Python 3 版本（要求 **3.9+**）：
   ```bash
   python3 --version
   ```
   若无 `python3` 或版本低于 3.9，请停止并提示用户升级。

3. 收紧 `.env` 文件权限（不要打印内容，仅校验变量键名存在）：
   ```bash
   chmod 600 .env
   python3 -c "from pathlib import Path; ks=[l.split('=',1)[0].strip() for l in Path('.env').read_text(encoding='utf-8').splitlines() if '=' in l and not l.strip().startswith('#')]; print('ENV_KEYS:', ks)"
   ```
   确认输出包含 `MK_WEB_USER`、`MK_WEB_PASS`（推送密钥可选，也可部署后在网页设置中填写）。若缺失 Web 账号密码，请停止并提示用户补齐。

---

## Step 2：安装 / 校验 Chromium 或 Chrome

运行项目自带检查脚本（会自动尝试用 `apt-get` 或 `dnf` 安装 Chromium）：
```bash
bash linux/install_linux.sh
```
校验浏览器二进制存在：
```bash
command -v chromium || command -v chromium-browser || command -v google-chrome
```
- **若未检测到且无法自动安装**（无 `sudo`/网络受限/源失败），**立即停止并向用户汇报**，不要继续启动服务。
- 可选检查：安装 `serverchan-sdk`（失败不影响运行，`notifier.py` 已内置标准库 HTTP 兜底）：
  ```bash
  python3 -m pip install -q serverchan-sdk || echo "[跳过] 使用内置 urllib 兜底"
  ```

---

## Step 3：语法检查与基础状态校验

```bash
python3 -m py_compile cdp_browser.py injected_js.py qr_login.py bot.py storage.py strategy.py notifier.py douyu_sign.py qmx_redbag.py desktop_app.py web_server.py server_cli.py
python3 server_cli.py --status
```
- 期望：`py_compile` 无报错；`--status` 正常打印账号/战绩状态（因未带 `chrome_profile/`，显示未登录是正常现象）。
- **若出现 `ImportError` 或语法错误**，立即停止并汇报完整报错。

---

## Step 4：检查端口并启动 7×24 常驻服务

1. 检查 `8765` 端口是否空闲：
   ```bash
   (ss -tlnp 2>/dev/null || netstat -tlnp 2>/dev/null) | grep ':8765 ' || echo "PORT_8765_FREE"
   ```
   若端口已被其他进程占用，**停止并询问用户是否更换端口**（不要强杀未知进程）。

2. 优先使用 `systemd` 部署（假设目录为 `/opt/douyu-magic-knight`）：
   ```bash
   sudo cp linux/magicknightbot-web.service /etc/systemd/system/magicknightbot-web.service
   # 如果实际安装目录不是 /opt/douyu-magic-knight，先用 sed 替换路径：
   # APP_DIR="$(pwd)"
   # sudo sed -i "s|/opt/douyu-magic-knight|${APP_DIR}|g" /etc/systemd/system/magicknightbot-web.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now magicknightbot-web
   sudo systemctl status magicknightbot-web --no-pager -l
   ```
   确认状态为 `active (running)`。

   > 若服务器容器/环境无 `systemd`（`systemctl` 不可用），改用 `nohup` 后台启动，并明确告知用户机器重启后不会自动拉起：
   > ```bash
   > mkdir -p logs
   > nohup python3 server_cli.py --web --host 0.0.0.0 --port 8765 > logs/web_server.log 2>&1 &
   > sleep 2 && ps -ef | grep 'server_cli.py --web' | grep -v grep
   > ```

---

## Step 5：验证鉴权与防火墙

1. 本机验证 Basic Auth 生效（未带账号密码应返回 `401`）：
   ```bash
   curl -s -o /dev/null -w "NO_AUTH_HTTP=%{http_code}\n" http://127.0.0.1:8765/
   ```
   期望：`NO_AUTH_HTTP=401`。

2. 读取 `.env` 凭据验证正常登录与 API 返回 `200`（**不要打印账号密码**）：
   ```bash
   python3 -c "
   import os, base64, urllib.request
   env = {}
   for l in open('.env', encoding='utf-8'):
       if '=' in l and not l.strip().startswith('#'):
           k, v = l.split('=', 1); env[k.strip()] = v.strip()
   tok = base64.b64encode((env['MK_WEB_USER'] + ':' + env['MK_WEB_PASS']).encode()).decode()
   req = urllib.request.Request('http://127.0.0.1:8765/', headers={'Authorization': 'Basic ' + tok})
   with urllib.request.urlopen(req, timeout=5) as r:
       print('AUTH_HTTP=' + str(r.status))
   "
   ```
   期望：`AUTH_HTTP=200`。

3. 检查系统防火墙是否放行 `8765/tcp`：
   - 若启用了 `ufw`：`sudo ufw status`，未放行则提示或执行 `sudo ufw allow 8765/tcp`。
   - 若启用了 `firewalld`：`sudo firewall-cmd --list-ports`，未放行则提示或执行 `sudo firewall-cmd --permanent --add-port=8765/tcp && sudo firewall-cmd --reload`。
   - **提醒用户**：如果是阿里云/腾讯云/AWS 等云服务器，还需要用户在**云控制台安全组**手动放行入站 `TCP 8765`。

---

## Step 6：向用户汇报部署完成与首次使用说明

获取服务器公网 IP（若失败可留占位符提示用户自查）：
```bash
curl -s --max-time 5 https://ifconfig.me || echo "<服务器公网IP>"
```

向用户汇报：
1. 服务已启动：`http://<公网IP>:8765`（已启用 Basic Auth，使用你 `.env` 中配置的账号密码登录，**不要把密码明文复述到消息里**）。
2. 提醒放行云厂商安全组 `TCP 8765`（如有需要）。
3. 首次打开网页后的 4 步操作：
   - 右上角头像 → **扫码登录 / 切换账号**，用手机斗鱼 App 扫码授权（若偶发遇到滑块/短信二次验证，需在本地登录后上传 `chrome_profile/` 目录）；
   - 打开 **设置 → 运行与系统**：勾选 **「定时自动挂机」**（每小时 `:05` 自动检查体力并开局；Web 端默认无头运行，无需桌面静默选项）；
   - 打开 **设置 → 推送通知**：确认已启用微信推送（密钥已从 `.env` 自动加载，无需重复填写；建议不要频繁点测试以免消耗每日 5 条免费额度）；
   - 返回主页，点击 **「开始挂机」**，即可开始 7×24 小时自动运行并在网页实时查看日志、HUD 与战报收益。

---

## 可选：HTTPS 反向代理（公网访问推荐）

公网直接暴露 HTTP Basic Auth 存在明文传输风险，若有域名可配合 Caddy 自动签发 HTTPS 证书，并将服务改为仅监听 `127.0.0.1:8765`：

```caddyfile
bot.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

或使用 Nginx：

```nginx
server {
    listen 443 ssl http2;
    server_name bot.example.com;
    ssl_certificate     /path/to/fullchain.pem;
    ssl_certificate_key /path/to/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## 常见故障排查速查
- 查看 Web 服务实时日志：`sudo journalctl -u magicknightbot-web -n 100 --no-pager`（或 `tail -n 100 logs/web_server.log`）
- 重启服务：`sudo systemctl restart magicknightbot-web`
- 停止服务：`sudo systemctl stop magicknightbot-web`
- 更换端口：修改 `magicknightbot-web.service` 中的 `--port 8765`，执行 `sudo systemctl daemon-reload && sudo systemctl restart magicknightbot-web` 并放行新端口
