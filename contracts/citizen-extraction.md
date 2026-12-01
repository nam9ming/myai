# 시민 원문 추출·보관 v1

`extract-citizen-v1`은 시민5분야의 원문 표현을 보관하는 별도 추출 계약이다. 작성자의 호환성 구현안이며 실제 팀원·Flutter 최종 합의나 새 평가 기준을 뜻하지 않는다. 기존 `extract-schema-v1`·3유형·8필드 평가·계산 계약과 원본은 유지한다.

입력은 기존 [ai-input-v1](schemas/ai-input-v1.json)의 `data_kind/document_version_id/title/published_date/blocks`다. [합성 입력](examples/citizen-ai-input.json)과 [합성 출력](examples/citizen-ai-extraction.json)은 설명·기계 시험용이며 실제 공지 처리나 사람 검토 실적이 아니다. 출력 구조는 [extract-citizen-v1.json](schemas/extract-citizen-v1.json), 구현은 `processing/extraction/citizen.py`다.

## 출력·근거

root의 폐쇄 키는 `schema_version/document_version_id/items/evidence/warnings`다. schema_version은 `extract-citizen-v1`이며 입력의 문서 버전과 일치해야 한다. item은 유일한 `local_item_id`, `title/categories`와 아래12개 사실만 가진다.

| 필드 | 원문에서 구별할 정보 |
| --- | --- |
| `application_period` / `occurrences` | 신청 기간 / 실제 진행 일정 |
| `regions` / `locations` / `residency_requirement` | 적용 지역 / 진행 장소 / 거주 조건 |
| `target` / `eligibility` | 안내 대상 / 신청 자격·조건 |
| `application_method` / `preparation` | 신청 방법 / 준비사항 |
| `cost` / `recruitment` / `lifecycle` | 비용 / 모집 표현 / 진행·취소 표현 |

title·categories·12개 사실은 모두 `value/knowledge/evidence_ids/reason`의 폐쇄 FieldValue다.

- title의 known 값은 비어 있지 않은 문자열이다.
- categories의 known 값은 `education/support/culture/construction_traffic/living` 중 하나 이상의 중복 없는 배열이다. 분류 미상은 `value=null`, `knowledge=ambiguous`, 비어 있지 않은 reason으로 남긴다.
- 12개 사실의 known 값은 원문 문자열 또는 중복 없는 문자열 배열이다. 알려진 빈 배열은 명시적인 없음 표현이며 미기재와 구별한다.
- known은 기존 근거 ID를 하나 이상 참조한다. 그 밖의 `not_stated/ambiguous/not_applicable`은 value=null과 reason이 필요하다. 미상 title도 같은 규칙을 따른다.

evidence는 `evidence_id/block_id/quote/start_char/end_char/text_sha256`만 가진다. ID는 문서 내 유일하고 block_id는 실제 입력 블록이어야 한다. quote는 Unicode code point 기준 `[start_char,end_char)`의 정확한 부분문자열, text_sha256은 해당 블록의 UTF-8 SHA-256이다. 문서 전체 cleaned_text hash와 혼용하지 않는다. 정수 위치에 boolean·소수를 받지 않으며 근거·문서 불일치도 거부한다. 사건이 없으면 `items=[]`와 `NO_EVENT_FOUND` 경고를 함께 남긴다.

기존 JSON8MiB·깊이100·중복/추가 키·잘못된 UTF-8/Unicode 거부를 재사용한다. 인용 일치가 값의 의미 정확성을 인증하지는 않는다. 날짜·금액·무료 여부·신청 자격·모집/취소 상태·일정 대응을 추론하거나 정규화하지 않는다. 원출력을 공개/승인 상태로 만들지 않는다.

## 준비·수동 원본 보관

저장소 루트에서 실행하는 준비 예시다. 준비는 프롬프트 생성이며 AI를 호출하지 않는다.

```sh
python3.13 -B -m processing.extraction prepare \
  --input contracts/examples/citizen-ai-input.json \
  --schema-version extract-citizen-v1
```

기본 root의 `prepared/extract-citizen-v1/<input_sha256>/input.json,prompt.json`에 기록한다. `--schema-version`은 prepare에만 있으며 생략 시 기존 `extract-schema-v1`·`prepared/<input_sha256>/`·prompt-v1 bytes를 유지한다. 미지원 버전은 준비 root에 쓰기 전에 거부한다.

생성 템플릿은 `citizen-prompt-v1`이며 지시·schema·문서/블록과 블록별 hash/code point 길이를 담는다. 실제 수동 도구에 준 프롬프트와 같았다는 인증은 아니다. [metadata 예제](../processing/examples/extraction-metadata.json)의 전체 키를 유지해 새 run_id·문서 버전, `schema_version=extract-citizen-v1`, `execution_mode=manual_import`를 기록한다. prompt_version은 실제 사용한 도구/템플릿의 비어 있지 않은100자 이하 선언 라벨을 그대로 적는다. 생성 템플릿을 쓰지 않았다면 citizen-prompt-v1로 바꾸지 않는다. 알 수 없는 도구·모델·시각·사용량·비용을 생성하지 않고 기존 null/unavailable_reasons 규칙을 따른다.

```sh
python3.13 -B -m processing.extraction import \
  --input contracts/examples/citizen-ai-input.json \
  --metadata data/private/citizen-metadata.json \
  --attempt data/private/actual-prompt.txt data/private/citizen-raw-output.txt
python3.13 -B -m processing.extraction verify RUN_ID
python3.13 -B -m processing.extraction freeze RUN_ID
python3.13 -B -m processing.extraction verify-sealed RUN_ID --root PARENT_OF_SEALED_RUN
```

RUN_ID·봉인 부모 경로와 private 파일은 실제 결과로 바꾼다. import에는 schema 선택 옵션이 없으며 제공 metadata의 명시 family로 parser를 선택한다. 출력의 자기 선언으로 parser를 바꾸지 않는다. 수동 기록은 `manual_import`·`extraction-archive-v1`이다. API 실행은 [아래 절](#api-실행citizen-prompt-v2)을 따르며 archive-v2·chunk·규칙 실행은 시민 family에 없다.

[기존 archive-v1](extraction-run.md)의 파일 집합·identity/receipt·1~3시도·정확 재실행·충돌·symlink 방어·0400/0500 봉인을 유지한다. 실제 prompt/metadata/output 원래 bytes와 모든 실패를 보관하고, 마지막 출력의 기계 검증 상태를 실행 상태로 쓴다. 검증용 JSON8MiB 초과·비UTF-8 실패도 원출력 전체를 보존한다. 성공도 `review_required=true`다. CLI manual prompt의 기존 한도와 [HTTP 업로드](../backend/docs/extraction-upload.md)의 metadata64KiB/prompt20MiB/output5MiB 한도를 구별한다. 봉인은 전자서명·WORM·실제 사람 승인이 아니다.

시민 봉인본의 파일 집합은 receipt의 artifacts와 `identity.json/receipt.json`뿐이며 디렉터리0500·일반 파일0400을 정확히 요구한다. 재사용·verify-sealed·Java 판독·사람 수정 부모가 같은 조건을 적용한다. 봉인 전 canonical은 같은 파일 집합의0700/0600만 허용한다. 다른 권한이나 추가 파일/디렉터리/링크가 있으면 원본을 chmod하거나 항목을 버려 복구하지 않고 오류로 남긴다. 기존 family의 봉인 판정은 변경하지 않는다.

## API 실행(citizen-prompt-v2)

시민 family도 OpenAI API로 실행할 수 있다. 출력 계약은 그대로 `extract-citizen-v1`이다. 다만 모델은 근거에 `evidence_id/block_id/quote`만 쓰고, 같은 문구가 블록에 여러 번 나오면 1부터 세는 `occurrence`를 더한다. `start_char/end_char/text_sha256`은 `citizen.locate`가 입력 블록에서 인용문을 찾아 채운다. 모델이 글자 위치를 직접 세다 틀리는 일을 없애기 위해서다. 인용문을 찾지 못하거나 하나로 정할 수 없으면 고쳐 쓰지 않고 거부한다.

| 오류 코드 | 경우 |
| --- | --- |
| `EVIDENCE_QUOTE_NOT_FOUND` | 인용문이 해당 블록에 없음 |
| `EVIDENCE_QUOTE_AMBIGUOUS` | 여러 번 나오는데 `occurrence`가 없음 |
| `EVIDENCE_OCCURRENCE_INVALID` | `occurrence`가 1 미만이거나 나온 횟수를 넘음 |

세 오류는 구조 오류라서 같은 원문으로 다시 요청한다(최대3시도). 모델이 위치·hash 키를 직접 쓰면 `$.evidence[i]` 구조 오류다.

```sh
# OPENAI_API_KEY 환경변수가 미리 있어야 한다.
python3.13 -B -m processing.extraction run \
  --input contracts/examples/citizen-ai-input.json \
  --preprocessing-version fixture-nfc-v1 \
  --schema-version extract-citizen-v1
```

- 기본 모델은 `gpt-6.2-sol`이다. `--model` 또는 `OPENAI_MODEL`로 바꿀 수 있다. 지침은 `citizen.API_INSTRUCTIONS`, 버전은 `citizen-prompt-v2`다. 요청 한도는 기존 API와 같은 120초·출력8192토큰이다.
- 기록은 기존 archive-v1의 API 파일 집합(`attempt-N.prompt/response/exchange/output`)이다. `attempt-N.response`가 모델 원출력을 담은 API 원응답이고, `attempt-N.output`은 위치를 채운 출력이다. 위치 계산에 실패한 시도는 모델 원문 텍스트를 그대로 output에 둔다. verify는 response에서 output을 다시 계산해 bytes를 대조한다.
- metadata의 `execution_mode=api`는 시민 family에서 `prompt_version=citizen-prompt-v2`일 때만 받는다. 기존 `extract-schema-v1` API 실행은 이 버전을 쓸 수 없다.
- 시민 chunk 계약은 없다. 요청이128KiB를 넘으면 기록을 만들기 전에 `CITIZEN_REQUEST_TOO_LARGE`로 거부한다.
- 사람 수정·D06 인계·Java 판독은 API 부모도 수동 기록과 같은 규칙으로 받는다. Java는 `ExtractionArchiveReader.citizenExecution`에서 수동 기록 또는 citizen-prompt-v2 API 실행만 허용한다.
- 이 지침은 2026-12-01 실제 공지58건(본문 중복 제외)으로 고른 v5안이다. 기계 검증은58/58로, 6.2 기본 지침의56/58보다 높았다. 원문 대조는 정답표 없는 작성자 판정이며 정확도 평가가 아니다. 평가 자료는 Git 제외 `data/private/evaluation/model-compare-20261201/`에 있다.

## 사람 수정·Java 연결·기존 평가 격리

[human-review-v1](human-review.md)은 부모 metadata의 family로 이전/수정후 출력 전체를 검사한다. 전체 changes 감사·원래 review bytes·부모 D05 전체·실패 상태를 유지한다. 실패 부모는 `before=null`, `after=수정후 전체 출력` 기록이 필요하며 새 family로 바꿔 수정할 수 없다. 검토자·basis·시각은 제공자의 선언이다. 합성 check-review CLI 시험의600초는 `review_duration_ns=600000000000`, `human_verification=declared_only`이며 실제 사람 작업시간 측정이 아니다.

[시민 D06 인계](citizen-human-handoff.md)는 `citizen-human-handoff-v1`6키 선택으로 `citizen-human-handoff-projection-v1`을 만들고 기존 check/freeze/verify-handoff로 전체 이미지를 보관한다. title/categories는 검토 원본에 미상으로 남길 수 있지만 D06 투영에는 known·유효 값·근거가 필요하며 미해결이면 `HANDOFF_CITIZEN_FACTS_UNRESOLVED`다.12사실·known[]/null·배열 순서·실패 부모 상태를 보존한다. 명시 split_group_id는 D06 관계 group이며 D08 배정이 아니고 area/dictionary는 생성하지 않는다.

Java 저장은 별도 `citizen-human-handoff-import-v1` 요청이 등록 출처·전체 이미지·명시 revision/CAS를 대조하는 경로다. Python은 DB revision·승인·공개를 만들지 않으며 투영 JSON은 직접 import 입력이 아니다. Java의 시민 human-review/D06·S10·승인/공개 연결과 전체 검증·반영 상태는 [G5 계획](../docs/superpowers/plans/2026-11-18-citizen-human-handoff.md)을 따른다.

| 기존 경로 | 시민 family의 처리 |
| --- | --- |
| legacy `draft/check-draft` | `DRAFT_SCHEMA_UNSUPPORTED`로 기존 D06 투영을 거부. 실패 실행 등 선행 거부 조건은 그대로 유지 |
| legacy `human-handoff-v1` 선택 | `HANDOFF_SCHEMA_UNSUPPORTED`; 명시 시민 선택은 위 별도 경로 사용 |
| D08 실행 연결 | `BINDING_SCHEMA_UNSUPPORTED` |
| 직접/사람 수정후 8필드 평가 | `EVALUATION_SCHEMA_UNSUPPORTED`, 기존 채점기·8필드 분모에 전달하기 전에 거부 |

새 점수·gold/D09·실자료 평가를 만들지 않는다. 기존3유형 실제 처리 수·실패·과거 보관본과 평가 기준은 보존한다. parser·실제 prepare/import/review CLI·원래 경로 제거 후 봉인 재검증·legacy guard의 합성 시험과 실제 공식자료 정확도·사람 승인·운영 인수는 구별한다. 전체 Python/Java·DB·원격 MySQL8.4 검증 결과와 미완료는 [G4 추출 계획](../docs/superpowers/plans/2026-11-18-citizen-extraction.md)과 [G5 인계 계획](../docs/superpowers/plans/2026-11-18-citizen-human-handoff.md)을 따른다. 미확정 사업·자료·평가 사항은 [별도 기록](../backend/docs/citizen-open-items.md)에서 관리한다.
