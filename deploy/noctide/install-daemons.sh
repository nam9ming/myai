#!/bin/bash
# sudo로 한 번 실행한다: setup.sh가 만든 시스템 서비스(MySQL·백엔드)를 설치해 로그인 없이 뜨게 한다.
#   사용: sudo deploy/noctide/install-daemons.sh
# 서비스는 sudo를 실행한 배포 계정 권한으로 돈다. plist의 UserName이 그 계정이 아니면 설치하지 않는다.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "sudo로 실행하세요." >&2; exit 2; }
user=${SUDO_USER:-}
[[ -n $user && $user != root ]] || { echo "배포 계정에서 sudo로 실행하세요." >&2; exit 2; }
home=$(dscl . -read "/Users/$user" NFSHomeDirectory | awk '{print $2}')
uid=$(id -u "$user")
src="$home/myai-deploy/shared/launchd"

# 예전 로그인용 사용자 서비스는 내린다.
launchctl bootout "gui/$uid/dev.noctide.myai-backend" 2>/dev/null || true
rm -f "$home/Library/LaunchAgents/dev.noctide.myai-backend.plist"

for label in dev.noctide.myai-mysql dev.noctide.myai-backend; do
  plist="$src/$label.plist"
  plutil -lint "$plist" >/dev/null
  [[ $(plutil -extract UserName raw "$plist") == "$user" ]] || { echo "$label의 UserName이 $user가 아닙니다." >&2; exit 3; }
  [[ $(plutil -extract Label raw "$plist") == "$label" ]] || { echo "$label의 Label이 다릅니다." >&2; exit 3; }
  install -m 644 -o root -g wheel "$plist" "/Library/LaunchDaemons/$label.plist"
  launchctl bootout "system/$label" 2>/dev/null || true
  for ((attempt = 0; attempt < 15; attempt++)); do
    launchctl print "system/$label" >/dev/null 2>&1 || break
    sleep 1
  done
  launchctl bootstrap system "/Library/LaunchDaemons/$label.plist"
done

for ((second = 0; second < 120; second++)); do
  if curl -sf --connect-timeout 1 --max-time 2 http://127.0.0.1:8080/health >/dev/null; then
    echo "설치 완료: MySQL·백엔드가 시스템 서비스로 떴습니다(헬스체크 ${second}초)."
    exit 0
  fi
  sleep 1
done
echo "서비스는 설치했지만 120초 안에 백엔드 헬스체크가 응답하지 않았습니다. $home/myai-deploy/logs를 확인하세요." >&2
exit 1
