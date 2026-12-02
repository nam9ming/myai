# 프런트엔드용 시민 공지 API 안내

`frontend/yeogi-it-flutter` 브랜치의 Flutter 앱이 백엔드에서 시민 공지를 받는 방법을 정리한다. 세부 규칙의 원본은 [시민 API 계약](../../contracts/citizen-api.md)이고, 이 문서는 화면 개발에 필요한 부분만 옮겼다. 둘이 다르면 계약 문서를 따른다.

## 1. 어디로 요청하나

| 환경 | API 기본 주소 | 설명 |
| --- | --- | --- |
| 배포(noctide.dev, 준비 중) | 같은 출처의 `/api/v1` | 앱 기본값 `API_BASE_URL=/api/v1`을 그대로 쓴다. 브라우저 → 맥미니 Caddy → 같은 기기 안의 백엔드(`127.0.0.1:8080`) 순서로 전달한다. 백엔드 포트는 외부에 열지 않으며 Caddy는 시민 공개 조회 경로만 넘긴다. |
| 로컬 개발 | `http://localhost:8080/api/v1` | 저장소 루트에서 `backend/scripts/citizen-dev-server.sh`를 실행한다. 합성 공지 1건이 공개된 서버가 뜬다. |

- 로컬에서는 `flutter run -d chrome --web-port 5173 --dart-define=API_BASE_URL=http://localhost:8080/api/v1`로 띄운다.
- CORS는 `http://localhost:5173` 한 출처만 허용한다. 그래서 `127.0.0.1:5173`으로 열면 막힌다.
- 배포에서는 같은 출처라 CORS가 필요 없다.
- 첫 배포 빌드는 시제품 모드(`DATA_MODE=prototype`)라서 서버를 부르지 않는다. 앱을 시민 API에 연결한 뒤 `DATA_MODE=api`로 빌드한다.

## 2. 요청은 두 가지다

| 요청 | query | 응답 |
| --- | --- | --- |
| `GET {API}/citizen/notices` | `snapshot_id`(선택) | 현재 공개본의 전체 공지 목록 |
| `GET {API}/citizen/notices/{event_id}` | `snapshot_id`(필수), `history_before_version`·`history_limit`(선택) | 같은 공개본의 공지 하나·출처·공개 이력 |

- **ID 형식:** UUID는 소문자 표준 36자 형식이다. `event_id`는 목록 notice의 `event_id`를 쓴다.
- **query 제한:** 위 표에 없는 query는 모두 `422 INVALID_REQUEST`다. 같은 키를 두 번 넣거나 빈 값을 넣어도 같다.
  - 검색·분야·지역·무료·모집 중·기간·정렬(`q`, `category`, `district`, `free`, `open`, `period`, `sort`)은 서버가 아직 지원하지 않는다.
  - 받은 목록에서 앱이 할 수 있는 것은 판정이 필요 없는 조건뿐이다. 분야(`categories`) 필터와 제목·원문 값의 글자 검색이 여기에 해당한다.
  - 무료·모집 중·마감·기간처럼 원문을 해석해야 하는 조건은 판정 기준을 김윤기와 합의하기 전까지 화면에 넣지 않는다(3절).
  - 페이지 나누기도 없어서 목록 한 번에 전체가 온다(응답 한도 8MiB).
- **공개본 ID:** 목록 응답의 `snapshot_id`를 보관했다가 상세 요청에 그대로 넣는다. 그래야 목록과 상세가 같은 공개본에서 나온다.
  - 상세에서 `409 SNAPSHOT_RETIRED`를 받으면 공개본이 바뀐 것이다.
  - 응답의 `current_snapshot_id`로 다시 요청하거나 목록을 새로 받는다.
- **이력 페이지:** 상세 이력은 최신 페이지가 먼저 온다. 이전 페이지는 응답의 `history.window.next_before_version`을 `history_before_version`에 넣어 받는다.
  - `history_limit`은 1~1000이고 기본값은 1000이다.

```bash
curl 'http://localhost:8080/api/v1/citizen/notices'
curl --get 'http://localhost:8080/api/v1/citizen/notices/<event_id>' --data-urlencode 'snapshot_id=<목록의 snapshot_id>'
```

### 장소·변경 피드(추가)

| 요청 | query | 응답 |
| --- | --- | --- |
| `GET {API}/citizen/notices/places` | `snapshot_id`(선택) | 공지별 `scope`(`citywide/places/unknown`)·`districts`(읍면동 이름)·`places`(좌표 여러 개) |
| `GET {API}/citizen/notices/changes` | `snapshot_id`·`limit`(선택, 1~100, 기본 20)·`kinds`(선택, 예: `changed,restored`) | 최근 공개본끼리 비교한 `changed/withdrawn/restored`. `kinds`는 종류를 먼저 거른 뒤 개수를 자른다 |

- **지도:** 마커는 `places[].place_id`마다 하나, 카드·상세는 `event_id`로 연다. 좌표가 없는 공지는 지도에 올리지 않는다.
- **동네 필터:** 고른 읍면동이 `districts`에 있거나 `scope=citywide`인 공지만 보인다. `scope=unknown`은 '안성시 전체'에서만 보인다.
- **달라진 소식:** `kind`별 문구를 쓰고 `changed`는 `fields[0]`을 대표로 보여 준다. `fields`가 빈 배열이면(철회, 지금 공개본에 없는 공지) 제목만 보여 준다. `in_current_snapshot=false`면 상세 링크를 걸지 않는다.
- 자세한 규칙은 [시민 API 계약](../../contracts/citizen-api.md#장소변경-피드)을 따른다.

## 3. 응답 구조

모든 정상 응답은 아래 형태다. 예제는 [목록](../../contracts/examples/citizen-list-response.json)과 [상세](../../contracts/examples/citizen-detail-response.json)에 있다.

```json
{ "schema_version": "citizen-api-v1", "snapshot_id": "…", "generated_at": "2026-12-02T00:00:00Z", "data": { … } }
```

- **`schema_version`:** 항상 `citizen-api-v1`이다. 기존 소상공인 API는 `api-v1`이라 서로 다르다.
- **`generated_at`:** 응답을 만든 시각이다.
- **`data.created_at`:** 공개본을 만든 시각이다. 둘 다 UTC이고, 화면에는 `timezone`(`Asia/Seoul`)으로 바꿔 표시한다.

| data 키 | 목록 | 상세 | 뜻 |
| --- | --- | --- | --- |
| `created_at`, `data_kind`, `mode`, `timezone` | O | O | 공개본 생성 시각. `data_kind`는 `synthetic`(합성) 또는 `real`(실제). `mode`는 `current`. |
| `notice_count`, `notices` | O | | 공지 수와 공지 배열. 공개본이 비었으면 0건·빈 배열이 정상 응답이다. |
| `notice` | | O | 공지 하나 |
| `sources` | O | O | 공지가 인용한 원문 문서 정보. 상세는 그 공지가 인용한 문서만 담는다. |
| `history` | | O | 공개 이력(아래 참조) |

`data_kind=synthetic`이면 화면에 합성 자료임을 표시하고 실제 공지처럼 보이지 않게 한다.

### 공지(notice)

| 키 | 값 |
| --- | --- |
| `event_id`, `revision_id` | 공지 ID와 공개된 검토본 ID |
| `title` | FieldValue. 값은 문자열 |
| `categories` | FieldValue. 값은 `education`(교육·배움), `support`(지원·혜택), `culture`(행사·문화), `construction_traffic`(공사·교통), `living`(생활정보) 중 하나 이상 |
| `application_period` / `occurrences` | 신청 기간 / 실제 진행 일정 |
| `regions` / `locations` / `residency_requirement` | 적용 지역 / 진행 장소 / 거주 조건 |
| `target` / `eligibility` | 안내 대상 / 신청 자격·조건 |
| `application_method` / `preparation` | 신청 방법 / 준비사항 |
| `cost` / `recruitment` / `lifecycle` | 비용 / 모집 표현(선착순·추첨·인원 등) / 진행·취소 표현 |
| `source_version_ids` | 인용한 원문 문서 버전 ID |
| `document_links` | 문서와 공지의 관계(`document_id`, `role`, `evidence_ids`) |
| `relations` | 다른 공지와의 관계 |
| `evidence` | 근거 인용 목록 |

`title`·`categories`와 사실 12개는 모두 FieldValue다. FieldValue의 키는 `value`, `knowledge`, `evidence_ids`, `reason` 네 개다.

| knowledge | value | 화면 표시 |
| --- | --- | --- |
| `known` | 원문 문자열 또는 문자열 배열(`categories`는 분야 배열) | 값을 표시한다. `evidence_ids`로 근거 인용을 보여 줄 수 있다. |
| `not_stated` | `null` | 원문에 없다. "공지에 안내 없음"처럼 표시한다. |
| `ambiguous` | `null` | 원문이 모호하거나 서로 다르다. `reason`을 보여 주고 원문 확인을 안내한다. |
| `not_applicable` | `null` | 이 공지에는 해당하지 않는다(예: 신청 없이 참여하는 행사의 신청 기간). 항목을 숨겨도 된다. |

값은 원문 그대로다. 서버는 다음 판정을 하지 않으므로, 앱도 값만 보고 판정하지 않는다.
- 무료인지
- 지금 모집 중인지
- 마감됐는지
- 신청 자격이 맞는지
- 취소됐는지

특히 `cost`의 value가 `null`이어도 무료가 아니다. `knowledge`가 `not_stated`일 때만 "비용 안내 없음"으로 표시하고, `ambiguous`·`not_applicable`은 위 표의 규칙을 따른다. 신청 마감은 행사 종료나 취소가 아니다.

### 근거(evidence)와 출처(sources)

- **근거 항목:** `evidence_id`, `document_version_id`, `block_id`, `quote`, `start_char`, `end_char`, `text_sha256`이다. `quote`는 원문에서 그대로 옮긴 문장이라 화면에 바로 보여 줘도 된다.
- **위치 주의:** `start_char`/`end_char`는 Unicode code point 위치다. Dart `String`의 인덱스(UTF-16)와 다르다. 원문 안에서 강조하려면 `String.runes`로 바꿔 계산한다. 이모지 같은 문자가 있으면 위치가 어긋난다.
- **출처 항목:** `publisher`, `official_url`, `title`, `official_number`, `published_date`, `collected_at`, `last_verified_at`, `latest_check_attempt_at`, `check_result`, `checks` 등이다.
  - `official_url`은 원문 링크로 쓴다.
  - `last_verified_at`은 공개 당시에 원문을 확인한 시각이다. 응답 시각(`generated_at`)을 원문 확인 시각으로 표시하지 않는다.

### 공개 이력(history, 상세만)

- **구성:** 키는 `scope`, `completeness`, `status`, `window`, `entries`, `error`다.
- **항목:** 정상이면 `status=available`이다. `entries`의 각 항목은 `kind`, `snapshot_id`, `published_at`, `action`, `before`, `after`를 가진다.
  - `kind` 값은 `first_observed`, `observed`, `changed`, `withdrawn`, `restored` 중 하나다.
  - `withdrawn`은 공개 목록에서 빠졌다는 뜻이지 행사가 취소됐다는 뜻이 아니다.
- **조회 불가:** 이력이 너무 크면 공지는 정상(200)으로 오고 `history`만 `status=unavailable`, `error.code=CITIZEN_HISTORY_TOO_LARGE`로 온다. 이때 빈 이력으로 표시하지 말고 "이력을 불러올 수 없음"으로 표시한다. 더 작은 `history_limit`으로 다시 요청할 수 있다.

## 4. 오류

오류 응답은 아래 형태다. 헤더 `X-Request-ID`와 `request_id`가 같다. 문의할 때 이 값을 함께 전한다.

```json
{ "error": { "code": "SNAPSHOT_RETIRED", "message": "…", "field_errors": [], "retryable": false }, "request_id": "…", "current_snapshot_id": "…" }
```

`current_snapshot_id`는 `409 SNAPSHOT_RETIRED`일 때만 있다.

| HTTP / code | 뜻 | 앱 동작 |
| --- | --- | --- |
| 422 `INVALID_REQUEST` | query·ID 형식 오류 | 요청 코드를 고친다. 사용자에게는 일반 오류로 표시한다. |
| 503 `PUBLIC_DATA_NOT_READY` | 아직 공개한 공지가 없음 | "준비 중"을 표시한다. 빈 목록으로 바꾸지 않는다. |
| 404 `SNAPSHOT_NOT_FOUND` | 없거나 공개하지 않은 공개본 ID | 목록을 다시 받는다. |
| 409 `SNAPSHOT_RETIRED` | 공개본이 교체됨 | `current_snapshot_id`로 다시 받거나 목록을 새로 받는다. |
| 404 `NOTICE_NOT_FOUND` | 그 공개본에 해당 공지가 없음 | 목록에서 빠졌다고 안내한다. 저장된 관심 공지라면 표시를 바꾼다. |
| 503 `DATABASE_UNAVAILABLE` | 저장소 연결 실패 | `retryable=true`면 사용자가 다시 시도할 수 있게 한다. 자동으로 계속 다시 요청하지 않는다. |
| 503 `CITIZEN_HISTORY_TOO_LARGE` | 이력 대체 응답도 한도를 넘음 | 다시 시도해도 해결되지 않는다. 공지만 다른 경로로 보여 줄 수 없으므로 오류로 표시한다. |
| 500 `SNAPSHOT_INVALID`, `INTERNAL_ERROR` | 공개본 무결성 확인 실패, 그 밖의 서버 오류 | 오류를 표시하고 `request_id`를 남긴다. |

네트워크 오류나 해석할 수 없는 응답을 예시 자료나 빈 결과로 대신하지 않는다.

## 5. 지금 Flutter 코드에서 바꿀 곳

`frontend/yeogi-it-flutter` 브랜치(커밋 `bc7b46c` 기준)의 `lib/data/repositories.dart`에 있는 `SpringNoticeRepository`는 기존 소상공인 API를 쓴다. 지금 구현은 이렇다.
- `/config`, `/matches`, `/events/{id}`를 부른다.
- `schema_version == 'api-v1'`만 받는다.
- fixture가 아닌 모드에서는 `UNSUPPORTED_CITIZEN_FEED`를 던진다.

시민 API로 바꾸려면 다음이 필요하다.

1. **저장소 클래스:** 시민 API용 저장소를 하나 두거나 `SpringNoticeRepository`를 바꾼다.
   - 목록은 `GET /citizen/notices` 한 번으로 받는다. 지점·영업시간 조건은 보내지 않는다.
   - 상세는 `GET /citizen/notices/{event_id}?snapshot_id=…`로 받는다.
2. **스키마 확인:** `schema_version`은 `citizen-api-v1`으로 확인한다. 공개본 ID는 목록 응답의 `snapshot_id`를 쓰고, 기준일 계산은 `/config` 대신 `generated_at`을 쓴다.
3. **모델 변환:** `Notice.fromApi`의 변환을 위 notice 구조에 맞춘다.
   - `categories`의 `construction_traffic`는 화면의 공사·교통 탭에 묶는다.
   - FieldValue의 `knowledge`별 표시 규칙(3절)을 따른다.
4. **화면 필터:** 분야 필터와 글자 검색만 받은 목록 안에서 앱이 처리한다. 서버로 보내면 422가 난다. 무료·모집 중·기간 필터는 판정 기준을 합의한 뒤 넣는다.
5. **응답 고정 시험:** [합성 HTTP 재현 자료](citizen-api-repro.md)의 실제 응답 묶음으로 확인한다. 묶음에는 분야별 목록/상세, 0건, 409/404/503 오류, 이력 페이지, 이력 조회 불가가 들어 있다.

## 6. 지금 받을 수 있는 자료와 한계

- **로컬 개발 서버:** 합성 공지 1건만 공개한다(`data_kind=synthetic`).
- **실제 공지:** 다음 단계를 거친 뒤에만 이 API에 나온다.
  1. 수집
  2. AI 추출(`gpt-6.2-sol`, `citizen-prompt-v2`)
  3. 사람 검토·승인
  4. 공개
  배포 서버에 실제 공지가 몇 건 공개될지는 배포 시점에 정한다.
- **아직 없는 기능:** 서버 검색·필터·페이지 나누기, 지역별 범위, 계정 동기화는 아직 없다. 필요한 필드나 조건은 김윤기와 먼저 합의한다.
