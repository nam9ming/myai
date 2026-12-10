#!/bin/bash
# launchd가 실행하는 공개 백엔드. 외부에서 직접 접속하지 못하도록 127.0.0.1에만 연다.
# DB 접속값과 Java 경로는 setup.sh가 만든 shared/env(0600)에서 읽는다.
set -euo pipefail
ROOT=${DEPLOY_ROOT:-$HOME/myai-deploy}
log="$ROOT/logs/backend.log"
mkdir -p "$ROOT/logs"
# shortcut: 시작할 때만 50MiB를 넘은 로그를 한 세대 보관한다. 오래 켜 두며 로그가 많아지면 newsyslog로 바꾼다.
if [[ -f $log && $(wc -c < "$log") -gt 52428800 ]]; then mv -f "$log" "$log.1"; fi
exec >>"$log" 2>&1
set -a
# shellcheck source=/dev/null
source "$ROOT/shared/env"
set +a
# setup.sh용 MySQL 비밀번호(root 포함)는 공개 백엔드에 넘기지 않는다. 백엔드는 DB_*만 쓴다.
unset MYSQL_PASSWORD MYSQL_ROOT_PASSWORD
exec "$JAVA" -jar "$ROOT/current/backend.jar" --server.address=127.0.0.1 --server.port=8080
