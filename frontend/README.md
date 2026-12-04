# 여기:it Flutter Web

안성시 시민용 시제품을 Flutter Web으로 구현했습니다. 온보딩·홈·목록·검색·상세·관심정보·설정을 원본 예시 16건으로 연결합니다. 기존 Spring 합성 API는 별도 모드에서 조회하며, 실제 시민용 API의 미지원 기능은 준비 상태로 표시합니다.

이번 구현의 시각·동작 기준은 사용자 지시와 인계 원본이며 [개발 계획](DEVELOPMENT_PLAN.md)에 기록했습니다. 최신 [TASK](TASK.md)와 [화면 명세](../docs/spec/02_화면과모바일UX.md)의 시민5분야·기존 기능 유지·계약 합의·접근성·인계 절차를 함께 따릅니다. 김윤기와 필드/API/오류를 합의하고 강명묵의 반복 시나리오 검증으로 연결합니다. 기존 계산 책임·근거·미상·공개/비공개 경계는 유지합니다.

주요 변경의 검증·커밋·작업 브랜치 공유 규칙과 최신 윤기 커밋 검토는 [GIT_WORKFLOW](GIT_WORKFLOW.md)를 따릅니다.

## 개발 버전과 실행

Flutter **3.50.0 stable** (`ab2912035e160d9cad6306df307576da6128ebdb`), 번들 Dart **3.14.0**을 사용합니다. `pubspec.lock`을 포함합니다. Windows에서 Chrome 157·Edge 157을 SDK가 인식하며, 아래 코드는 다른 OS에서도 같은 SDK로 실행할 수 있습니다. 실제 브라우저별 수동 검수는 [검증 기록](VERIFICATION.md)을 확인해주세요.

```powershell
cd frontend
flutter pub get --enforce-lockfile
flutter run -d web-server --web-hostname 127.0.0.1 --web-port 5173 --dart-define=DATA_MODE=prototype
```

브라우저는 자동으로 열지 않습니다. 직접 `http://localhost:5173/#/start` 또는 `http://localhost:5173/#/home`을 엽니다. 실행 터미널의 Ctrl+C로 종료합니다. 이 PC에서 SDK가 PATH에 없다면 저장소 루트의 `.local/dev.cmd`로 개발 셸을 연 뒤 실행할 수 있습니다. 로컬 SDK 설치 경로는 Git에 포함하지 않습니다.

## 데이터 모드

| 설정 | 동작 | 실제 확인 범위 |
|---|---|---|
| `DATA_MODE=prototype` | 원본 예시 16건, 고정 기준일 2026-11-16, 지역·관심·검색·무료·모집·기간 필터 | 단위·위젯 검사와 웹 빌드 |
| `DATA_MODE=backend-fixture` | Spring fixture의 config → 원래 고정 matches 조건 → 같은 snapshot 상세 | 실제 Spring HTTP·CORS 검사 |
| `DATA_MODE=api` | 공개 config·상세 소비, 시민용 목록은 준비 안내 | DTO·오류 모사·컴파일 검사. 실제 public DB/실자료 연결 미검증 |

API 모드의 기본 `API_BASE_URL`은 같은 origin의 `/api/v1`입니다. 개발 서버가 다르면 다음처럼 지정합니다.

```powershell
flutter run -d web-server --web-hostname 127.0.0.1 --web-port 5173 --dart-define=DATA_MODE=backend-fixture --dart-define=API_BASE_URL=http://localhost:8080/api/v1
```

백엔드 CORS 기본값은 `http://localhost:5173`입니다. API 연결 시 브라우저도 이 origin으로 열어주세요. fixture의 지점·영업시간은 **명시적으로 선택한 개발 모드의 합성 조건**입니다. 시민 설정에 영업시간을 자동 입력하지 않습니다. public 모드는 `/matches`에 임의 조건을 보내지 않습니다.

미지원 교육·지원·생활 분야, 무료·신청 마감·동네·전역 검색을 API에 있는 것처럼 취급하지 않습니다. API 오류는 0건이나 예시 데이터로 대체하지 않습니다. 409 공개본 교체는 사용자 선택 후 새로 읽고, 재시도는 서버의 `retryable`을 따릅니다. 확장 범위는 [API_GAPS](API_GAPS.md)를 참고해주세요.

## 라우팅과 저장

기본 hash URL 전략과 Flutter `Router`/`Navigator`를 사용합니다. 경로는 `#/start?step=0..5`, `#/home`, `#/list`, `#/search`, `#/detail?id=...`, `#/saved`, `#/settings`입니다. 목록 쿼리는 `cat/q/free/open/period/district/sort/past/due`를 사용합니다. API 상세 링크에는 `snapshot_id`도 보존합니다.

상세에서 돌아갈 때 목록 조건·스크롤을 복원합니다. 상세 직접 진입의 목록 버튼은 앱 내부에 남습니다. 오래된 비동기 응답은 최신 설정·목록·snapshot을 덮어쓰지 않습니다. 필터 모달·설정 draft는 적용 전 값과 분리합니다.

설정은 `yeogi-settings-v2`, 저장은 `yeogi-saved-v2-<mode>`에 버전 2로 기록합니다. API 저장은 event_id·snapshot_id·revision_id 문맥을 남깁니다. 같은 origin에 기존 `yeogi-settings-v1`/`yeogi-saved-v1`이 있으면 읽어 옮길 수 있습니다. 다른 origin의 저장 데이터 이전·계정 동기화는 지원하지 않습니다. 손상된 JSON·저장 실패는 메모리 기본값과 지속 저장 불가 안내로 처리합니다.

위치는 버튼에서만 권한을 요청하고 좌표를 저장하지 않습니다. 거부·미지원·시간 초과 후 직접 선택한 지역으로 진행합니다. 현재 위치→행정구역 변환·실거리 검색은 미지원입니다. 앱의 위치 사용 해제와 브라우저 권한 철회는 다릅니다.

## 지난 소식 숨김

API 모드의 홈·목록·검색·지도·바뀐 소식은 끝난 공지를 뺍니다. 저장한 공지와 링크로 연 상세는 그대로 보입니다. 판단은 `lib/data/dates.dart`의 `citizenLastDate`가 진행 일정·신청 기간 원문에서 읽은 가장 늦은 날이 오늘(한국 시각)보다 앞일 때만 합니다. 아직 안 끝난 공지를 숨기면 시민이 놓치므로, 끝을 확신할 수 없으면 숨기지 않습니다. 끝을 확신하지 못하는 경우는 다음과 같습니다.

- 주 단위·연도 수식어('3주차', '익년')
- 끝 없는 반복('매주', '상시')
- 시작만 적힌 일정('12/10부터', '이후')
- 열린 신청('마감 시까지', '소진 시')
- 연도를 정할 수 없는 월·일

목록·검색에는 '지난 소식 포함' 토글이 있습니다(기본 끔, API 모드에서만). 켜면 판정된 지난 소식(`AppState.past`, 같은 공개본에서 취소된 공지 제외)을 지금 소식 뒤에 붙이고 카드 배지를 '지난 소식'으로 바꿉니다. 고른 정렬은 두 묶음 안에서 각각 따릅니다. 화면 읽기는 토글을 켜짐/꺼짐 상태로 읽습니다. 끝 날짜를 못 읽은 공지는 원래 보이므로 따로 표시하지 않습니다.

홈 일정표 블록 끝의 '지난 소식 N건 보기'는 지난 소식만 보기(`/list?district=…&past=only`)로 갑니다. 이 보기는 첫머리에 '지난 소식 N건'(화면 읽기 liveRegion)을 두고 지난 소식만 최근에 끝난 순(같은 날이면 ID순)으로 보입니다. 검색어·동네·분야는 그대로 적용하고, 검색 화면에서 검색어가 없어도 추천 대신 목록을 보입니다. 정렬 상자와 토글 대신 '지금 소식도 보기'(`past=1`)와 '지난 소식만 보기 해제'(×, 기본 보기) 단추를 둡니다. 홈의 N과 목록의 건수는 같은 계산(`AppState.pastOnly`)을 씁니다.

보기 상태는 주소 `past`에 남습니다. `1`과 `only`만 인정하고 다른 값은 기본 보기로 둡니다. 새로고침·뒤로가기·상세 갔다 오기에서 그대로이고 '조건 초기화'로도 바뀌지 않습니다. 스크롤 위치는 주소마다 기억하므로, 처음 바꾼 보기는 맨 위에서 시작하고 돌아오면 그 보기의 위치로 돌아갑니다. 지도와 '달라진 소식'은 보기와 상관없이 지난 소식을 뺍니다.

알려진 한계(모두 운영 자료에는 아직 없음):

- 지난 설명회 날짜만 일정에 있고 신청이 '마감 시까지'로 열려 있으면 일정 기준으로 숨깁니다.
- 반복 일정 안의 '접수는 11.30. 오후 6:00까지' 같은 다른 일의 끝을 전체 끝으로 읽을 수 있습니다.
- 원문 범위가 모순이면('11.2.~10.25.') 다음 해로 읽어 오래 보입니다. '12월 12.8.'은 12/12로 읽습니다(늦게 숨김).
- 지도는 자정을 넘겨도 다시 불러오기 전까지 핀을 유지합니다.

새 공지가 들어오면 운영 목록을 받아 숨김 판정을 훑습니다. 최근에 숨긴 공지부터 나오므로 위쪽의 종료일이 원문과 맞는지 확인합니다. 일찍 숨긴 공지가 있으면 그 원문을 `test/dates_test.dart`에 넣고 고칩니다.

```bash
curl -s https://noctide.dev/api/v1/citizen/notices -o /tmp/notices.json
NOTICES_JSON=/tmp/notices.json flutter test tool/last_dates_report_test.dart
```

## 신청 마감 추출

API 모드의 상태 배지와 카드의 'M월 D일 마감'은 `lib/data/dates.dart`의 `citizenDeadline`이 `known`인 신청 기간 원문에서 읽은 마감일을 씁니다. 지난 소식 판정(`citizenLastDate`)은 늦게 읽어도 안전하지만 마감은 틀리면 시민이 신청을 놓치므로, **근거가 분명한 종료일만** 읽고 조금이라도 불확실하면 비워 둡니다. 비워 둔 공지는 배지가 '안내'이고 마감 집계에서 빠집니다. 신청 기간 원문은 어느 경우든 그대로 보입니다.

- 읽는 것: 바로 앞 '~'로 이어진 범위의 끝, 뒤에 '까지'가 붙은 날짜. 시작일은 그 끝과 이어진 날짜만 씁니다. 마감 시각은 끝 날짜 바로 뒤에 적힌 것만 씁니다(접수 시간대 '09:00~18:00'은 18:00, '24:00'은 그날 끝).
- 읽지 않는 것: 열린 끝(마감 시·소진·선착순·상시·충원), 시작만 있는 신청, 서로 다른 회차나 다른 날짜가 섞인 글, 주차·'익년', 일 없이 월만 있는 기간, 'N일간'으로 계산한 끝, 게시일 없이 연도 없는 월·일, 날짜와 요일이 어긋난 글, 0시 마감.
- 시작일을 못 읽으면 마감일만 채웁니다. 배지는 '신청 기간 확인 필요'이고 '모집 중'에 들지 않습니다.
- API 모드의 상태는 공개본 생성일이 아니라 한국 시각의 지금(`AppState.day`)으로 가릅니다. 마감 시각이 있으면 그 시각부터, 없으면 마감일 다음 날 0시부터 '접수 종료'입니다.

알려진 한계:

- 신청 시작 시각은 쓰지 않습니다(시작일 0시부터 접수 중으로 봅니다).
- 화면을 다시 그리기 전까지는 마감 시각이 지나도 배지가 그대로입니다.
- '11.11. 수요일 까지'(괄호 없는 요일), '10. 16(금) - 11. 10(화)'('-' 범위), '7일 이내(2027년 01월 20일까지)'는 끝을 읽지 못해 제외합니다.
- 목록의 '모집 중'·'7일 내 마감' 조건은 API 모드에서 아직 미지원 안내로 남아 있습니다. 홈 일정표가 여는 마감 조회(`due`)만 받은 목록 안에서 거릅니다([홈 일정표](#홈-일정표)).

새 공지가 들어오면 운영 목록으로 추출 결과를 훑습니다. 마감이 늦은 순으로 마감일·시작일·원문이 나오고, 이어서 제외한 공지와 사유별 건수가 나옵니다. 위쪽(앞으로 올 마감)이 원문과 맞는지 확인하고, 틀리게 읽은 원문은 `test/dates_test.dart`에 넣고 고칩니다.

```bash
NOTICES_JSON=/tmp/notices.json flutter test tool/deadline_report_test.dart
```

## 홈 일정표

API 모드 홈은 위에서부터 일정표 → 달라진 소식(있을 때) → 가까운 곳에서 배우고, 즐겨요(교육·행사 최대 4건) → 이동 전에 확인해요(공사·교통, 좁은 화면 2행·넓은 화면 4행) → 공개된 소식(최대 12건) 순서입니다. 시제품·backend-fixture 홈은 그대로입니다.

- 일정표 첫 줄은 '우리 동네 공개 공지 N건 중 오늘부터 7일간 신청 마감이 확인된 M건'입니다. N과 '전체 보기'는 고른 동네의 전체 목록(`/list?district=…`), M은 마감 조회 목록(`due=7d`)으로 갑니다.
- 요일 띠는 한국 시각의 오늘부터 D+6까지 7칸입니다. 칸마다 날짜·요일·건수를 글자로 적고, 가장 가까운 마감일(아직 신청할 수 있는 공지가 있는 날부터)을 고른 상태로 엽니다. 고른 날의 공지를 최대 3건 보이고 '…마감 N건 모두 보기'(`due=YYYY-MM-DD`)로 그날 목록을 엽니다. 고른 날은 앱 실행 동안 기억하고 공개본을 새로 받으면 가장 가까운 마감일로 돌아갑니다.
- 건수는 목록의 마감 조회와 같은 계산(`filterNotices`의 `due`)이라 요일별 합·M·목록 건수가 같습니다. 마감일은 `citizenDeadline`이 읽은 값만 쓰므로 끝이 불확실한 신청은 세지 않습니다. 날짜로 세기 때문에 오늘 마감 시각이 지난 공지도 그날 칸에 남고 '접수 종료'로 적습니다(아직 신청할 수 있는 공지 뒤).
- `due`는 시제품의 '7일 내 마감'(`period=deadline`, D+7까지·모집 중 조건)과 다릅니다. `7d`와 날짜만 받고, 마감이 가까운 순으로 고정이라 정렬 상자를 숨깁니다. '조건 초기화'로 풀립니다.
- 7일 안에 확인된 마감이 없으면 일정표 대신 예전 공개 공지 띠(제목 3건)를 보입니다. API 오류는 0건으로 보이지 않고 오류 안내와 '다시 시도'로 구분합니다.
- 일정표 아래 공지 줄에 나온 공지는 그 아래 구역 미리보기에서 빼고 다음 공지로 채웁니다(건수와 전체 목록에는 그대로 있습니다). '달라진 소식'은 빼지 않습니다. 공개 공지 띠로 바뀐 경우에는 예전처럼 겹쳐도 둡니다.
- 집계는 공개본·설정(지역·관심)·한국 날짜가 바뀔 때만 다시 만듭니다. 화면을 다시 그리기 전까지는 자정이 지나도 요일 띠가 그대로입니다.
- 좁은 화면의 홈 카드는 대상·일정·비용 글을 2줄까지만 보입니다(화면 읽기와 상세에는 전체 글). 카드의 날짜는 '신청 마감 M월 D일'과 '진행 일정 …'으로 구분해 적습니다.
- 접근성: 요일 칸의 화면 읽기 이름은 '12월 6일 일요일, 마감 5건, 선택됨' 모양이고, 고른 날의 제목 줄은 바뀌면 알립니다(liveRegion). 칸 폭이 44px에 못 미치거나 글자 배율이 약 130%를 넘으면 요일 띠를 세로 목록으로 바꿉니다. 고른 날과 노란 막대는 색과 함께 테두리(대비 3:1 이상)로 구분합니다.
- 공지 줄을 눌렀을 때의 동작은 `lib/features/home/page.dart`의 `onOpenNotice` 한 곳입니다(지금은 기존 상세).

알려진 한계:

- '이동 전에 확인해요'는 공지 줄만 보입니다. 공사 기간 막대와 '오늘 공사 N건' 같은 집계는 넣지 않았습니다.
- 로딩 스켈레톤은 일정표가 있고 '달라진 소식'이 없는 홈을 따릅니다. 공개 공지 띠로 바뀌거나 글자가 커서 세로 목록이 되면 로딩 뒤 배치가 달라집니다.
- 글자 배율 130~200% 사이의 요일 띠 가로 배치는 따로 두지 않고 세로 목록을 씁니다.

## 의존성과 자산

| 직접 패키지 | 고정 버전 | 용도와 대안 |
|---|---|---|
| `material_ui` | 1.11.1 | Flutter 3.50 기본 템플릿의 Material 위젯. 대안은 deprecated `flutter/material.dart` 또는 SDK 기본 위젯 직접 조합 |
| `flutter_svg` | 2.4.0 | 원본 SVG·아이콘을 벡터로 표시. PNG 변환이나 HTML view 삽입 대신 원본 해상도 유지 |
| `web` | 1.1.2 | Dart 공식 브라우저 API 바인딩. fetch·localStorage·위치·외부 링크·모션 감소 이벤트. 대안은 JS interop 바인딩 직접 작성 |

상태는 SDK `ChangeNotifier`, 라우팅은 SDK Router를 사용합니다. 별도 상태관리·라우팅·UI 패키지를 추가하지 않았습니다. 웹 코드와 메모리 구현을 조건부 import로 나누어 화면 제어 없이 테스트합니다.

원본 SVG 7개는 bytes를 보존했고 원본 시제품 커밋은 `4c5edf0a10751d2463400e62a2538e2101ab23df`입니다. [자산 manifest](assets/prototype/SOURCE_MANIFEST.json)에 원본 해시·파생 fixture 해시를 기록합니다. SVG를 실제 API 공지 포스터로 재사용하지 않습니다.

본문 Noto Sans KR는 원본 variable TTF를 글자·굵기 축 손실 없이 WOFF2로 압축한 로컬 자산을 사용합니다. `main()`에서 한 번 다운로드한 ByteData를 `FontLoader`의 `sans-serif` 한 이름으로 등록하며 본문과 SVG 포스터가 공유합니다. 같은 10MB TTF를 굵기별로 7번 받던 초기 로딩을 제거했습니다. 원본 TTF는 재생성용으로 보존하고 웹 빌드에는 포함하지 않습니다. 압축 내역은 `assets/fonts/BODY-COMPRESSION.json`, 재생성은 `python tool/compress_body_font.py` (`fonttools[woff]==4.68.0`)를 따릅니다. 포스터의 `serif`는 Noto Serif KR에서 **포스터에 쓰인 글자와 ASCII만 추린** 56,264 bytes의 `YeogiPosterSerif`를 사용합니다. OFL 라이선스와 [파생 기록](assets/fonts/SERIF-SUBSET.json)을 함께 포함합니다. 기본 한국어·포스터 글꼴은 원격 CSS 없이 로컬 자산에서 읽고, 실패 시 Flutter 기본 fallback을 사용합니다.

포스터 serif 재생성은 선택 작업입니다. `fonttools==4.68.0`이 설치된 Python에서 원본 TTF 경로를 전달합니다.

```powershell
python tool/subset_poster_font.py C:\path\to\NotoSerifKR-Original.ttf
```

## 검증 명령

```powershell
python tool/verify_sources.py
dart format --output=none --set-exit-if-changed lib test tool
flutter analyze
flutter test
flutter build web --dart-define=DATA_MODE=prototype
python tool/compress_web_assets.py build/web
```

기본 단위·위젯 검증과 별도로 Spring fixture의 실제 HTTP를 확인할 수 있습니다. JDK21을 준비하고 첫 터미널에서 저장소 루트 기준으로 실행합니다.

```powershell
.\backend\gradlew.bat -p backend bootRun --args="--spring.profiles.active=fixture" --no-daemon
```

두 번째 터미널은 `frontend/`에서 실행합니다. 이 테스트는 창을 띄우지 않으며 DB를 사용하지 않습니다.

```powershell
flutter test tool/spring_http_test.dart
```

위젯 이미지는 사용자 화면을 제어하지 않고 별도로 생성합니다.

```powershell
flutter test test/screens_test.dart --dart-define=CAPTURE_QA=true --plain-name "화면 제어 없이"
```

파일은 로컬 `.local/qa/`에 저장합니다.

운영 공개 API 응답으로 홈·상세·온보딩 화면을 찍어 전후를 비교할 때는 받은 응답을 한 폴더에 `notices.json`·`detail.json`·`places.json`·`changes.json`으로 두고 실행합니다. 이미지는 Git 제외 폴더에 둡니다. 홈은 390px·1280px 첫 화면과 전체 길이, 390px 글자 200%를 찍고 전체 높이를 출력합니다. `UX_NOW=2026-12-05T03:00:00Z`처럼 주면 그 시각을 '지금'으로 봅니다(없으면 실제 시각).

```bash
UX_JSON_DIR=/tmp/ux UX_OUT=../data/private/design-drafts/<폴더> UX_LABEL=after flutter test tool/ux_capture_test.dart
``` 생성 이미지만으로 원본 브라우저와의 일치나 실제 브라우저 인수를 완료 처리하지 않습니다. 기존 저장소의 `npm run lint`, `npm test`, `npm run build`도 유지합니다. Flutter CI는 별도 `frontend.yml`에 추가했으며 기존 check를 변경하지 않았습니다.

## 빌드와 인계

`flutter build web`의 **`build/web/` 전체**를 사용합니다. CanvasKit도 `canvaskit/`에서 로컬 로딩합니다. 하위 경로에서는 `--base-href /경로/`를 지정하고 API 접두사·직접 URL·새로고침을 확인해야 합니다. 공개 배포 빌드에는 실제 API 주소 또는 같은 origin 경로를 사용하며 localhost를 지정하지 않습니다.

빌드·캐시·SDK·비공개 자료는 소스 커밋에서 제외합니다. 현재 버전의 변경·실행 결과·남은 수동 검수와 산출물 위치는 [VERIFICATION](VERIFICATION.md), 인수 30건별 범위는 [acceptance-results.json](acceptance-results.json)에 기록했습니다. 실제 시민용 데이터 연결·100개 시나리오·실자료 평가·main 병합·운영 배포는 완료하지 않았습니다.

기존 [착수 가이드](../docs/spec/11_개발착수가이드.md), [기술 구성](../docs/spec/08_기술구성과연결.md), [계약](../contracts/README.md)의 계산 책임과 공개/비공개 경계를 유지합니다.

## 초기 로딩과 오류 안내

CanvasKit와 앱을 내려받는 동안 정적 로딩 화면이 표시됩니다. 엔진 준비와 앱 실행 단계를 구분하며 실제 `flutter-first-frame` 이벤트에서 로딩 화면을 제거합니다. 12초 이상 걸리면 다시 시도 버튼과 카카오톡 내부 브라우저에서 Safari로 여는 안내를 표시합니다. 로더·스크립트·비동기 초기화 오류는 오류 안내로 전환합니다. 재시도는 페이지를 새로 읽습니다. 서버의 CSP·캐시 설정을 변경하지 않으며 실제 iPhone 카카오톡 앱 검수와 테스트 브라우저 결과를 구분합니다.

### 로딩 화면과 압축 전송

첫 화면이 그려지기 전에는 홈과 같은 배치(안내 띠·머리글·분야 탭·제목·일정표 블록·구역 제목·카드 격자, 넓은 화면 4열·좁은 화면 2열)의 스켈레톤과 아래 가운데 상태 알림을 표시합니다. `web/index.html`의 값은 `lib/core/skeleton.dart`의 `FeedSkeleton`과 같게 둡니다. 0.3초 안에 끝나는 로딩은 깜빡임을 막기 위해 보이지 않고, 그 뒤에는 페이스북식 시머(연회색 `#eeeeee` 상자 위를 `#dddddd` 띠가 1초 주기로 왼쪽→오른쪽 이동)가 움직입니다. 추가 이미지나 글꼴을 받지 않으며 모션 감소 설정에서는 움직임을 생략합니다. 첫 프레임에서 200ms 페이드로 전환하고, 지연·실패 시 재시도 안내를 가운데 카드로 키웁니다(짧은 화면에서는 카드 안을 스크롤). 실제 완료 전 퍼센트를 표시하지 않습니다. 앱 안에서도 홈·목록·상세·내 주변 목록을 불러오는 동안 같은 규칙의 스켈레톤(`lib/core/skeleton.dart`)을 보입니다.

`python tool/compress_web_assets.py build/web`는 JavaScript와 CanvasKit의 gzip 사본을 생성합니다. 현대 브라우저의 표준 `DecompressionStream`으로 압축을 풀며, 고정 Flutter 3.50.0의 `window.flutterCanvasKit` 초기화 훅과 `buildConfig.builds[].mainJsPath`를 사용합니다. 원본 SDK 파일은 수정하지 않습니다. 해당 훅을 사용하는 최적화는 SDK 버전을 올릴 때 브라우저 검사를 다시 해야 합니다. 미지원 브라우저·압축 파일 실패 시 원본 경로로 복귀하고, 디버그 실행은 원본 로더를 사용합니다. 압축 JavaScript는 같은 문서에서 만든 Blob URL로 실행하며 원래 문서의 자산 경로와 CSP를 유지합니다. CSP에서 Blob 스크립트를 차단하는 환경에는 주소의 해시 앞에 `?startup=raw`를 붙여 원본 로딩 모드를 사용합니다. 오류 화면에서 재시도할 때도 이 모드로 복귀합니다. CEHUB의 공용 서버 설정은 변경하지 않습니다.

본문 글꼴은 정적 preload로 먼저 요청해 엔진과 병렬로 받습니다. 브라우저 검사에서 실제 요청이 한 번인지 확인합니다.

압축/원본/미지원/손상된 압축 경로와 모션 감소·지연·오류 안내 검사는 Playwright가 있는 별도 도구 환경에서 실행합니다. 앱의 npm 의존성을 추가하지 않습니다.

```bash
PLAYWRIGHT_MODULE=/path/to/playwright node tool/check_startup.cjs build/web /tmp/yeogi-startup-check
```

### 중앙 로고와 재방문 최적화

대기 화면의 이미지는 기존 favicon SVG를 인라인으로 재사용합니다. 별도 이미지 요청 없이 화면의 가로·세로 중앙에 고정하며, 하단 안내·재시도 버튼은 로고의 위치를 밀어내지 않습니다. 작은 화면에서는 대기 패널을 스크롤해 재시도 버튼에 접근할 수 있습니다.

압축 파일마다 SHA-256 기반 버전 쿼리를 넣고 브라우저 HTTP 캐시를 재사용합니다. 내용이 달라진 파일만 새 버전을 사용하며, HTML과 bootstrap의 서버 캐시 정책은 유지하므로 새 배포를 확인할 수 있습니다. LocalStorage·IndexedDB·Service Worker를 추가하거나 CSP를 완화하지 않습니다. 글꼴 준비와 공지 fixture 읽기도 병렬로 시작합니다.

### 글꼴 해석 중복 제거

동일한 글꼴을 두 가족 이름으로 등록하면 CanvasKit이 WOFF2 해석과 글꼴 공급자 재등록을 반복합니다. 본문 테마·직접 스타일·SVG의 글꼴 이름을 `sans-serif`로 통일해 한 번만 등록합니다. 전체 23,174자와 원래 가변 굵기·포스터 SVG는 유지합니다. 다운로드 중 Wasm 컴파일 방식과 Wasm 빌드 지원 조건, 전송·초기화 측정 결과는 성능 조사 보고서에서 별도로 구분합니다.

초기 전송·글꼴 해석·Wasm·압축·캐시 전체 조사와 후속 후보는 [STARTUP_AUDIT](STARTUP_AUDIT.md)를 확인해주세요.

## 내 주변 지도

기존 하단 네 메뉴 가운데 `내 주변`을 추가했습니다. 예시 8건·지도/카드 선택·분야 필터·지도 영역 목록·명시적 현재 위치·실패/재조회와 교체 가능한 JSON/API 조회를 제공합니다. 데이터만 준비되면 재빌드 없이 파일 또는 조회 URL을 바꿀 수 있습니다. 실제 수집 서버는 미연결이며 [데이터 형식·교체 방법](NEARBY.md)을 따릅니다.

내 주변은 전체 화면 지도이며 마커를 누르면 하단 시트가 요약 높이로 열립니다. 위로 끌어 상세를 읽고 아래로 끌어 접을 수 있습니다. 상단 필터·시트와 native 지도의 터치를 분리하고 지도 로고·축척을 시트 위에 유지합니다.
