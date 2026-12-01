#!/usr/bin/env bash
# 프런트엔드 개발용 시민 API 서버. 일회용 MySQL에 합성 시민 공지 1건을 등록·승인·공개하고 public 서버를 띄운다.
# 개발 DB(compose의 myai_dev)·실제 자료를 쓰지 않으며, 끝나면(Ctrl-C) 컨테이너와 임시 파일을 지운다.
# 필요: Docker, Java 21, Python 3. 사용: backend/scripts/citizen-dev-server.sh  (PORT·CORS_ALLOWED_ORIGIN 선택)
set -euo pipefail
cd "$(dirname "$0")/../.."
PORT=${PORT:-8080}
ORIGIN=${CORS_ALLOWED_ORIGIN:-http://localhost:5173}
# 이미 떠 있는 다른 서버의 /health를 새 서버 준비로 오인하지 않게, 포트가 비었는지 먼저 확인한다.
port_free() { python3 -c 'import socket, sys; socket.socket().bind(("127.0.0.1", int(sys.argv[1])))' "$1" 2>/dev/null; }
port_free "$PORT" || { echo "포트 ${PORT}를 이미 다른 프로그램이 쓰고 있습니다. PORT=<다른 번호>로 실행해 주세요." >&2; exit 1; }
java21() { "$1" -version 2>&1 | grep -q 'version "21'; }
JAVA=${JAVA_HOME:+$JAVA_HOME/bin/}java
# JAVA_HOME이 다른 판(예: 17)이면 macOS의 Java 21을 찾는다.
if ! java21 "$JAVA" && [ -x /usr/libexec/java_home ]; then
  JAVA_HOME=$(/usr/libexec/java_home -v 21 2>/dev/null || true)
  JAVA=${JAVA_HOME:+$JAVA_HOME/bin/}java
fi
java21 "$JAVA" || { echo "Java 21이 필요합니다(JAVA_HOME 확인)." >&2; exit 1; }
[ -n "${JAVA_HOME:-}" ] && export JAVA_HOME  # Gradle(bootJar)도 같은 Java 21을 쓴다.
JAR=backend/build/libs/myai-backend-0.1.0.jar
# 백엔드를 고친 뒤에도 예전 JAR을 쓰지 않게 매번 빌드한다(바뀐 것이 없으면 Gradle이 건너뛴다).
./backend/gradlew -q -p backend bootJar

WORK=$(mktemp -d)
container=""
server=""
cleanup() {
  if [ -n "$server" ]; then
    # 서버가 정상 종료를 마칠 때까지(최대 15초) 기다린 뒤 DB를 멈춘다. 남으면 강제로 끝낸다.
    kill "$server" 2>/dev/null || true
    for _ in $(seq 15); do kill -0 "$server" 2>/dev/null || break; sleep 1; done
    kill -9 "$server" 2>/dev/null || true
  fi
  [ -n "$container" ] && docker stop "$container" >/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT
# 신호를 받으면 그 자리에서 끝낸다(정리는 EXIT 트랩). 정리만 하고 계속 진행하지 않게 한다.
trap 'exit 130' INT
trap 'exit 143' TERM

MYSQL_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
MYSQL_ROOT_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
export MYSQL_PASSWORD MYSQL_ROOT_PASSWORD
container=$(docker run --rm -d -p 127.0.0.1::3306 -e MYSQL_DATABASE=myai_citizen_dev -e MYSQL_USER=myai_dev \
  -e MYSQL_PASSWORD -e MYSQL_ROOT_PASSWORD mysql:8.4.13)
for _ in $(seq 90); do
  docker exec "$container" mysqladmin ping -h 127.0.0.1 --silent 2>/dev/null && break
  sleep 1
done
sleep 5  # ping이 된 뒤에도 초기화 중 사용자 생성이 끝나지 않았을 수 있다.
binding=$(docker port "$container" 3306/tcp)
export DB_URL="jdbc:mysql://127.0.0.1:${binding##*:}/myai_citizen_dev?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&characterEncoding=UTF-8"
export DB_USERNAME=myai_dev DB_PASSWORD="$MYSQL_PASSWORD"

# 일회성 명령을 실행하고 결과 JSON을 돌려준다. 실패하면 결과와 로그 끝을 보여 주고 멈춘다.
step() {
  local out
  if ! out=$("$JAVA" -jar "$JAR" --spring.profiles.active="$1" "${@:2}" 2>"$WORK/step.log"); then
    echo "실패: $1" >&2; echo "$out" >&2; tail -5 "$WORK/step.log" >&2; exit 1
  fi
  printf '%s' "$out"
}
step local-import --myai.import.file=backend/examples/citizen-reviewed-import.json \
  --myai.import.source-root=backend/examples --myai.import.actor=synthetic-reviewer >/dev/null
approved=$(step local-publication --myai.publication.file=backend/examples/citizen-approve.json \
  --myai.publication.source-root=backend/examples --myai.publication.actor=synthetic-reviewer \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["result"]["revision_id"])')
# 공개 예제의 revision ID는 승인 전 자리표시자라 승인 결과로 바꿔 공개한다(backend/docs/citizen-publication.md).
python3 - "$approved" > "$WORK/publish.json" <<'PY'
import json, sys
command = json.load(open("backend/examples/citizen-publish.json", encoding="utf-8"))
command.update(action="publish", reason="프런트엔드 개발용 합성 공개본", revision_ids=[sys.argv[1]])
print(json.dumps(command, ensure_ascii=False))
PY
step local-publication --myai.publication.file="$WORK/publish.json" \
  --myai.publication.source-root=backend/examples --myai.publication.actor=synthetic-reviewer >/dev/null

port_free "$PORT" || { echo "준비하는 사이 포트 ${PORT}를 다른 프로그램이 차지했습니다." >&2; exit 1; }
CORS_ALLOWED_ORIGIN="$ORIGIN" "$JAVA" -jar "$JAR" --server.port="$PORT" >"$WORK/server.log" 2>&1 &
server=$!
ready=""
deadline=$((SECONDS + 90))  # 응답하지 않는 서버에도 90초 안에 끝나게 경과 시간으로 제한한다.
while [ "$SECONDS" -lt "$deadline" ]; do
  kill -0 "$server" 2>/dev/null || break  # 이 스크립트가 띄운 서버가 살아 있을 때만 준비로 본다.
  curl -sf --connect-timeout 1 --max-time 2 "http://127.0.0.1:$PORT/health" >/dev/null \
    && kill -0 "$server" 2>/dev/null && { ready=1; break; }
  sleep 1
done
if [ -z "$ready" ]; then
  echo "서버가 90초 안에 준비되지 않았습니다." >&2; tail -20 "$WORK/server.log" >&2; exit 1
fi
echo "시민 API 준비: http://localhost:$PORT/api/v1/citizen/notices (합성 공지 1건, CORS $ORIGIN). Ctrl-C로 종료."
wait "$server"
