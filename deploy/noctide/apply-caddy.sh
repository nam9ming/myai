#!/bin/bash
# 운영 Caddyfile(/etc/caddy/Caddyfile)의 noctide.dev 블록만 shared/Caddyfile.noctide로 바꾸고 검증·적용한다.
# 다른 사이트 블록(mon·comfy 등)은 그대로 둔다. 바뀌는 내용을 보여 주고 확인을 받은 뒤 적용한다.
# 검증에 실패하면 파일을 바꾸지 않고, 적용(reload)에 실패하면 백업으로 되돌린다. 파일 교체는 rename이라 중간에 끊겨도 잘린 설정이 남지 않는다.
#
# 사용: sudo ~/myai-deploy/bin/apply-caddy.sh [--yes]
# 신뢰 전제: 이 스크립트와 블록 파일은 배포 계정 소유다. 배포 계정은 맥미니 관리자(sudo 가능) 계정이라 권한이 새로 늘지 않지만,
# root로 도는 Caddy에 들어갈 내용이므로 확인 단계의 diff를 보고 적용한다. --yes는 시험·자동화에서만 쓴다.
# 시험은 CADDY_FILE(대상 파일)·CADDY_BIN(caddy 대신 쓸 명령)·DEPLOY_ROOT로 대신한다.
set -euo pipefail

ROOT=${DEPLOY_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
TARGET=${CADDY_FILE:-/etc/caddy/Caddyfile}
CADDY=${CADDY_BIN:-/opt/homebrew/opt/caddy/bin/caddy}
BLOCK=$ROOT/shared/Caddyfile.noctide
YES=0
[[ ${1:-} == --yes ]] && YES=1

fail() { echo "적용 중단: $1" >&2; exit 1; }
[[ -n ${CADDY_FILE:-} || $(id -u) -eq 0 ]] || fail "sudo로 실행하세요."
[[ -f $BLOCK ]] || fail "$BLOCK 가 없습니다. setup.sh를 먼저 실행하세요."
[[ -f $TARGET ]] || fail "$TARGET 가 없습니다."

# 동시에 두 번 적용·복원하지 않게 한다.
mkdir "$TARGET.apply-lock" 2>/dev/null || fail "다른 적용이 진행 중입니다($TARGET.apply-lock)."
work=$(mktemp -d)
next=
trap 'rm -rf "$work"; [[ -n $next ]] && rm -f "$next"; rmdir "$TARGET.apply-lock" 2>/dev/null || true' EXIT

# 새 블록: 머리 주석을 빼고, "noctide.dev {"로 시작해 맨 앞 칸 "}"로 끝나야 한다.
awk '!started && /^#/ { next } { started = 1; print }' "$BLOCK" > "$work/block"
[[ $(head -1 "$work/block") == "noctide.dev {" && $(tail -1 "$work/block") == "}" ]] \
  || fail "$BLOCK 의 모양이 noctide.dev { … } 블록이 아닙니다."

# 기존 "noctide.dev {"부터 맨 앞 칸 "}"까지를 새 블록으로 바꾼다. 그런 블록이 정확히 하나가 아니거나,
# 지우는 구간 안에서 다른 사이트(맨 앞 칸에서 시작해 "{"로 끝나는 줄)가 보이면 멈춘다(닫는 줄 모양이 달라 다음 사이트까지 지우는 일을 막는다).
awk -v block="$work/block" '
  BEGIN { while ((getline line < block) > 0) body = body line "\n" }
  $0 == "noctide.dev {" { found++; printf "%s", body; skip = 1; next }
  skip && /^[^ \t#}].*\{[ \t]*$/ { bad = 1 }
  skip { if ($0 == "}") skip = 0; next }
  { print }
  END { if (found != 1 || skip || bad) exit 2 }
' "$TARGET" > "$work/Caddyfile" || fail "noctide.dev 블록을 안전하게 찾지 못했습니다. $TARGET 는 바꾸지 않았습니다."

if cmp -s "$work/Caddyfile" "$TARGET"; then
  echo "바뀐 내용이 없습니다."
  exit 0
fi
"$CADDY" validate --adapter caddyfile --config "$work/Caddyfile" >/dev/null \
  || fail "새 설정 검증에 실패했습니다. $TARGET 는 바꾸지 않았습니다."

diff -u "$TARGET" "$work/Caddyfile" || true
if (( !YES )); then
  [[ -t 0 ]] || fail "확인할 터미널이 없습니다. 내용을 확인했으면 --yes로 다시 실행하세요."
  read -r -p "위 내용으로 적용할까요? [y/N] " answer
  [[ $answer == [yY] ]] || fail "적용하지 않았습니다."
fi

# 같은 폴더의 임시 파일에 소유자·권한을 복사해 쓰고 rename으로 바꾼다.
backup="$TARGET.bak-$(date +%Y%m%d-%H%M%S)"
cp -p "$TARGET" "$backup"
next=$(mktemp "$TARGET.next.XXXXXX")
cp -p "$TARGET" "$next"
cat "$work/Caddyfile" > "$next"
mv -f "$next" "$TARGET"
next=
if ! "$CADDY" reload --adapter caddyfile --config "$TARGET"; then
  next=$(mktemp "$TARGET.next.XXXXXX")
  cp -p "$backup" "$next"
  mv -f "$next" "$TARGET"
  next=
  "$CADDY" reload --adapter caddyfile --config "$TARGET" || echo "백업 설정 재적용도 실패했습니다." >&2
  fail "적용에 실패해 $backup 으로 되돌렸습니다."
fi
echo "적용 완료(백업: $backup)"
