# noctide.dev 개발 배포(맥미니)

develop에 들어간 커밋을 CI 검사 뒤 맥미니에 자동으로 올린다. 개발 단계 배포이며 운영 인수나 사람 승인을 대신하지 않는다.

## 구성

```text
브라우저 ─(HTTPS)→ Cloudflare ─→ 맥미니 Caddy(root, /etc/caddy/Caddyfile의 noctide.dev 블록)
                                    ├─ /api/v1/citizen/notices(…)  GET·HEAD → 127.0.0.1:8080 백엔드
                                    ├─ 그 밖의 /api/*                → 404
                                    └─ 나머지                         → ~/myai-deploy/current/web (Flutter 빌드)
백엔드(launchd dev.noctide.myai-backend, 127.0.0.1:8080) ─→ MySQL 8.4.13 컨테이너(127.0.0.1:3307)
```

- **백엔드:** `127.0.0.1`에만 열어 외부에서 직접 접속할 수 없다. Caddy는 Cloudflare 주소대역에서 온 요청만 받고, 시민 공개 조회만 넘긴다.
- **프런트:** 같은 출처의 `/api/v1`을 부른다. 앱 기본값이 그대로 맞는다.
- **공개 자료:** 실제 공지만 공개한다. 수집 → AI 추출 → 사람 검토·승인 → 공개를 거친 것만 나온다. 공개 전에는 API가 `503 PUBLIC_DATA_NOT_READY`다.

## 자동 배포 흐름

1. develop에 푸시되면 `.github/workflows/ci.yml`의 `check`가 돌아간다. 이 작업은 린트, 시험, MySQL 시험, `bootJar`를 하고 `backend-<SHA>` JAR을 보관한다.
2. `check`가 통과하면 같은 워크플로의 `deploy`가 돈다.
   - JAR을 받는다.
   - `frontend/pubspec.yaml`이 develop에 있으면 Flutter 3.50.0(고정 커밋)으로 웹을 빌드한다. `FRONTEND_DATA_MODE`의 기본은 `prototype`이다.
   - `REVISION`, `backend.jar`, `web/`을 tar.gz로 묶는다.
3. `deploy`는 `noctide` 환경의 비밀값으로 맥미니에 SSH 접속한다. 묶음을 표준 입력으로 보내고 커밋 SHA를 인자로 준다.
4. 맥미니의 배포 키는 `restrict,command=".../bin/receive.sh"`로 묶여 있어 이 스크립트만 실행한다. `receive.sh`가 하는 일은 다음과 같다.
   - 묶음의 크기, 경로, 파일 종류, REVISION을 검사한다.
   - `releases/<SHA>-<시각>-<프로세스 번호>`에 펼친다. 같은 커밋을 다시 올려도 직전 릴리스를 덮어쓰지 않는다. 빠진 `backend.jar`나 `web/`은 직전 릴리스에서 가져온다.
   - `current` 링크를 바꾸고 백엔드를 다시 띄운다.
   - 재시작이 실패하거나 `/health`가 120초 안에 응답하지 않으면 직전 릴리스로 되돌린다.
   - 릴리스는 최근 5개를 남긴다.

검사가 늦게 끝난 옛 커밋은 그 사이 develop에 새 커밋이 들어왔으면 보내지 않는다. 최신 커밋의 CI가 배포한다. PR과 외부 포크는 `deploy`를 실행하지 않고 `noctide` 비밀값도 받지 못한다. 비밀값이 아직 없으면 `deploy`는 경고만 남기고 보내지 않는다.

비밀값은 `noctide` 환경(develop 브랜치만 쓰도록 제한 가능)이나 저장소 Actions 비밀값 중 한 곳에 둔다. 같은 이름이면 환경 쪽이 우선한다. 저장소 비밀값은 쓰기 권한이 있는 사람이 다른 브랜치의 워크플로에서도 읽을 수 있으니, 관리자가 환경을 설정하면 그쪽으로 옮긴다.

| 비밀값 | 값 |
| --- | --- |
| `DEPLOY_HOST` | 맥미니 공인 주소(저장소에 적지 않는다) |
| `DEPLOY_USER` | 맥미니 배포 계정 |
| `DEPLOY_SSH_KEY` | 배포 전용 ed25519 개인키 전체 |
| `DEPLOY_KNOWN_HOSTS` | `<공인 주소> ssh-ed25519 <맥미니 호스트 공개키>` 한 줄 |

## 맥미니 최초 준비

배포 계정으로 저장소 루트에서 `deploy/noctide/setup.sh <배포 공개키 파일>`을 실행한다. sudo 없이 다음을 한다.
- `openjdk@21`을 설치한다.
- `~/myai-deploy`(bin, shared, releases, logs, certs)를 만든다.
- DB 접속값(`shared/env`, 0600)을 처음 한 번만 만든다.
- MySQL 8.4.13 컨테이너 `myai-mysql`(127.0.0.1:3307, 볼륨 `myai-mysql-data`)을 띄운다.
- 자체 서명 원본 인증서(`certs/origin.*`, noctide.dev와 `*.noctide.dev`)를 만든다.
- launchd 서비스를 설치한다.
- `authorize-key.sh`로 배포 키를 강제 명령으로 등록한다. 같은 공개키가 다른 옵션으로 이미 있으면 덮어쓰지 않고 중단한다.
- `shared/Caddyfile.noctide`를 만든다.

다시 실행해도 이미 만든 비밀값, DB, 인증서는 그대로 둔다. root 권한이 필요한 Caddy 적용은 아래처럼 직접 한다.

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
  launchctl kickstart -k gui/$(id -u)/dev.noctide.myai-backend
  ```

- macOS에서 손으로 묶음을 만들 때는 `COPYFILE_DISABLE=1 tar -czf …`로 만든다. 그냥 만들면 확장 속성용 `._*` 항목이 들어가 `receive.sh`가 거부한다.
- 로그는 `~/myai-deploy/logs/backend.log`에 쌓인다. 50MiB를 넘으면 시작할 때 `.1`로 한 세대만 보관한다.

## 한계

- 원본 인증서는 자체 서명이고 Cloudflare SSL은 `Full` 모드다. Cloudflare와 맥미니 사이 구간에서 원본 서버의 신원을 검증하지 않으므로 그 구간의 중간자 공격은 막지 못한다. 소유자가 2026-12-02에 이 방식을 골랐다. 올릴 때는 Cloudflare Origin CA 인증서를 `certs/origin.*`에 넣고 SSL을 `Full (strict)`로 바꾼다.

- 실제 공지 공개(검토·승인·`local-publication`)는 맥미니 DB에 대해 따로 실행한다. 자동 배포에 포함하지 않는다.
- 백엔드 DB 계정은 스키마 변경 권한이 있는 단일 계정이다. 공개 조회 전용 계정 분리는 후속이다.
- launchd 사용자 서비스라 맥미니에 배포 계정이 로그인해 있어야 한다. 맥미니는 FileVault가 켜져 있어 자동 로그인을 쓸 수 없다. 재부팅하면 배포 계정 비밀번호로 디스크 잠금을 풀어야 한다. 그러면 로그인되면서 `dev.noctide.colima`(colima 시작), MySQL 컨테이너(`unless-stopped`), 백엔드 순서로 뜬다. 백엔드는 DB가 준비될 때까지 launchd가 10초 간격으로 다시 띄운다. Caddy는 시스템 서비스라 로그인과 무관하게 뜬다.
