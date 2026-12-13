#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════
#  X → Discord Monitor  一键部署脚本
#  在你的 Mac Terminal 中运行：
#      chmod +x deploy.sh && ./deploy.sh
# ═══════════════════════════════════════════════════════════
set -euo pipefail

SSH_KEY="$HOME/Documents/my_new_key.pem"
SSH_HOST="ubuntu@43.131.233.10"
APP_DIR="/home/ubuntu/x-monitor"
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)"

# 国内直连境外 VPS 常被阻断，改走本地 SOCKS5 代理（Clash/Surge 等）。
# 若你的网络无需代理，将 PROXY 置空即可。
PROXY="127.0.0.1:7897"
SSH_PROXY_OPTS=()
[[ -n "$PROXY" ]] && SSH_PROXY_OPTS=(-o "ProxyCommand=nc -X 5 -x $PROXY -w 30 %h %p" -o "ServerAliveInterval=15" -o "ServerAliveCountMax=4")

echo "══════════════════════════════════════"
echo "  X → Discord Monitor  一键部署"
echo "  服务器: $SSH_HOST"
echo "══════════════════════════════════════"

# ── 1. 上传文件 ──
echo ""
echo "[1/4] 上传文件到服务器..."
ssh -i "$SSH_KEY" "${SSH_PROXY_OPTS[@]}" "$SSH_HOST" "mkdir -p $APP_DIR"

scp -i "$SSH_KEY" "${SSH_PROXY_OPTS[@]}" \
    "$LOCAL_DIR/x_monitor.py" \
    "$LOCAL_DIR/config.json" \
    "$LOCAL_DIR/.env" \
    "$LOCAL_DIR/requirements.txt" \
    "$LOCAL_DIR/x-monitor.service" \
    "$LOCAL_DIR/logrotate.conf" \
    "$SSH_HOST:$APP_DIR/"

echo "  ✅ 文件已上传"

# ── 2. 安装依赖 ──
echo ""
echo "[2/4] 安装 Python 依赖..."
ssh -i "$SSH_KEY" "${SSH_PROXY_OPTS[@]}" "$SSH_HOST" bash -s << 'REMOTE'
set -euo pipefail
APP_DIR="/home/ubuntu/x-monitor"

# 安装 Python3 + venv（如果没有）
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-pip python3-venv

# 强制重建虚拟环境（避免系统 python 升级后 venv 符号链接损坏）
rm -rf "$APP_DIR/venv"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --upgrade pip -q
"$APP_DIR/venv/bin/pip" install -r "$APP_DIR/requirements.txt" -q

# 确保文件属主正确（防止 root 运行导致 ubuntu 用户无权限写入日志）
sudo chown -R ubuntu:ubuntu "$APP_DIR"
echo "  ✅ 依赖已安装"
REMOTE

# ── 3. 安装 systemd 服务 ──
echo ""
echo "[3/4] 配置 systemd 服务..."
ssh -i "$SSH_KEY" "${SSH_PROXY_OPTS[@]}" "$SSH_HOST" bash -s << 'REMOTE'
set -euo pipefail
APP_DIR="/home/ubuntu/x-monitor"

sudo cp "$APP_DIR/x-monitor.service" /etc/systemd/system/
sudo install -m 644 "$APP_DIR/logrotate.conf" /etc/logrotate.d/x-monitor
sudo systemctl daemon-reload
sudo systemctl enable x-monitor
echo "  ✅ systemd 已配置"
REMOTE

# ── 4. 启动服务 ──
echo ""
echo "[4/4] 启动服务..."
ssh -i "$SSH_KEY" "${SSH_PROXY_OPTS[@]}" "$SSH_HOST" bash -s << 'REMOTE'
set -euo pipefail
sudo systemctl restart x-monitor
sleep 2
sudo systemctl status x-monitor --no-pager -l || true
REMOTE

echo ""
echo "══════════════════════════════════════"
echo "  ✅ 部署完成！"
echo "══════════════════════════════════════"
echo ""
echo "常用命令（在服务器上）："
echo "  systemctl status x-monitor      查看状态"
echo "  journalctl -u x-monitor -f      实时日志"
echo "  tail -f /home/ubuntu/x-monitor/monitor.log  文件日志"
echo "  systemctl restart x-monitor     重启服务"
