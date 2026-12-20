# noctide.dev 개발 배포(맥미니)

develop에 들어간 커밋을 CI 검사 뒤 맥미니에 자동으로 올린다. 개발 단계 배포이며 운영 인수나 사람 승인을 대신하지 않는다.

## 구성

```text
브라우저 ─(HTTPS)→ Cloudflare ─→ 맥미니 Caddy(root, /etc/caddy/Caddyfile의 noctide.dev 블록)
                                    ├─ /api/v1/citizen/notices(…)  GET·HEAD → 127.0.0.1:8080 백엔드
                                    ├─ 그 밖의 /api/*                → 404
                                    ├─ 나머지                         → ~/myai-deploy/current/web (Flutter 빌드)
                                    └─ 처리하지 못한 요청(handle_errors) → 503 업데이트 중·일시 장애 안내
백엔드(시스템 서비스 dev.noctide.myai-backend, 127.0.0.1:8080) ─→ MySQL 8.4(시스템 서비스 dev.noctide.myai-mysql, 127.0.0.1:3307)
```

- **실행:** MySQL과 백엔드는 `/Library/LaunchDaemons`의 시스템 서비스로, 배포 계정 권한으로 돈다. 로그인하지 않아도 뜬다.
- **백엔드:** `127.0.0.1`에만 열어 외부에서 직접 접속할 수 없다. Caddy는 Cloudflare 주소대역에서 온 요청만 받고, 시민 공개 조회만 넘긴다.
- **프런트:** 같은 출처의 `/api/v1`을 부른다. 앱 기본값이 그대로 맞는다.
- **공개 자료(API):** 시민 API에는 실제 공지만 나온다. 수집 → AI 추출 → 사람 검토·승인 → 공개를 거친 것뿐이다. 공개 전에는 `503 PUBLIC_DATA_NOT_READY`다.
- **배포 중 안내:** `receive.sh`는 백엔드를 다시 띄우는 동안만 `~/myai-deploy/.maintenance`를 두고, 끝나면(성공·실패·중단 모두) 지운다. Caddy는 백엔드에 연결하지 못한 시민 API 요청(502·504)을 표시가 있으면 `503 MAINTENANCE`, 없으면 `503 SERVICE_UNAVAILABLE`(둘 다 `retryable: true`, `Retry-After: 10`)로 바꿔 준다. 앱은 `MAINTENANCE`를 받으면 업데이트 중 패널을 보이고 스스로 다시 확인한다. 백엔드가 응답하면 이 안내를 거치지 않으므로 표시가 남아도 서비스를 막지 않는다. 웹 폴더를 잠깐 찾지 못하면 릴리스 밖의 `shared/maintenance.html`(외부 파일 없는 업데이트 중 화면, 다시 열리면 스스로 새로 고침)을 503으로 보인다. 웹 전용 배포는 `current` 링크를 원자적으로 바꿔 끊김이 없어 표시를 만들지 않는다.
- **화면:** 웹은 `DATA_MODE=api` 빌드라 같은 출처의 시민 API를 부른다. 웹을 보내는 곳은 한 곳뿐이다(아래 [웹 전용 배포](#웹-전용-배포프런트-api-브랜치)). 지도 키(`map-config.js`)는 배포 때 저장소 비밀값 `KAKAO_MAP_JS_KEY`에서 넣는다.
- **웹 파일 캐시:** 주소가 바뀌지 않는 파일은 Caddy가 `Cache-Control: no-cache`로 내어, 받을 때마다 원본에 다시 확인하게 한다. 진입 파일(`/`, `index.html`, `flutter_bootstrap.js`, `flutter_service_worker.js`, `version.json`)과 앱 자산(`/assets/*`: 분류 그림·글꼴)이 여기에 든다. 앱 코드(`main.dart.js`)·CanvasKit·지도 코드는 초기 로더가 내용 해시를 붙인 주소로 부르므로 배포하면 주소가 바뀐다. 앱 자산은 내용이 바뀌어도 주소가 같아서, 이 머리가 없던 2026-12-05 배포에서는 Cloudflare가 옛 분류 그림을 계속 내어 주었다(74개 중 30개, `cf-cache-status: HIT`). 그때처럼 옛 파일이 보이면 Cloudflare 대시보드에서 그 주소의 캐시를 지운다.

## 자동 배포 흐름

1. develop에 푸시되면 `.github/workflows/ci.yml`의 `check`가 돌아간다. 이 작업은 린트, 시험, MySQL 시험, `bootJar`를 하고 `backend-<SHA>` JAR을 보관한다.
2. `check`가 통과하면 같은 워크플로의 `deploy`가 돈다.
   - JAR을 받는다.
   - 저장소 변수 `WEB_DEPLOY_OWNER`가 `develop`이고 `frontend/pubspec.yaml`이 develop에 있을 때만 Flutter 3.50.0(고정 커밋)으로 웹을 `api` 모드로 빌드한다. 그 밖에는 웹을 보내지 않으며 맥미니는 직전 릴리스의 웹을 그대로 쓴다.
   - `REVISION`, `backend.jar`, `web/`을 tar.gz로 묶는다.
3. `deploy`는 `noctide` 환경의 비밀값으로 맥미니에 SSH 접속한다(아래 [tailnet으로 보내기](#tailnet으로-보내기)). 묶음을 표준 입력으로 보내고 커밋 SHA를 인자로 준다.
4. 맥미니의 배포 키는 `restrict,command=".../bin/receive.sh"`로 묶여 있어 이 스크립트만 실행한다. `receive.sh`가 하는 일은 다음과 같다.
   - 묶음의 크기, 경로, 파일 종류, REVISION을 검사한다.
   - `releases/<SHA>-<시각>-<프로세스 번호>`에 펼친다. 같은 커밋을 다시 올려도 직전 릴리스를 덮어쓰지 않는다. 빠진 `backend.jar`나 `web/`은 직전 릴리스에서 가져온다.
   - `current` 링크를 바꾸고 백엔드를 다시 띄운다. 일반 계정은 시스템 서비스를 kickstart할 수 없으므로, 배포 계정이 소유한 Java 프로세스를 끝내 launchd(KeepAlive)가 새로 띄우게 한다. 재시작 전과 다른 PID가 8080을 열었을 때만 성공으로 본다.
   - 재시작이 실패하거나 `/health`가 120초 안에 응답하지 않으면 직전 릴리스로 되돌린다.
   - 릴리스는 최근 5개를 남긴다.

검사가 늦게 끝난 옛 커밋은 그 사이 develop에 새 커밋이 들어왔으면 보내지 않는다. 최신 커밋의 CI가 배포한다. 웹 전용 배포가 진행 중이면 `receive.sh`가 잠금으로 거부(종료 3)하므로, 최신 커밋인지 다시 확인한 뒤 30초 간격으로 최대 6번 다시 보낸다. PR과 외부 포크는 `deploy`를 실행하지 않고 `noctide` 비밀값도 받지 못한다. 비밀값이 아직 없으면 `deploy`는 경고만 남기고 보내지 않는다.

비밀값은 `noctide` 환경(develop 브랜치만 쓰도록 제한 가능)이나 저장소 Actions 비밀값 중 한 곳에 둔다. 같은 이름이면 환경 쪽이 우선한다. 저장소 비밀값은 쓰기 권한이 있는 사람이 다른 브랜치의 워크플로에서도 읽을 수 있으니, 관리자가 환경을 설정하면 그쪽으로 옮긴다.

| 비밀값 | 값 |
| --- | --- |
| `DEPLOY_HOST` | 맥미니 공인 주소(저장소에 적지 않는다) |
| `DEPLOY_USER` | 맥미니 배포 계정 |
| `DEPLOY_SSH_KEY` | 배포 전용 ed25519 개인키 전체 |
| `DEPLOY_KNOWN_HOSTS` | `<공인 주소> ssh-ed25519 <맥미니 호스트 공개키>` 한 줄 |
| `TS_OAUTH_CLIENT_ID` | Tailscale 연합 신원(workload identity federation) 자격의 client ID. 없으면 공인 주소로 보낸다 |
| `TS_AUDIENCE` | 같은 자격의 audience |
| `DEPLOY_TS_HOST` | 맥미니의 tailnet 주소(`100.x.y.z`) |

### tailnet으로 보내기

맥미니는 SSH(22)를 tailnet과 내부망에서만 받는다. GitHub 러너는 주소가 매번 바뀌므로, 배포 단계 직전에 `tailscale/github-action`으로 러너를 `tag:ci` 임시 노드로 tailnet에 붙이고 `DEPLOY_TS_HOST`로 보낸다. 작업이 끝나면 노드는 사라진다.

- **장기 비밀값 없음:** GitHub OIDC 토큰으로 인증한다. Tailscale 관리 콘솔의 연합 신원 자격은 발급자 `https://token.actions.githubusercontent.com`, subject `<sub_claim_prefix>:environment:noctide`, 권한 `auth_keys`(쓰기), 태그 `tag:ci`로 만든다. `<sub_claim_prefix>`는 `gh api repos/<소유자>/myai/actions/oidc/customization/sub`가 돌려주는 값이고 `repo:<소유자>@<소유자 ID>/myai@<저장소 ID>` 꼴이다. 그래서 `noctide` 환경을 쓰는 작업만 붙을 수 있다.
- **접근 범위:** tailnet 정책에서 `tag:ci`는 맥미니의 `tcp:22`에만 닿게 한다. 들어와도 배포 키의 강제 명령(`receive.sh`)만 실행할 수 있다. `noctide` 환경에 배포 브랜치 제한이 없으면 쓰기 권한이 있는 사람은 다른 브랜치의 워크플로로도 붙을 수 있다.
- **호스트 키:** tailnet 주소로 접속해도 `HostKeyAlias`로 `DEPLOY_KNOWN_HOSTS`의 `DEPLOY_HOST` 줄과 대조한다. 그래서 `DEPLOY_HOST`와 `DEPLOY_KNOWN_HOSTS`는 그대로 둔다.
- **전환 전:** `TS_OAUTH_CLIENT_ID`와 `DEPLOY_TS_HOST`가 둘 다 있어야 러너를 tailnet에 붙이고 tailnet 주소로 보낸다. 하나라도 없으면 연결 단계를 건너뛰고 예전처럼 공인 주소로 보낸다.

## 웹 전용 배포(프런트 api 브랜치)

시민 API에 연결한 앱은 아직 develop에 합치지 않고 `frontend/yeogi-it-flutter-api` 브랜치에서 관리한다. 이 브랜치의 `frontend.yml`이 검사(`flutter`) 뒤 웹만 맥미니로 보낸다.

> 프로토타입 기간에 한해 사용자가 승인한 예외다(2026-12-02). 기능 브랜치가 develop 검토를 거치지 않고 개발 서버 웹을 바꾸므로, 정식 운영 전에는 프런트를 develop에 병합하고 `WEB_DEPLOY_OWNER=develop`으로 되돌린다.

- **담당 한 곳:** 저장소 변수 `WEB_DEPLOY_OWNER`가 없거나 `frontend-api`면 이 브랜치가 웹을 보낸다. `develop`이면 develop CI가 보내고 브랜치는 보내지 않는다. 프런트를 develop에 합치면 변수를 `develop`으로 바꾸고 브랜치의 배포 작업을 지운다.
- **웹 전용 키:** 별도 ed25519 키를 `authorize-key.sh --web-only <배포 폴더> <공개키>`로 등록한다. 강제 명령에 `DEPLOY_WEB_ONLY=1`이 붙어 `receive.sh`는 `web/`만 받고 `backend.jar`가 든 묶음을 거부한다. 백엔드를 재시작하지 않고, 백엔드 커밋(`REVISION`)과 JAR은 직전 릴리스 것을 유지한다. 웹 커밋은 `WEB_REVISION`에 남는다.
- **비밀값:** `DEPLOY_WEB_SSH_KEY`(웹 전용 개인키 전체). 주소·계정·호스트 키는 위 표의 비밀값을 함께 쓴다. 지도 키는 `KAKAO_MAP_JS_KEY`(도메인 제한 JavaScript 키).
- **순서:** 두 워크플로는 서로의 대기 작업을 취소하지 않도록 동시성 그룹을 따로 쓰고, `receive.sh`의 잠금으로 한 번에 하나만 반영한다. 잠금(종료 3)이면 각자 브랜치 최신 커밋인지 다시 확인한 뒤 재시도한다.

## 맥미니 최초 준비

1. 배포 계정으로 저장소 루트에서 `deploy/noctide/setup.sh <배포 공개키 파일>`을 실행한다. sudo 없이 다음을 한다.
   - `openjdk@21`과 `mysql@8.4`(keg-only)를 설치한다.
   - `~/myai-deploy`(bin, shared, releases, logs, certs, mysql)를 만든다.
   - DB 접속값(`shared/env`, 0600)과 `shared/my.cnf`(127.0.0.1:3307, 소켓·데이터·로그는 배포 폴더 안)를 만든다.
   - MySQL 데이터 폴더를 처음 한 번 초기화한다. 임시로 띄워 DB `myai`·계정 `myai`를 만들고 root 비밀번호를 정한 뒤 내린다.
   - 자체 서명 원본 인증서(`certs/origin.*`, noctide.dev와 `*.noctide.dev`)를 만든다.
   - `authorize-key.sh`로 배포 키를 강제 명령으로 등록한다. 같은 공개키가 다른 옵션으로 이미 있으면 덮어쓰지 않고 중단한다.
   - `shared/Caddyfile.noctide`와 시스템 서비스 plist 두 개(`shared/launchd/`)를 만든다.
   - `bin/`에 `receive.sh`·`run-backend.sh`를, `shared/`에 배포 중 화면 `maintenance.html`을 둔다. `run-backend.sh`는 `shared/env`를 읽되 setup용 `MYSQL_PASSWORD`·`MYSQL_ROOT_PASSWORD`는 지우고 백엔드를 띄운다(백엔드는 `DB_*`만 쓴다).
   - 배포(`receive.sh`)는 `bin/`을 바꾸지 않는다. 두 스크립트를 고쳤으면 `install -m 700 deploy/noctide/receive.sh deploy/noctide/run-backend.sh ~/myai-deploy/bin/`로 다시 두고, `run-backend.sh`는 다음 백엔드 재시작(배포)부터 적용된다.
2. 같은 계정에서 `sudo deploy/noctide/install-daemons.sh`를 실행한다. 배포 폴더를 바꿨으면 그 경로를 인자로 준다.
   - plist의 `UserName`이 sudo를 실행한 계정인지 확인한 뒤 `/Library/LaunchDaemons`에 설치하고 띄운다.
   - 예전 로그인용 백엔드 서비스(`gui/<uid>/dev.noctide.myai-backend`)가 있으면 내린다.
   - 백엔드 헬스체크가 응답하면 끝난다. 아직 배포된 JAR이 없으면 설치만 하고, 첫 배포 뒤에 뜬다.
   - MySQL 초기화가 끝까지 되면 `mysql/.bootstrapped`를 남긴다. 이 표시 없이 데이터 폴더만 있으면 `setup.sh`는 멈춘다.

다시 실행해도 이미 만든 비밀값, DB, 인증서는 그대로 둔다. root 권한이 필요한 Caddy 적용은 직접 한다.

### Caddy 블록 적용·갱신

root는 배포 계정의 스크립트를 실행하지 않는다. 배포 계정(sudo 없이)이 후보 파일을 만들고, 사람이 root 전용 사본을 확인한 뒤 적용한다.

1. 배포 계정에서 `shared/Caddyfile.noctide`를 새로 만들고(`setup.sh`의 `sed` 한 줄), `/etc/caddy/Caddyfile`의 `noctide.dev {` … 맨 앞 칸 `}` 블록만 바꾼 후보를 `shared/Caddyfile.candidate`로 만든다.
2. 후보가 `caddy adapt`를 통과하고 noctide.dev 블록 밖은 운영 파일과 한 줄도 다르지 않은지 확인한다.
3. 사람이 아래를 같은 셸에서 **한 단계씩** 실행한다(`$next`·`$backup`은 그 셸에만 남으므로, 창을 새로 열었으면 실제 경로를 다시 지정한다). 먼저 root 전용 사본(`Caddyfile.next`)을 만들고, 그 뒤로는 이 사본만 보고·검증하고·설치한다(배포 계정 파일이 중간에 바뀌어도 반영되지 않는다).

```bash
# ① 이번 적용만 쓰는 root 전용 사본을 만들고 바뀌는 내용을 확인한다(동시에 적용해도 서로 덮어쓰지 않는다).
next=$(sudo mktemp /etc/caddy/Caddyfile.next.XXXXXX)
sudo install -m 644 -o root -g wheel ~/myai-deploy/shared/Caddyfile.candidate "$next"
diff -u /etc/caddy/Caddyfile "$next"
# ② 확인했으면: 검증 → 백업 → rename 교체 → reload. 앞 단계가 실패하면 뒤 단계는 실행되지 않는다.
backup=$(sudo mktemp /etc/caddy/Caddyfile.bak.XXXXXX)   # 적용마다 고유한 백업
sudo /opt/homebrew/opt/caddy/bin/caddy validate --config "$next" \
  && sudo cp -p /etc/caddy/Caddyfile "$backup" \
  && sudo mv "$next" /etc/caddy/Caddyfile \
  && sudo /opt/homebrew/opt/caddy/bin/caddy reload --config /etc/caddy/Caddyfile
```

reload가 실패하면 미리 만든 백업을 rename으로 되돌린다(복사가 없어 디스크가 차도 된다): `sudo mv "$backup" /etc/caddy/Caddyfile && sudo /opt/homebrew/opt/caddy/bin/caddy reload --config /etc/caddy/Caddyfile`. 검증에 실패해 남은 `$next`는 `sudo rm "$next"`로 지운다.

- 배포가 강제 종료(SIGKILL)되면 `.lock`과 `.maintenance`가 남을 수 있다(잠금 잔존은 이 기능 전부터의 동작이다). 진행 중인 배포가 없는지 확인한 뒤 `rm -f ~/myai-deploy/.maintenance; rmdir ~/myai-deploy/.lock`으로 지운다. 표시만 남은 경우는 다음 배포가 시작할 때 지운다. 표시가 남아도 백엔드가 응답하면 서비스에는 영향이 없다.

최초 적용(2026-12-02)은 아래처럼 손으로 했다.

맥미니와 noctide.dev의 기존 사이트(presentation, mon, comfy)는 연구실 서비스가 아니라 맥미니 소유자의 개인 서비스다. presentation 블록은 소유자 요청(2026-12-02)으로 내린다. mon·comfy가 가리키던 인증서 파일은 이미 지워져 있다. 그대로 두면 Caddy를 다시 적용할 때 두 사이트가 함께 내려가므로 새 인증서로 경로만 바꾼다.

```bash
sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-$(date +%Y%m%d-%H%M%S)
# 편집: 기존 ":443 { … presentation … }" 블록을 지우고 ~/myai-deploy/shared/Caddyfile.noctide 내용을 붙인다.
# mon·comfy 블록의 tls 두 경로를 ~/myai-deploy/certs/origin.crt·origin.key로 바꾼다(기존 presentation 인증서 파일이 없다).
sudo /opt/homebrew/opt/caddy/bin/caddy validate --config /etc/caddy/Caddyfile
sudo /opt/homebrew/opt/caddy/bin/caddy reload --config /etc/caddy/Caddyfile
```

## 손으로 다시 배포·되돌리기

- 같은 커밋을 다시 배포하려면 GitHub에서 그 develop 커밋의 CI 실행을 다시 돌린다.
- 직전 릴리스로 되돌리려면 맥미니에서 아래를 실행한다.

  ```bash
  ln -sfn ~/myai-deploy/releases/<되돌릴 릴리스 폴더> ~/myai-deploy/current
  sudo launchctl kickstart -k system/dev.noctide.myai-backend
  ```

- macOS에서 손으로 묶음을 만들 때는 `COPYFILE_DISABLE=1 tar -czf …`로 만든다. 그냥 만들면 확장 속성용 `._*` 항목이 들어가 `receive.sh`가 거부한다.
- 로그는 `~/myai-deploy/logs/`에 쌓인다. `backend.log`는 50MiB를 넘으면 시작할 때 `.1`로 한 세대만 보관한다. MySQL은 `mysql.err`다.

## 한계

- Cloudflare를 거친 응답에서는 `no-cache`로 낸 `flutter_bootstrap.js`도 `cache-control: max-age=14400`으로 바뀌어 있었다(2026-12-05 확인). Cloudflare의 Browser Cache TTL 설정으로 보인다. 이 값이면 이미 파일을 받은 브라우저에는 앱 자산이 최대 4시간 옛 것으로 남을 수 있다. 대시보드에서 Browser Cache TTL을 'Respect Existing Headers'로 두면 브라우저도 원본의 `no-cache`를 따른다. 따로 만든 Cache Rule이 있으면 그 규칙이 우선할 수 있다. 설정을 바꾼 뒤 `curl -sI`로 `cache-control`과 `cf-cache-status`를 확인하고, 같은 그림 주소로 받은 본문의 해시가 배포한 파일과 같은지 본다.
- 원본 인증서는 자체 서명이고 Cloudflare SSL은 `Full` 모드다. Cloudflare와 맥미니 사이 구간에서 원본 서버의 신원을 검증하지 않으므로 그 구간의 중간자 공격은 막지 못한다. 소유자가 2026-12-02에 이 방식을 골랐다. 올릴 때는 Cloudflare Origin CA 인증서를 `certs/origin.*`에 넣고 SSL을 `Full (strict)`로 바꾼다.

- 실제 공지 공개(검토·승인·`local-publication`)는 맥미니 DB에 대해 따로 실행한다. 자동 배포에 포함하지 않는다.
- 백엔드 DB 계정은 스키마 변경 권한이 있는 단일 계정이다. 공개 조회 전용 계정 분리는 후속이다.
- 맥미니는 FileVault가 켜져 있다. 재부팅하면 누군가 디스크 잠금을 풀어야 macOS가 뜬다(로그인은 필요 없다). 잠금이 풀리면 Caddy, MySQL, 백엔드가 시스템 서비스로 뜬다. 백엔드는 DB가 준비될 때까지 launchd가 10초 간격으로 다시 띄운다. macOS 26부터는 부팅 화면에서 SSH로 잠금을 풀 수 있다고 알려져 있으나, 이 맥미니에서는 아직 확인하지 않았다.
