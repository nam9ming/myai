#!/bin/bash
# 운영 Caddyfile(/etc/caddy/Caddyfile)의 noctide.dev 블록만 shared/Caddyfile.noctide로 바꾸고 검증·적용한다.
# 다른 사이트 블록(mon·comfy 등)은 그대로 둔다. 검증에 실패하면 파일을 바꾸지 않고, 적용에 실패하면 백업으로 되돌린다.
#
# 사용: sudo ~/myai-deploy/bin/apply-caddy.sh
# 시험은 CADDY_FILE(대상 파일)·CADDY_BIN(caddy 대신 쓸 명령)·DEPLOY_ROOT로 대신한다.
set -euo pipefail

ROOT=${DEPLOY_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
TARGET=${CADDY_FILE:-/etc/caddy/Caddyfile}
CADDY=${CADDY_BIN:-/opt/homebrew/opt/caddy/bin/caddy}
BLOCK=$ROOT/shared/Caddyfile.noctide

fail() { echo "적용 중단: $1" >&2; exit 1; }
[[ -n ${CADDY_FILE:-} || $(id -u) -eq 0 ]] || fail "sudo로 실행하세요."
[[ -f $BLOCK ]] || fail "$BLOCK 가 없습니다. setup.sh를 먼저 실행하세요."
[[ -f $TARGET ]] || fail "$TARGET 가 없습니다."

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# 머리 주석을 뺀 새 블록으로 기존 "noctide.dev {"부터 맨 앞 칸의 "}"까지를 바꾼다. 그런 블록이 정확히 하나가 아니면 멈춘다.
awk -v block="$BLOCK" '
  BEGIN { while ((getline line < block) > 0) { if (body == "" && line ~ /^#/) continue; body = body line "\n" } }
  $0 == "noctide.dev {" { found++; printf "%s", body; skip = 1; next }
  skip { if ($0 == "}") skip = 0; next }
  { print }
  END { if (found != 1 || skip) exit 2 }
' "$TARGET" > "$work/Caddyfile" || fail "noctide.dev 블록을 하나로 찾지 못했습니다. $TARGET 는 바꾸지 않았습니다."

if cmp -s "$work/Caddyfile" "$TARGET"; then
  echo "바뀐 내용이 없습니다."
  exit 0
fi
"$CADDY" validate --adapter caddyfile --config "$work/Caddyfile" >/dev/null \
  || fail "새 설정 검증에 실패했습니다. $TARGET 는 바꾸지 않았습니다."

backup="$TARGET.bak-$(date +%Y%m%d-%H%M%S)"
cp -p "$TARGET" "$backup"
cat "$work/Caddyfile" > "$TARGET"   # 소유자·권한을 그대로 두려고 덮어쓴다.
if ! "$CADDY" reload --adapter caddyfile --config "$TARGET"; then
  cat "$backup" > "$TARGET"
  "$CADDY" reload --adapter caddyfile --config "$TARGET" || echo "백업 설정 재적용도 실패했습니다." >&2
  fail "적용에 실패해 $backup 으로 되돌렸습니다."
fi
echo "적용 완료(백업: $backup)"
