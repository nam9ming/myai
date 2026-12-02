#!/bin/bash
# 맥미니 최초 준비(배포 계정으로 실행, sudo 불필요). 다시 실행해도 이미 만든 비밀값·DB·인증서는 그대로 둔다.
#   사용: deploy/noctide/setup.sh <CI 배포용 SSH 공개키 파일>
# 하는 일: Java 21·MySQL 8.4 설치, 배포 폴더·DB 접속값, MySQL 데이터 폴더 초기화(127.0.0.1:3307),
#          자체 서명 원본 인증서, 배포 키(강제 명령 receive.sh), Caddy 사이트 블록과 시스템 서비스 plist 생성.
# 시스템 서비스 설치(install-daemons.sh)와 Caddy 적용(/etc/caddy)은 root 권한이 필요해 하지 않는다. README를 따른다.
set -euo pipefail
umask 077
export PATH=/opt/homebrew/bin:$PATH

ROOT=${DEPLOY_ROOT:-$HOME/myai-deploy}
HERE=$(cd "$(dirname "$0")" && pwd)
PUBKEY=${1:?CI 배포용 SSH 공개키 파일 경로를 인자로 주세요.}
"$HERE/authorize-key.sh" --check "$PUBKEY"   # 잘못된 키면 아무것도 설치하기 전에 멈춘다.
JAVA=/opt/homebrew/opt/openjdk@21/bin/java
MYSQL=/opt/homebrew/opt/mysql@8.4/bin

[[ -x $JAVA ]] || brew install openjdk@21
[[ -x $MYSQL/mysqld ]] || brew install mysql@8.4
mkdir -p "$ROOT"/{bin,shared/launchd,releases,logs,certs,mysql}
install -m 700 "$HERE/receive.sh" "$HERE/run-backend.sh" "$HERE/apply-caddy.sh" "$ROOT/bin/"
# 배포 중 웹 파일을 찾지 못할 때 Caddy가 보여 주는 화면. 릴리스와 따로 두어 릴리스가 없어도 열린다.
install -m 600 "$HERE/maintenance.html" "$ROOT/shared/maintenance.html"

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
set -a
# shellcheck source=/dev/null
source "$ROOT/shared/env"
set +a

# MySQL은 루프백 3307에만 연다. 소켓·데이터·로그는 배포 폴더 안에 둔다.
cat > "$ROOT/shared/my.cnf" <<EOF
[mysqld]
datadir=$ROOT/mysql/data
socket=$ROOT/mysql/mysqld.sock
pid-file=$ROOT/mysql/mysqld.pid
log-error=$ROOT/logs/mysql.err
bind-address=127.0.0.1
port=3307
mysqlx=OFF
EOF

# 계정·root 비밀번호까지 끝났다는 표시. 데이터 폴더만 있고 표시가 없으면 초기화가 중간에 끊긴 것이다.
bootstrapped="$ROOT/mysql/.bootstrapped"
if [[ -d $ROOT/mysql/data && ! -f $bootstrapped ]]; then
  echo "MySQL 초기화가 끝나지 않은 데이터 폴더가 있습니다. 비밀번호 없는 root가 남았을 수 있으니 $ROOT/mysql/data 를 확인해 지운 뒤 다시 실행하세요." >&2
  exit 1
fi
if [[ ! -d $ROOT/mysql/data ]]; then
  ! nc -z 127.0.0.1 3307 2>/dev/null || { echo "127.0.0.1:3307을 다른 프로그램이 쓰고 있습니다." >&2; exit 1; }
  "$MYSQL/mysqld" --defaults-file="$ROOT/shared/my.cnf" --initialize-insecure
  # 처음 한 번만 임시로 띄워 DB·계정을 만들고 root 비밀번호를 정한 뒤 내린다. 이후는 시스템 서비스가 띄운다.
  # 비밀번호 없는 root가 다른 계정에 열리지 않도록 TCP를 끄고, 배포 계정만 쓸 수 있는 소켓으로만 접속한다.
  "$MYSQL/mysqld" --defaults-file="$ROOT/shared/my.cnf" --skip-networking &
  bootstrap_pid=$!
  trap 'kill "$bootstrap_pid" 2>/dev/null || true' EXIT   # 아래에서 실패하면 임시 서버를 내린다.
  for ((attempt = 0; attempt < 60; attempt++)); do
    "$MYSQL/mysqladmin" --socket="$ROOT/mysql/mysqld.sock" -uroot ping --silent >/dev/null 2>&1 && break
    sleep 1
  done
  "$MYSQL/mysql" --socket="$ROOT/mysql/mysqld.sock" -uroot <<EOF
CREATE DATABASE myai CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'myai'@'127.0.0.1' IDENTIFIED BY '$DB_PASSWORD';
CREATE USER 'myai'@'localhost' IDENTIFIED BY '$DB_PASSWORD';
GRANT ALL PRIVILEGES ON myai.* TO 'myai'@'127.0.0.1', 'myai'@'localhost';
ALTER USER 'root'@'localhost' IDENTIFIED BY '$MYSQL_ROOT_PASSWORD';
EOF
  MYSQL_PWD="$MYSQL_ROOT_PASSWORD" "$MYSQL/mysqladmin" --socket="$ROOT/mysql/mysqld.sock" -uroot shutdown
  wait "$bootstrap_pid" || true
  trap - EXIT
  touch "$bootstrapped"
fi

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
for label in dev.noctide.myai-mysql dev.noctide.myai-backend; do
  sed -e "s#__ROOT__#$ROOT#g" -e "s#__USER__#$(id -un)#g" -e "s#__HOME__#$HOME#g" -e "s#__MYSQLD__#$MYSQL/mysqld#g" \
    "$HERE/$label.plist" > "$ROOT/shared/launchd/$label.plist"
  plutil -lint "$ROOT/shared/launchd/$label.plist" >/dev/null
done

"$HERE/authorize-key.sh" "$ROOT" "$PUBKEY"

echo "준비 완료: $ROOT (MySQL 127.0.0.1:3307, 백엔드 127.0.0.1:8080)"
echo "다음: sudo $HERE/install-daemons.sh 로 시스템 서비스를 설치하고, sudo $ROOT/bin/apply-caddy.sh 로 Caddy 블록을 적용한다."
