#!/usr/bin/env bash
set -euo pipefail

# MagicKnightBot Linux 一键安全无缝更新脚本（兼容 v0.0.1 / v0.0.2 / v0.0.3 升级）
# 用法：
#   1) 从 GitHub 拉取更新：  bash linux/update.sh
#   2) 从压缩包覆盖更新：    bash linux/update.sh /root/douyu-magic-knight-linux-web.tar.gz
#
# 安全保证：严格保留 .env、config.json、daily_stats.json、chrome_profile/、avatars/、logs/

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

export PAGER=cat
export SYSTEMD_PAGER=cat
export GIT_PAGER=cat

TS="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${APP_DIR}/backup_${TS}"
mkdir -p "$BACKUP_DIR"

CODE_FILES=(
  bot.py injected_js.py qr_login.py cdp_browser.py storage.py strategy.py
  notifier.py douyu_sign.py qmx_redbag.py desktop_app.py web_server.py server_cli.py
  requirements.txt .env.example
)

OLD_FILES=(
  knight_gui.py
  knight_gui.spec
  DEPLOY_FOR_AGENT.md
)

_run_priv() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo -n "$@"
  fi
}

echo "=== [1/6] 备份现有代码至 ${BACKUP_DIR} ==="
for f in "${CODE_FILES[@]}"; do
  [ -f "$f" ] && cp -p "$f" "${BACKUP_DIR}/"
done
[ -d web ] && cp -rp web "${BACKUP_DIR}/web"

echo "=== [2/6] 更新代码与静态资源 ==="
if [ $# -ge 1 ] && [ -f "$1" ]; then
  ARCHIVE="$1"
  TMP_DIR="$(mktemp -d /tmp/mk_update.XXXXXX)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  tar -xzf "$ARCHIVE" -C "$TMP_DIR" --strip-components=1
  for f in "${CODE_FILES[@]}"; do
    [ -f "${TMP_DIR}/${f}" ] && cp -f "${TMP_DIR}/${f}" "${APP_DIR}/${f}"
  done
  [ -d "${TMP_DIR}/web" ] && rm -rf "${APP_DIR}/web" && cp -rp "${TMP_DIR}/web" "${APP_DIR}/web"
  [ -d "${TMP_DIR}/game_data" ] && rm -rf "${APP_DIR}/game_data" && cp -rp "${TMP_DIR}/game_data" "${APP_DIR}/game_data"
  [ -d "${TMP_DIR}/linux" ] && rm -rf "${APP_DIR}/linux" && cp -rp "${TMP_DIR}/linux" "${APP_DIR}/linux"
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

echo "=== [3/6] 校验 Python 语法 ==="
python3 -m py_compile bot.py injected_js.py qr_login.py cdp_browser.py storage.py strategy.py notifier.py douyu_sign.py qmx_redbag.py desktop_app.py web_server.py server_cli.py
echo "PY_COMPILE_OK"

echo "=== [4/6] 同步 systemd 服务并重启 ==="
if command -v systemctl >/dev/null 2>&1; then
  # 迁移旧版 v0.0.1 服务单元（先停用释放 8765 端口，避免冲突）
  for old_svc in magic-knight-web.service magic-knight.service; do
    if [ -f "/etc/systemd/system/${old_svc}" ] || systemctl list-unit-files --no-pager 2>/dev/null | grep -q "^${old_svc}"; then
      echo "检测到旧服务 ${old_svc}，正在停用并移除..."
      _run_priv systemctl disable --now "$old_svc" || true
      _run_priv rm -f "/etc/systemd/system/${old_svc}" || true
    fi
  done

  if [ -f "${APP_DIR}/linux/magicknightbot-web.service" ]; then
    TMP_UNIT="$(mktemp /tmp/mk_unit.XXXXXX)"
    sed -e "s|/opt/douyu-magic-knight|${APP_DIR}|g" -e "s|/opt/MagicKnightBot|${APP_DIR}|g" \
      "${APP_DIR}/linux/magicknightbot-web.service" > "$TMP_UNIT"
    _run_priv cp -f "$TMP_UNIT" /etc/systemd/system/magicknightbot-web.service
    rm -f "$TMP_UNIT"
    _run_priv systemctl daemon-reload
    _run_priv systemctl enable magicknightbot-web.service >/dev/null 2>&1 || true
    _run_priv systemctl restart magicknightbot-web.service
    sleep 2
    STATE="$(systemctl is-active magicknightbot-web.service || true)"
    echo "SERVICE_STATE=${STATE}"
    if [ "$STATE" != "active" ]; then
      echo "[错误] 服务未正常启动，请检查 journalctl -u magicknightbot-web -n 50"
      exit 1
    fi
  else
    echo "[提示] 未找到 linux/magicknightbot-web.service，请手动重启 server_cli.py --web"
  fi
else
  echo "[提示] 未检测到 systemctl，请手动重启 server_cli.py --web"
fi

echo "=== [5/6] 清理已知废弃残留文件 ==="
for old_f in "${OLD_FILES[@]}"; do
  if [ -f "${APP_DIR}/${old_f}" ]; then
    rm -f "${APP_DIR}/${old_f}"
    echo "已清理废弃文件: ${old_f}"
  fi
done

echo "=== [6/6] 端口鉴权自检 ==="
CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8765/ || echo '000')"
echo "NO_AUTH_HTTP=${CODE}（预期 401）"
echo "=== 更新完成（备份位于 ${BACKUP_DIR}）==="
