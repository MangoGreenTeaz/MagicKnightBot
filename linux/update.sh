#!/usr/bin/env bash
set -euo pipefail

# MagicKnightBot Linux 一键安全更新脚本
# 用法：
#   1) 从 GitHub 拉取更新：  bash linux/update.sh
#   2) 从压缩包覆盖更新：    bash linux/update.sh /root/douyu-magic-knight-linux-web.tar.gz
#
# 安全保证：严格保留 .env、config.json、daily_stats.json、chrome_profile/、avatars/、logs/

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

TS="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${APP_DIR}/backup_${TS}"
mkdir -p "$BACKUP_DIR"

CODE_FILES=(
  bot.py injected_js.py qr_login.py cdp_browser.py storage.py strategy.py
  notifier.py desktop_app.py web_server.py server_cli.py
  requirements.txt .env.example
)

echo "=== [1/5] 备份现有代码至 ${BACKUP_DIR} ==="
for f in "${CODE_FILES[@]}"; do
  [ -f "$f" ] && cp -p "$f" "${BACKUP_DIR}/"
done
[ -d web ] && cp -rp web "${BACKUP_DIR}/web"

echo "=== [2/5] 更新代码文件 ==="
if [ $# -ge 1 ] && [ -f "$1" ]; then
  ARCHIVE="$1"
  TMP_DIR="$(mktemp -d /tmp/mk_update.XXXXXX)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  tar -xzf "$ARCHIVE" -C "$TMP_DIR" --strip-components=1
  for f in "${CODE_FILES[@]}"; do
    [ -f "${TMP_DIR}/${f}" ] && cp -f "${TMP_DIR}/${f}" "${APP_DIR}/${f}"
  done
  [ -d "${TMP_DIR}/web" ] && rm -rf "${APP_DIR}/web" && cp -rp "${TMP_DIR}/web" "${APP_DIR}/web"
  [ -f "${TMP_DIR}/game_data/logo.png" ] && mkdir -p "${APP_DIR}/game_data" && cp -f "${TMP_DIR}/game_data/logo.png" "${APP_DIR}/game_data/logo.png"
  echo "已从压缩包更新: ${ARCHIVE}"
elif [ -d .git ]; then
  git fetch origin main || git fetch mine main
  BRANCH_REF="origin/main"
  git rev-parse --verify "$BRANCH_REF" >/dev/null 2>&1 || BRANCH_REF="mine/main"
  git checkout "$BRANCH_REF" -- "${CODE_FILES[@]}" web game_data linux
  echo "已从 Git (${BRANCH_REF}) 更新代码"
else
  echo "[错误] 未指定压缩包且当前目录不是 Git 仓库。用法: bash linux/update.sh <archive.tar.gz>"
  exit 1
fi

echo "=== [3/5] 校验 Python 语法 ==="
python3 -m py_compile bot.py injected_js.py qr_login.py cdp_browser.py storage.py strategy.py notifier.py desktop_app.py web_server.py server_cli.py
echo "PY_COMPILE_OK"

echo "=== [4/5] 重启服务 ==="
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q '^magicknightbot-web\.service'; then
  if [ "$(id -u)" -eq 0 ]; then
    systemctl restart magicknightbot-web
  else
    sudo -n systemctl restart magicknightbot-web
  fi
  sleep 2
  STATE="$(systemctl is-active magicknightbot-web || true)"
  echo "SERVICE_STATE=${STATE}"
  if [ "$STATE" != "active" ]; then
    echo "[错误] 服务未正常启动，请检查 journalctl -u magicknightbot-web -n 50"
    exit 1
  fi
elif command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q '^magic-knight-web\.service'; then
  if [ "$(id -u)" -eq 0 ]; then
    systemctl restart magic-knight-web
  else
    sudo -n systemctl restart magic-knight-web
  fi
  sleep 2
  STATE="$(systemctl is-active magic-knight-web || true)"
  echo "SERVICE_STATE=${STATE}"
else
  echo "[提示] 未检测到 magicknightbot-web.service，请手动重启 server_cli.py --web"
fi

echo "=== [5/5] 端口鉴权自检 ==="
CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8765/ || echo '000')"
echo "NO_AUTH_HTTP=${CODE}（预期 401）"
echo "=== 更新完成（备份位于 ${BACKUP_DIR}）==="
