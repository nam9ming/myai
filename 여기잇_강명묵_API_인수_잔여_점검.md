# 여기:it API 연동 인수 잔여 점검

2026-11-20 KST 갱신 · 강명묵 인수 시험

## 판정

**남은 작업이 있다.** Y01~Y10의 정식 인수는 통과 0·실패 0·보류 10이다. 각 Y 항목의 필수 화면 또는 승인 기준이 남아 있다. QA-422의 격리 수정본은 이전 실제 응답에서 통과했으며 팀 브랜치 반영과 승인된 환경의 재시험이 남아 있다. 상세 시험 보고서 (로컬 증빙: `.runtime/kang-qa-R9cQmj/report.md`)

- 시민 API는 통합 시험 후보 `9d81f1e`의 빈 전용 MySQL 8.4.13에서 2회 실행했다. 매회 Java 47건 통과, HTTP 응답 19건·공개본 10개·파일 해시 67개 검증을 완료했다. 상태·분류·비용·일정 등 지정 필드의 반복 결과도 일치했다. 실행 증빙 (로컬 증빙: `.runtime/kang-qa-R9cQmj/citizen-verification.json`)
- 후속 회귀 Python 693건과 Java 154건이 통과했다. 기존 Spring–Python 실제 연결, 공개·복구, 중복 가져오기, 동시 편집 충돌과 출처 검토 회귀를 확인했다. Python (로컬 증빙: `.runtime/kang-qa-R9cQmj/regression-python.log`) · Java (로컬 증빙: `.runtime/kang-qa-R9cQmj/regression-java.log`)
- 기존 소상공인 합성 흐름은 모바일 크기와 PC 크기의 Chromium에서 HTTP 200과 동일 event/snapshot을 확인했다. 시민용 통합 화면 증빙은 미확보다. 브라우저 기록 (로컬 증빙: `.runtime/kang-qa-R9cQmj/browser-observations.json`)
- 원격 develop `dc7e521`, Flutter `d2b9bff`를 확인했다. PR #20은 열려 있고 병합 상태는 false다. `9d81f1e`는 PR 통합 시험 후보 SHA다. 조회 가능한 사람 승인 리뷰는 0건이었다. [PR #20](https://github.com/nam9ming/myai/pull/20) · [통합 CI](https://github.com/nam9ming/myai/actions/runs/44231362221)
- 이번 점검에서 원격 Flutter SHA를 격리 체크아웃해 기존 24건을 다시 실행했고 모두 통과했다. 앞서 채집한 실제 HTTP 422 본문으로 파서를 재시험했을 때 요청 ID `61ee2abc-fa82-4eba-9289-1653e0c8ebbc`는 유지됐고 `fieldErrors={}`가 출력돼 1건 실패했다. QA-422는 관측한 최신 브랜치에서도 남아 있다. 회귀 로그 (로컬 증빙: `.runtime/kang-qa-R9cQmj/latest-flutter-regression.log`) · 422 재시험 (로컬 증빙: `.runtime/kang-qa-R9cQmj/latest-flutter-422.log`)
- 원격 통합 CI 원문 로그에서 SELECT 전용 JAR 이력 시험의 **통과**를 확인했다. 시험은 Python 없이 시민 이력을 읽고 로컬·fixture 경로가 제외되는지 검사한다. 로컬 Docker 재실행과 번들 원본 5응답의 직접 대조는 미실행이다. 합성 번들 14396635312 및 JAR 14396585464는 메타데이터에서 유효했다. [CI 시험 로그](https://github.com/nam9ming/myai/actions/runs/44231362221/job/134556937029) · 로그 발췌 (로컬 증빙: `.runtime/kang-qa-R9cQmj/ci-jar-history-evidence.txt`) · [합성 번들](https://github.com/nam9ming/myai/actions/runs/44231362221/artifacts/14396635312)

## 잔여 항목과 완료 조건

### 판정에 사용할 증빙

| 관점 | 통과에 필요한 증빙 | 지금 기록할 판정 |
|---|---|---|
| 계약·데이터 정확성 | 고정 SHA와 합성 입력에서 목록·상세·원문 근거의 ID와 값이 사전 기대와 일치. 오류의 HTTP 상태·본문·요청 ID를 함께 대조 | 전용 DB의 범위에서 검증. 최초·재실행 증빙이 모두 있음 |
| 오류 수정 | 수정 전후에 동일 입력과 기대를 적용. 결함이 사라지고 관련 정상 경로가 유지됨 | QA-422는 격리 수정본 통과. 팀 반영과 승인 빌드 재시험 대기 |
| 사용자 동작·접근성 | 같은 사용자 동작을 실제 브라우저에서 수행. 키 입력, 실제 포커스 대상, 이동 URL, 화면과 Network를 함께 기록 | 시제품에서 확인한 동작만 부분 통과. 목표 컨트롤의 포커스와 활성화가 함께 확인되지 않으면 재현 대기 |
| 정식 인수 | 승인 SHA·Origin·fixture·기대값을 고정하고 각 Y 항목의 필수 증빙을 담당자가 확인 | 필수 증빙이 빠진 Y01~Y10은 모두 보류 |

확정 기대와 관측이 다르고 입력·환경·재현 순서가 재사용 가능하면 실패로 기록한다. 셀렉터나 탐색 경로가 불확실하면 관측 증상과 시험 한계를 함께 남긴다. 실행 횟수는 반복성 증빙으로 쓰고 Y 항목의 완료 건수와 별도로 센다.

| 항목 | 확보한 증빙 | 완료에 필요한 증빙 | 담당 |
|---|---|---|---|
| Y01 | 5분야와 복수 분야 API | 우선 연결 분야 확정, 미확인·복수 분류 실제 화면 | 남규민·김윤기·이상헌 |
| Y02 | 목록·상세 공개본 일치, 0건·404·409·503, query 422 검사 | Q07 검색·지역·조건 결합/해제·정렬/페이지 결정과 빈·오류 화면 재시도 | 김윤기·이상헌·강명묵 |
| Y03 | 신청 마감/진행 중 분리, 취소·종료·미기재 API | KST 경계 기대값, 직전·일치·직후 및 취소 표시 | 김윤기·이상헌 |
| Y04 | 비용 5종 원문 근거와 목록·상세 10응답 | 실제 화면 5종과 교재비·미상·상충의 필터 포함 기준 | 김윤기·이상헌 |
| Y05 | 대상·자격·방법·준비·원문 API 근거 | 누락 문구·원문 링크·관심과 자격 구분 화면 | 이상헌 |
| Y06 | MySQL 이력·커서·조회 불가 200, 원격 SELECT 전용 JAR 시험 통과 | 원문 단절, 이력 없음/조회 불가 UI 및 번들의 JAR 응답 5건 직접 대조 | 김윤기·이상헌 |
| Y07 | Flutter 저장 상태 검사와 Chromium 합성 브라우저 하위 4건 통과 | Q08 확정, 승인된 빌드에서 관심·설정 초기화 범위와 동작 검증 | 남규민·이상헌 |
| Y08 | 합성 공개·교체·복구·DB 회귀 | 승인 환경의 기존 스키마 복제본 호환, 승인·복구 절차 인수 | 김윤기·남규민 |
| Y09 | 기존 소상공인 브라우저 목록·상세, Flutter 시제품의 포커스 시험, 공개 웹 시제품의 Tab·Enter 및 200% 확대 사용자 확인 | 승인된 시민용 Flutter 빌드에서 키보드·확대 재확인과 화면·API 대조 | 이상헌·강명묵 |
| Y10 | 동일 SHA·새 DB 두 번과 manifest 대조 | Q10 확정 후 시민용 통합 화면 반복, 수정 SHA의 동일 입력 재시험 | 김윤기·이상헌·강명묵 |
| QA-422 | 격리 수정 `37bbd8b`에서 Flutter 관련 33건 통과. 재기동한 Spring의 정상 POST 200 및 새 422 응답에서 `point_id` 보존 확인 | 팀 리뷰·반영과 승인 환경의 정상/오류 POST 및 화면 재시험 | 이상헌 |

담당별 기한은 확인된 자료에서 미정이다. 다음 인수에는 Q07·Q08·Q10 결정 기록, 승인된 백엔드·Flutter SHA와 개발 URL/Origin, 합성 fixture·snapshot manifest, 422 수정 SHA가 필요하다. [팀 미결 기록](https://github.com/nam9ming/myai/blob/dc7e521cb3dee7a1aa76ac70730de4cd4e9c8686/backend/docs/citizen-open-items.md)

### 담당자 피드백 문안

- **이상헌 · QA-422** — “정상 합성 POST에서 `point_id`만 제거하면 서버가 422와 필드 오류 배열을 반환합니다. `d2b9bff`는 이 배열을 빈 값으로 읽었습니다. 격리 수정 `37bbd8b`에서 같은 응답과 새 응답 모두 `point_id`를 보존했고 정상 POST도 200이었습니다. 패치 검토 후 팀 반영 SHA를 알려주세요. 그 SHA에서 정상 POST, 같은 422, 화면의 필드 오류 문구를 재시험하겠습니다.” 격리 패치 (로컬 증빙: `.runtime/kang-qa-R9cQmj/422-field-errors.patch`) · 새 요청 증빙 (로컬 증빙: `.runtime/kang-qa-R9cQmj/live-parser-22402/http-observations.json`)
- **이상헌 · Y09** — “같은 홈에서 포인터 없이 Tab으로 행사·문화 버튼까지 이동해 보이는 포커스와 실제 활성 대상을 확인해 주세요. Enter 직후 주소가 `#/list?cat=event`로 바뀌는지 기록하고, Space도 별도 실행해 주세요. 재현되면 브라우저·OS·Flutter SHA, 포커스 화면, 키 입력과 전후 URL을 연결해 주세요. 정식 인수 때 목록 카드와 원문 버튼도 같은 방식으로 보겠습니다.”
- **김윤기 · Y02/Y04/Y06/Y08/Y10** — “전용 DB에서 두 차례 같은 계약을 검증했습니다. 승인된 시민 개발 API의 SHA·Origin과 시험용 공개본 ID, 원격 번들의 JAR 이력 응답 5건, 기존 스키마 복제본 및 복구 입력의 위치를 공유해 주세요. 인계받은 조합에서 화면과 같은 snapshot/event를 대조하겠습니다.” 실행별 증빙 (로컬 증빙: `.runtime/kang-qa-R9cQmj/citizen-verification.json`)
- **남규민 · 인수 요약** — “합성 API·회귀와 422 격리 수정 검증까지 완료했습니다. Y 상위 10건은 승인 빌드와 각 필수 화면·기대값이 남아 보류입니다. 항목별 담당과 기한은 결정표에 연결하고, 시제품과 승인 빌드의 결과를 구분해 취합해 주세요.”

## 11월 20일 추가 실행

공개 웹 시제품에서 강명묵이 Tab과 Enter로 조작할 수 있고 브라우저 200% 확대가 가능하다고 확인했다. 사용자 수동 확인으로 기록했다. 브라우저·OS·세부 조작 경로와 캡처는 미제공이다. 이 결과는 아래 격리 Flutter 자동 시험의 대상과 구분한다. 승인된 시민용 Flutter 빌드에서의 Y09 정식 인수는 보류다. [확인 대상 시제품](https://yeogi-it-neighborhood.kmnam001.chatgpt.site/)

Y09에서 행사·문화 버튼의 Flutter `FocusNode`를 지정하고 실제 기본 포커스인지 확인한 뒤 Enter와 Space를 각각 보냈다. 너비 390px과 1280px에서 네 검사 모두 행사·문화가 선택되고 해당 공지가 표시됐다. 이로써 위젯의 키 활성화는 범위 내 통과다. 브라우저에서 Tab만으로 그 버튼까지 도달하는지와 전체 목록·상세 동선은 별도 확인이 남아 있다. 이상헌에게는 키 처리 변경 요청보다 브라우저에서 가시 포커스 순서와 Enter 전후 URL을 기록해 달라고 전달한다. 4건 실행 로그 (로컬 증빙: `.runtime/kang-qa-R9cQmj/category-keyboard-22417.log`)

Y09 키보드 후속 실행 22405에서 Chromium 모바일·PC 크기에 각각 접근성 노드 활성화 유무를 적용했다. 홈을 새로 열고 Tab을 1~14회 누른 다음 Enter를 입력한 56회 모두 주소가 `#/home`에 머물렀다. 어느 실행에서도 행사·문화 버튼이 실제 포커스를 받았다는 증빙을 확보하지 못했다. 따라서 목록 전환 실패를 관찰 결과로 보관하며, 행사·문화 버튼 결함은 미확정이다. 위 이상헌 전달 문안대로 가시 포커스와 Enter 전후 URL을 수동으로 한 번에 기록하면 판정할 수 있다. 56회 관측 기록 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-keyboard-observations.json`)

Flutter `d2b9bff`의 `DATA_MODE=prototype` 빌드를 루프백에서 실행했다. Chromium 390×844의 별도 시험용 프로필에서 합성 공지 `evt-cancel`을 사용했다. 관심 저장, 새로고침 유지, 동일 프로필의 새 탭 재방문 및 해제 유지, 저장 쓰기 차단 후 방문 한정 안내와 새로고침 시 관심 상태 소실을 확인했다. 앱의 명시적 초기화는 검증하지 못했다. 기존 실패 시도 네 건은 테스트 도구가 Flutter 접근성 노드와 클릭 대상을 찾는 과정에서 발생했다. 최종 실행 22363은 화면에서 확인한 버튼 위치를 클릭하고 브라우저 저장값과 화면을 확인했다. 관측 기록 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y07-observations.json`) · 저장 차단 화면 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y07-blocked.png`) · 시험 스크립트 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y07.cjs`)

원격 develop `dc7e521`과 Flutter `d2b9bff`에는 새 SHA가 없었다. 조회한 열린 PR은 #20 하나였다. 422 수정본과 시민용 승인 빌드의 재시험은 계속 보류다.

Y09 후속 Slurm 22404에서 Chromium 모바일 뷰포트의 페이지 배율 2.0을 관측하고 화면을 캡처했다. 배율을 1.0으로 복귀시킨 뒤 원문 버튼을 실제 클릭하자 합성 데이터의 예시 안내 대화상자가 열렸다. 원문 버튼의 좌표를 화면에 맞춰 재시도했다. Flutter 화면·탐색 검사 58건도 통과했으며 200% 글자 크기, 키보드 포커스 복귀와 Enter 활성화 검사를 포함한다. Chromium 배율은 확대 제스처 에뮬레이션이다. 브라우저 메뉴 확대와 승인된 시민용 빌드의 실제 원문 및 홈 버튼 키보드 활성화는 별도 확인이 남아 있다. 브라우저 증빙 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-zoom-observations.json`) · 확대 화면 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-pinch-200.png`) · 원문 안내 화면 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-source-dialog.png`) · Flutter 58건 로그 (로컬 증빙: `.runtime/kang-qa-R9cQmj/navigation-regression.log`)

QA-422는 Flutter `d2b9bff`의 격리 브랜치 `fix/qa-422-field-errors`에서 수정했다. 기존 Map 형식을 유지하고 서버 배열의 정상 항목을 필드별로 보존한다. 같은 요청 ID의 기존 실제 HTTP 422 본문에서 수정 전 `fieldErrors={}`, 수정 후 `fieldErrors={point_id: [must not be null]}`이었다. 중복 메시지·기존 Map·잘못된 배열 항목과 화면 회귀를 포함해 33건이 통과했다. 실제 POST는 수정 전 채집한 응답을 재사용했으며 팀 브랜치에 반영하거나 배포하지 않았다. 수정 패치 (로컬 증빙: `.runtime/kang-qa-R9cQmj/422-field-errors.patch`) · 재시험 로그 (로컬 증빙: `.runtime/kang-qa-R9cQmj/parser-fix.log`)

후속 격리 실행 Slurm 22402에서 Spring fixture를 다시 기동했다. 정상 config·matches·상세는 200이고 snapshot ID가 일치했다. 같은 POST 입력에서 `point_id`를 제거한 새 요청은 HTTP 422였으며 본문과 헤더의 요청 ID `4c0b16a2-a52d-4f05-9bbe-c891b7498d9d`가 일치했다. 수정 Flutter가 같은 ID와 `fieldErrors={point_id: [must not be null]}`을 읽었다. 정상 HTTP·지원하지 않는 조건의 503·개발 Origin CORS·422 파서 검사 4건이 통과했다. 새 HTTP 증빙 (로컬 증빙: `.runtime/kang-qa-R9cQmj/live-parser-22402/http-observations.json`) · Flutter 로그 (로컬 증빙: `.runtime/kang-qa-R9cQmj/live-parser-22402/flutter.log`)

Y09는 같은 시제품을 Chromium 390×844, 1280×800, 640×400에서 추가 확인했다. 상세 URL을 새로고침하자 같은 합성 공지가 표시됐고, 원문 버튼을 포커스할 수 있었다. 홈의 행사·문화 버튼에서 Tab과 Shift+Tab으로 포커스가 복귀했으나 Enter로 목록 전환을 관찰하지 못해 직접 URL로 이동했다. 테스트가 Flutter 접근성 노드를 활성화하고 자동 포커스를 사용했으므로 키보드 결함 확정은 수동 재현 후로 남긴다. 640×400은 작은 뷰포트로 시험했다. 브라우저 200% 확대, 원문 열기, 시민 API 요청은 이 실행에서 확인하지 못했다. Slurm 22369는 종료됐다. 관측 기록 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-observations.json`) · 모바일 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-mobile-detail.png`) · PC (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-desktop-detail.png`) · 작은 뷰포트 (로컬 증빙: `.runtime/kang-qa-R9cQmj/y09-narrow-detail.png`)

기존 작업 파일과 공유 서버·DB에는 변경이 없었다. Slurm 작업 22331은 종료됐다. 팀 메시지 발송과 배포는 수행하지 않았다.
