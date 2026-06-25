#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  X → Discord Monitor  一键部署脚本
#  适用：Ubuntu 22.04 (腾讯云)
#  用法：sudo bash setup.sh
# ═══════════════════════════════════════════════════════════════
set -euo pipefail

APP_DIR="/home/ubuntu/x-monitor"
VENV_DIR="$APP_DIR/venv"

export DEBIAN_FRONTEND=noninteractive

echo "══════════════════════════════════════"
echo "  X → Discord Monitor 部署"
echo "══════════════════════════════════════"

# ── 1. 系统依赖 ──
echo ""
echo "[1/4] 安装系统依赖..."
apt-get update -qq
apt-get install -y -qq python3 python3-pip python3-venv

# ── 2. Python 虚拟环境（每次重建，确保干净） ──
echo "[2/4] 配置 Python 虚拟环境..."
rm -rf "$VENV_DIR"
python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install --upgrade pip -q
"$VENV_DIR/bin/pip" install -r "$APP_DIR/requirements.txt" -q
echo "  ✅ venv 已就绪"

# ── 3. 配置文件 ──
echo "[3/4] 检查配置文件..."
if [ ! -f "$APP_DIR/config.json" ]; then
    if [ -f "$APP_DIR/config.example.json" ]; then
        cp "$APP_DIR/config.example.json" "$APP_DIR/config.json"
        echo "  ⚠️  已从模板创建 config.json，请编辑填入账号和 Webhook"
    else
        echo "  ❌ 缺少 config.json，请手动创建"
        exit 1
    fi
fi
echo "  ✅ config.json 已就绪"

# ── 4. 权限 & systemd ──
echo "[4/4] 安装 systemd 服务..."
chown -R ubuntu:ubuntu "$APP_DIR"
cp "$APP_DIR/x-monitor.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable x-monitor
systemctl restart x-monitor

sleep 3
echo ""
echo "══════════════════════════════════════"
echo "  ✅ 部署完成！"
echo "══════════════════════════════════════"
echo ""
systemctl status x-monitor --no-pager -l || true
echo ""
echo "常用命令："
echo "  systemctl status x-monitor      查看状态"
echo "  journalctl -u x-monitor -f      实时日志"
echo "  tail -f $APP_DIR/monitor.log    文件日志"
echo "  systemctl restart x-monitor     重启服务"
