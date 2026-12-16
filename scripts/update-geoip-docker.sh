#!/usr/bin/env bash
# @Moxin1044 2026-12-14
# 在宿主机上下载新版 GeoIP 数据库并拷进 api 容器的 /data/geoip。
# 供 cron 每月调用一次。
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

"$PROJECT/scripts/update-geoip.sh" "$TMP/GeoLite2-City.mmdb"

cd "$PROJECT"
newgrp docker <<EOF
docker compose exec -T api mkdir -p /data/geoip
docker compose cp "$TMP/GeoLite2-City.mmdb" api:/data/geoip/GeoLite2-City.mmdb
EOF
echo "[geoip] 已同步到 api 容器，新文件在下次查询时自动生效（按 mtime 失效缓存）"
