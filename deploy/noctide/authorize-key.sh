#!/bin/bash
# CI 배포 키를 receive.sh만 실행하는 제한 항목으로 authorized_keys에 등록한다.
#   사용: authorize-key.sh [--web-only] <배포 폴더> <공개키 파일>   |   authorize-key.sh --check <공개키 파일>
# --web-only는 웹만 받는 프런트 배포 키다(receive.sh의 DEPLOY_WEB_ONLY=1, JAR 거부·재시작 없음).
# 같은 공개키가 다른 옵션(제한 없음 등)으로 이미 있으면 덮어쓰지 않고 멈춘다. 사람이 확인해 정리한다.
set -euo pipefail
umask 077

mode=
if [[ ${1:-} == --web-only ]]; then mode="DEPLOY_WEB_ONLY=1 "; shift; fi
if [[ ${1:-} == --check ]]; then pubkey=${2:?공개키 파일이 필요합니다.}; root=; else root=${1:?배포 폴더가 필요합니다.}; pubkey=${2:?공개키 파일이 필요합니다.}; fi
key=$(tr -d '\n' < "$pubkey")
[[ $key =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ .*)?$ ]] || { echo "ed25519 공개키가 아닙니다." >&2; exit 2; }
[[ -z $root ]] && exit 0

file="$HOME/.ssh/authorized_keys"
mkdir -p "$HOME/.ssh"; touch "$file"; chmod 600 "$file"
# 설치 경로를 강제 명령에 명시해 DEPLOY_ROOT를 바꾼 설치도 같은 폴더를 쓴다.
expected="restrict,command=\"DEPLOY_ROOT=$root $mode$root/bin/receive.sh\" $key"
material="ssh-ed25519 $(cut -d' ' -f2 <<<"$key")"
if grep -qF "$material" "$file"; then
  if grep -F "$material" "$file" | grep -qvxF "$expected"; then
    echo "같은 공개키가 다른 옵션으로 이미 등록돼 있습니다. $file 을 확인해 정리한 뒤 다시 실행하세요." >&2
    exit 3
  fi
  exit 0
fi
printf '%s\n' "$expected" >> "$file"
