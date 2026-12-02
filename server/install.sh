#!/usr/bin/env bash
# 局域网播放代理一键安装（自动识别 CPU 架构，不用自己查）
#
# 用法（在 Linux 机器上）：
#   curl -fsSL https://cdn.jsdelivr.net/gh/Hululu007/MyCatVodSpiders-Bin@main/server/install.sh | sudo bash
# 或先把本脚本拷到机器上：
#   sudo bash install.sh
#
# 可重复执行 = 升级：病毒本已存在会跳过下载（想强制更新先删掉 /opt/video-proxy-server/video-proxy-server）。
# 端口默认 12350，可用环境变量改：PROXY_PORT=12345 sudo -E bash install.sh
set -euo pipefail

REPO="Hululu007/MyCatVodSpiders-Bin"
BRANCH="main"
PORT="${PROXY_PORT:-12350}"
INSTALL_DIR="/opt/video-proxy-server"
BIN="$INSTALL_DIR/video-proxy-server"
SERVICE="video-proxy-server"

log() { printf '\n[*] %s\n' "$*"; }
die() { printf '\n[×] %s\n' "$*" >&2; exit 1; }
elf_ok() { [ "$(head -c4 "$1" 2>/dev/null | od -An -tx1 | tr -d ' \n')" = "7f454c46" ]; }

[ "$(id -u)" -eq 0 ] || die "请用 root 运行：sudo bash install.sh"

# ---- 1. 自动识别架构（用户不用管是 x86 还是 ARM）----
ARCH_RAW="$(uname -m)"
case "$ARCH_RAW" in
  x86_64|amd64)   FILE="video-proxy-server-linux-amd64"; ARCH="amd64" ;;
  aarch64|arm64)  FILE="video-proxy-server-linux-arm64"; ARCH="arm64" ;;
  *) die "没识别的架构：$ARCH_RAW。本项目只提供 amd64 / arm64 二进制" ;;
esac
log "检测到架构 $ARCH_RAW → 使用 $FILE"

mkdir -p "$INSTALL_DIR"

# ---- 2. 下载二进制（多个源依次试，国内通常第 1、2 个就通）----
if [ -x "$BIN" ] && elf_ok "$BIN"; then
  log "已有二进制且校验通过，跳过下载（要更新请先删除 $BIN 再跑）"
else
  BASE_PATH="server/$FILE"
  URLS=(
    "https://gcore.jsdelivr.net/gh/$REPO@$BRANCH/$BASE_PATH"
    "https://ghproxy.net/https://raw.githubusercontent.com/$REPO/$BRANCH/$BASE_PATH"
    "https://fastly.jsdelivr.net/gh/$REPO@$BRANCH/$BASE_PATH"
    "https://cdn.jsdelivr.net/gh/$REPO@$BRANCH/$BASE_PATH"
    "https://raw.githubusercontent.com/$REPO/$BRANCH/$BASE_PATH"
  )
  TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
  ok=0
  for u in "${URLS[@]}"; do
    log "尝试下载：$u"
    if curl -fSL --connect-timeout 10 --max-time 180 "$u" -o "$TMP" \
       && [ "$(stat -c%s "$TMP" 2>/dev/null || echo 0)" -gt 1000000 ] \
       && elf_ok "$TMP"; then
      ok=1; break
    fi
  done
  [ "$ok" -eq 1 ] || die "所有下载源都失败。可在别的机器下载 $FILE 传到本机，放到 $BIN 后再跑本脚本"
  install -m 755 "$TMP" "$BIN"
  log "已安装二进制：$BIN ($(stat -c%s "$BIN") bytes)"
fi

# ---- 3. 注册常驻服务 ----
if command -v systemctl >/dev/null 2>&1 && [ -d /etc/systemd/system ]; then
  log "写入 systemd 服务 $SERVICE.service（端口 $PORT）"
  cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=LAN video playback proxy (luserver-v2)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=PROXY_PORT=$PORT
ExecStart=$BIN
Restart=on-failure
RestartSec=3
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now "$SERVICE"
else
  log "没检测到 systemd（可能是 OpenWrt/Alpine），请自行加开机启动；现在手动拉起一次："
  echo "  PROXY_PORT=$PORT nohup $BIN >/tmp/$SERVICE.log 2>&1 &"
  PROXY_PORT="$PORT" nohup "$BIN" >"/tmp/$SERVICE.log" 2>&1 &
fi

# ---- 4. 防火墙：ufw 开着就自动放行本机所在网段（默认 deny incoming 会挡住局域网）----
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -qi 'active\|激活'; then
  LOCAL_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  if [ -n "$LOCAL_IP" ]; then
    LOCAL_CIDR="${LOCAL_IP%.*}.0/24"
    log "检测到 ufw 已开启，自动放行 $LOCAL_CIDR 访问 $PORT 端口"
    ufw allow from "$LOCAL_CIDR" to any port "$PORT" proto tcp >/dev/null 2>&1 || true
  fi
fi

# ---- 5. 验证并告诉用户手机填什么 ----
sleep 2
V="$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/version" 2>/dev/null || true)"
if [ "$V" != "luserver-v2" ]; then
  die "服务没起来或版本不对（/version='$V'）。查日志：journalctl -u $SERVICE -n 50；或 cat /tmp/$SERVICE.log"
fi
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -n "$IP" ] || IP="<填本机局域网IP>"

log "完成 ✓"
echo
echo "  App 端：配置 → 网盘 → 播放代理服务器地址，填  $IP:$PORT"
echo "  本机验证：curl http://127.0.0.1:$PORT/version  →  $V"
echo "  防火墙：若开了 ufw，执行  ufw allow from 192.168.0.0/16 to any port $PORT proto tcp"
echo "  查日志：journalctl -u $SERVICE -f"
echo "  升级：删除 $BIN 后重新跑本脚本"
