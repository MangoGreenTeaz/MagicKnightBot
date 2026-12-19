#!/usr/bin/env bash
set -euo pipefail

echo "=== 魔法骑士 · Linux 无头服务器环境检查 ==="
if ! command -v python3 >/dev/null 2>&1; then
  echo "[错误] 未找到 python3，请先安装 Python 3.9+"
  exit 1
fi
python3 --version

if ! command -v google-chrome >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
  echo "[提示] 未检测到 Chrome/Chromium，尝试自动安装..."
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y chromium || sudo apt-get install -y chromium-browser
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y chromium
  else
    echo "[错误] 请手动安装 chromium 或 google-chrome-stable"
    exit 1
  fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "[完成] 零 Python 第三方依赖，校验当前状态："
python3 "${SCRIPT_DIR}/server_cli.py" --status
