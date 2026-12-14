#!/usr/bin/env bash
# MC Copilot 安装脚本（不会删除任何已有文件，仅新增本工具相关文件）
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/mc-copilot}"
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="/etc/mc-copilot.env"

if [ "$(id -u)" -ne 0 ]; then
  echo "请用 root 运行：sudo bash deploy/install.sh" >&2
  exit 1
fi

echo "==> 检查 Python"
python3 -c 'import sys; assert sys.version_info >= (3, 9)' || { echo "需要 Python 3.9+"; exit 1; }

echo "==> 创建运行用户 mc-copilot（已存在则跳过）"
id -u mc-copilot >/dev/null 2>&1 || useradd -r -s /usr/sbin/nologin mc-copilot

echo "==> 复制程序到 $APP_DIR"
mkdir -p "$APP_DIR"
for f in "$SRC_DIR"/*.py "$SRC_DIR"/requirements.txt "$SRC_DIR"/run.sh; do
  cp "$f" "$APP_DIR"/
done
cp -r "$SRC_DIR"/static "$SRC_DIR"/samples "$SRC_DIR"/deploy "$SRC_DIR"/assets "$APP_DIR"/
chmod +x "$APP_DIR"/deploy/*.sh
mkdir -p "$APP_DIR/data"

echo "==> 创建虚拟环境并安装依赖"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -U pip -q
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt" -q

chown -R mc-copilot:mc-copilot "$APP_DIR"
chmod 700 "$APP_DIR/data"

echo "==> 生成环境变量文件（已存在则保留不动）"
if [ -f "$ENV_FILE" ]; then
  echo "    $ENV_FILE 已存在，跳过"
else
  INIT_PW="$(python3 -c 'import secrets,string;print("".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(12)))')"
  cat > "$ENV_FILE" <<ENV
# 后台管理密码的初始值；登录后台后可在「管理密码」里改，改完优先于这里
APP_PASSWORD=$INIT_PW
# 后台开关：0 则 /admin 与 /login 全部 404
ADMIN_ENABLED=1
# 是否允许探测 127.0.0.1 / 内网地址，默认关闭以防被当成扫描器
ALLOW_PRIVATE_PING=0
# 单 IP 每分钟请求数；AI 对话单独用 CHAT_RATE_PER_MIN（默认 15）
RATE_LIMIT_PER_MIN=60
# 诊断记忆保留天数与文件上限
ANALYSIS_RETENTION_DAYS=1
ANALYSIS_MAX_FILES=2000
ENV
  chmod 600 "$ENV_FILE"
  echo "    初始管理密码：$INIT_PW"
  echo "    （已写入 $ENV_FILE，登录后台后请立即修改）"
fi

echo "==> 安装 systemd 服务"
cp "$SRC_DIR/deploy/mc-copilot.service" /etc/systemd/system/mc-copilot.service
systemctl daemon-reload
systemctl enable --now mc-copilot

echo "==> 安装每日自动备份（03:20，保留 7 份）"
cp "$SRC_DIR/deploy/mc-copilot-backup.service" /etc/systemd/system/
cp "$SRC_DIR/deploy/mc-copilot-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now mc-copilot-backup.timer

echo "==> 限制 journal 占用（防止日志把磁盘写满）"
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/mc-copilot.conf <<CONF
[Journal]
SystemMaxUse=500M
SystemMaxFileSize=50M
MaxRetentionSec=90day
CONF
systemctl restart systemd-journald

echo
echo "完成。服务已在 127.0.0.1:8000 启动。"
echo "下一步："
echo "  1) 配置 Nginx 反向代理（参考 deploy/nginx.conf.example），放行 80/443"
echo "  2) 打开 https://你的域名/admin 登录后台，填 AI Key、站点图标、页脚备案"
echo "查看状态：systemctl status mc-copilot"
echo "查看日志：journalctl -u mc-copilot -f"
