# 시민 공지 첨부 근거 계약 제안

**상태: 제안(2026-12-05, 독립 검토 반영).** 남규민(프런트)·김윤기(백엔드) 합의 전이며 백엔드·프런트 구현은 없다. 필드 이름과 값은 합의 과정에서 바뀔 수 있다. 요청 근거는 2026-12-04 업무협의안(규민 → 윤기)이다.

공지 본문에 기간·장소·대상·비용·제출 방법이 빠졌거나 '붙임 참조'만 있으면, 같은 공지의 첨부에서 값을 확인해 근거 문장과 함께 [시민 상세](citizen-api.md)에 싣는다. 이 문서는 그때 필요한 다음 내용을 정한다.

- 추가 필드
- 공개 기준
- '첨부파일 확인 필요'와 '확인한 자료에 미기재'를 가르는 규칙
- 호환성
- 백엔드 작업 순서

## 원칙

- 기존 `value/knowledge/evidence_ids/reason`, `evidence[].quote`, 상태값(`known/not_stated/ambiguous/not_applicable`), null 의미를 그대로 쓴다. 필드는 **추가만** 하고 기존 의미를 바꾸지 않는다. 버전도 올리지 않는다. `citizen-revision-v1`·`citizen-snapshot-v1`·`citizen-api-v1`에 선택 키만 더한다.
- 읽은 첨부의 글자는 **첨부마다 별도 원문 문서 버전(D03)**으로 등록한다. 버전마다 `document_id`·`document_version_id`·`text_sha256`을 따로 가진다. 매체 첨부를 D03으로 등록하는 기존 경로(`archive_kind=media`, [처리 안내](../processing/README.md))와 같은 방식이다. 그래서 첨부 근거도 지금의 `evidence.document_version_id`·`sources`·`source_version_ids`로 연결된다.
- 첨부 문서의 `document_links.role`은 그 첨부가 달린 본문 문서와 같은 역할(`original`·`correction` 등)이다. 역할 값은 새로 만들지 않는다.
- 새 키가 없는 기존 공개본은 지금과 똑같이 읽힌다. 키 생략과 `null`은 같은 뜻(확인 여부 모름)이다.
- **첫 인수(남풍저수지)는 첨부별 D03 등록 + 기존 수동 검토 입력**(`citizen-reviewed-import-v1`, `origin=human`)으로 진행한다. 자동 추출·인계로 여러 문서를 잇는 규칙은 [여러 문서에 걸친 근거](#여러-문서에-걸친-근거)에 따로 둔다.

## 추가 필드

### `notice.attachments` — 첨부 목록, 판독 상태, 공개 상태

**상세에만** 싣는다. 목록 응답의 notice에서는 이 키를 생략한다. 새 공개본에서는 목록 notice와 상세 notice가 이 키 하나만큼 달라진다.

값은 배열 또는 `null`이다.

- `null`(또는 키 생략): 첨부 목록을 확인하지 않음(기존 공개본)
- `[]`: 첨부가 없음을 확인함

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `parent_document_version_id` | UUID | 이 첨부가 달린 본문 문서 버전. `source_version_ids`에 있어야 한다 |
| `position` | 정수 ≥1 | 원문 첨부 목록의 순서. 같은 부모 안에서 중복 없음 |
| `file_name` | 문자열 \| null | 원문 파일명. 공개 가능할 때만 값이 있다(아래 공개 기준) |
| `official_url` | URL \| null | 공개 상태와 재접근을 확인한 공식 주소만. 그 밖에는 null |
| `file_sha256` | hex64 \| null | 받은 파일의 SHA-256(파일 버전). 받지 못했거나 공개 제한이면 null |
| `document_version_id` | UUID \| null | 판독 글자를 등록한 공개 문서 버전. `read`·`partial`이고 공개일 때만 값이 있다 |
| `role` | 아래 표 | 첨부 내용의 성격 |
| `read_status` | 아래 표 | 판독 상태 |
| `disclosure` | `public` \| `restricted` | 공개 상태. 판독 상태와 따로 관리한다 |
| `status_reason` | 문자열 \| null | `read`·`public`이 아니면 필수. 공개 기준을 지킨 짧은 이유(쪽·항목) |

| `read_status` | 뜻 |
| --- | --- |
| `read` | 파일 전체를 읽고 사람이 원문과 대조함 |
| `partial` | 일부만 읽음(흐린 스캔, 깨진 쪽 등). 읽은 부분만 근거로 씀 |
| `failed` | 받았지만 열거나 읽지 못함 |
| `unread` | 아직 받지 못했거나 검토 전. 내용·인용을 공개하지 않음 |

| `disclosure` | 응답에 남는 것 |
| --- | --- |
| `public` | 위 키 전부. 판독한 문서는 `sources`·`document_links`·`evidence`에 들어간다 |
| `restricted` | `parent_document_version_id`·`position`·`role`·`read_status`·`disclosure`·`status_reason`, 그리고 공개 가능하면 `file_name`. `official_url`·`file_sha256`·`document_version_id`는 null이다. 그 문서와 인용, 그 인용만 쓰던 사실 참조는 `sources`·`source_version_ids`·`document_links`·`evidence`에서 함께 뺀다 |

공개 제한은 공개본에서만 가린다. 비공개 검토본(revision payload)에는 첨부와 D03 버전의 연결, 파일 hash, 원래 파일명을 그대로 보존한다. 공개본을 만들 때 검토본의 이 연결로 뺄 문서를 정하고, 뺀 문서가 공개 출처나 인용에 남지 않았는지 검증한다. 공개본에는 제한 문서의 ID가 없으므로 이 대조는 발행 시점에만 할 수 있다. 예제 검사는 [문서 고정본](examples/citizen-attachment-sources.json)의 `review_attachments`를 비공개 검토본 대신 써서 같은 대조를 한다.

| `role` | 뜻 |
| --- | --- |
| `notice` | 공고문·안내문처럼 사실을 담은 문서 |
| `form` | 빈 신청서·동의서 같은 서식. 빈칸과 작성 예시는 사실 근거가 아니다 |
| `other` | 도면·사진·참고 자료 |
| `unknown` | 읽지 못해 성격을 모름 |

### `evidence[].locator` — 근거 위치

객체 또는 `null`(키 생략 포함)이다. **첨부 문서의 근거에는 필수**이고, 본문 근거는 생략할 수 있다. `start_char/end_char`는 지금처럼 block 안의 code point 위치이며 `0 ≤ start < end ≤ block 길이`를 지킨다.

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `kind` | `text` \| `table_cell` \| `image` | 일반 글 / 표의 칸 / 그림 속 글자(사람이 옮겨 적음) |
| `item` | 문자열 \| null | 원문에 적힌 항목 번호(구두점 없이, 예: `"4"`) |
| `page` | 정수 ≥1 \| null | 쪽. 쪽 구분이 없는 hwpx·웹 본문은 null |
| `table`, `row`, `column` | 정수 ≥1 \| null | `table_cell`일 때만 셋 다 값(문서 안 표 순번, 머리행 포함 행·열) |
| `image` | 정수 ≥1 \| null | `image`일 때만 값(문서 안 그림 순번) |

출처 종류·파일·버전은 따로 싣지 않고 연결해서 읽는다.

- `evidence.document_version_id`가 어떤 `attachments[].document_version_id`와 같으면 첨부 근거다(파일명·`file_sha256`·`official_url`). 아니면 본문 근거다.
- 수신 시각과 확인 기록은 그 버전의 `sources` 항목에 있다.

### FieldValue 선택 키 `purpose`, `check_note`

12개 사실과 아래 `other_periods`의 FieldValue에 붙일 수 있다. 키가 없거나 null이면 지금과 같다.

- `purpose`: 기간·장소의 용도를 원문 표현 그대로 적은 짧은 이름(100자 이하). 예: `열람 및 의견서 제출 기간`, `모집 기간`, `운영 일시`. 화면에서는 기본 이름에 덧붙인다. 같은 용도의 날짜·장소에는 `purpose` 하나로 충분하다.
- `check_note`: `known` 값에만 쓴다(200자 이하). 값은 근거대로 공개하되 다른 표기가 있어 사람이 확인해야 하는 이유를 적는다. 예: 본문·첨부 제2항은 `580번지`, 삽입 도면 제목은 `산15-4`.

`reason`은 기존처럼 근거 설명이다. known 값에도 이미 쓰이고 있어(운영 공개본 698건 중 6건) 확인 필요 신호로 겸하지 않는다.

### `locations.place_purposes` — 장소 값마다 용도 코드

`locations` FieldValue에만 붙는다. 값은 장소 값 개수와 같은 길이의 **문자열 배열**이며, 장소 값이 문자열 하나면 길이 1이다. 객체나 null은 받지 않는다. 키가 없는 기존 공개본은 지금처럼 모든 장소를 지도·동네 필터에 쓴다.

| 코드 | 뜻 | 지도 핀·동네 필터(`places()`·`districts`) |
| --- | --- | --- |
| `event_venue` | 행사·교육·진행 장소 | 씀 |
| `project_area` | 공사·사업 대상지 | 씀 |
| `application_office` | 방문 신청·접수처 | 빼고 상세에만 |
| `submission` | 서류·의견서 제출처, 열람 장소 | 빼고 상세에만 |

**확정(2026-12-05):** 접수처(`application_office`)도 제출처처럼 지도 핀과 `districts` 산정에서 모두 뺀다. 상세에서는 '방문 접수처' 줄에 기관명·주소·층을 보여 주고, 행사장·사업 대상지와 구분한다.

새 계약으로 만든 notice(`attachments` 키가 있는 notice)는 known `locations`에 이 키가 **필수**다. `purpose`에 '제출'·'접수'·'열람'이 들어 있는데 `submission`·`application_office` 코드가 하나도 없으면 거부한다. 제출처·접수처 코드를 빠뜨려 지도에 잘못 오르는 일을 막기 위해서다.

적용 지역(`regions`)은 지금처럼 동네 범위를 정한다. 남풍저수지는 보개면을 유지한다.

### `notice.other_periods` — 신청·진행이 아닌 기간

배열 또는 `null`(키 생략 포함)이다. 시설 사용 기간·공사 기간·허가 기간처럼 **신청 기간도 진행 일정도 아닌** 기간을 담는다.

- 각 항목은 FieldValue에 `purpose`가 필수이고, `knowledge`는 `known` 또는 `ambiguous`다.
- 이 기간은 `application_period`·`occurrences`에 넣지 않는다. 프런트의 '지난 소식 숨김'(`dates.dart`의 `citizenLastDate`)이 그 두 항목의 known 값 가운데 가장 늦은 날짜를 보기 때문이다.

## 공개 기준

- **개인정보.** 인용은 발행 전에 필요한 구절만 가림 처리한 D03 블록(`redaction_log`)에서 다시 뽑는다. 가리지 않은 원본이나 미검토 원본(`unread`)은 인용하지 않는다. 같은 기준을 `status_reason`·`check_note`·`file_name`·`purpose`에도 적용한다. 파일명에 개인정보가 있으면 `file_name=null`·`disclosure=restricted`로 둔다.
- **이력.** 상세의 `history.entries[].before/after`는 과거 공개 상태의 notice와 sources를 그대로 돌려준다. 그래서 현행 notice와 **같은 공개 기준**을 모든 `before`·`after`에 적용한다. 과거 공개본에 기준 위반이 있으면 새 공개본에서 고칠 수 없으므로 발행 전에 막는다.
- **길이.** 첨부 근거 인용은 1개에 300 code point, 공지 하나의 첨부 인용 합계는 2,000 code point까지다. `status_reason`·`check_note`는 200자, `purpose`는 100자, `file_name`은 255자까지다. 본문 근거는 기존 공개본과 같이 별도 한도가 없다(운영 최대 369자).
- **링크.** `attachments[].official_url`과 `sources[].official_url`에는 공개 상태와 재접근을 확인한 주소만 쓴다. 형식은 Java 검증(`ReviewedImportReader`·`CitizenPublicationContent.source()`)과 같다: 8192자 이하, `http`/`https`, host 필수, 사용자 정보(`user:pass@`) 금지. 여기에 더해 다음 주소는 공개 응답과 이력에서 뺀다.
  - 공백·제어 문자가 든 주소(Java `URI.create`도 거부)
  - 경로 매개변수(`;jsessionid` 등)가 든 주소
  - query 키 이름에 `token`·`sig`·`session`·`expire`·`auth`·`credential`·`secret`·`password`·`key`·`file_path`·`file_nm`이 들어간 주소(예: `serviceKey`, `X-Amz-Signature`, `sys_file_nm`)
  - 키 이름 검사는 보조 수단이다. 재접근 확인 자체는 비공개 검토 기록이 맡는다.
  - 확인하지 못한 첨부 주소는 `null`로 둔다.
  - 첨부 문서의 `sources[].official_url`은 공식 공고 상세(부모 본문 문서와 같은 주소)로 연결한다.
  - 재접근 확인 기록은 비공개 검토 기록에 남긴다.
- **공개 제한.** 공개 사실값은 공개 근거만 쓴다. 공개 제한 첨부에서만 확인한 값은 공개하지 않는다. 그 사실은 `not_stated`로 두므로 화면에는 '첨부파일 확인 필요'가 나온다.

## 상태 결정 규칙

검토자가 값을 정할 때 다음 순서를 따른다.

1. 본문에 없거나 '붙임 참조'면 같은 공지의 첨부(`role=notice`)에서 찾는다. known은 근거 문장이 있는 값만이다.
2. 빈 서식(`role=form`)의 빈칸·작성 예시 날짜는 사실 근거로 쓰지 않는다. 서식은 문서 연결 근거(제목 등)만 가진다.
3. 일부 판독(`partial`)이어도 이미 검증한 known 값은 유지한다. 항목 이름은 보이는데 값이 흐리면 그 사실만 `ambiguous`로 두고 reason에 쪽·항목을 적는다.
4. 본문과 첨부, 또는 정정 공고와 첨부의 값이 서로 다르면 `ambiguous`·`value=null`로 둔다. 이때 **양쪽 근거 ID를 모두** `evidence_ids`에 남기고, reason에 어느 쪽이 무엇이라 했는지 적는다. 사람이 확정하기 전에는 한쪽으로 고치지 않는다.
5. 같은 대상의 다른 표기(지번 등)는 합치지 않는다. 근거가 더 분명한 값을 known으로 두고 차이는 `check_note`로 남긴다.
6. 신청·진행이 아닌 기간은 `other_periods`로 보낸다.
7. 비용 근거가 없으면 `not_stated`다. '무료'로 채우지 않는다.

화면 문구(프런트)는 아래 표를 따른다. 예제 검사의 `missing_text()`가 이 표의 기준 구현이다.

| 사실 상태 | `attachments` | 문구 |
| --- | --- | --- |
| `not_stated` | null·키 생략(기존 공개본) | 지금 문구 그대로: '확인한 자료에 미기재' + '원문에 첨부파일이 있다면 함께 확인해 주세요.' |
| `not_stated` | `[]` 또는 모두 `read`·`public` | '확인한 자료에 미기재' |
| `not_stated` | `read`가 아니거나 `restricted`인 첨부가 하나라도 있음 | '첨부파일 확인 필요' |
| `ambiguous` | 무관 | 지금처럼 '원문 확인 필요 · reason' |
| `known` + `check_note` | 무관 | 값 + '확인 필요 · check_note' |

## 여러 문서에 걸친 근거

지금의 Python 추출(`extract-citizen-v1`)과 시민 인계(`citizen-human-handoff-v1`의 `source`)는 **문서 버전 하나**를 기준으로 한다. 그래서 다음처럼 진행한다.

- **첫 인수.** 첨부마다 D03을 등록하고, 기존 수동 검토 입력 한 건으로 본문·첨부 버전을 모두 `source_version_ids`에 넣는다. 근거와 새 키는 사람이 작성하고, 승인·공개는 기존 시민 경로를 따른다. 자동 인계는 쓰지 않는다.
- **자동 인계는 후속 설계가 필요하다.** 지금의 투영은 event·근거 UUID5를 **부모 run namespace**로 만든다. Java 인계 요청(`citizen-human-handoff-import-v1`)의 `revisions`는 그 투영 event_id를 정확히 한 번씩 받는다. 그래서 첨부 문서의 run을 투영하면 본문 run과 다른 event_id가 나오고, 기존 사건에 후속 revision으로 붙일 방법이 없다. 넓히려면 아래 규칙을 따로 설계·구현해야 한다.
  1. 문서 버전마다 추출 run·사람 수정본·인계 봉인을 따로 만든다. 한 인계에 여러 문서를 섞지 않는다.
  2. Java 요청에 투영 사건 → 대상 사건 매핑(예: `revisions[].target_event_id`)을 명시한다. 배열 순서나 제목으로 대응을 추정하지 않는다.
  3. 매핑마다 다음을 검증한다.
     - 투영 사건이 봉인된 인계의 투영에 실제로 있다.
     - 대상 사건이 존재하고 시민 계열이다.
     - 대상 사건의 현재 번호와 `expected_revision_no`가 맞는다(CAS).
     - 투영 사건 하나가 대상 하나에만 연결된다.
  4. 새 revision은 대상 사건의 `source_version_ids`·`originating_run_ids`를 누적한다. 기존 run의 proof와 `human_overrides` prefix를 그대로 보존하고, 새 run의 proof를 더한다. 시민 실행마다 같은 사건의 proof를 요구하는 기존 규칙도 매핑된 대상 사건 기준으로 적용한다.
  5. 매핑과 그 근거(인계 ref·receipt hash·투영 event_id)를 비공개 감사에 남긴다. 공개본·API에는 넣지 않는다.
  6. 본문 `not_stated`를 첨부 `known`으로 바꾸는 병합과 서로 다른 값의 판단은 자동으로 하지 않는다. 사람 수정(`human_overrides`)으로 기록하고, 충돌은 위 규칙 4대로 `ambiguous`로 둔다.
  7. `attachments`(판독·공개 상태)와 `place_purposes`는 인계 투영이 아니라 사람 검토 revision에서 정한다.

## 호환성

- **기존 공개본·응답**: 새 키가 없으면 null로 읽는다. 기존 [상세 예제](examples/citizen-detail-response.json)가 키 생략·명시적 null·`[]` 세 형태로 검사를 통과한다.
- **프런트(읽기 확인만)**: `Notice.fromCitizen`과 상세 `_citizenBody`는 아는 키만 읽고 응답 전체를 `api`에 복사한다. 새 키나 `locator`가 있어도 지금 화면은 깨지지 않고, 새 정보만 보이지 않는다.
- **지난 소식 숨김**: 남풍저수지 정상 예제의 마지막 날짜는 2026-12-12다. 2026-12-12에는 보이고 2026-12-13에 숨는다. 2031-12-31(시설 사용 기간)은 `other_periods`에 있어 계산에 들어가지 않는다.
  - Python 검사는 `dates.dart`의 연·월·일 표기(`2026. 12. 12.`, `2026년 12월 31일`, `2026-12-03`, `20311231`)만 읽는 축약판이다. 진행 일정에 `20311231`을 넣는 부정 사례도 잡는다.
  - 실제 `citizenLastDate`와 맞추려면 프런트 `test/dates_test.dart`에 남풍 예제 원문을 넣는 시험을 제안한다. 아래 두 번째 기대값은 프런트에서 실행해 확인해야 한다.

```dart
test('남풍저수지: 시설 사용 기간은 지난 소식 계산에 넣지 않는다', () {
  const period = '2026. 11. 28. ~ 2026. 12. 12. (14일간)';
  expect(last(const [], application: [period]), d(2026, 12, 12));
  // other_periods 값이 진행 일정에 섞이면 2031년까지 남는다(분리하는 이유).
  expect(last(['사용개시일로부터 2031년 12월 31일까지'], application: [period]), d(2031, 12, 31));
});
```
- **목록**: 새 공개본의 목록 notice에는 `attachments`가 없다. 그 밖의 키는 상세와 같다.
- **백엔드 바이너리**: 지금 공개본 검증은 키 집합을 정확히 비교한다.
  - 새 키를 읽을 수 있는 바이너리(이하 '호환판')를 먼저 배포한다. 새 키가 든 공개본은 그 뒤에만 발행한다.
  - **호환판이 롤백 하한이다.** 새 키가 든 공개본을 한 번이라도 발행했다면 호환판보다 이전 바이너리로 내려가지 않는다.
  - 공개본을 이전 것으로 복구해도 이 하한은 그대로다. 상세 이력(`history`)과 변경 피드(`changes`)가 공개 감사에서 새 공개본을 다시 읽기 때문이다. 구 바이너리의 `verifySnapshot()`·`shape()`는 추가 키 때문에 `500 SNAPSHOT_INVALID`를 낸다.
  - 호환판에 문제가 생기면 호환판 위에서 고쳐 다시 배포한다.

## 프런트 표시 연결(규민)

- `citizenFactText`에 상세 notice의 `attachments`를 넘겨 위 표대로 문구를 고른다. '원문에 첨부파일이 있다면…' 안내는 `attachments`가 null일 때만 남긴다.
- 사실 이름 뒤에 `purpose`를 덧붙인다(예: '신청 기간 · 열람 및 의견서 제출 기간').
- 장소는 `place_purposes`에 따라 값마다 줄을 나눈다.
  - `event_venue`·`project_area`: '장소'·'사업 대상지' 줄. 지도 핀이 있다.
  - `application_office`: '방문 접수처' 줄에 기관명·주소·층. 지도 핀은 없다.
  - `submission`: '제출처' 줄. 지도 핀은 없다.
- 첨부 근거에는 근거 칩과 근거 목록에서 위치를 붙인다.
  - 항목: '첨부 「주민공고문(남풍저수지).hwpx」 4항'
  - 표: '1쪽 표1 2행 2열'
  - 그림: '그림 1'
  - `official_url`이 있으면 파일 링크를 두고, 없으면 출처의 공고 상세로 안내한다.
- 첨부 목록 영역에는 파일명(없으면 '공개하지 않는 첨부')과 상태 문구를 둔다.
  - `read`: 확인함
  - `partial`: 일부만 확인
  - `failed`: 열지 못함
  - `unread`: 아직 확인 못함
  - `restricted`: 내용 비공개
  - 각 문구 뒤에 `status_reason`을 붙인다. `role=form`은 '서식'으로 표시한다.
- `other_periods`는 '그 밖의 기간' 줄로 보여 주고 지난 소식 계산에는 넣지 않는다.

## 예제

`python3 contracts/validate_examples.py`(`npm test`에 포함)가 기존 예제와 함께 검사한다. 원문 글자와 hash는 [문서 고정본](examples/citizen-attachment-sources.json)에서 대조한다.

| 파일 | 경우 |
| --- | --- |
| [citizen-attachment-namphung.json](examples/citizen-attachment-namphung.json) | 남풍저수지 정상: 첨부 1개 전체 판독, 제출 기간, 제출처(`submission`), 시설 사용 기간, 지번 차이 |
| [citizen-attachment-partial.json](examples/citizen-attachment-partial.json) | 흐린 스캔 일부 판독, 판독 실패, 미수신, 공개 제한(파일명 비공개), 표 칸 근거 |
| [citizen-attachment-forms.json](examples/citizen-attachment-forms.json) | 본문은 '붙임 참조'뿐이고 공고문·빈 신청서·동의서가 붙음. 시상식 장소와 방문 접수처가 섞인 장소 |
| [citizen-attachment-conflict.json](examples/citizen-attachment-conflict.json) | 정정 공고 본문과 첨부의 제출 기간 충돌. 양쪽 근거 보존 |
| [citizen-detail-response.json](examples/citizen-detail-response.json) | 첨부 정보가 없는 기존 공개본(키 생략·null·`[]` 세 형태로 검사) |

남풍저수지 예제는 **제안 응답**이다(`data_kind=real`). 실제 공개 공고(event `00505ed0-15f9-5a31-b7ab-684aa9b6d60b`, 기준 공개본 `4db511f6-a71a-4abc-a9be-30596c18770a`)의 본문과 첨부 `주민공고문(남풍저수지).hwpx`(2026-12-04 수신)의 글자를 사람이 옮겨 만들었다.

- 운영 응답이 아니다. revision·snapshot·첨부 문서 ID(`a77a0000-…`)는 제안용이다.
- 본문 문서와 본문 근거 ID는 운영 값과 같다.
- 첨부의 직접 내려받기 주소는 재접근을 확인하지 못해 `official_url=null`로 두었다.
- 나머지 예제는 합성 자료다.

검사가 확인하는 관계는 다음과 같다.

- 연결: 첨부↔부모 본문 버전·출처, 판독·공개 상태↔문서 버전·hash·이유
- 공개 제한: 비공개 검토본(`review_attachments`)과 공개 첨부의 대응, 공개 제한 문서가 공개 출처·인용에 없음, 허용 메타데이터만 공개
- 공개 기준: 현행 notice와 이력의 모든 `before`·`after`에 같은 기준, Java와 같은 링크 형식과 위험 주소 거부
- 인용: 근거↔문서 버전·블록·code point 범위(`0 ≤ start < end ≤ 길이`)·인용·hash, 첨부 근거의 위치 필수와 위치 키 조합, 첨부 인용 길이, 개인정보 패턴(휴대전화·주민번호·전자우편)
- 사실값: 서식 근거를 known 사실에 쓰지 않음, 장소 용도 코드의 배열 형식·개수·값·필수 여부, 모든 출처 문서의 연결
- 새 키 세 형태: 기존 상세에서 키 생략·명시적 null·`[]`
- 남풍저수지 인수: 인수 값, 시설 사용 종료일(2031-12-31) 정확값, 지난 소식 날짜(2026-12-12에는 보이고 12-13에 숨음)
- 화면 문구 규칙: 공개 제한 첨부가 있으면 '첨부파일 확인 필요'

**부정 사례**는 `validate_examples.py`의 `NEGATIVE_CASES`(24개)에 커밋되어 있어 같은 명령으로 누구나 재현할 수 있다. 각 사례는 예제를 일부러 틀리게 바꾼 뒤 **정해 둔 검사 줄에서** 실패해야 한다. 통과하거나 다른 줄에서 실패하면 검사 전체가 실패한다. 대표 사례는 다음과 같다.

- 시설 사용 기간이 진행 일정에 들어감(문장 표기, `20311231`)
- 직접 내려받기·`serviceKey`·사용자 정보·공백이 든 주소
- 장소 용도 코드 생략·객체·제출처 코드 누락
- 공개 제한 문서가 출처·인용에 남음
- 이력 `before`의 개인정보

## 결정 권장안(규민 합의용)

| # | 질문 | 권장 답 |
| --- | --- | --- |
| 1 | 필드 이름 | 이 문서의 이름과 `read_status` 네 값을 그대로 쓴다 |
| 2 | `purpose` 형식 | 원문 표현 그대로 두고 기본 이름에 덧붙인다. 지도·필터에는 `place_purposes` 코드를 쓴다 |
| 3 | 값별 용도 | 용도가 섞인 장소에는 값마다 코드를 필수로 둔다. 같은 용도의 날짜·장소는 `purpose` 하나로 충분하다 |
| 4 | 제출처의 지도·필터 | **확정.** 제출처·접수처는 상세에만 보이고 지도 핀·`districts` 산정에서 뺀다. 접수처는 '방문 접수처' 줄에 기관명·주소·층으로 보인다. 남풍저수지 적용 지역은 보개면을 유지한다 |
| 5 | 개인정보·공개 제한 | 판독 상태(`read_status`)와 공개 상태(`disclosure`)를 따로 관리한다 |
| 6 | `partial`의 known 값 | 검증한 known 값은 유지하고, 판독이 어려운 값만 `ambiguous`로 둔다 |
| 7 | 목록의 첨부 목록 | `attachments`는 상세에만 싣고 목록에서는 키를 생략한다 |
| 8 | 내려받기 주소 | 세션·서명·일회성 주소는 뺀다. 재접근을 확인한 공식 주소만 쓰고, 없으면 공고 상세로 연결한다 |
| 9 | 변경 피드 | 판독·공개 상태만 바뀐 경우는 상세 이력에만 남긴다. `other_periods`의 실제 기간 변경은 변경 피드에 `changed`로 표시한다 |

## 백엔드 영향과 작업 순서(윤기)

새 테이블과 Flyway 마이그레이션은 필요 없다. 값은 revision payload JSON과 공개본 canonical JSON에 들어간다. 버전은 올리지 않고 `citizen-revision-v1`·`citizen-snapshot-v1`에 선택 키를 더한다.

| 위치 | 할 일 |
| --- | --- |
| `importing/ReviewedImportReader` | 시민 revision에 `attachments`·`other_periods`, FieldValue의 `purpose`·`check_note`, `locations.place_purposes`, evidence의 `locator`를 선택 키로 받는다. 예제 검사와 같은 규칙으로 값과 참조를 검증한다. `citizenEvidenceIds`(:53)에 `other_periods` 근거를 넣는다. `human_overrides`(:335)의 `field_path`에 새 키 경로를 허용하고, 전후 근거 대조(`ReviewedImportRepository`)에 새 근거를 포함한다. 기존 payload bytes는 그대로 둔다. `LocalManagementService`의 입력·검토 경로는 같은 reader를 쓴다 |
| `publication/CitizenPublicationContent.snapshot()` | 고정 목록 복사(:57) 뒤에 선택 키는 **있을 때만** 복사한다. 그래야 기존 revision으로 만든 canonical bytes와 hash가 그대로다. evidence는 통째로 복사(:64)하므로 `locator`는 이미 따라온다. 공개 제한 첨부는 revision의 첨부↔D03 연결로 그 문서를 찾는다. 그 문서를 notice의 `source_version_ids`·`document_links`·`evidence`와 공개 `sources`에서 거르고, 남은 사실이 뺀 근거를 참조하지 않는지 **발행 시점에** 검증한다. 공개본에는 제한 문서 ID가 남지 않으므로 조회 시점 검증으로는 대신할 수 없다. 첨부 필드는 공개 메타데이터만 남긴다 |
| `publication/CitizenPublicationContent.verifySnapshot()` | `shape()`(:272)의 정확 비교를 notice(:123)·evidence(:202)·field_value(:219)에서만 '필수 ⊆ 실제 ⊆ 필수 ∪ 선택'으로 바꾼다. 다른 객체는 정확 비교를 유지한다. 첨부·위치·용도 코드·`other_periods`의 값과 참조, 공개 기준(길이·링크·개인정보 패턴)을 검증한다. 이 검증은 조회할 때마다 `CitizenNoticeService`(:490)에서 이력 공개본까지 불리므로, 기존 공개본이 그대로 통과해야 한다 |
| `service/CitizenNoticeService` | 상세는 notice를 그대로 복사한다. `list()`(:316)는 각 notice에서 `attachments`를 뺀다. `places()`는 `place_purposes`가 있으면 `event_venue`·`project_area` 장소만 핀·`districts`에 쓰고, 없으면 기존 방식이다. `changes()`는 비교 대상에 `other_periods` 값을 넣고 우선순위(:66)는 `occurrences` 뒤에 둔다. 판독·공개 상태 변화는 피드에 넣지 않는다 |
| `processing/` | 고시(새올) 첨부는 지금 `parsed-*.json`의 `attachments`(kind·source_url·label·format)에만 있고, `media`의 게시판 목록에 고시 경로가 없다. 다음 경로가 필요하다(첨부 수집·판독 작업과 연결). ① 첨부 수집 ② 가림 처리 ③ 첨부별 D03 등록 ④ block → locator 대응 기록 ⑤ 재접근 확인한 주소 기록 |
| `review/ReviewReportService`·`ReviewReportWriter` | 비공개 검토 보고서에 판독·공개 상태를 표시한다 |
| 좌표 | `citizen_location_geocodes`는 `locations` 문자열 기준이다. 지도용 새 장소 문자열은 좌표 반입을 다시 해야 한다. 남풍저수지 제출처는 지도에 쓰지 않으므로 필요 없다 |
| 시험 | 다음을 확인한다. ① `CitizenPublicationContent`: 기존 공개본 검증 회귀, 새 키, 공개 제한 거름과 발행 시점 누출 거부 ② `CitizenReviewedImportReaderTest` ③ `CitizenNoticeServiceTest`·`CitizenNoticeApiTest`: 목록 키 생략, `places`(제출처·접수처 제외), `changes` ④ MySQL·JAR 시험: 아래 '발행 → 복구 → 이력 조회' ⑤ `validate_examples.py`(부정 사례 포함) |

**'발행 → 복구 → 이력 조회' 시험 시나리오**(MySQL·JAR, 호환판):

1. 새 키가 없는 공개본 A를 발행한다.
2. A에 있던 사건에 `attachments`·`other_periods`·`locator`를 더한 공개본 B를 발행한다.
3. A로 복구한다.
4. 현재 공개본(A 복구본)의 상세를 이력과 함께 조회한다. 200이어야 하고, 이력 항목이 B의 before/after를 포함해야 한다.
5. 변경 피드를 조회한다. 200이어야 하고, B의 `other_periods` 변경이 `changed`로 나와야 한다.
6. 내보내기 결과가 B의 canonical bytes·hash와 같아야 한다.
7. 같은 DB에 호환판 이전 바이너리를 띄우면 4·5단계가 `500 SNAPSHOT_INVALID`임을 기록해, 롤백 하한의 근거로 남긴다.

작업 순서:

1. 계약 확정(이 문서의 권장안 합의).
2. Java 읽기·검증 호환판을 배포한다. 이 바이너리가 이후 롤백 하한이다.
3. 기존 공개본과 새 키가 든 합성 공개본으로 다음을 확인한다: 목록·상세 조회, 이력, 내보내기, 복구, 변경 피드, 장소, 위 시나리오.
4. 남풍저수지 수동 revision을 입력하고 승인한 뒤 시민 공개본으로 발행한다. 프런트에 반영한다.
5. 되돌리기: 4단계 뒤에는 공개본 복구만 쓴다. 바이너리는 호환판 아래로 내리지 않는다. 공개본을 복구해도 이력·변경 피드가 새 공개본을 다시 읽기 때문이다.

이번 제안에서는 백엔드 코드를 바꾸지 않았다. 새 필드를 '그대로 통과'만 시키려 해도 세 곳을 함께 바꿔야 한다.

- 입력 reader
- 공개본 생성
- 공개본 검증

세 곳 모두 키 집합을 정확히 비교하고, 기존 공개본도 같은 코드로 검증된다. 그래서 위 표의 Java 작업으로 넘긴다.
