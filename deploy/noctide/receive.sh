#!/bin/bash
# 배포 키의 강제 명령(authorized_keys command=). 표준 입력의 묶음(tar.gz)을 새 릴리스로 펼치고
# 백엔드를 다시 띄운다. 헬스체크가 실패하면 직전 릴리스로 되돌린다.
#
# 묶음 내용: REVISION(커밋 40자, 필수), backend.jar(선택), web/(선택).
# backend.jar나 web/이 없으면 직전 릴리스의 것을 그대로 쓴다. 웹만 따로 올리는 배포도 이 규칙을 따른다.
# 커밋 값은 SSH 명령 인자(SSH_ORIGINAL_COMMAND)로 받고 REVISION과 같아야 한다.
#
# 웹 전용 키(강제 명령에 DEPLOY_WEB_ONLY=1)는 web/만 받는다. backend.jar가 든 묶음은 거부하고 백엔드를 재시작하지 않는다.
# 이때 묶음의 REVISION(프런트 커밋)은 WEB_REVISION으로 저장하고, REVISION(백엔드 커밋)은 직전 릴리스 것을 유지한다.
set -euo pipefail
umask 077

ROOT=${DEPLOY_ROOT:-$HOME/myai-deploy}
SERVICE=${DEPLOY_SERVICE:-dev.noctide.myai-backend}
MAX_BYTES=${DEPLOY_MAX_BYTES:-314572800}          # 압축 묶음 300MiB
MAX_UNPACKED=${DEPLOY_MAX_UNPACKED:-1073741824}  # 풀린 뒤 총크기 1GiB
KEEP=${DEPLOY_KEEP:-5}
HEALTH_SECONDS=${DEPLOY_HEALTH_SECONDS:-120}
WEB_ONLY=0
# 백엔드를 다시 띄우는 동안만 두는 표시 파일. Caddy가 이 동안의 API 오류를 '업데이트 중'(503 MAINTENANCE)으로 알린다.
MAINTENANCE="$ROOT/.maintenance"
[[ ${DEPLOY_WEB_ONLY:-} == 1 ]] && WEB_ONLY=1

fail() { echo "배포 거부: $1" >&2; exit "${2:-2}"; }

point_current() {
  # 임시 링크를 만든 뒤 rename(2)으로 바꿔 current가 잠깐도 비지 않게 한다. mv는 디렉터리 링크를 따라가므로 perl을 쓴다.
  ln -sfn "$1" "$ROOT/.current.tmp"
  perl -e 'rename($ARGV[0], $ARGV[1]) or die "$!\n"' "$ROOT/.current.tmp" "$ROOT/current"
}

restart() {
  # 시험은 DEPLOY_RESTART로 대신한다. 시스템 서비스는 일반 계정이 kickstart할 수 없으므로,
  # 배포 계정이 소유한 프로세스를 끝내 launchd(KeepAlive)가 새로 띄우게 한다.
  if [[ -n ${DEPLOY_RESTART:-} ]]; then bash -c "$DEPLOY_RESTART"; return; fi
  launchctl print "system/$SERVICE" >/dev/null 2>&1 || return 1
  local pid
  pid=$(service_pid)
  if [[ -n $pid ]]; then kill -TERM "$pid"; fi
}

stop_service() {
  # current가 없으면 launchd가 다시 띄워도 JAR을 찾지 못해 응답하지 않는다. 다음 배포의 restart가 다시 띄운다.
  if [[ -n ${DEPLOY_STOP:-} ]]; then bash -c "$DEPLOY_STOP"; return; fi
  local pid
  pid=$(service_pid)
  if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
}

service_pid() { launchctl print "system/$SERVICE" 2>/dev/null | awk '$1 == "pid" {print $3; exit}'; }

healthy() {
  if [[ -n ${DEPLOY_HEALTH:-} ]]; then bash -c "$DEPLOY_HEALTH"; return; fi
  # 기존 프로세스나 다른 프로그램의 응답을 새 릴리스로 착각하지 않도록, 재시작 뒤 새 PID가 8080을 열었는지 본다.
  local pid
  pid=$(service_pid)
  [[ -n $pid && $pid != "${old_pid:-}" ]] || return 1
  [[ $(lsof -nP -t -iTCP@127.0.0.1:8080 -sTCP:LISTEN 2>/dev/null | head -1) == "$pid" ]] || return 1
  curl -sf --connect-timeout 1 --max-time 2 http://127.0.0.1:8080/health >/dev/null
}

sha=${SSH_ORIGINAL_COMMAND:-${1:-}}
[[ $sha =~ ^[0-9a-f]{40}$ ]] || fail "커밋 값이 40자 소문자 16진수가 아닙니다."

mkdir -p "$ROOT/releases"
mkdir "$ROOT/.lock" 2>/dev/null || fail "다른 배포가 진행 중입니다." 3
# 잠금을 잡은 직후에 정리를 등록해, 이후 어느 단계에서 실패해도 잠금이 남지 않게 한다.
staging=
previous=
switched=0
finished=0
cleanup() {
  [[ -n $staging ]] && rm -rf "$staging" "$staging.tgz"
  # current를 바꾼 뒤 성공 전에 끝났으면(신호·연결 끊김·예상 못 한 오류) 직전 릴리스로 되돌린다.
  # 직전 릴리스가 없으면 실패한 릴리스를 서비스하지 않도록 current를 지운다.
  if (( switched && !finished )); then
    if [[ -n $previous && -d $previous ]]; then
      point_current "$previous"
      restart || echo "직전 릴리스 재시작도 실패했습니다." >&2
    else
      rm -f "$ROOT/current"
      stop_service
    fi
  fi
  # 배포가 끝나면(성공·실패·중단 모두) 업데이트 중 표시를 내린다.
  rm -f "$MAINTENANCE" 2>/dev/null || echo "경고: 업데이트 중 표시($MAINTENANCE)를 지우지 못했습니다." >&2
  rmdir "$ROOT/.lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# 강제 종료(SIGKILL)된 이전 배포가 남긴 업데이트 중 표시를 지운다. 정리(trap)를 먼저 걸어 실패해도 잠금이 남지 않는다.
rm -f "$MAINTENANCE" 2>/dev/null || true
staging=$(mktemp -d "$ROOT/releases/.incoming.XXXXXX")

head -c $((MAX_BYTES + 1)) > "$staging.tgz"
size=$(wc -c < "$staging.tgz")
(( size > 0 && size <= MAX_BYTES )) || fail "묶음 크기가 0이거나 한도를 넘었습니다."

# 풀기 전에 목록을 검사한다: 일반 파일·폴더만, 허용한 경로만, 절대·상위 경로 없이, 풀린 총크기·항목 수 한도 안.
python3 - "$staging.tgz" "$MAX_UNPACKED" "$WEB_ONLY" <<'CHECK' || fail "묶음 항목·경로·크기가 규칙에 맞지 않습니다."
import sys, tarfile
path, limit, web_only = sys.argv[1], int(sys.argv[2]), sys.argv[3] == "1"
total = count = 0
with tarfile.open(path, "r:gz") as archive:
    for member in archive:
        name = member.name[2:] if member.name.startswith("./") else member.name
        parts = name.split("/")
        allowed = name in ("", ".", "REVISION", "web") or parts[0] == "web" or (name == "backend.jar" and not web_only)
        if not allowed or name.startswith("/") or ".." in parts or not (member.isfile() or member.isdir()):
            sys.exit(1)
        count, total = count + 1, total + member.size
        if count > 20000 or total > limit:
            sys.exit(1)
CHECK
tar -xzf "$staging.tgz" -C "$staging"

[[ -f $staging/REVISION && $(tr -d '\n' < "$staging/REVISION") == "$sha" ]] || fail "REVISION이 커밋 값과 다릅니다."
if (( WEB_ONLY )); then
  [[ -d $staging/web ]] || fail "웹 전용 배포 묶음에 web/이 없습니다."
  mv "$staging/REVISION" "$staging/WEB_REVISION"
elif [[ -d $staging/web ]]; then
  printf '%s\n' "$sha" > "$staging/WEB_REVISION"
fi
previous=$(readlink "$ROOT/current" 2>/dev/null || true)
for part in backend.jar web REVISION WEB_REVISION; do
  if [[ ! -e $staging/$part && -n $previous && -e $previous/$part ]]; then
    cp -Rp "$previous/$part" "$staging/$part"
  fi
done
[[ -f $staging/backend.jar ]] || fail "backend.jar가 묶음에도 직전 릴리스에도 없습니다."
chmod -R go-rwx "$staging"   # 웹 파일은 root로 도는 Caddy가 읽으므로 다른 사용자에게 열 필요가 없다.

# 같은 커밋을 다시 올려도 직전 릴리스를 덮어쓰지 않도록 배포마다 다른 폴더를 쓴다.
release="$ROOT/releases/$sha-$(date +%Y%m%d%H%M%S)-$$"
mv "$staging" "$release"
point_current "$release"
switched=1

prune() {
  # 현재·직전과, 지금 도는 백엔드가 시작한 릴리스(.backend-release)를 빼고 오래된 릴리스부터 지운다.
  # 웹 전용 배포는 백엔드를 재시작하지 않으므로, 웹 배포가 쌓여도 백엔드의 릴리스는 남겨 둔다.
  local running
  # 기록 전 설치(이 기능 이전 배포)는 매 배포마다 백엔드를 재시작했으므로, 이번 배포 직전 current가 도는 백엔드의 릴리스다.
  # 그 릴리스를 기록해 지우지 않으면서 보관 개수 정리는 그대로 한다(웹 배포가 쌓여 디스크를 채우지 않게).
  if [[ ! -s $ROOT/.backend-release && -n $previous ]]; then printf '%s\n' "$previous" > "$ROOT/.backend-release"; fi
  running=$(cat "$ROOT/.backend-release" 2>/dev/null || true)
  ls -1t "$ROOT/releases" | grep -E '^[0-9a-f]{40}-' | tail -n +$((KEEP + 1)) | while read -r old; do
    [[ $ROOT/releases/$old == "$release" || $ROOT/releases/$old == "$previous" || $ROOT/releases/$old == "$running" ]] \
      || rm -rf "${ROOT:?}/releases/$old"
  done
}

if (( WEB_ONLY )); then
  # 백엔드는 그대로 두고 웹만 바꿨으므로 재시작하지 않는다. 백엔드 응답은 참고로만 확인한다.
  finished=1
  prune
  if [[ -n ${DEPLOY_HEALTH:-} ]]; then up=$(bash -c "$DEPLOY_HEALTH" && echo 1 || true)
  else up=$(curl -sf --connect-timeout 1 --max-time 2 http://127.0.0.1:8080/health >/dev/null && echo 1 || true); fi
  [[ -n $up ]] || echo "경고: 백엔드 health 응답이 없습니다. 웹 배포는 완료했습니다." >&2
  echo "배포 완료(웹): $sha"
  exit 0
fi

old_pid=$(service_pid 2>/dev/null || true)
# 표시는 안내용이라 만들지 못해도 배포는 계속한다.
{ : > "$MAINTENANCE"; } 2>/dev/null || echo "경고: 업데이트 중 표시($MAINTENANCE)를 만들지 못했습니다." >&2
if restart; then
  for ((second = 0; second < HEALTH_SECONDS; second++)); do
    if healthy; then
      printf '%s\n' "$release" > "$ROOT/.backend-release"
      prune
      finished=1
      echo "배포 완료: $sha"
      exit 0
    fi
    sleep 1
  done
fi

# 재시작 실패나 헬스체크 실패 모두 직전 릴리스로 되돌린다.
if [[ -n $previous && -d $previous ]]; then
  point_current "$previous"
  switched=0
  restart || echo "직전 릴리스 재시작도 실패했습니다." >&2
  fail "새 릴리스가 뜨지 않아 직전 릴리스로 되돌렸습니다." 4
fi
fail "새 릴리스가 뜨지 않았고 되돌릴 릴리스가 없어 current를 지웁니다." 4
