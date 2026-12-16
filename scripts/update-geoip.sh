#!/usr/bin/env bash
# @Moxin1044 2026-12-14
# 自动更新 GeoIP City 数据库（DB-IP Free City Lite，每月发布，无需账号）
# 用法: ./scripts/update-geoip.sh [目标路径]
set -euo pipefail

TARGET="${1:-/data/geoip/GeoLite2-City.mmdb}"
DIR="$(dirname "$TARGET")"
MONTH="$(date -u +%Y-%m)"
URL="https://download.db-ip.com/free/dbip-city-lite-${MONTH}.mmdb.gz"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "[geoip] 下载 $URL"
curl -fsSL --retry 3 --retry-delay 5 -A 'zhuzhuxia-geoip-updater' -o "$TMP/db.gz" "$URL"
gzip -dc "$TMP/db.gz" > "$TMP/db.mmdb"
SIZE=$(stat -c%s "$TMP/db.mmdb")
if [ "$SIZE" -lt 1000000 ]; then
  echo "[geoip] 文件异常（${SIZE} 字节），放弃更新" >&2
  exit 1
fi

mkdir -p "$DIR"
if [ -f "$TARGET" ]; then
  cp -f "$TARGET" "$TARGET.bak"
fi
# 先写临时文件再 mv，避免 api 进程读到半个文件
cp -f "$TMP/db.mmdb" "$TARGET.new"
mv -f "$TARGET.new" "$TARGET"
echo "[geoip] 已更新 $TARGET ($(du -h "$TARGET" | cut -f1), ${MONTH})"
