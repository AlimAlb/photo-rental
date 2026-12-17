#!/usr/bin/env bash
set -euo pipefail

image=${1:?Usage: scripts/check_container.sh IMAGE REPORT_DIRECTORY [smoke]}
reports=${2:?REPORT_DIRECTORY required}
mode=${3:-passive}
mkdir -p "$reports"
net="photo-rental-ek3-$$"
app="$net-app"
zap="$net-zap"
zap_image=${ZAP_IMAGE:-ghcr.io/zaproxy/zaproxy:stable}

cleanup() {
  docker rm -f "$app" "$zap" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker network create --internal "$net" >/dev/null
docker run -d --name "$app" --network "$net" --network-alias rental-app \
  --read-only --tmpfs /data:rw,uid=10001,gid=10001,mode=0700 "$image" >/dev/null
for attempt in {1..25}; do
  if docker exec "$app" python -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:8000/catalog", timeout=1).close()' >/dev/null 2>&1; then
    break
  fi
  if [ "$attempt" -eq 25 ]; then
    docker logs "$app"
    exit 1
  fi
  sleep 1
done
docker exec -i "$app" python - < scripts/dynamic_check.py > "$reports/http-direct.json"
if [ "$mode" = smoke ]; then
  exit 0
fi

docker run -d --name "$zap" --network "$net" --network-alias rental-zap "$zap_image" \
  zap.sh -daemon -host 0.0.0.0 -port 8090 -config mode=safe -config api.disablekey=true \
  -config 'api.addrs.addr.name=.*' -config api.addrs.addr.regex=true >/dev/null
for attempt in {1..45}; do
  if docker exec "$app" python -c 'from urllib.request import urlopen; urlopen("http://rental-zap:8090/JSON/core/view/version/", timeout=1).close()' >/dev/null 2>&1; then
    break
  fi
  if [ "$attempt" -eq 45 ]; then
    docker logs "$zap"
    exit 1
  fi
  sleep 1
done
docker exec -i "$app" python - --proxy < scripts/dynamic_check.py > "$reports/http-via-zap.json"
docker exec -i "$app" python - < scripts/zap_report.py > "$reports/zap-passive.json"
