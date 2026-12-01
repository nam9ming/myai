# 시민 공개 API 합성 재현 자료

공개 목록·상세·오류·이력의 실제 합성 HTTP 응답을 화면 개발과 반복 검증에 사용한다. GitHub Actions에서 검사한 커밋의 `citizen-api-repro-<checkout SHA>`를 내려받거나 전용 시험 DB에서 같은 시나리오를 다시 실행한다. 요청과 응답은 [시민 API 계약](../../contracts/citizen-api.md)을 따른다.

## 실행과 초기화

Java 21, 저장소 Gradle Wrapper, Spring Boot 3.5.16, MySQL 8.4.13, Python 3.13과 Docker가 필요하다. Java에 `DB_URL`, `DB_USERNAME`, `DB_PASSWORD`를 환경변수로 전달하고 `MYAI_MYSQL_TESTS=true`를 켠다. 전용 DB 이름은 `myai_test` 또는 `myai_citizen_test`이며, 매번 새 빈 DB를 사용한다. 기본 개발용 `myai_dev`와 운영·공용 DB를 이 시험에 연결하지 않는다.

저장소 루트의 Bash에서 실행한다. 예제는 임의 포트와 시험용 임시 암호를 사용한다. 종료 시 이 실행이 만든 컨테이너를 정리한다. JAR 시험은 별도의 `myai_recovery` 컨테이너를 만들고 직접 정리한다.

```bash
(
  set -eu
  export MYSQL_PASSWORD="$(python3.13 -c 'import secrets; print(secrets.token_hex(16))')"
  export MYSQL_ROOT_PASSWORD="$(python3.13 -c 'import secrets; print(secrets.token_hex(16))')"
  export DB_USERNAME=myai_repro DB_PASSWORD="$MYSQL_PASSWORD" MYAI_MYSQL_TESTS=true
  repro_container=$(docker run --rm -d -p 127.0.0.1::3306 \
    -e MYSQL_DATABASE=myai_test -e MYSQL_USER=myai_repro \
    -e MYSQL_PASSWORD -e MYSQL_ROOT_PASSWORD mysql:8.4.13)
  trap 'docker stop "$repro_container" >/dev/null' EXIT
  for ((attempt=0; attempt<90; attempt++)); do
    if docker exec "$repro_container" mysqladmin ping -h 127.0.0.1 --silent; then
      break
    fi
    sleep 1
  done
  test "$attempt" -lt 90
  binding=$(docker port "$repro_container" 3306/tcp)
  export DB_URL="jdbc:mysql://127.0.0.1:${binding##*:}/myai_test?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&characterEncoding=UTF-8"
  ./backend/gradlew -p backend test \
    --tests '*CitizenNoticeMySqlTest' --tests '*CitizenNoticeJarMySqlTest' --no-daemon
)
```

이 시험은 전용 DB에 Flyway를 적용하고 시나리오별 합성 공개본을 만든다. `MYAI_MYSQL_TESTS=true`에서는 Gradle이 시험을 매번 실행한다. 위 명령을 다시 실행하면 새 DB와 새 결과 디렉터리가 생긴다. 서버·DB가 종료된 뒤에도 아래 파일을 읽을 수 있다.

## 로컬 서버로 받기(프런트엔드 개발용)

Docker·Java 21·Python 3만 있으면 저장소 루트에서 한 명령으로 합성 시민 공지가 공개된 서버를 띄운다. 기본 포트는 `PORT=8080`, 허용 출처는 `CORS_ALLOWED_ORIGIN=http://localhost:5173`이다.

```bash
backend/scripts/citizen-dev-server.sh
```

- 볼륨 없는 일회용 MySQL 8.4.13(`myai_citizen_dev`)에 기존 합성 예제(`citizen-reviewed-import.json`·`citizen-approve.json`·`citizen-publish.json`)를 등록→승인→공개한 뒤 public 서버를 띄운다. 공개 예제의 revision ID는 승인 전 자리표시자라 승인 결과로 바꿔 공개한다. compose의 개발 DB(`myai_dev`)와 실제 자료는 쓰지 않는다.
- 준비 문구가 나오면 `GET http://localhost:8080/api/v1/citizen/notices`(목록)와 목록의 `snapshot_id`·`event_id`로 `GET /api/v1/citizen/notices/{event_id}?snapshot_id=…`(상세)를 받는다. Ctrl-C로 끝내면 서버·컨테이너·임시 파일을 지운다.
- `JAVA_HOME`이 다른 판(예: 17)이면 macOS `java_home -v 21`로 Java 21을 찾는다. JAR이 없으면 `bootJar`로 만든다.
- 2026-12-01 확인: 목록은 `citizen-api-v1`·`synthetic`·공지 1건(교육), 상세는 출처 1건·이력 `available`이었다. `Origin: http://localhost:5173` 사전 요청이 200이고 `Access-Control-Allow-Origin`이 그 출처였다. SIGTERM으로 끝낸 뒤 서버·컨테이너가 남지 않았다.
- 한계: 합성 공지 1건뿐이다. 분야별·오류·교체·이력 응답은 아래 재현 묶음 파일을 쓴다. 검색·필터 query는 아직 422다. 실제 수집 자료는 사람 검토·공개 뒤에만 이 API에 나온다.

## 확인할 응답

| 시나리오 | 건수 | 기대 결과 |
| --- | ---: | --- |
| `mysql-education`, `mysql-support`, `mysql-culture`, `mysql-construction_traffic`, `mysql-living` | 10 | HTTP 200 목록과 상세의 공개본·공지·출처 일치. 신청기간·진행일정과 비용 원문·근거 보존 |
| `mysql-not-ready` | 1 | HTTP 503 `PUBLIC_DATA_NOT_READY` |
| `mysql-empty-and-retired` | 6 | HTTP 200 빈 목록, HTTP 409 교체본 ID가 있는 이전 목록·상세, HTTP 404 공지/공개본 누락, HTTP 200 복구 상세 |
| `mysql-multi-source` | 1 | HTTP 200 복수 분야·원문·공개 근거 |
| `mysql-history-unavailable` | 1 | HTTP 200 현재 사실·출처, `history.status=unavailable`, `CITIZEN_HISTORY_TOO_LARGE`. 두 공개본의 파일 크기 합이 8MiB를 초과한다. |
| `jar-history` | 5 | SELECT 전용 계정의 실제 JAR에서 목록·상세·두 이력 페이지와 HTTP 422 잘못된 조건 |

목록·상세의 `mysql-support`는 11월 2일 확인한 같은 공지의 `recruitment.value=신청 마감`과 `lifecycle.value=프로그램 진행 중`을 각각 보존한다. `mysql-culture`는 당초 일정과 `행사 취소`를, `mysql-construction_traffic`는 종료된 일정과 `공사 종료`를 제공한다. 상태를 밝힌 원문 인용과 신청기간·진행일정도 함께 확인한다. `mysql-education`과 `mysql-living`의 모집·진행 상태는 사유가 있는 `not_stated`와 null이다.

비용은 `mysql-education`의 명시 무료, `mysql-support`의 5,000원, `mysql-culture`의 무료(교재비 별도)를 원문 인용과 함께 확인한다. `mysql-construction_traffic`은 미기재(`not_stated`)와 null이다. `mysql-living`은 무료와 2,000원 안내가 상충해 `ambiguous`와 null, 그 이유와 근거를 확인한다.

Y01에는 분야·복수 분류, Y02에는 목록/상세·0건·오류, Y03~Y05에는 합성 공지의 일정·비용·대상/조건 원문, Y06·Y08에는 확보 이력과 공개 교체·복구, Y10에는 재생성 절차를 제공한다. 시점별 모집 판정, 검색/복합 필터, 개인 설정(Y07), 실제 Flutter 화면(Y09), 팀 인수와 실자료 평가는 후속 확인 항목이다. 전체 기준은 [시험·평가·인수 기준](../../docs/spec/05_시험과인수기준.md)을 따른다.

## 파일로 대조하기

시험 결과는 `backend/build/repro/citizen-api-v1/`의 새 실행 디렉터리에 쓴다. `manifest.json`의 `response_checks=passed`를 확인한 뒤 파일을 사용한다. CI는 전체 시험과 빌드가 성공한 뒤 묶음을 14일간 보관한다.

- `<case>.request.json`은 GET과 상대 URI를 담는다. `<case>.actual.json`에는 수신한 UTF-8 응답 바이트를 그대로 저장한다. HTTP 상태는 manifest의 해당 case에서 확인한다.
- `<case>.expected.json`에는 기대 HTTP 상태와 검증할 JSON Pointer별 값이 있다. 공지·출처와 이력 전후는 공개본·감사 이력에서, 오류와 페이지 조건은 시험 입력과 계약에서 구한다.
- `snapshots/`에는 기존 내보내기 서비스가 저장한 공개 snapshot을 둔다. UUID·SHA-256을 파일명 및 manifest와 비교한다.
- manifest에는 시나리오·실행 버전·응답 상태·공개 ID·상대 경로·크기·SHA-256이 있다. CI에서 실행한 소스는 checkout SHA로 식별한다. 로컬 결과를 전달할 때는 `git rev-parse HEAD`와 로컬 변경 여부를 함께 적는다.

재실행하면 UUID, 공개 시각, `generated_at`과 오류 `request_id`가 달라질 수 있다. 매 실행의 기록끼리 비교한다. 상세 요청에는 목록에서 받은 `snapshot_id`·`event_id`, 이전 이력 요청에는 응답의 `next_before_version`을 사용한다. 새 실패를 전달할 때는 시나리오·커밋·manifest·기대/실제 상태와 비교가 어긋난 JSON Pointer를 함께 적는다.

응답 묶음은 오프라인 연동 검토용이다. 원문 작업본, 로컬 관리 자료, DB 설정값과 로그의 전달 범위는 기존 저장소 규칙을 따른다. [작업·인계 방식](../../CONTRIBUTING.md)
