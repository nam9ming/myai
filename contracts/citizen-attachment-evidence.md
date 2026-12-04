# 시민 공지 첨부 근거 계약 제안

**상태: 제안(2026-12-05).** 남규민(프런트)·김윤기(백엔드) 합의 전이며 백엔드·프런트 구현은 없다. 필드 이름과 값은 합의에서 바뀔 수 있다. 근거 요청은 2026-12-04 업무협의안(규민 → 윤기)이다.

공지 본문에 기간·장소·대상·비용·제출 방법이 빠졌거나 '붙임 참조'만 있으면, 같은 공지의 첨부에서 값을 확인해 근거 문장과 함께 [시민 상세](citizen-api.md)에 싣는다. 이 문서는 그때 필요한 **추가 필드**, '첨부파일 확인 필요'와 '확인한 자료에 미기재'를 가르는 규칙, 호환성, 백엔드 작업 순서를 정한다.

## 원칙

- 기존 `value/knowledge/evidence_ids/reason`, `evidence[].quote`, 상태값(`known/not_stated/ambiguous/not_applicable`)과 null 의미를 그대로 쓴다. 필드는 **추가만** 하고 기존 의미를 바꾸지 않는다.
- 읽은 첨부의 글자는 기존처럼 **별도 원문 문서 버전**(자기 `document_id`·`document_version_id`·`text_sha256`)으로 등록한다. 매체 첨부를 D03으로 등록하는 기존 경로(`archive_kind=media`, [처리 안내](../processing/README.md))와 같다. 그래서 첨부 근거도 지금의 `evidence.document_version_id`·`sources`·`source_version_ids`로 연결된다.
- 첨부 문서의 `document_links.role`은 붙어 있던 본문 문서와 같은 역할(`original`·`correction` 등)이다. 역할 값은 새로 만들지 않는다.
- 새 키가 없는 기존 공개본은 지금과 똑같이 읽힌다. 키가 없으면 `null`과 같은 뜻(확인 여부 모름)이다.

## 추가 필드

### `notice.attachments` — 첨부 목록과 판독 상태

배열 또는 `null`. `null`(또는 키 없음)은 첨부 목록을 확인하지 않은 기존 공개본, `[]`는 첨부가 없음을 확인했다는 뜻이다.

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `parent_document_version_id` | UUID | 이 첨부가 달린 본문 문서 버전. `source_version_ids`에 있어야 한다 |
| `position` | 정수 ≥1 | 원문 첨부 목록의 순서. 같은 부모 안에서 중복 없음 |
| `file_name` | 문자열 | 원문에 보이는 파일명. 개인정보가 들어 있으면 가린 이름 |
| `official_url` | URL \| null | 공식 내려받기 주소. 다시 받을 수 없는 일회성 주소면 null |
| `file_sha256` | hex64 \| null | 받은 파일의 SHA-256(파일 버전). 받지 못했으면 null |
| `document_version_id` | UUID \| null | 판독한 글자를 등록한 문서 버전(근거가 가리키는 버전). `read`·`partial`만 값이 있다 |
| `role` | 아래 표 | 첨부 내용의 성격 |
| `read_status` | 아래 표 | 판독 상태 |
| `status_reason` | 문자열 \| null | `read`가 아니면 필수. 공개해도 되는 짧은 이유(쪽·항목) |

| `read_status` | 뜻 | `document_version_id` |
| --- | --- | --- |
| `read` | 파일 전체를 읽고 사람이 원문과 대조함 | 필수 |
| `partial` | 일부만 읽음(흐린 스캔·깨진 쪽 등). 읽은 부분만 근거로 씀 | 필수 |
| `failed` | 받았지만 열거나 읽지 못함 | null |
| `unread` | 아직 받지 못했거나 검토 전. 내용·인용을 공개하지 않음 | null |

| `role` | 뜻 |
| --- | --- |
| `notice` | 공고문·안내문처럼 사실을 담은 문서 |
| `form` | 빈 신청서·동의서 등 서식. 빈칸·작성 예시는 사실 근거가 아니다 |
| `other` | 도면·사진·참고 자료 |
| `unknown` | 읽지 못해 성격을 모름 |

### `evidence[].locator` — 근거 위치

객체 또는 `null`(키 없음 포함). **첨부 문서의 근거에는 필수**, 본문 근거는 생략할 수 있다. `start_char/end_char`는 지금처럼 block 안 code point 위치다.

| 키 | 형식 | 의미 |
| --- | --- | --- |
| `kind` | `text` \| `table_cell` \| `image` | 일반 글 / 표의 칸 / 그림 속 글자(사람이 옮겨 적음) |
| `item` | 문자열 \| null | 원문에 적힌 항목 번호(구두점 없이, 예: `"4"`) |
| `page` | 정수 ≥1 \| null | 쪽. 쪽 구분이 없는 hwpx·웹 본문은 null |
| `table`, `row`, `column` | 정수 ≥1 \| null | `table_cell`일 때만 모두 값(문서 안 표 순번, 머리행 포함 행·열) |
| `image` | 정수 ≥1 \| null | `image`일 때만 값(문서 안 그림 순번) |

출처 종류·파일·버전은 따로 싣지 않고 연결로 읽는다. `evidence.document_version_id`가 어떤 `attachments[].document_version_id`와 같으면 첨부 근거(파일명·`file_sha256`·`official_url`), 아니면 본문 근거다. 수신 시각과 확인 기록은 그 버전의 `sources` 항목에 있다.

### FieldValue 선택 키 `purpose`, `check_note`

12개 사실(과 아래 `other_periods`)의 FieldValue에 붙일 수 있다. 없거나 null이면 지금과 같다.

- `purpose`: 기간·장소의 용도를 원문 표현으로 적은 짧은 이름. 예: `열람 및 의견서 제출 기간`, `모집 기간`, `운영 일시`, `행사장`, `열람 및 의견서 제출 장소`. 사실 하나에 용도 하나다.
- `check_note`: `known` 값에만 쓴다. 값은 근거대로 공개하되 다른 표기가 있어 사람이 확인해야 하는 이유. 예: 본문·첨부 제2항은 `580번지`, 삽입 도면 제목은 `산15-4`.

`reason`은 기존처럼 근거 설명이며, known 값에도 이미 쓰이고 있어(운영 공개본 698건 중 6건) 확인 필요 신호로 겸하지 않는다.

### `notice.other_periods` — 신청·진행이 아닌 기간

배열 또는 `null`(키 없음 포함). 시설 사용 기간·공사 기간·허가 기간처럼 **신청 기간도 진행 일정도 아닌** 기간을 담는다. 각 항목은 FieldValue에 `purpose`가 필수이고 `knowledge`는 `known` 또는 `ambiguous`다. 이 기간은 `application_period`·`occurrences`에 넣지 않는다. 프런트의 '지난 소식 숨김'이 그 두 항목의 known 날짜만 보기 때문이다.

## 상태 결정 규칙

검토자가 값을 정할 때:

1. 본문에 없거나 '붙임 참조'면 같은 공지의 첨부(`role=notice`)에서 찾는다. known은 근거 문장이 있는 값만이다.
2. 빈 서식(`role=form`)의 빈칸·작성 예시 날짜는 사실 근거로 쓰지 않는다. 서식은 문서 연결 근거(제목 등)만 가진다.
3. 일부 판독(`partial`)이면 읽은 부분의 확정값은 유지한다. 항목 이름은 보이는데 값이 흐리면 그 사실만 `ambiguous`로 두고 reason에 쪽·항목을 적는다.
4. 본문과 첨부, 또는 정정 공고와 첨부의 값이 서로 다르면 `ambiguous`·`value=null`로 두고 **양쪽 근거 ID를 모두** `evidence_ids`에 남긴다. reason에 어느 쪽이 무엇이라 했는지 적는다. 사람이 확정하기 전에는 한쪽으로 고치지 않는다.
5. 같은 대상의 다른 표기(지번 등)는 합치지 않는다. 근거가 더 분명한 값을 known으로 두고 `check_note`로 남긴다.
6. 신청·진행이 아닌 기간은 `other_periods`로 보낸다.
7. 비용 근거가 없으면 `not_stated`다. '무료'로 채우지 않는다.
8. 미검토 원본(`unread`)은 인용하지 않는다. 개인정보는 기존 가림(redaction) 규칙을 거친 글만 인용한다.

화면 문구(프런트). 예제 검사의 `missing_text()`가 이 표의 기준 구현이다.

| 사실 상태 | `attachments` | 문구 |
| --- | --- | --- |
| `not_stated` | null·키 없음(기존 공개본) | 지금 문구 그대로: '확인한 자료에 미기재' + '원문에 첨부파일이 있다면 함께 확인해 주세요.' |
| `not_stated` | `[]` 또는 모두 `read` | '확인한 자료에 미기재' |
| `not_stated` | 하나라도 `read`가 아님 | '첨부파일 확인 필요' |
| `ambiguous` | 무관 | 지금처럼 '원문 확인 필요 · reason' |
| `known` + `check_note` | 무관 | 값 + '확인 필요 · check_note' |

## 호환성

- **기존 공개본·응답**: 새 키가 없으면 null로 읽는다. 첨부 정보가 없는 공개본의 예는 기존 [상세 예제](examples/citizen-detail-response.json)이며 그대로 검사를 통과한다.
- **프런트(읽기 확인만)**: `Notice.fromCitizen`과 상세 `_citizenBody`는 아는 키만 읽고 응답 전체를 `api`에 복사한다. 새 키·`locator`가 있어도 지금 화면은 깨지지 않으며 새 정보만 보이지 않는다.
- **지난 소식 숨김**: `citizenLastDate`는 `occurrences`·`application_period`의 known 값만 본다. 남풍저수지는 신청 기간 마감 2026. 12. 12. 이후 숨겨지고, 2031년(시설 사용 기간)은 `other_periods`에 있어 영향을 주지 않는다.
- **목록**: 목록 notice는 상세 notice와 같은 객체이므로 새 키도 목록에 실린다(질문 7).
- **현재 백엔드**: 공개본 검증이 notice·FieldValue·evidence의 키 집합을 정확히 비교한다. 새 키가 든 revision·공개본은 백엔드 변경 전까지 거부되므로 운영에 바로 실을 수 없다(아래 작업 순서).

## 프런트 표시 연결(규민)

- `citizenFactText`에 notice의 `attachments`를 넘겨 위 표대로 문구를 고른다. '원문에 첨부파일이 있다면…' 안내는 `attachments`가 null일 때만 남긴다.
- 사실 이름 옆에 `purpose`를 붙인다(예: '신청 기간 · 열람 및 의견서 제출 기간'). 대체할지 덧붙일지는 질문 2.
- 근거 번호 칩·근거 목록에서 첨부 근거는 '첨부 「주민공고문(남풍저수지).hwpx」 4항', 표는 '1쪽 표1 2행 2열', 그림은 '그림 1'처럼 위치를 붙인다. `official_url`이 있으면 파일 링크를 둔다.
- 첨부 목록 영역: 파일명과 상태 문구(`read` 확인함, `partial` 일부만 확인, `failed` 열지 못함, `unread` 아직 확인 못함 + `status_reason`). `role=form`은 '서식'으로 표시한다.
- `other_periods`는 '그 밖의 기간' 줄로 보여 주고, 지난 소식 계산에는 넣지 않는다.

## 예제

`python3 contracts/validate_examples.py`가 기존 예제와 함께 검사한다. 원문 글자·hash는 [문서 고정본](examples/citizen-attachment-sources.json)에서 대조한다.

| 파일 | 경우 |
| --- | --- |
| [citizen-attachment-namphung.json](examples/citizen-attachment-namphung.json) | 남풍저수지 정상: 첨부 1개 전체 판독, 제출 기간·장소·시설 사용 기간·지번 차이 |
| [citizen-attachment-partial.json](examples/citizen-attachment-partial.json) | 흐린 스캔 일부 판독 + 판독 실패 + 미수신, 표 칸 근거 |
| [citizen-attachment-forms.json](examples/citizen-attachment-forms.json) | 본문 '붙임 참조', 공고문 + 빈 신청서 + 동의서 |
| [citizen-attachment-conflict.json](examples/citizen-attachment-conflict.json) | 정정 공고 본문과 첨부의 제출 기간 충돌, 양쪽 근거 보존 |
| [citizen-detail-response.json](examples/citizen-detail-response.json) | 첨부 정보가 없는 기존 공개본 |

남풍저수지 예제는 실제 공개 공고(event `00505ed0-15f9-5a31-b7ab-684aa9b6d60b`, 기준 공개본 `4db511f6-a71a-4abc-a9be-30596c18770a`)의 본문과 첨부 `주민공고문(남풍저수지).hwpx`(2026-12-04 수신) 글자를 사람이 옮겨 만든 **제안 응답**이다(`data_kind=real`). 운영 응답이 아니며 revision·snapshot·첨부 문서 ID(`a77a0000-…`)는 제안용이다. 본문 문서·근거 ID는 운영 값과 같다. 나머지 예제는 합성 자료다.

검사가 확인하는 관계: 첨부↔부모 본문 버전·출처, 판독 상태↔문서 버전·이유, 근거↔문서 버전·블록·code point 인용·hash, 첨부 근거의 위치 필수와 위치 키 조합, 서식 근거를 known 사실에 쓰지 않음, 모든 출처 문서의 연결, 남풍저수지 인수 값, 시설 사용 기간이 신청·진행 항목에 섞이지 않음, 화면 문구 규칙.

## 규민과 합의할 질문

1. 새 키 이름(`attachments`, `read_status` 값, `locator`, `purpose`, `check_note`, `other_periods`)을 그대로 쓸지.
2. `purpose`를 원문 표현 그대로 둘지, 고정 코드 + 표시 이름으로 둘지. 화면에서 사실 이름을 대체할지 덧붙일지.
3. 한 사실 안에서 장소마다 용도가 다를 때(행사장과 접수처) 값별 용도가 필요한지. 이 제안은 사실 하나에 용도 하나다.
4. 제출처·접수처 용도의 장소를 지도 핀과 동네 필터(`places`의 `districts`)에 넣을지. 지금 규칙이면 남풍저수지가 보개면 외에 시청 소재 동에서도 보일 수 있다.
5. 개인정보 때문에 내용을 공개하지 못하는 첨부를 별도 상태로 둘지. 이 제안은 `read` + 인용 없음(또는 가린 인용)이다.
6. 첨부가 `partial`이어도 이미 known인 사실의 표시는 그대로 둘지(제안: 그대로).
7. 목록 응답에도 `attachments`를 실을지, 상세에만 둘지(지금 계약은 목록·상세 notice가 같다).
8. 세션·일회성 내려받기 주소를 `official_url`로 공개할지(제안: 다시 받을 수 있는 공식 주소만).
9. 변경 피드에서 판독 상태 변화(`partial`→`read`)나 `other_periods` 변경을 `changed`로 보일지.

## 백엔드 영향과 작업 순서(윤기)

새 테이블·Flyway 마이그레이션은 필요 없다. 값은 revision payload JSON과 공개본 canonical JSON에 들어간다.

| 순서 | 위치 | 할 일 |
| --- | --- | --- |
| 1 | `contracts/` | 위 질문 합의 후 필드·예제 확정 |
| 2 | `importing/ReviewedImportReader` | 시민 revision에 `attachments`·`other_periods`, FieldValue `purpose`·`check_note`, evidence `locator`를 받고 예제 검사와 같은 규칙으로 검증. `citizenEvidenceIds`에 `other_periods` 근거 포함. payload는 `citizen-revision-v1`에 선택 키를 더할지 v2로 올릴지 결정(기존 payload bytes는 그대로). `LocalManagementService`의 입력·검토 경로는 같은 reader를 쓴다 |
| 3 | `publication/CitizenPublicationContent` | `snapshot()`이 새 키를 notice로 복사(evidence는 통째 복사라 `locator`는 이미 따라옴). `verifySnapshot()`의 `shape()` 정확 비교를 notice·field_value·evidence에서 '필수 ⊆ 실제 ⊆ 필수 ∪ 선택'으로 바꾸고 첨부 규칙 추가. 기존 공개본 canonical·hash가 그대로 검증돼야 한다. `citizen-snapshot-v1` 유지 여부 결정 |
| 4 | `service/CitizenNoticeService` | 상세·목록은 notice를 그대로 복사하므로 추가 작업 없음. `places()`는 질문 4에 따라 `locations.purpose`로 동네 범위 포함 여부를 가름. `changes()`의 비교 대상에 `other_periods`·첨부 상태를 넣을지(질문 9) |
| 5 | `processing/` | 고시(새올) 첨부는 지금 `parsed-*.json`의 `attachments`(kind·source_url·label·format)에만 있고 `media` 게시판 목록에 고시 경로가 없다. 첨부 수집·판독 결과를 첨부별 D03 문서로 등록하고 block → locator 대응을 남기는 경로 필요(첨부 수집·판독 작업과 연결). `extract-citizen-v1` 입력에 첨부 문서 블록, 시민 사람 인계 투영에 새 키 |
| 6 | `review/ReviewReportService`·`ReviewReportWriter` | 비공개 검토 보고서에 첨부 판독 상태 표시 |
| 7 | 좌표 | `citizen_location_geocodes`는 `locations` 문자열 기준이므로 새 장소 문자열(예: 안성시청 제1별관)은 좌표 반입을 다시 해야 지도에 나온다 |
| 8 | 시험 | `CitizenPublicationContent` 기존 공개본 검증 회귀 + 새 키, `CitizenReviewedImportReaderTest`, `CitizenNoticeServiceTest`·`CitizenNoticeApiTest`, MySQL·JAR 시험, `validate_examples.py` |
| 9 | 운영 | 남풍저수지 새 revision 입력 → 승인 → 시민 공개 → 프런트 반영 순서로 인수 확인 |

이번 제안에서는 백엔드 코드를 바꾸지 않았다. DTO가 새 필드를 '그대로 통과'만 시키려 해도 입력 reader·공개본 생성·공개본 검증 세 곳이 키 집합을 정확히 비교하고, 기존 공개본 검증도 같은 코드를 쓰므로 세 곳을 함께 바꿔야 한다. 작은 변경이 아니어서 2~3단계로 넘긴다.
