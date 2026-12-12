#!/usr/bin/env bash
# MC Copilot 数据备份：每天把 data/ 与站点配置打包，保留最近若干份。
#
# 退出码约定（配合 systemd 的 failed 状态做告警）：
#   0 = 备份成功
#   1 = 备份失败（打包出错、目录不可写）
#   2 = 备份成功，但根分区使用率超过阈值，需要清理磁盘
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/mc-copilot}"
DEST="${BACKUP_DIR:-/var/backups/mc-copilot}"
KEEP="${KEEP:-7}"
DISK_WARN="${DISK_WARN:-85}"
STAMP="$(date +%Y%m%d-%H%M%S)"

if [ ! -d "$APP_DIR/data" ]; then
  echo "找不到数据目录：$APP_DIR/data" >&2
  exit 1
fi

mkdir -p "$DEST"
# data/ 里有诊断记忆、统计、审计与分享快照，可能含玩家名和日志片段，只给 owner 读
chmod 700 "$DEST"

echo "==> 备份 $APP_DIR/data 到 $DEST"
if ! tar czf "$DEST/data-$STAMP.tar.gz" -C "$APP_DIR" data; then
  echo "打包 data 失败" >&2
  exit 1
fi

# 后台密码、AI Key、站点信息都在这里，丢了等于重新配一遍站
if [ -f /etc/mc-copilot.env ]; then
  tar czf "$DEST/etc-$STAMP.tar.gz" -C /etc mc-copilot.env
fi

chmod 600 "$DEST"/*-"$STAMP".tar.gz

# 只保留最近 $KEEP 份。按修改时间倒序，第 KEEP+1 份之后的全删。
find "$DEST" -maxdepth 1 -type f -name 'data-*.tar.gz' -printf '%T@ %p\n' \
  | sort -rn | tail -n +$((KEEP + 1)) | cut -d' ' -f2- \
  | while read -r old; do rm -f "$old"; done

find "$DEST" -maxdepth 1 -type f -name 'etc-*.tar.gz' -printf '%T@ %p\n' \
  | sort -rn | tail -n +$((KEEP + 1)) | cut -d' ' -f2- \
  | while read -r old; do rm -f "$old"; done

SIZE="$(du -sh "$DEST" | cut -f1)"
COUNT="$(find "$DEST" -maxdepth 1 -type f -name 'data-*.tar.gz' | wc -l)"
USE="$(df -P / | awk 'NR == 2 { gsub(/%/, "", $5); print $5 }')"

echo "备份完成：$DEST 共 $SIZE（$COUNT 份），根分区已用 ${USE}%"

if [ "$USE" -ge "$DISK_WARN" ]; then
  echo "警告：根分区已用 ${USE}%，超过 ${DISK_WARN}%。请清理 journal 或旧备份，否则写入会失败。" >&2
  exit 2
fi

exit 0
