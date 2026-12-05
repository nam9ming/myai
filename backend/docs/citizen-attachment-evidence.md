# 첨부 근거 호환판(백엔드)

[첨부 근거 계약](../../contracts/citizen-attachment-evidence.md)의 선택 키를 **읽고, 검증하고, 공개본에 싣는** 백엔드 구현이다. 버전은 올리지 않는다. `citizen-reviewed-import-v1`·`citizen-revision-v1`·`citizen-snapshot-v1`·`citizen-api-v1`에 선택 키만 더했고, 테이블·마이그레이션은 없다.

- 선택 키가 없는 기존 revision·공개본은 bytes와 hash가 그대로다(시험이 변경 전 hash를 고정해 둔다).
- 이 바이너리가 **롤백 하한**이다. 새 키가 든 공개본을 한 번이라도 발행하면 이보다 앞선 바이너리로 내리지 않는다. 공개본을 복구해도 상세 이력과 변경 피드가 새 공개본을 다시 읽기 때문이다.
- 실제 자료는 아직 넣지 않았다. 시험은 계약 예시(남풍저수지 예시 응답 1건, 합성 4건)와 합성 자료만 쓴다.

## 검토 입력에 더할 수 있는 키

`events[].revision`과 `evidence[]`에 아래 키를 더한다. 모두 선택이며, 없으면 지금과 똑같이 읽힌다.

| 위치 | 키 | 내용 |
| --- | --- | --- |
| revision | `attachments` | 첨부 목록(검토본 형태). 공개 첨부 키에 비공개 원래 이름 `file_name`과 공개 승인명 `public_file_name`이 함께 있다. `null`은 확인 안 함, `[]`은 첨부 없음 |
| revision | `restricted_document_version_ids` | 공개본에서 뺄 문서 버전. `source_version_ids` 안에 있어야 한다 |
| revision | `other_periods` | 신청·진행이 아닌 기간. 항목마다 `purpose`가 필수이고 `known` 또는 `ambiguous`다 |
| 12개 사실·`other_periods` | `purpose`, `check_note` | 용도 이름, 확인 필요 이유(`known`에만) |
| `locations` | `place_purposes` | `{value, code, evidence_ids}` 쌍. 값 순서가 `locations.value`와 같아야 한다 |
| evidence | `locator` | 근거 위치. 공개 첨부 문서의 근거에는 필수다 |

입력 때 보는 것:

- 판독한 첨부(`read`·`partial`)는 D03 문서 버전에 연결돼 있어야 하고, 읽지 못한 첨부에는 버전이 없어야 한다. 한 revision의 첨부 둘이 같은 버전을 쓸 수 없다(공개 제한 첨부도 같다).
- 공개 첨부에는 `public_file_name`이 있어야 한다. 제한 첨부의 문서 버전은 `restricted_document_version_ids`에 있어야 하고, 공개 첨부의 버전은 거기 없어야 한다.
- 공개 사실값은 공개 근거만 쓴다. 제한 문서의 인용이나 빈 서식(`role=form`)의 인용을 사실 근거로 쓰면 거부한다. 서식 인용은 확인 상태(`known`·`ambiguous`·`not_stated`)와 무관하게 거부하고, `other_periods`도 같다. 제한 문서의 인용은 문서 연결(`document_links`)의 근거로만 남는다.
- 첨부 문서의 역할은 부모 본문 문서의 역할과 같아야 하고, 첨부 D03의 `sources[].official_url`은 부모 본문 문서와 같아야 한다(파일 주소인 `attachments[].official_url`과 다른 값이다). 공개 제한 첨부도 같다. 제한 첨부는 공개본으로 투영하면 문서 버전이 지워지므로 이 대조를 검토 입력에서 따로 한다(`sources.official_url`, `document_links.role`).
- 근거의 `locator.page`는 인용한 D03 블록의 쪽과 같아야 한다. 블록에 쪽이 없으면(`page: null`) 대조하지 않는다. 발행 전 원문 재검증도 같은 대조를 한다.
- 후속 revision에서 `attachments`·`restricted_document_version_ids`·`other_periods`를 바꾸면 다른 사실과 같이 `human_overrides` 기록이 필요하다. 키가 없던 값은 `before: null`로 적는다.
- 사실 안에 더하거나 뺀 하위 키(`purpose`·`check_note`·`place_purposes`)는 사실 전체(`application_period`)로 적어도 되고, 그 키의 경로(`application_period.purpose`)로 적어도 된다. 경로로 적을 때도 없던 값은 `before: null`, 뺀 값은 `after: null`이다.
- 선택 키가 없는 객체(문서·확인 기록·문서 연결·관계·사람 수정 기록 등)는 키 집합을 정확히 비교한다. 이름이 빈 키(`""`)도 허용 밖 키다.

## 발행할 때

검토본을 공개 notice로 투영한다(`CitizenAttachmentRules.project`).

- 첨부의 `file_name`은 `public_file_name`으로 바꾼다. 공개 제한 첨부는 `official_url`·`file_sha256`·`document_version_id`를 `null`로 두고 위치·성격·상태·이유만 남긴다.
- 공개 제한은 **문서 버전 단위**다. 제한한 버전과 그 인용은 `source_version_ids`·`sources`·`evidence`와 문서 연결의 `evidence_ids`에서 뺀다.
  - 그 문서의 모든 버전이 제한이면 `document_links`·`relations`에서도 빠지고, 문서 ID도 공개본에 남지 않는다.
  - 같은 문서의 다른 버전이 공개로 남으면(예: 가리기 전 버전만 제한) 문서 연결과 관계는 남는다. 이때 연결에 공개 버전의 인용이 하나도 없으면 입력에서 거부한다(`document_links.evidence_ids`).
- 같은 공개본 안에서 같은 문서 버전을 한 공지는 제한하고 다른 공지는 공개하면 발행을 거부한다(`restricted_document_version_ids`).

**새 발행 검증**은 이번에 만드는 공개본의 모든 공지에 적용한다. 오류는 `PUBLICATION_VALIDATION_ERROR`와 필드 이름으로 알린다. 공개본은 전부 아니면 전무라서, 메시지 끝에 막은 대상을 붙인다: 공지는 `대상: event_id=…, revision_id=…`, 출처 링크와 공개 결정 충돌은 `대상: document_version_id=…`다. 걸린 값 자체는 메시지에 넣지 않는다.

| 검사 | 대상 | 필드 |
| --- | --- | --- |
| 휴대전화·주민번호·전자우편 패턴 | 사실 `reason`·`purpose`·`check_note`, 첨부 `status_reason`·`file_name`, 관계 `reason`, 첨부 인용 | `field_value.*`, `attachments.*`, `relations.reason`, `evidence.quote` |
| 길이(code point) | 첨부 인용 300, 공지별 첨부 인용 합 2,000, `status_reason`·`check_note` 200, `purpose` 100, `file_name` 255 | 위와 같음 |
| 링크 정책 | `sources[].official_url`, `attachments[].official_url`의 경로 매개변수(`;jsessionid`, `%3B`로 적은 것 포함)와 세션·서명·일회성 query 키 | `sources.official_url`, `attachments.official_url` |
| 접수처·제출처 용도 쌍 | 첨부를 확인한 공지에서, 확정한(`known`) 장소의 근거 인용에 '제출·접수·열람'이 있는데 쌍이 없는 경우 | `locations.place_purposes` |
| 서식 인용(모든 확인 상태) | 사실 12개와 `other_periods`가 서식 문서를 인용하는 경우. 조회 검증은 확정한(`known`) 사실만 본다 | `field_value.evidence_ids` |

- 기존 revision도 새 공개본에 들어가면 개인정보 패턴과 링크 정책을 받는다. 그래서 운영에서 처음 발행하기 전에 `preview`로 먼저 확인한다.
- 용도 쌍 검사는 `attachments`가 배열인 공지의 확정한 장소에만 적용한다. 키가 없거나 `null`인 공지는 쌍이 없어도 지금처럼 모든 장소를 쓴다. 확정하지 않은 장소(`ambiguous`·`not_stated`)는 근거를 남겨 두어도 쌍을 요구하지 않는다(쌍은 `known`에만 붙일 수 있다).
- 접수처·제출처인지는 사람 검토가 판정한다. 단어 규칙은 쌍이 빠진 장소를 일부 찾는 보조 수단이라, 단어가 없는 접수처는 잡지 못한다.
- 쌍이 있으면 검토자가 고른 코드를 그대로 따른다. 접수 안내가 섞인 행사장 문장이나 이름에 '열람'이 든 장소(열람실)도 검토자가 `event_venue`로 확인했으면 발행된다. 접수처를 행사장으로 잘못 고른 코드는 발행 단계가 잡지 못하므로 검토에서 확인한다.

## 조회할 때

`verifySnapshot()`은 `notice`·`evidence`·사실값 객체에서만 선택 키를 허용하고, 나머지 객체는 지금처럼 키 집합을 정확히 비교한다. 새 키의 형식과 참조(첨부 조합, 위치 형식, 장소 쌍의 순서·근거, 서식 근거 금지, 역할 상속)는 공개본 자체로 검증한다.

새 발행 검증은 조회에 넣지 않았다. 이미 발행한 공개본과 복구한 공개본은 개인정보 패턴·길이·새 링크 정책 때문에 `500 SNAPSHOT_INVALID`가 되지 않는다. 그 판정은 배포 전 전수 대조가 맡는다.

| 경로 | 달라진 점 |
| --- | --- |
| 목록 | notice에서 `attachments`를 뺀다. 그 밖의 키는 상세와 같다 |
| 상세·이력 | notice를 그대로 돌려준다. 판독·공개 상태만 바뀐 발행도 이력에 `changed`로 남는다 |
| `/places` | `place_purposes`가 있으면 `event_venue`·`project_area` 장소만 좌표와 `districts`에 쓴다. 접수처·제출처는 좌표를 찾지 않고 `unresolved_count`에도 넣지 않는다. 쌍이 없으면 지금처럼 모든 장소를 쓴다 |
| 변경 피드 | `fields`에 `other_periods`가 더해진다. 값은 문자열 배열 또는 `null`이고, 기간마다 `용도: 값` 한 줄이다(값이 여럿이면 `, `로 잇는다. 예: `["시설 사용 기간: 2026년 6월, 2026년 7월", "공사 기간: 2026년 8월"]`). 순서는 신청 기간 → 진행 일정 → 그 밖의 기간 → 장소 → 비용이다. 확인 상태나 첨부 상태만 바뀌면 피드에 나오지 않는다 |

프런트 참고:

- 변경 피드의 필드 이름표에 `other_periods`('그 밖의 기간')를 더해야 화면에 키 이름이 그대로 보이지 않는다.
- `other_periods`의 전후 값은 기간마다 한 줄이라, 지금처럼 배열을 ` · `로 이어도 어느 기간이 바뀌었는지 읽힌다. 날짜가 한 기간에서 다른 기간으로 옮겨 간 경우와 용도 이름이 바뀐 경우도 변경으로 나온다.

## 시험

```bash
cd backend
./gradlew test --tests '*CitizenAttachmentEvidenceTest'      # DB 없이: 입력 검증 → 발행 → 조회
MYAI_MYSQL_TESTS=true ./gradlew test --tests '*CitizenAttachmentMySqlTest'   # 전용 myai_test DB 필요
python3 ../contracts/validate_examples.py
```

- `CitizenAttachmentEvidenceTest`: 계약 예시 5개(남풍·일부 판독·서식·충돌·기존 상세)가 입력에서 같은 공개 상세로 나오는지, 기존 revision의 payload·공개본 hash, 공개 제한 투영(문서 버전 단위 포함), 공유 문서 충돌, 입력·발행 부정 사례(예시 검증기의 부정 사례를 옮김, 이름이 빈 키·쪽 번호 불일치 포함), 확정하지 않은 장소와 검토자가 고른 용도 코드의 발행, 발행 실패 메시지의 대상 표시, 조회 검증이 새 정책을 소급하지 않는지, 목록·장소·변경 피드(기간별 값)·복구 뒤 이력.
- `CitizenAttachmentMySqlTest`: 같은 예시를 실제 입력 → 승인 → 발행 → HTTP 조회로 통과시키고, '발행(A) → 새 키가 든 발행(B) → A로 복구' 뒤 상세·이력·변경 피드·장소가 200인지, 내보내기가 B의 bytes·hash 그대로인지 본다.

### 롤백 하한 확인 기록(2026-12-05, 로컬)

전용 임시 MySQL 8.4.13에 남풍저수지 예시로 '발행(A) → 새 키가 든 발행(B) → A로 복구' 상태를 만든 뒤, 같은 DB에 두 바이너리를 차례로 띄워 조회했다. 이전 바이너리는 이 구현을 넣기 직전 커밋(`2d7c2fb`)에서 빌드했다.

| 경로(head는 A) | 이전 바이너리 | 호환판 |
| --- | --- | --- |
| 목록 | 200 | 200 |
| 상세(이력 포함) | 500 `SNAPSHOT_INVALID` | 200 |
| 변경 피드 | 500 `SNAPSHOT_INVALID` | 200 |
| `/places` | 200 | 200 |

현재 공개본이 예전 형태(A)여도 이력과 변경 피드가 B를 다시 읽기 때문에, 공개본 복구만으로는 이전 바이너리로 돌아갈 수 없다. 운영 DB에서 확인한 기록은 아니다.

## 계약과 다르게 둔 곳

- **공개 제한 인용을 사실이 참조하는 경우**: 참조만 조용히 빼지 않고 입력과 발행에서 거부한다. 사람이 승인한 근거 목록을 발행 단계가 바꾸지 않게 하려는 것이다.
- **접수처·제출처 용도 쌍**: 계약은 사람이 확인한 용도와의 일치만 요구하고, 단어 규칙은 계약 조건이 아니다. 그래서 단어 규칙은 쌍이 빠진 확정 장소를 찾는 데만 쓰고, 쌍에 적힌 코드는 다시 판정하지 않는다. 예시 검증기의 '제출처를 행사장 코드로' 부정 사례는 Java가 막지 않는다.
- **근거 위치의 쪽**: 계약과 예시 검증기에는 없는 대조다. D03 블록에 쪽이 있으면 `locator.page`가 같아야 한다.
- **Java 링크 문법**: 잘못된 `%` 표기, 한글·밑줄이 든 host는 Java가 거부한다(예시 검증기는 받는다). 한글 경로·IPv6·인코딩 문자는 같은 결론이다.

## 남은 것

이 구현에 넣지 않은 일이다. 새 키가 든 공개본을 운영에 발행하기 전에 필요한 것도 있다.

1. **비공개 판정 값의 노출 차단**: [후속 설계 초안](../../contracts/citizen-private-value-withholding.md)이 다룬다. 제목·사실값·본문 인용처럼 이미 공개된 값에서 판정값을 막는 기능은 없다.
2. **운영 공개본 전수 대조**: 운영 공개본·이력 전체를 새 발행 정책(링크·개인정보 패턴)과 대조하지 않았다. 배포 관문의 선행 조건이다.
3. **사건·경로 단위 임시 차단 수단**: 없다. 배포 관문 1의 선행 조건이다.
4. **자동 인계 매핑**: 본문·첨부처럼 여러 문서에 걸친 자동 인계(투영 사건 → 대상 사건)는 구현하지 않았다. 첫 인수는 수동 검토 입력으로 한다. 인계로 만든 revision에는 `attachments`·`place_purposes`가 실리지 않는다.
5. **processing의 첨부 D03 등록 경로**: 첨부 수집·가림 처리·D03 등록·블록↔위치 대응·재접근 확인 기록은 백엔드 밖의 일이다.
6. **남풍저수지 revision 운영 입력**: 실제 입력·승인·발행은 하지 않았다.
7. **비공개 검토 보고서**: `ReviewReportService`는 첨부의 판독·공개 상태와 원래 파일명을 따로 표시하지 않는다.
8. **한도 보정**: 인용 길이 300·2,000은 실제 첨부 판독 결과로 보정하지 않은 값이다.
9. **첨부 파일 hash 대조**: 공개 첨부의 `file_sha256`은 형식만 본다. 계약에 대조할 원천(수집 기록의 hash, 또는 첨부 D03의 원문이 첨부 파일 자체라는 규칙)이 정해져 있지 않아 실제 파일과 대조하지 않는다. 계약 예시의 hash도 합성 값이다.
