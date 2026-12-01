#!/bin/bash
# 맥미니 최초 준비(배포 계정으로 실행, sudo 불필요). 다시 실행해도 이미 만든 비밀값·DB·인증서는 그대로 둔다.
#   사용: deploy/noctide/setup.sh <CI 배포용 SSH 공개키 파일>
# 하는 일: Java 21 설치, 배포 폴더·DB 접속값, MySQL 8.4.13 컨테이너(127.0.0.1:3307), 자체 서명 원본 인증서,
#          백엔드 launchd 서비스, 배포 키(강제 명령 receive.sh), Caddy 사이트 블록 생성.
# Caddy 적용(/etc/caddy)은 root 권한이 필요해 하지 않는다. README의 직접 할 일을 따른다.
set -euo pipefail
umask 077
export PATH=/opt/homebrew/bin:$PATH

ROOT=${DEPLOY_ROOT:-$HOME/myai-deploy}
HERE=$(cd "$(dirname "$0")" && pwd)
PUBKEY=${1:?CI 배포용 SSH 공개키 파일 경로를 인자로 주세요.}
"$HERE/authorize-key.sh" --check "$PUBKEY"   # 잘못된 키면 아무것도 설치하기 전에 멈춘다.
JAVA=/opt/homebrew/opt/openjdk@21/bin/java
LABEL=dev.noctide.myai-backend

[[ -x $JAVA ]] || brew install openjdk@21
mkdir -p "$ROOT"/{bin,shared,releases,logs,certs}
install -m 700 "$HERE/receive.sh" "$HERE/run-backend.sh" "$ROOT/bin/"

if [[ ! -f $ROOT/shared/env ]]; then
  password=$(openssl rand -hex 24)
  {
    printf "MYSQL_PASSWORD='%s'\n" "$password"
    printf "MYSQL_ROOT_PASSWORD='%s'\n" "$(openssl rand -hex 24)"
    printf "DB_USERNAME='myai'\nDB_PASSWORD='%s'\n" "$password"
    printf "DB_URL='jdbc:mysql://127.0.0.1:3307/myai?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&characterEncoding=UTF-8'\n"
    printf "JAVA='%s'\n" "$JAVA"
  } > "$ROOT/shared/env"
fi

if [[ $(docker inspect -f '{{.State.Running}}' myai-mysql 2>/dev/null) == false ]]; then
  docker start myai-mysql >/dev/null
elif ! docker inspect myai-mysql >/dev/null 2>&1; then
  (
    set -a
    # shellcheck source=/dev/null
    source "$ROOT/shared/env"
    set +a
    docker run -d --name myai-mysql --restart unless-stopped -p 127.0.0.1:3307:3306 \
      -v myai-mysql-data:/var/lib/mysql -e MYSQL_DATABASE=myai -e MYSQL_USER=myai \
      -e MYSQL_PASSWORD -e MYSQL_ROOT_PASSWORD mysql:8.4.13 >/dev/null
  )
fi
for ((attempt = 0; attempt < 90; attempt++)); do
  docker exec myai-mysql mysqladmin ping -h 127.0.0.1 --silent >/dev/null 2>&1 && break
  sleep 1
done
(( attempt < 90 )) || { echo "MySQL 컨테이너가 준비되지 않았습니다." >&2; exit 1; }

if [[ ! -f $ROOT/certs/origin.key ]]; then
  # Cloudflare SSL "Full" 모드용 원본 인증서. 브라우저는 Cloudflare 인증서를 보므로 자체 서명으로 충분하다.
  # -addext가 없는 LibreSSL에서도 되도록 SAN을 설정 파일로 넘긴다.
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
    -config <(printf '[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=v3\n[dn]\nCN=noctide.dev\n[v3]\nsubjectAltName=DNS:noctide.dev,DNS:*.noctide.dev\n') \
    -keyout "$ROOT/certs/origin.key" -out "$ROOT/certs/origin.crt" 2>/dev/null
fi
openssl x509 -in "$ROOT/certs/origin.crt" -noout -text | grep -q 'DNS:\*\.noctide\.dev' \
  || { echo "원본 인증서에 *.noctide.dev SAN이 없습니다." >&2; exit 1; }

sed "s#__ROOT__#$ROOT#g" "$HERE/Caddyfile.noctide" > "$ROOT/shared/Caddyfile.noctide"

install_agent() {
  local label=$1 plist="$HOME/Library/LaunchAgents/$1.plist"
  sed "s#__ROOT__#$ROOT#g" "$HERE/$label.plist" > "$plist"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  # bootout은 비동기라 해제가 끝나기 전에 bootstrap하면 실패한다. 해제를 기다렸다가 몇 번 다시 시도한다.
  for ((attempt = 0; attempt < 15; attempt++)); do
    launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1 || break
    sleep 1
  done
  for ((attempt = 0; attempt < 5; attempt++)); do
    launchctl bootstrap "gui/$(id -u)" "$plist" 2>/dev/null && break
    sleep 2
  done
  launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1 || { echo "launchd 서비스 $label을 등록하지 못했습니다." >&2; exit 1; }
}
mkdir -p "$HOME/Library/LaunchAgents"
# 로그인할 때 colima를 켠다(이미 켜져 있으면 그대로). MySQL 컨테이너는 unless-stopped라 Docker와 함께 뜬다.
install_agent dev.noctide.colima
install_agent "$LABEL"

"$HERE/authorize-key.sh" "$ROOT" "$PUBKEY"

echo "준비 완료: $ROOT (MySQL 127.0.0.1:3307, 백엔드 127.0.0.1:8080, Caddy 블록 $ROOT/shared/Caddyfile.noctide)"
