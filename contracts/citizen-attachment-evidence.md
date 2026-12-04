# 시민 공지 첨부 근거 계약 제안

**상태: 제안(2026-12-05, 송부본). 독립 검토를 여러 차례 거쳐 반영했고 최종 판정은 '송부 가능'이다.** 남규민(프런트)·김윤기(백엔드)의 합의 전이며, 백엔드·프런트 구현은 아직 없다. 필드 이름과 값은 합의에서 바뀔 수 있다. 근거 요청은 2026-12-04 업무협의안(규민 → 윤기)이다.

공지 본문에 기간·장소·대상·비용·제출 방법이 없거나 '붙임 참조'만 있으면, 같은 공지의 첨부에서 그 값을 확인한다. 확인한 값은 근거 문장과 함께 [시민 상세](citizen-api.md)에 싣는다. 이 문서는 다음을 정한다.

- 이를 위해 추가할 필드
- 기대값의 원천(비공개 검토본)
- 공개 기준
- '첨부파일 확인 필요'와 '확인한 자료에 미기재'를 가르는 규칙
- 호환성
- 백엔드 작업 순서

**검증의 역할 분담.**

- 이 저장소의 예제 검증기(`contracts/validate_examples.py`)는 **제안의 의미를 고정하는 예시**다. 검사 경로를 계속 늘리기보다, 필드 뜻과 경계 사례를 예제와 자체 시험으로 못박는 데서 멈춘다.
- 실제 강제는 **Java 발행 단계**(`CitizenPublicationContent.snapshot()`)가 맡는다.
- 실제 자료로 확인할 항목은 [구현 단계 검증 목록](#구현-단계에서-java실자료로-검증할-것)으로 넘긴다.

## 원칙

- **비공개로 판정한 값은 판정 시점부터, 공개본의 모든 필드(제목·사실값·인용·공유 출처 제목·파생 응답)에서, 어떤 경로로도 시민에게 나가지 않는다. 감사 원본은 보존한다.** 이 원칙의 상세 설계(필드·시점·경로별 동작과 시험)는 첨부 근거 계약의 범위를 넘으므로 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)로 분리했다. 이 문서에는 아래 [배포 관문](#배포-관문)만 둔다.

- **추가만 한다.** 기존 `value/knowledge/evidence_ids/reason`, `evidence[].quote`, 상태값(`known/not_stated/ambiguous/not_applicable`), null 의미는 그대로 쓰고 기존 의미를 바꾸지 않는다. 버전도 올리지 않는다. `citizen-revision-v1`·`citizen-snapshot-v1`·`citizen-api-v1`에 선택 키만 더한다.
- **첨부도 별도 원문 문서다.** 읽은 첨부의 글자는 첨부마다 별도의 원문 문서 버전(D03)으로 등록한다. 버전마다 `document_id`·`document_version_id`·`text_sha256`을 따로 가진다. 매체 첨부를 D03으로 등록하는 기존 경로(`archive_kind=media`, [처리 안내](../processing/README.md))와 같은 방식이다. 그래서 첨부 근거도 지금의 `evidence.document_version_id`·`sources`·`source_version_ids`로 연결된다.
- **문서 역할은 새로 만들지 않는다.** 첨부 문서의 `document_links.role`은 그 첨부가 달린 본문 문서의 역할(`original`·`correction` 등)을 따른다.
- **기존 공개본은 그대로 읽힌다.** 새 키가 없는 공개본도 지금과 똑같이 읽힌다. `null`을 허용하는 키(`attachments`·`other_periods`·`locator`·`purpose`·`check_note`)는 키를 생략한 것과 `null`이 같은 뜻이며, 확인 여부를 모른다는 뜻이다. `place_purposes`는 생략할 수 있지만 명시적 `null`은 거부한다.
- **첫 인수는 수동 검토로 진행한다.** 남풍저수지는 첨부별 D03 등록과 기존 수동 검토 입력(`citizen-reviewed-import-v1`, `origin=human`)으로 처리한다. 자동 추출·인계로 여러 문서를 잇는 규칙은 [여러 문서에 걸친 근거](#여러-문서에-걸친-근거)에 따로 정리했다.

## 기대값의 원천: 비공개 검토본

공개 응답만 보면 무엇이 빠졌는지 알 수 없다. 그래서 첨부의 파일명, 공개 제한 여부, 출처 집합은 **revision별 비공개 검토본**(revision payload)을 기준으로 정하고, 공개 응답은 그 검토본을 **투영**한 결과로 만든다. 예제 검사는 [검토본 고정본](examples/citizen-attachment-review.json)을 이 원천으로 쓴다.

revision 하나의 기록은 다음과 같다.

| 키 | 의미 |
| --- | --- |
| `event_id` | 사건 ID |
| `source_version_ids` | 검토에 쓴 모든 원문 버전. 공개 제한 문서도 포함한다 |
| `restricted_document_version_ids` | 공개본에서 뺄 문서 버전 집합. 공개 제한 첨부의 D03 버전은 반드시 포함한다 |
| `attachments` | 첨부 목록 또는 `null`(첨부 확인 안 함). 각 항목은 공개 첨부 키에 `public_file_name`이 더해진 형태다 |

검토본 첨부의 규칙은 다음과 같다.

- `read`·`partial`이면 `document_version_id`(D03 버전)가 **필수**다. 공개 제한이어도 마찬가지다. 그 버전은 검토본 `source_version_ids`에 있어야 한다. `null`이면 실패한다.
- `failed`·`unread`이면 `document_version_id`는 `null`이다.
- `file_name`은 원래 파일명(비공개)이다. `public_file_name`은 공개가 승인된 파일명 또는 `null`이며, 공개 첨부는 `null`일 수 없다.

공개 응답은 이 검토본에서 다음처럼 정해진다. 검사는 이 대조를 현행 상세와 이력의 모든 상태에 똑같이 적용한다.

- 공개 `source_version_ids` = 검토본 `source_version_ids` − 공개 제한 문서
- 공개 `attachments` = 검토본 첨부를 `project()`로 투영한 결과
  - `file_name`은 `public_file_name`을 쓴다.
  - 공개 제한 첨부는 `official_url`·`file_sha256`·`document_version_id`를 `null`로 둔다.

## 추가 필드

### `notice.attachments` — 첨부 목록, 판독 상태, 공개 상태

`attachments`는 **상세에만** 싣는다. 목록 응답의 notice에서는 이 키를 생략한다. 그래서 새 공개본에서는 목록 notice와 상세 notice가 이 키 하나만큼 다르다. 값은 다음 셋 중 하나다.

- `null`(또는 키 생략): 첨부 목록을 확인하지 않음(기존 공개본)
- `[]`: 첨부가 없음을 확인함
- 배열: 아래 키를 가진 첨부 목록

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `parent_document_version_id` | UUID | 첨부가 달린 본문 문서 버전. 공개 `source_version_ids`에 있어야 한다 |
| `position` | 정수 ≥1 | 원문 첨부 목록의 순서. 같은 부모 안에서 중복이 없다 |
| `file_name` | 문자열 \| null | 검토본의 `public_file_name` |
| `official_url` | URL \| null | 공개 상태와 재접근을 확인한 공식 주소만. 그 밖에는 null |
| `file_sha256` | hex64 \| null | 받은 파일의 SHA-256(파일 버전). 받지 못했거나 공개 제한이면 null |
| `document_version_id` | UUID \| null | 판독한 글자를 등록한 공개 문서 버전. `read`·`partial`이면서 공개일 때만 값이 있다 |
| `role` | 아래 표 | 첨부 내용의 성격 |
| `read_status` | 아래 표 | 판독 상태 |
| `disclosure` | `public` \| `restricted` | 공개 상태. 판독 상태와 따로 관리한다 |
| `status_reason` | 문자열 \| null | `read`이면서 `public`인 경우가 아니면 필수. 공개 기준을 지킨 짧은 이유(쪽·항목) |

| `read_status` | 뜻 |
| --- | --- |
| `read` | 파일 전체를 읽고 사람이 원문과 대조함 |
| `partial` | 일부만 읽음(흐린 스캔, 깨진 쪽 등). 읽은 부분만 근거로 씀 |
| `failed` | 받았지만 열거나 읽지 못함 |
| `unread` | 아직 받지 못했거나 검토 전. 내용과 인용을 공개하지 않음 |

| `disclosure` | 응답에 남는 것 |
| --- | --- |
| `public` | 위 키 전부. 판독한 문서는 `sources`·`document_links`·`evidence`에 들어간다 |
| `restricted` | `parent_document_version_id`·`position`·`role`·`read_status`·`disclosure`·`status_reason`과, 공개가 승인됐을 때만 `file_name`. 그 문서와 인용, 그 인용에만 기대던 사실 참조는 `sources`·`source_version_ids`·`document_links`·`evidence`·`relations`에서 모두 뺀다 |

| `role` | 뜻 |
| --- | --- |
| `notice` | 공고문·안내문처럼 사실을 담은 문서 |
| `form` | 빈 신청서·동의서 같은 서식. 빈칸과 작성 예시는 사실 근거가 아니다 |
| `other` | 도면·사진·참고 자료 |
| `unknown` | 읽지 못해 성격을 모름 |

공개본에는 제한 문서의 ID가 남지 않는다. 그래서 제한 문서가 새지 않았는지는 **발행 시점에** 검토본과 대조해야만 확인할 수 있다. 조회 시점 검증으로는 대신할 수 없다.

**같은 문서를 여러 공지가 쓸 때.** 공개 제한은 revision별로 정하지만, 공개본의 `sources`는 여러 공지가 함께 쓴다. 그래서 같은 문서 버전을 한 공지는 제한하고 다른 공지는 공개하면 제한이 무의미해진다.

- 같은 공개본 안에서 같은 문서 버전의 공개 결정이 서로 다르면 **발행 전에 거부**한다.
- 결정은 문서 버전 단위로 하나로 맞춘다. 공지마다 따로 정하지 않는다.
- 예제 [citizen-attachment-shared-document.json](examples/citizen-attachment-shared-document.json)에 공지 두 건짜리 발행 후보 두 개를 두었다.
  - 두 공지가 같은 첨부를 모두 제한하는 후보: 통과한다.
  - 한 공지만 제한하고 다른 공지는 공개하는 후보: 거부된다.
- 이 대조는 발행 시점에만 할 수 있다.

**사용권 제한(D03 `use_review`)과의 관계.** 공개 제한과 사용권 제한은 다른 개념이다.

- `use_review`가 `allowed`가 아닌 D03은 지금도 승인·공개 경로가 거부한다(`PublicationContent.java:50`). 그런 첨부는 revision에 연결할 수 없다. 이때는 `read_status=unread`, `document_version_id=null`로 두고, `status_reason`에 '사용권 확인 전'처럼 적는다. 그러면 화면에는 '첨부파일 확인 필요'가 나온다.
- 사용은 허용(`use_review=allowed`)됐지만 시민 공개만 제한하는 경우에는 `disclosure=restricted`로 둔다. D03 연결은 비공개 검토본에만 두고, 공개본에서는 위 규칙대로 뺀다. 내부 검토의 근거로는 쓸 수 있지만, 공개 사실값의 근거로는 쓸 수 없다.

### `evidence[].locator` — 근거 위치

객체 또는 `null`(키 생략 포함)이다. **첨부 문서의 근거에는 필수**이고, 본문 근거는 생략할 수 있다. `start_char`·`end_char`는 지금처럼 블록 안의 code point 위치이며 `0 ≤ start < end ≤ 블록 길이`를 지킨다.

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `kind` | `text` \| `table_cell` \| `image` | 일반 글 / 표의 칸 / 그림 속 글자(사람이 옮겨 적음) |
| `item` | 문자열 \| null | 원문 항목 식별자. 숫자(`4`, `1-2`), 한 글자(`가`, `A`), 로마 숫자(`Ⅱ`)만 받는다 |
| `page` | 정수 ≥1 \| null | 쪽. 쪽 구분이 없는 hwpx·웹 본문은 null |
| `table`, `row`, `column` | 정수 ≥1 \| null | `table_cell`일 때만 셋 다 값이 있다(문서 안 표 순번, 머리행 포함 행·열) |
| `image` | 정수 ≥1 \| null | `image`일 때만 값이 있다(문서 안 그림 순번) |

출처의 종류·파일·버전은 따로 싣지 않고 연결해서 읽는다.

- `evidence.document_version_id`가 어떤 `attachments[].document_version_id`와 같으면 첨부 근거다. 이때 파일명·`file_sha256`·`official_url`은 그 첨부에서 읽는다.
- 같은 것이 없으면 본문 근거다.
- 수신 시각과 확인 기록은 그 버전의 `sources` 항목에 있다.

### FieldValue 선택 키 `purpose`, `check_note`

12개 사실과 아래 `other_periods`의 FieldValue에 붙일 수 있다. 키가 없거나 null이면 지금과 같다.

- `purpose`: 기간·장소의 용도를 원문 표현 그대로 적은 짧은 이름이다(100자 이하). 예: `열람 및 의견서 제출 기간`, `모집 기간`, `운영 일시`. 화면에서는 기본 이름 뒤에 덧붙인다.
- `check_note`: `known` 값에만 쓴다(200자 이하). 값은 근거대로 공개하되, 다른 표기가 있어 사람이 확인해야 하는 이유를 적는다. 예: 본문·첨부 제2항은 `580번지`인데 삽입 도면 제목은 `산15-4`.

`reason`은 지금처럼 근거 설명이다. known 값에도 이미 쓰이고 있어서(운영 공개본 698건 중 6건) 확인 필요 신호로 겸하지 않는다.

### `locations.place_purposes` — 장소 값과 용도 코드의 쌍

`locations` FieldValue에만 붙는다. **권고 구조는 값·코드·근거를 묶은 쌍의 배열**이다.

```json
"place_purposes": [
  {"value": "합성문화센터", "code": "event_venue", "evidence_ids": ["att1-item3"]},
  {"value": "합성문화센터 1층 안내실", "code": "application_office", "evidence_ids": ["att1-item2"]}
]
```

쌍 구조를 권고하는 이유는 다음과 같다.

- 코드만 담은 병렬 배열은 값 순서가 바뀌어도 알아차릴 수 없다.
- 쌍은 각 코드가 어느 값의 것인지 글자로 밝히고, 그 값이 나온 근거를 가리킨다.
- `value`의 형식(문자열 또는 문자열 배열)은 그대로 두므로 지금 프런트와 호환된다.

규칙:

| 규칙 | 내용 |
| --- | --- |
| 형식 | 배열이어야 한다. 각 항목은 `{value, code, evidence_ids}` 키만 가진다. 객체나 null은 받지 않는다 |
| 순서 | 쌍의 `value`를 차례로 늘어놓은 목록이 `locations.value`(문자열이면 길이 1)와 같아야 한다. 값 순서만 뒤집으면 실패한다 |
| 근거 대조 | `evidence_ids`는 비어 있지 않고 `locations.evidence_ids` 안에 있어야 한다. `value`는 그 근거 인용 가운데 하나에 그대로 나와야 한다 |
| 코드 대조 | 코드는 사람이 확인한 그 장소의 용도와 일치해야 한다. 행사장 설명에 접수 안내가 함께 있는 경우처럼 문장만으로 헷갈리면 사람 판정이 우선한다 |
| 필수 여부(새 발행) | 새로 검토한 접수처·제출처에는 원문 표현과 상관없이 이 키가 필수다. 판정은 사람 검토가 한다. 키가 없는 기존 공개본과 `attachments=null`만 더한 공지는 지금처럼 모든 장소를 지도·동네 필터에 쓴다. 용도를 추정해 넣지 않는다 |

| 코드 | 뜻 | 지도 핀·동네 필터(`places()`·`districts`) | 상세 |
| --- | --- | --- | --- |
| `event_venue` | 행사·교육·진행 장소 | 씀 | '장소' 줄 |
| `project_area` | 공사·사업 대상지 | 씀 | '사업 대상지' 줄 |
| `application_office` | 방문 신청·접수처 | 빼고 상세에만 | '방문 접수처' 줄에 기관명·주소·층 |
| `submission` | 서류·의견서 제출처, 열람 장소 | 빼고 상세에만 | '제출처' 줄 |

**확정(2026-12-05):** 접수처(`application_office`)도 제출처처럼 지도 핀과 `districts` 산정에서 모두 뺀다. 적용 지역(`regions`)은 지금처럼 동네 범위를 정한다. 남풍저수지는 보개면을 유지한다.

### `notice.other_periods` — 신청·진행이 아닌 기간

배열 또는 `null`(키 생략 포함)이다. 시설 사용 기간·공사 기간·허가 기간처럼 **신청 기간도 진행 일정도 아닌** 기간을 담는다.

- 각 항목은 FieldValue에 `purpose`가 필수이고, `knowledge`는 `known` 또는 `ambiguous`다.
- 이 기간은 `application_period`·`occurrences`에 넣지 않는다. 프런트의 '지난 소식 숨김'(`dates.dart`의 `citizenLastDate`)이 이 두 항목의 known 값 가운데 가장 늦은 날짜를 기준으로 삼기 때문이다.

## 공개 기준

기준은 **조회 검증**과 **새 발행 검증** 두 단계로 나뉜다. 이 구분은 이 표 한 곳에서 확정하며, 예제 검증기와 Java 지침도 같은 구분을 따른다.

- **조회 검증**(Java `verifySnapshot()`): 모든 공개 상태에 적용한다. 현행 상세, 이력의 모든 `before`·`after`, 복구로 다시 현행이 된 과거 공개본이 모두 해당한다. 공개본 **자체**의 구조·참조와 Java 링크 형식만 본다. 공개본에는 검토본이나 제한 문서 ID가 없으므로 그것들과의 대조는 할 수 없다.
- **새 발행 검증**(Java `snapshot()`): 이번에 발행하는 상태에만 조회 검증에 더해 적용한다. 비공개 검토본·D03 원본과의 대조를 여기서 한다.
  - '현행 revision인지'로 판단하지 않는다. 과거 공개본을 복구해 그 revision이 다시 현행이 되어도 조회 검증만 받는다.
  - 과거 공개본에는 소급하지 않는다. 이미 발행된 공개본과 이력은 [배포 전 전수 대조](#배포-전-전수-대조)에서 판정하고 기록한다.

| 항목 | 조회 검증(공개본 자체, 모든 공개 상태) | 새 발행 검증(검토본·D03 대조와 정책, 추가) |
| --- | --- | --- |
| 구조 | `sources`·`checks[]`·`document_links[]`, 이력 항목과 상태 `{notice, sources}`는 허용 키 집합만 가진다. 원문 경로(`raw_asset_path`) 같은 비공개 키는 거부한다. 문서 버전 중복을 거부한다. `locator.item`은 원문 항목 식별자 형식만 받는다 | — |
| 문서 참조 | 공개본 안에서 `sources[].document_id`와 `document_links`의 문서, `relations`의 양끝이 서로 맞는다. 첨부 문서의 역할은 부모 본문 문서의 역할과 같다 | D03 원본의 버전→문서 매핑과 대조한다 † |
| 링크 형식 | Java와 같다: `sources[].official_url`은 필수(`null` 거부), `attachments[].official_url`은 `null` 허용. 값이 있으면 8192자 이하, URI 문법(공백·제어 문자·`"<>\^`{|}` 거부), 소문자 `http`/`https` 스킴(Java는 대소문자를 구분해 비교한다), host 필수, 사용자 정보(`user:pass@`) 금지 | 세션·서명·일회성 주소를 뺀다: 경로 매개변수(`;jsessionid`)를 거부하고, query 키 이름이 세션·서명·만료·인증·비밀·서비스 키·서버 경로(예: `token`, `signature`, `expires`, `serviceKey`, `X-Amz-*`, `sys_file_nm`, `file_path`)이면 거부한다 |
| 공개 제한 | 관계 양끝·문서 연결·근거가 공개 `sources`의 문서 안에 있다 | 그 revision의 검토본과 대조해, 공개 제한 문서가 `sources`·`source_version_ids`·`document_links`·`evidence`·`relations`에 없는지 본다 †. 같은 공개본 안에서 같은 문서 버전의 공개 결정이 하나여야 한다 |
| 첨부 투영 | 첨부 키·값의 형식, `read_status`·`disclosure`와 문서 버전·이유의 조합 | 공개 첨부가 검토본을 투영한 값(공개 승인된 파일명, 제한 시 허용 메타데이터만)과 같다 † |
| 개인정보 | — | `reason`·`status_reason`·`check_note`·`purpose`·`file_name`·관계 `reason`과 첨부 인용에서 휴대전화·주민번호·전자우편 패턴을 거부한다 |
| 길이 | — | 첨부 인용 1개는 300 code point, 공지 하나의 첨부 인용 합계는 2,000 code point까지다. `status_reason`·`check_note`는 200자, `purpose`는 100자, `file_name`은 255자까지다 |
| 장소 용도 | 쌍이 있으면 형식·순서·근거(값이 근거 인용에 있음)와 코드 값(네 가지 중 하나)을 검사한다 | 새로 검토한 접수처·제출처에는 원문 표현과 상관없이 쌍(용도 코드)이 반드시 있어야 하고, 코드는 사람이 확인한 용도와 일치해야 한다 |

† **예시 검증기 표시.** Java에서는 발행 시점에만 할 수 있는 대조다. 예시 검증기(`validate_examples.py`)는 의미를 고정하기 위해, 이 대조를 고정본(`citizen-attachment-review.json`·`citizen-attachment-sources.json`)으로 현행과 이력의 모든 상태에 적용한다. Java 조회 검증에 이 대조를 넣으라는 뜻이 아니다.

**장소 용도 판정.** 새로 검토한 장소가 접수처·제출처인지는 **사람 검토 단계가 판정**한다. '방문 신청은 시청 민원실에서'처럼 '제출·접수·열람'이라는 단어가 없어도 판정은 같다.

- 행사장 설명에 접수 안내가 함께 있는 경우처럼 문장만으로 헷갈리면 사람 판정이 우선한다.
- **예시 검증기 설명(계약 아님).** 예시 검증기는 근거 인용에 '제출·접수·열람'이 있으면 쌍과 제출처·접수처 코드를 요구하는 단어 규칙으로 누락을 일부 잡는다. 보조 수단일 뿐이다.
  - 단어가 없는 접수처는 잡지 못한다.
  - 접수 안내가 섞인 행사장 문장은 장소 부분만 따로 인용해야 이 규칙에 걸리지 않는다.
  - 이 단어 규칙은 계약 조건이 아니다.
- 기존 공개본과 `attachments=null`만 더한 공지는 쌍이 없어도 지금처럼 모든 장소를 지도·동네 필터에 쓴다.

추가 규칙:

- **인용은 가림 처리한 블록에서만 뽑는다.** 첨부 인용은 발행 전에 필요한 구절만 가림 처리한 D03 블록(`redaction_log`)에서 다시 뽑는다. 가리지 않은 원본이나 미검토 원본(`unread`)은 인용하지 않는다.
- **개인정보가 든 파일명은 내지 않는다.** 이런 파일명은 공개 승인하지 않으므로, 검토본의 `public_file_name=null`이 된다.
- **링크는 재접근을 확인한 공식 주소만 쓴다.** 재접근 확인 기록은 비공개 검토 기록에 남긴다. 확인하지 못한 첨부 주소는 `null`로 둔다. 첨부 문서의 `sources[].official_url`은 공식 공고 상세(부모 본문 문서와 같은 주소)로 연결한다.
- **공개 사실값은 공개 근거만 쓴다.** 공개 제한 첨부에서만 확인한 값은 공개하지 않는다. 그 사실은 `not_stated`로 남고, 화면에는 '첨부파일 확인 필요'가 나온다.
- **이력은 조회 검증으로 본다.** 상세의 `history.entries[].before/after`는 과거 공개 상태의 notice와 sources를 그대로 돌려준다. Java는 이 상태들에 공개본 자체의 조회 검증을 적용한다. 예시 검증기는 † 표시대로 그 `revision_id`의 검토본 고정본과도 대조한다.
  - 개인정보·길이·새 링크 정책은 새 발행 검증에서 막는다. 과거 공개본의 bytes는 나중에 고칠 수 없기 때문이다.
  - 이미 있는 이력은 배포 전 전수 대조에서 판정하고 기록한다.

### 배포 전 전수 대조

새 발행 정책을 켜기 전에 기존 시민 공개본과 이력 전체를 대조한다.

1. 공개 감사에 있는 모든 시민 공개본·이력과 신규 발행 후보로 시민 API가 만들어 내는 응답 본문을 대조해 목록을 만든다. 응답은 목록·상세·이력·변경 피드·`/places`이고, 공개용 내보내기 파일도 포함한다. 이 목록은 비공개로 둔다.
   - 새 링크 정책: `sources[].official_url`
   - 개인정보 패턴과 판정값: 응답 본문 전체. 공개본 밖에서 합쳐지는 파생값(좌표 표의 `matched_name`·좌표 등)도 포함한다. 필드 이름은 예시다.
   - 판정값이 어느 응답에서든 발견된 사건
2. 실제 민감 링크(세션·서명·서비스 키)가 있으면 원문 기관이나 내부 담당자를 통해 그 값을 무효화한다. 과거 공개본 bytes는 바꿀 수 없기 때문이다. 이후 새 공개본에서는 링크를 고친다.
3. 평범한 키가 정책에 걸리면 정책을 좁힌 뒤 다시 대조한다.
4. 대조 결과와 처리 내역을 배포 기록에 남긴다.

2026-12-01 운영 공개본의 로컬 사본(공지 698건, 출처 574건)으로 1단계를 미리 돌린 결과는 다음과 같다.

- 출처 링크: 사용자 정보, 경로 매개변수, 대문자 스킴은 모두 0건이다. 출처 query 키는 `mId`·`bIdx`·`ptIdx`·`idx`·`state`·`currentPage`·`searchKeyword` 등 20종이다. 처음 규칙은 키 이름에 `key`가 들어가기만 해도 거부해서 `searchKeyword`(2건)까지 걸렸다. 이를 좁힌 지금 규칙으로는 0건이다.
- 개인정보 패턴: 사실 `reason`·관계 `reason`에서는 0건이다. **본문 근거 인용에서는 13건이 걸렸다**(휴대전화 3건, 전자우편 10건). 이 13건은 사전 대조에서 발견한 표본으로, **사람의 판정이 필요하다**는 사실만 기록한다. 판정 대상은 운영 DB의 전체 공개본·이력이다. 판정 절차와 비공개 판정 뒤의 처리는 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)를 따른다.

### 배포 관문

노출 차단 설계는 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)에 있다. 이 계약의 배포는 다음 관문을 지킨다.

1. **임시 중단 수단 먼저 검증.** 전수 대조를 시작하기 전에, 사건 제외 발행 전까지 쓸 임시 중단 수단(해당 사건의 시민 조회 일시 차단)을 먼저 마련하고 검증한다. 판정 즉시의 시민 제공 중단은 이 수단이 검증된 경우에만 약속한다. 지금의 배포 점검 표시(`.maintenance`)는 백엔드 연결 실패(502·504) 때만 동작하므로 이 수단이 아니다.
2. **시민 응답 기준 대조.** 판정값은 현행 공개본과 신규 발행 후보로 시민 API가 실제로 만들어 내는 모든 응답 본문에서 대조한다. 대상 응답은 목록, 상세, 이력, 변경 피드, `/places`이고, 공개용 내보내기 파일도 포함한다. 공개본 밖에서 합쳐지는 파생값(좌표 표의 `matched_name`·좌표 등)도 포함한다. 운영 이력도 같은 방식으로 대조한다. 필드 이름(제목·사실값·근거 인용·공유 `sources[].title`·첨부 파일명·사유·장소명 등)은 예시일 뿐이며 대조 범위를 정하지 않는다.
3. **발견된 사건의 차단과 제외.** 비공개 판정이 한 건이라도 나오면, 노출 차단 설계의 구현·검증이 끝나기 전에는 판정값이 어느 응답에서든 발견된 사건을 임시 차단하고 발행에서 제외한다. 공개본에는 판정값이 없고 좌표 표에서 합쳐진 `/places`의 `matched_name`에서만 발견돼도 같다. 발행 전에 그 사건들이 모두 제외됐는지 확인하고, 좌표 표를 다시 반입할 때도 같은 대조를 다시 한다. 사건에 귀속되지 않는 값(예: `/places`의 `geocoding.provider`)에서 판정값이 발견되면 해당 응답 경로를 즉시 차단하고, 반입·발행 후 제공할 응답 전체에서 판정값이 0건임을 확인한 뒤 재개한다.
4. **변경 피드 제목.** 사건을 철회해도 변경 피드는 `fields=[]`와 함께 이전 `title`을 돌려준다(`CitizenNoticeService.java:278`). 제목에 판정값이 있으면 그 사건의 피드 노출 차단을 유지한다. 구체 방식은 노출 차단 설계에서 정한다.

원칙: **비공개로 판정한 값은 판정 시점부터, 공개본의 모든 필드(제목·사실값·인용·공유 출처 제목·파생 응답)에서, 어떤 경로로도 시민에게 나가지 않는다. 감사 원본은 보존한다.** 필드·시점·경로별 동작, 제한 값 대조, 열린 질문, 경로별 시험은 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)에 있다.

## 상태 결정 규칙

검토자가 값을 정할 때 다음을 따른다.

1. 본문에 없거나 '붙임 참조'면 같은 공지의 첨부(`role=notice`)에서 찾는다. known은 근거 문장이 있는 값만이다.
2. 빈 서식(`role=form`)의 빈칸·작성 예시 날짜는 사실 근거로 쓰지 않는다. 서식은 문서 연결 근거(제목 등)만 가진다.
3. 일부만 판독(`partial`)했어도 이미 검증한 known 값은 유지한다. 항목 이름은 보이는데 값이 흐리면 그 사실만 `ambiguous`로 두고, reason에 쪽·항목을 적는다.
4. 본문과 첨부, 또는 정정 공고와 첨부의 값이 서로 다르면 `ambiguous`·`value=null`로 둔다. 이때 **양쪽 근거 ID를 모두** `evidence_ids`에 남기고, reason에 어느 쪽이 무엇이라고 했는지 적는다. 사람이 확정하기 전에는 한쪽으로 고치지 않는다.
5. 같은 대상의 다른 표기(지번 등)는 합치지 않는다. 근거가 더 분명한 값을 known으로 두고, 차이는 `check_note`로 남긴다.
6. 신청·진행이 아닌 기간은 `other_periods`로 보낸다.
7. 비용 근거가 없으면 `not_stated`다. '무료'로 채우지 않는다.

화면 문구(프런트)는 아래 표를 따른다. 예제 검사의 `missing_text()`가 이 표를 구현한 기준이다.

| 사실 상태 | `attachments` | 문구 |
| --- | --- | --- |
| `not_stated` | null·키 생략(기존 공개본, `attachments=null`만 더한 공지 포함) | 지금 화면 그대로: 문구 '확인한 자료에 미기재'와 안내 '원문에 첨부파일이 있다면 함께 확인해 주세요.' |
| `not_stated` | `[]`, 또는 모든 첨부가 `read`·`public` | '확인한 자료에 미기재' |
| `not_stated` | `read`가 아니거나 `restricted`인 첨부가 하나라도 있음 | '첨부파일 확인 필요' |
| `ambiguous` | 무관 | 지금처럼 '원문 확인 필요 · reason' |
| `known` + `check_note` | 무관 | 값 + '확인 필요 · check_note' |

## 여러 문서에 걸친 근거

지금의 Python 추출(`extract-citizen-v1`)과 시민 인계(`citizen-human-handoff-v1`의 `source`)는 **문서 버전 하나**를 기준으로 한다. 그래서 다음처럼 진행한다.

**첫 인수는 수동으로 한다.**

- 첨부마다 D03을 등록한다.
- 기존 수동 검토 입력 한 건에 본문·첨부 버전을 모두 `source_version_ids`로 넣는다.
- 근거와 새 키는 사람이 작성하고, 승인·공개는 기존 시민 경로를 따른다.
- 자동 인계는 쓰지 않는다.

**자동 인계는 후속 설계가 필요하다.** 지금의 투영은 사건·근거 UUID5를 **부모 run namespace**로 만든다. 그리고 Java 인계 요청(`citizen-human-handoff-import-v1`)의 `revisions`는 그 투영 event_id를 정확히 한 번씩 받는다. 그래서 첨부 문서의 run을 투영하면 본문 run과 다른 event_id가 나오고, 기존 사건에 후속 revision으로 붙일 방법이 없다. 자동 인계로 넓히려면 아래 규칙을 따로 설계·구현해야 한다.

1. 문서 버전마다 추출 run·사람 수정본·인계 봉인을 따로 만든다. 한 인계에 여러 문서를 섞지 않는다.
2. Java 요청에 투영 사건 → 대상 사건 매핑(예: `revisions[].target_event_id`)을 명시한다. 배열 순서나 제목으로 대응을 추정하지 않는다.
3. 매핑마다 다음을 모두 검증한다.
   - 투영 사건이 봉인된 인계의 투영에 실제로 있다.
   - 대상 사건이 존재하고 시민 계열이다.
   - 대상 사건의 현재 번호와 `expected_revision_no`가 맞는다(CAS).
   - 투영 사건 하나는 대상 하나에만 연결된다.
4. 새 revision은 대상 사건의 `source_version_ids`·`originating_run_ids`를 누적한다.
   - 기존 run의 proof와 `human_overrides` prefix는 그대로 보존하고, 새 run의 proof를 더한다.
   - 시민 실행마다 같은 사건의 proof를 요구하는 기존 규칙은 매핑된 대상 사건을 기준으로 적용한다.
5. 매핑과 그 근거(인계 ref·receipt hash·투영 event_id)는 비공개 감사에 남긴다. 공개본과 API에는 넣지 않는다.
6. 본문의 `not_stated`를 첨부의 `known`으로 바꾸는 병합과, 서로 다른 값의 판단은 자동으로 하지 않는다. 사람 수정(`human_overrides`)으로 기록하고, 충돌은 상태 결정 규칙 4에 따라 `ambiguous`로 둔다.
7. `attachments`(판독·공개 상태)와 `place_purposes`는 인계 투영이 아니라 사람 검토 revision에서 정한다.

## 호환성

**기존 공개본**

새 키가 없으면 null로 읽는다. 기존 [상세 예제](examples/citizen-detail-response.json)로 네 가지 경우를 검사하며 모두 통과한다. 어느 경우에도 장소 용도를 추정해 넣지 않는다.

- 키 생략
- `attachments=null`만 더함
- `attachments`·`other_periods` 둘 다 null
- 둘 다 빈 배열

**프런트(코드를 읽어서만 확인함)**

`Notice.fromCitizen`과 상세 `_citizenBody`는 아는 키만 읽고, 응답 전체는 `api`에 복사한다. 그래서 새 키나 `locator`가 있어도 지금 화면은 깨지지 않는다. 새 정보가 보이지 않을 뿐이다.

**이력**

- 백엔드는 공개 감사 버전 오름차순, 즉 과거에서 현재 순서로 항목을 만든다(`CitizenNoticeService`의 이력 생성부). 빈 `entries`도 정상이다.
- 앞 항목의 `after`는 다음 항목의 `before`와 같다.
- 마지막 `after`가 늘 현행인 것은 아니다. 같은 상태를 다시 공개하면 항목이 생기지 않기 때문이다.
- 남풍저수지 예제의 이력은 두 항목이다. 2026-12-01 운영 공개본의 첨부 정보 없는 revision이 `first_observed`이고, 제안 revision이 `changed`다.

**지난 소식 숨김**

남풍저수지 정상 예제의 마지막 날짜는 2026-12-12다. 2026-12-12에는 보이고 2026-12-13에 숨는다. 2031-12-31(시설 사용 기간)은 `other_periods`에 있으므로 계산에 들어가지 않는다.

- Python 검사는 `dates.dart`를 줄인 판이다. `2026. 12. 12.`, `2026년 12월 31일`, `2026-12-03`, `20311231`처럼 연·월·일을 모두 적은 표기만 읽는다. 진행 일정에 `20311231`을 넣는 부정 사례도 잡는다.
- 실제 `citizenLastDate`와 맞추려면, 프런트 `test/dates_test.dart`에 남풍 예제 원문을 넣는 아래 시험을 제안한다. 두 번째 기대값은 프런트에서 실행해 확인해야 한다.

```dart
test('남풍저수지: 시설 사용 기간은 지난 소식 계산에 넣지 않는다', () {
  const period = '2026. 11. 28. ~ 2026. 12. 12. (14일간)';
  expect(last(const [], application: [period]), d(2026, 12, 12));
  // other_periods 값이 진행 일정에 섞이면 2031년까지 남는다(분리하는 이유).
  expect(last(['사용개시일로부터 2031년 12월 31일까지'], application: [period]), d(2031, 12, 31));
});
```

**목록**

새 공개본의 목록 notice에는 `attachments`가 없다. 그 밖의 키는 상세와 같다.

**백엔드 바이너리**

지금의 공개본 검증은 키 집합을 정확히 비교한다. 그래서 다음 순서를 지켜야 한다.

- 새 키를 읽을 수 있는 바이너리(이하 '호환판')를 먼저 배포한다. 새 키가 든 공개본은 그 뒤에만 발행한다.
- **호환판이 롤백 하한이다.** 새 키가 든 공개본을 한 번이라도 발행했다면, 호환판보다 이전 바이너리로 내려가지 않는다.
- 공개본을 이전 것으로 복구해도 이 하한은 그대로다. 상세 이력(`history`)과 변경 피드(`changes`)가 공개 감사에서 새 공개본을 다시 읽는데, 구 바이너리의 `verifySnapshot()`·`shape()`는 추가 키 때문에 `500 SNAPSHOT_INVALID`를 낸다.
- 호환판에 문제가 생기면 호환판 위에서 고쳐 다시 배포한다.

## 프런트 표시 연결(규민)

- `citizenFactText`에 상세 notice의 `attachments`를 넘겨, 위 표대로 문구를 고른다. '원문에 첨부파일이 있다면…' 안내는 `attachments`가 null일 때만 남긴다.
- 사실 이름 뒤에 `purpose`를 덧붙인다. 예: '신청 기간 · 열람 및 의견서 제출 기간'.
- 장소는 `place_purposes`의 쌍마다 줄을 나눈다(코드표의 '상세' 열). 지도 핀은 `event_venue`·`project_area`에만 둔다.
- 첨부 근거에는 근거 칩과 근거 목록에 위치를 붙인다.
  - 항목: '첨부 「주민공고문(남풍저수지).hwpx」 4항'
  - 표: '1쪽 표1 2행 2열'
  - 그림: '그림 1'
  - `official_url`이 있으면 파일 링크를 두고, 없으면 출처의 공고 상세로 안내한다.
- 첨부 목록 영역에는 파일명(없으면 '공개하지 않는 첨부')과 상태 문구를 둔다. 각 문구 뒤에는 `status_reason`을 붙인다.
  - `read`: 확인함
  - `partial`: 일부만 확인
  - `failed`: 열지 못함
  - `unread`: 아직 확인 못함
  - `restricted`: 내용 비공개
  - `role=form`인 첨부는 '서식'으로 표시한다.
- `other_periods`는 '그 밖의 기간' 줄로 보여 주고, 지난 소식 계산에는 넣지 않는다.

## 예제와 검사

`python3 contracts/validate_examples.py`가 기존 예제와 함께 이 예제들을 검사한다. `npm test`에도 포함돼 있다.

- 원문 글자와 hash는 [문서 고정본](examples/citizen-attachment-sources.json)에서 대조한다.
- 기대값은 [검토본 고정본](examples/citizen-attachment-review.json)에서 가져온다.

| 파일 | 경우 |
| --- | --- |
| [citizen-attachment-namphung.json](examples/citizen-attachment-namphung.json) | 남풍저수지 정상: 첨부 1개 전체 판독, 제출 기간, 제출처(`submission`), 시설 사용 기간, 지번 차이, 과거→현재 두 항목 이력 |
| [citizen-attachment-partial.json](examples/citizen-attachment-partial.json) | 흐린 스캔 일부 판독, 판독 실패, 미수신, 공개 제한(파일명 비공개, D03 연결은 검토본에만), 표 칸 근거 |
| [citizen-attachment-forms.json](examples/citizen-attachment-forms.json) | 본문은 '붙임 참조'뿐이고 공고문·빈 신청서·동의서가 붙은 경우, 시상식 장소와 방문 접수처가 섞인 장소 쌍 |
| [citizen-attachment-conflict.json](examples/citizen-attachment-conflict.json) | 정정 공고 본문과 첨부의 제출 기간 충돌, 양쪽 근거 보존 |
| [citizen-detail-response.json](examples/citizen-detail-response.json) | 첨부 정보가 없는 기존 공개본(키 생략·null·빈 배열 네 가지) |
| [citizen-attachment-review.json](examples/citizen-attachment-review.json) | revision별 비공개 검토본 8건. 남풍 과거 revision, 기존 합성 상세, 공유 문서 후보용 2건을 포함한다 |
| [citizen-attachment-shared-document.json](examples/citizen-attachment-shared-document.json) | 같은 첨부 문서를 쓰는 공지 두 건의 발행 후보. 통과 1건, 발행 전 거부 1건 |
| [citizen-attachment-sources.json](examples/citizen-attachment-sources.json) | 문서 고정본. 버전별 `document_id`·원문·블록·hash |

남풍저수지 예제는 **제안 응답**이다(`data_kind=real`). 실제 공개 공고(event `00505ed0-15f9-5a31-b7ab-684aa9b6d60b`, 기준 공개본 `4db511f6-a71a-4abc-a9be-30596c18770a`)의 본문과 첨부 `주민공고문(남풍저수지).hwpx`(2026-12-04 수신)의 글자를 사람이 옮겨 만들었다.

- 운영 응답이 아니다. 현재 revision·snapshot과 첨부 문서 ID(`a77a0000-…`)는 제안용이다.
- 본문 문서·본문 근거 ID와, 이력의 과거 상태(revision `752d2342-…`, 2026-12-01 공개본 `a99a3be5-…`)는 운영 값이다.
- 첨부의 직접 내려받기 주소는 재접근을 확인하지 못해 `official_url=null`로 두었다.
- 나머지 예제는 합성 자료다.

검사 구조는 다음과 같다.

- **함수 하나로 조회 검증.** `check_public_state()` 하나를 현행 상세와 이력의 모든 `before`·`after`에 똑같이 적용한다. 공개 기준 표의 † 항목에 따라, 각 상태를 그 `revision_id`의 검토본 고정본과도 대조한다. 이 고정본 대조는 Java에서는 발행 검증에 해당한다.
- **새 발행 검증의 대상.** 현행 상세가 이번 발행으로 생긴 경우에만 새 발행 검증을 더한다. 판단 기준은 마지막 감사가 `publish`이고 그 `after`가 현행과 같은지이다. 복구(`rollback`)로 현행이 된 과거 공개본은 조회 검증만 받는다.
- **공개 상태 검사 항목.**
  - 검토본 투영 대조: 파일명·공개 여부·출처 집합
  - 허용 키: 출처·확인 기록·문서 연결·이력 항목과 상태
  - 중복 거부
  - D03 문서 매핑: `document_id`·문서 연결·관계 양끝, 첨부 역할 상속
  - 링크 형식
  - 공개 제한 문서 부재(`relations` 포함)
  - 인용: 범위·위치
  - 사실값, 장소 쌍, 서식 근거 금지
  - 새 발행일 때만: 개인정보·길이·링크 정책·장소 쌍 필수
- **발행 후보 검사.** 같은 공개본 안 공유 문서의 공개 결정이 서로 다르면 거부한다(`check_shared_disclosure()`).
- **이력 검사.** 과거→현재 순서, 항목 종류와 `before`·`after`의 null 여부, 앞 항목의 `after` = 다음 항목의 `before`를 본다. 순서는 예제에서 `published_at`으로 근사하며, 실제 기준인 감사 버전은 구현 단계에서 확인한다.
- **남풍저수지 인수 검사.** 제안 revision 상태에서 다음을 본다.
  - 인수 값
  - 시설 사용 종료일이 정확히 2031-12-31인지
  - 지난 소식 날짜: 12-12에는 보이고 12-13에 숨는지
  - 이력이 과거→현재 두 항목인지
- **충돌 예제 검사.** 상충하는 두 마감일(12. 12.·12. 19.)의 근거 ID가 각각 남아 있는지 본다.

**자체 시험.** `validate_examples.py`의 `NEGATIVE_CASES`(40개)와 `POSITIVE_CASES`(5개)가 커밋돼 있어, 같은 명령으로 누구나 재현할 수 있다.

- 부정 사례는 예제나 검토본을 일부러 틀리게 바꾼 뒤, **정해 둔 assert 줄에서** 실패해야 한다. 통과하거나 다른 줄에서 실패하면 검사 전체가 실패한다.
- 긍정 사례는 통과해야 한다.

| 종류 | 사례 |
| --- | --- |
| 부정 — 날짜 | 시설 사용 기간이 진행 일정에 들어감(문장 표기, `20311231`), 종료일 틀림 |
| 부정 — 링크 | 검토본의 직접 내려받기 주소, 공백, 새 발행 출처의 `serviceKey`, 사용자 정보, 대문자 스킴, 출처 주소 null |
| 부정 — 장소 | 쌍 생략, 객체, 제출처를 행사장 코드로, 값 순서 뒤집기, 쌍 개수 틀림 |
| 부정 — 근거 | 위치 누락, `locator.item`·`reason`에 전화번호, 인용 범위 밖 |
| 부정 — 검토본 대조 | D03 ID null, 판독 실패인데 버전 있음, 공개 첨부의 승인 파일명 없음, 판독 이유에 휴대전화, 제한 첨부 파일명 복원, 제한 첨부에 버전·hash, 검토본과 다른 파일명 |
| 부정 — 공개 제한 | 제한 문서가 출처·인용에 남음, `relations`에 제한 문서, 중복 문서 버전, 과거 revision의 제한 문서 |
| 부정 — 문서 매핑·키 | 출처 `document_id`가 D03 매핑과 다름, 첨부 역할이 부모와 다름, `document_links`에 허용 밖 키, 이력 상태에 허용 밖 키 |
| 부정 — 이력 | 이력 `sources`에 비공개 키, 현재→과거 순서 |
| 부정 — 기타 | 표 칸 행 누락, 서식 근거로 사실값, 충돌 근거 한쪽만, 충돌의 옛 마감일 근거 빠짐 |
| 긍정 | 빈 이력, `boardKey`가 든 첨부 주소, 과거 공개본에는 새 링크 정책을 소급하지 않음, 과거 공개본을 복구해 현행이 돼도 조회 검증만 적용, 과거 공개본의 개인정보 패턴은 조회 시 막지 않음(배포 전 전수 대조 대상) |

## 구현 단계에서 Java·실자료로 검증할 것

예제 검증기로 더 정교하게 막지 않고, 구현 단계에서 확인할 항목이다.

| 항목 | 무엇을 | 어디서 |
| --- | --- | --- |
| 이력 조회 불가 형식 | `history.status=unavailable`일 때 `window`·`entries`가 null이고 `error`가 있는 형식, 선택한 공개본의 `after`가 상세 전체와 일치하는지 | `CitizenNoticeServiceTest`·`CitizenNoticeApiTest`, MySQL·JAR 시험 |
| 출처 확인 기록 일관성 | `check_result=verified`와 `checks`의 마지막 결과·시각·hash가 맞는지. Java 공개본 검증(`CitizenPublicationContent.source()`)이 이미 요구한다 | `CitizenPublicationContent` 시험(새 키를 더해도 유지되는지) |
| 이력 순서의 기준 | 순서가 `published_at`이 아니라 공개 감사 버전 기준인지, 같은 시각의 감사가 여럿일 때도 맞는지 | `CitizenNoticeService`의 이력 생성 시험(발행 → 복구 → 이력 조회 시나리오) |
| 사용권 판정 | 첨부 D03의 `use_review` 판정 절차와 기록, `allowed`가 아닌 첨부를 `unread`로 두는 흐름 | 원문 사용권 검토(`SourceReviewCommandReader`·`SourceReviewState`)와 승인 시험 |
| Java URI 문법 경계 | 비ASCII 문자, IPv6 host, 인코딩된 문자 등에서 Python 근사치와 `URI.create`가 같은 결론을 내는지 | Java 단위 시험(발행·조회 각각) |
| 실제 첨부 보정 | 가림 처리 결과, 사용권, 길이 한도(300·2,000)가 실제 첨부에 맞는지 | 첨부 수집·판독 결과(첨부 판독 작업)로 표본 대조 |
| 운영 이력 전수 대조 | 링크 정책·개인정보 패턴 위반 목록과 판정 기록. 12/1 사본의 본문 인용 13건은 사전 대조 표본이고, 대상은 전체 공개본·이력이다. 비공개 판정이 나오면 배포 관문을 적용한다 | 운영 DB의 공개 감사 전체, 배포 전 |
| 지난 소식 날짜 | 남풍 원문으로 `citizenLastDate`가 2026-12-12를 내고, 시설 사용 기간이 섞이면 2031-12-31이 되는지 | 프런트 `test/dates_test.dart`(위 제안 시험) |
| 공유 문서 공개 결정 | 같은 공개본 안 같은 문서 버전의 공개 결정이 다를 때 발행이 거부되는지 | `CitizenPublicationContent.snapshot()` 시험 |

비공개 판정 값의 노출 차단 시험(목록 생성, 판정 직후 차단, 제한 값 대조, 이력, 변경 피드, `/places`, 복구, 옛 공개본, 내보내기)은 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)의 검증 목록에 있다.

## 결정 권장안(규민 합의용)

| # | 질문 | 권장 답 |
| --- | --- | --- |
| 1 | 필드 이름 | 이 문서의 이름과 `read_status` 네 값을 그대로 쓴다 |
| 2 | `purpose` 형식 | 원문 표현 그대로 두고 기본 이름 뒤에 덧붙인다. 지도·필터에는 `place_purposes`의 코드를 쓴다 |
| 3 | 값별 용도 | 장소는 `{value, code, evidence_ids}` 쌍으로 둔다(병렬 코드 배열보다 안전). 같은 용도의 날짜에는 `purpose` 하나로 충분하다 |
| 4 | 제출처의 지도·필터 | **확정.** 제출처·접수처는 상세에만 보이고, 지도 핀과 `districts` 산정에서 뺀다. 접수처는 '방문 접수처' 줄에 기관명·주소·층으로 보인다. 남풍저수지 적용 지역은 보개면을 유지한다 |
| 5 | 개인정보·공개 제한 | 판독 상태(`read_status`)와 공개 상태(`disclosure`)를 따로 관리한다. 사용권 제한(`use_review`)은 그와 별개로, 연결 자체를 막는다 |
| 6 | `partial`의 known 값 | 검증한 known 값은 유지하고, 판독이 어려운 값만 `ambiguous`로 둔다 |
| 7 | 목록의 첨부 목록 | `attachments`는 상세에만 싣고, 목록에서는 키를 생략한다 |
| 8 | 내려받기 주소 | 세션·서명·일회성 주소는 뺀다. 재접근을 확인한 공식 주소만 쓰고, 없으면 공고 상세로 연결한다. 새 정책은 새 발행에만 적용한다 |
| 9 | 변경 피드 | 판독·공개 상태만 바뀐 경우는 상세 이력에만 남긴다. `other_periods`의 실제 기간 변경은 변경 피드에 `changed`로 표시한다 |
| 10 | 같은 문서를 여러 공지가 쓸 때의 공개 결정 | 같은 공개본 안에서 같은 문서 버전의 공개 결정이 서로 다르면 발행 전에 거부한다. 결정은 문서 버전 단위로 하나로 맞춘다 |
| 11 | 비공개로 판정한 값의 노출 | 원칙('비공개로 판정한 값은 판정 시점부터, 공개본의 모든 필드(제목·사실값·인용·공유 출처 제목·파생 응답)에서, 어떤 경로로도 시민에게 나가지 않는다. 감사 원본은 보존한다.')과 [배포 관문](#배포-관문)에 동의하는지. 상세 설계는 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)로 후속 합의한다 |

## 백엔드 영향과 작업 순서(윤기)

새 테이블과 Flyway 마이그레이션은 필요 없다. 값은 revision payload JSON과 공개본 canonical JSON에 들어간다. 버전은 올리지 않고 `citizen-revision-v1`·`citizen-snapshot-v1`에 선택 키를 더한다. 예외가 하나 있다. 비공개 판정이 나와 노출 차단을 구현하게 되면, 노출 제한 목록을 위한 비공개 표나 설정이 필요할 수 있다. 이는 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)에서 다룬다.

**`importing/ReviewedImportReader`**

- 시민 revision이 다음을 선택 키로 받게 한다.
  - `attachments`: 검토본 형태. `public_file_name`과 D03 연결을 포함한다.
  - `restricted_document_version_ids`
  - `other_periods`
  - FieldValue의 `purpose`·`check_note`
  - `locations.place_purposes` 쌍
  - evidence의 `locator`
- 값과 참조는 예제 검사의 `check_review()`·`check_public_state()`와 같은 규칙으로 검증한다.
- `citizenEvidenceIds`(:53)에 `other_periods`와 장소 쌍의 근거를 넣는다.
- `human_overrides`(:335)의 `field_path`에 새 키 경로를 허용하고, 전후 근거 대조(`ReviewedImportRepository`)에 새 근거를 포함한다.
- 기존 payload bytes는 그대로 둔다.
- `LocalManagementService`의 입력·검토 경로는 같은 reader를 쓰므로 함께 적용된다.

**`publication/CitizenPublicationContent.snapshot()` — 발행 시점**

- 고정 목록 복사(:57) 뒤에서 선택 키는 **있을 때만** 복사한다. 그래야 기존 revision으로 만든 canonical bytes와 hash가 그대로 유지된다.
- evidence는 통째로 복사(:64)하므로 `locator`는 이미 따라온다.
- 검토본의 첨부와 제한 문서 집합으로 공개 첨부를 투영한다.
- 제한 문서를 notice의 `source_version_ids`·`document_links`·`evidence`·`relations`와 공개 `sources`에서 뺀다.
- 남은 사실이 뺀 근거를 참조하지 않는지 확인한다.
- 이번 공개본에 들어가는 모든 revision의 검토본을 모아, 같은 문서 버전의 공개 결정이 서로 다르면 발행을 거부한다.
- 위 '새 발행 검증'(링크 정책·개인정보·길이·장소 쌍 필수)을 여기서 검사한다.

**`publication/CitizenPublicationContent.verifySnapshot()` — 조회 시점**

- `shape()`(:272)의 정확 비교를 notice(:123)·evidence(:202)·field_value(:219)에서만 '필수 ⊆ 실제 ⊆ 필수 ∪ 선택'으로 바꾼다. 다른 객체는 정확 비교를 유지한다.
- 새 키의 형식과 참조 검증, 그리고 위 '조회 검증'(구조·문서 매핑·지금 Java 링크 규칙)만 더한다.
- 새 발행 검증(query 키·개인정보·길이 등)은 넣지 않는다. 이 검증은 `CitizenNoticeService`(:490)에서 이력·복구 공개본까지 조회할 때마다 불리므로, 기존 공개본이 그대로 통과해야 한다.

**`service/CitizenNoticeService`**

- 상세는 notice를 그대로 복사한다.
- `list()`(:316)는 각 notice에서 `attachments`를 뺀다.
- `places()`는 `place_purposes`가 있으면 `event_venue`·`project_area` 장소만 핀과 `districts`에 쓰고, 없으면 기존 방식을 따른다.
- `changes()`는 비교 대상에 `other_periods` 값을 넣고, 우선순위(:66)에서 `occurrences` 뒤에 둔다. 판독·공개 상태만 바뀐 경우는 피드에 넣지 않는다.

**`processing/`**

고시(새올) 첨부는 지금 `parsed-*.json`의 `attachments`(kind·source_url·label·format)에만 있고, `media`의 게시판 목록에는 고시 경로가 없다. 첨부 수집·판독 작업과 연결해 다음 경로가 필요하다.

1. 첨부 수집
2. 가림 처리
3. 첨부별 D03 등록
4. 블록 → locator 대응 기록
5. 재접근을 확인한 주소 기록

**그 밖의 위치**

- `review/ReviewReportService`·`ReviewReportWriter`: 비공개 검토 보고서에 판독·공개 상태와 원래 파일명을 표시한다.
- 좌표: `citizen_location_geocodes`는 `locations` 문자열을 기준으로 한다. 지도용 새 장소 문자열이 생기면 좌표를 다시 반입해야 한다. 남풍저수지 제출처는 지도에 쓰지 않으므로 필요 없다.

**시험**

1. `CitizenPublicationContent`: 기존 공개본 검증 회귀, 새 키, 공개 제한 투영과 발행 시점 누출 거부, 과거 공개본에 새 링크 정책을 소급하지 않음
2. `CitizenReviewedImportReaderTest`
3. `CitizenNoticeServiceTest`·`CitizenNoticeApiTest`: 목록 키 생략, `places`(제출처·접수처 제외), `changes`
4. MySQL·JAR 시험: 아래 '발행 → 복구 → 이력 조회'
5. `validate_examples.py`(자체 시험 포함)

**'발행 → 복구 → 이력 조회' 시험 시나리오**(MySQL·JAR, 호환판):

1. 새 키가 없는 공개본 A를 발행한다.
2. A에 있던 사건에 `attachments`·`other_periods`·`locator`를 더한 공개본 B를 발행한다.
3. A로 복구한다.
4. 현재 공개본(A 복구본)의 상세를 이력과 함께 조회한다. 응답이 200이고, 이력 항목이 B의 before·after를 과거→현재 순서로 포함하는지 확인한다.
5. 변경 피드를 조회한다. 응답이 200이고, B의 `other_periods` 변경이 `changed`로 나오는지 확인한다.
6. 내보내기 결과가 B의 canonical bytes·hash와 같은지 확인한다.
7. 같은 DB에 호환판 이전 바이너리를 띄웠을 때 4·5단계가 `500 SNAPSHOT_INVALID`인지 기록해, 롤백 하한의 근거로 남긴다.

**작업 순서**

1. 계약을 확정한다(이 문서의 권장안 합의).
2. 운영 공개본·이력 전체를 '배포 전 전수 대조'로 점검하고 처리를 정한다. 대조를 시작하기 전에 임시 중단 수단을 검증하는 등 [배포 관문](#배포-관문)의 네 조건을 지킨다.
3. Java 읽기·검증 호환판을 배포한다. 이 바이너리가 이후 롤백 하한이 된다.
4. 기존 공개본과, 새 키가 든 합성 공개본으로 다음을 확인한다: 목록·상세 조회, 이력, 내보내기, 복구, 변경 피드, 장소, 위 시나리오.
5. 남풍저수지 수동 revision을 입력·승인한 뒤 시민 공개본으로 발행하고, 프런트에 반영한다.
6. 되돌리기: 5단계 뒤에는 공개본 복구만 쓴다. 바이너리는 호환판 아래로 내리지 않는다. 공개본을 복구해도 이력·변경 피드가 새 공개본을 다시 읽기 때문이다.

이번 제안에서는 백엔드 코드를 바꾸지 않았다. 새 필드를 '그대로 통과'만 시키려 해도 입력 reader, 공개본 생성, 공개본 검증 세 곳을 함께 바꿔야 한다. 세 곳 모두 키 집합을 정확히 비교하고, 기존 공개본도 같은 코드로 검증되기 때문이다. 그래서 위 Java 작업으로 넘긴다.

## 알려진 한계

이번 반영 뒤에도 남는 한계다. 사람 검토를 대신하지 않는다.

- **예시 검증기는 의미 고정용이다.** 검사 경로를 늘릴수록 새 틈이 생기므로 여기서 멈추고, 실제 강제는 Java 발행 단계에 둔다. 남은 확인은 '구현 단계에서 Java·실자료로 검증할 것' 표에 있다.
- **개인정보 검사는 패턴뿐이고 새 발행에만 적용한다.** 휴대전화·주민번호·전자우편 패턴만 잡고, 이름·주소·사진 속 정보는 잡지 못한다. 본문 근거 인용은 검사하지 않는다. 과거 공개본은 조회 검증에서 막지 않고 배포 전 전수 대조로 판정한다. 비공개로 판정하면 배포 관문과 [비공개 판정 값의 노출 차단 — 후속 설계 초안](citizen-private-value-withholding.md)를 따른다. 사전 대조 표본(12/1 사본 본문 인용)에서 13건이 패턴에 걸렸다.
- **링크 query 검사는 키 이름 규칙이다.** 값에 든 서명, 키 이름이 평범한 일회성 주소, 새 서명 방식은 잡지 못한다. 재접근 확인은 비공개 검토 기록이 맡는다.
- **Java URI 문법은 근사치다.** Python은 ASCII 금지 문자만 거부한다. 비ASCII 문자나 IPv6 host처럼 경계에 있는 경우는 Java 시험으로 확인해야 한다.
- **장소 코드는 사람 판정이 기준이다.** 계약은 사람이 확인한 용도와 코드의 일치만 요구한다. 예시 검증기의 단어 규칙('제출·접수·열람')은 보조 수단이다. 그래서 단어가 없는 접수처(예: '방문 신청은 시청 민원실에서')의 코드 누락은 잡지 못하고, '현장 접수 가능' 같은 행사장 문장은 장소 부분만 따로 인용해야 한다.
- **날짜 검사는 축약판이다.** `dates.dart`의 연·월·일 전체 표기만 옮겼다. 실제 회귀는 제안한 Dart 시험을 프런트에서 돌려야 확인된다.
- **검토본 고정본은 대체물이다.** 실제 revision payload를 대신하는 합성 기록이다. Java 구현에서 같은 대조를 해야 효력이 있다.
- **공개 제한 누출은 발행 시점에만 잡힌다.** 공개본만으로는 제한 문서가 빠졌는지 알 수 없다.
- **길이 한도는 보정 전이다.** 300·2,000 code point는 운영 본문 인용 분포(p99 154, 최대 369)를 보고 정한 값이다. 실제 첨부 판독 결과로 보정하지 않았다.
