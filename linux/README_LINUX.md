# 魔法骑士 · Linux 无头服务器部署指南

仅需 **5 个纯标准库 Python 文件**（`cdp_browser.py`、`storage.py`、`strategy.py`、`bot.py`、`server_cli.py`）+ 系统 `chromium` / `google-chrome`，**无需安装任何 Python 第三方依赖（无需 pip / Playwright / Node.js / 桌面环境）**。

## 1. 快速安装（Ubuntu / Debian / Rocky）
```bash
bash linux/install_linux.sh
```

## 2. 登录斗鱼账号（二选一）
- **方式 A（推荐，最省事）**：把 Windows 上已登录好的 `chrome_profile/` 目录直接上传到服务器同目录。
- **方式 B（纯无头扫码）**：
  ```bash
  python3 server_cli.py --login-qr
  ```
  脚本会把二维码截图保存为 `logs/login_qr.png`，下载查看并用斗鱼 App 扫码即可自动保存登录态。

## 3. 常用命令
```bash
# 查看登录态、今日局数、收益与印章余额
python3 server_cli.py --status

# 立即无头挂机（默认限伤模式，耗尽当日免费体力后退出）
python3 server_cli.py --run --limit-dmg

# 24x7 后台守护（每小时 :05 检查，当日未满 30 场自动开局，满 30 场跳过）
python3 server_cli.py --daemon --limit-dmg --global-strategy weekly_perm_optimal --run-now

# 领取前只读预览 / 确认领取
python3 server_cli.py --preview-claim ach
python3 server_cli.py --claim daily
```

## 4. systemd 常驻后台
```bash
sudo cp linux/magic-knight.service /etc/systemd/system/
# 按实际目录修改 WorkingDirectory 与 ExecStart 后启用：
sudo systemctl daemon-reload
sudo systemctl enable --now magic-knight
sudo journalctl -u magic-knight -f
```

## 5. Docker 运行
```bash
docker build -f linux/Dockerfile -t magic-knight-headless .
docker run -d --name magic-knight --restart unless-stopped \
  -v $(pwd)/chrome_profile:/app/chrome_profile \
  -v $(pwd)/logs:/app/logs \
  magic-knight-headless
```
