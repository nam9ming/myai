# 여기:it — 가상 이용 관점 100개 시나리오

100명의 실사용자 평가가 아니다. AI 핵심 초안 3개 + AI 확장 97개. 사람 작성·검토는 미완료다.

대상: https://yeogi-it-neighborhood.kmnam001.chatgpt.site/ / 합성 데이터 기준일: 2026-11-16

조작의 open은 해당 주소의 새 문서 진입, ids는 결과 카드의 고유 ID 대조다. 설정은 매 항목 독립 초기화한다.

## S001 — 무료 교육의 신청 마감과 저녁 수업 일정을 구분한다

관점 P001: 퇴근 후 무료 취미를 찾는 사무직 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":".category-nav a[href=\"#/list?cat=education\"]"}`
3. `{"action":"click","selector":".filter-chips a[href*=\"free=1\"]"}`
4. `{"action":"ids","values":["edu-pottery","edu-digital"],"ordered":false}`
5. `{"action":"click","selector":"h3 a[href=\"#/detail?id=edu-pottery\"]"}`
6. `{"action":"text","selector":".detail-facts","contains":"11.20"}`
7. `{"action":"text","selector":".detail-facts","contains":"11.25"}`
8. `{"action":"text","selector":".detail-facts","contains":"19:00–21:00"}`
9. `{"action":"text","selector":".detail-facts","contains":"무료"}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital"],"ordered":false} / {"action":"text","selector":".detail-facts","contains":"11.20"} / {"action":"text","selector":".detail-facts","contains":"11.25"} / {"action":"text","selector":".detail-facts","contains":"19:00–21:00"} / {"action":"text","selector":".detail-facts","contains":"무료"}

## S002 — 공도읍의 무료 디지털 수업과 지참물을 확인한다

관점 P002: 스마트폰 기초를 배우려는 신규 기기 사용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&district=공도읍&free=1"}`
2. `{"action":"ids","values":["edu-digital"],"ordered":false}`
3. `{"action":"click","selector":"h3 a"}`
4. `{"action":"text","selector":".detail-copy","contains":"스마트폰을 지참"}`
5. `{"action":"text","selector":".detail-facts","contains":"10:00–12:00"}`

기대 결과: {"action":"ids","values":["edu-digital"],"ordered":false} / {"action":"text","selector":".detail-copy","contains":"스마트폰을 지참"} / {"action":"text","selector":".detail-facts","contains":"10:00–12:00"}

## S003 — 유료 수업을 무료로 오인하지 않는다

관점 P003: 주말 사진 취미를 시작하려는 교대근무자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-photo"}`
2. `{"action":"text","selector":".detail-facts","contains":"15,000원"}`
3. `{"action":"text","selector":".detail-facts","contains":"토요일 10:00–12:00"}`

기대 결과: {"action":"text","selector":".detail-facts","contains":"15,000원"} / {"action":"text","selector":".detail-facts","contains":"토요일 10:00–12:00"}

## S004 — 유료 사진 수업이 무료 필터에서 제외됨을 확인한다

관점 P004: 대덕면에서 비용 없는 강좌만 찾는 구직자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&district=대덕면&free=1"}`
2. `{"action":"ids","values":[],"ordered":false}`
3. `{"action":"text","selector":".empty","contains":"조건에 맞는 소식이 없어요."}`

기대 결과: {"action":"ids","values":[],"ordered":false} / {"action":"text","selector":".empty","contains":"조건에 맞는 소식이 없어요."}

## S005 — 교육 세 건을 신청 마감 순서로 비교한다

관점 P005: 수강 신청을 비교하는 학습 동아리 총무

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"select","selector":"#sort-select","value":"deadline"}`
3. `{"action":"ids","values":["edu-pottery","edu-photo","edu-digital"],"ordered":true}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-photo","edu-digital"],"ordered":true}

## S006 — 교육 목록을 진행 시작일 순서로 비교한다

관점 P006: 수업 시작일을 먼저 맞춰보는 시간제 근로자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"select","selector":"#sort-select","value":"start"}`
3. `{"action":"ids","values":["edu-pottery","edu-photo","edu-digital"],"ordered":true}`
4. `{"action":"text","selector":".results-caption","contains":"3개"}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-photo","edu-digital"],"ordered":true} / {"action":"text","selector":".results-caption","contains":"3개"}

## S007 — 신청 중 강좌를 이번 주 진행 강좌로 오인하지 않는다

관점 P007: 다음 주가 아닌 이번 주에 배우려는 방문 시민

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&period=week"}`
2. `{"action":"ids","values":[],"ordered":false}`
3. `{"action":"text","selector":".empty","contains":"조건에 맞는 소식이 없어요."}`

기대 결과: {"action":"ids","values":[],"ordered":false} / {"action":"text","selector":".empty","contains":"조건에 맞는 소식이 없어요."}

## S008 — 신청 연장 전후 날짜와 변경 근거를 대조한다

관점 P008: 도예 접수일을 놓쳤다고 생각한 재방문자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-pottery"}`
2. `{"action":"text","selector":".history-box","contains":"11.18"}`
3. `{"action":"text","selector":".history-box","contains":"11.20"}`
4. `{"action":"click","selector":".detail-evidence summary"}`
5. `{"action":"text","selector":".detail-evidence blockquote","contains":"11월 20일까지"}`

기대 결과: {"action":"text","selector":".history-box","contains":"11.18"} / {"action":"text","selector":".history-box","contains":"11.20"} / {"action":"text","selector":".detail-evidence blockquote","contains":"11월 20일까지"}

## S009 — 연령 미입력으로 교육 공지가 숨겨지지 않는다

관점 P009: 연령을 알리고 싶지 않은 성인 학습자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"age":"","gender":""}}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}

## S010 — 사진 수업의 준비물과 시간 근거를 펼쳐 확인한다

관점 P010: 자료 근거를 먼저 읽는 평생교육 자원봉사자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-photo"}`
2. `{"action":"click","selector":".detail-evidence summary"}`
3. `{"action":"text","selector":".detail-evidence blockquote","contains":"스마트폰을 지참"}`
4. `{"action":"text","selector":".detail-evidence","contains":"실제 기관 원문이 아닙니다."}`

기대 결과: {"action":"text","selector":".detail-evidence blockquote","contains":"스마트폰을 지참"} / {"action":"text","selector":".detail-evidence","contains":"실제 기관 원문이 아닙니다."}

## S011 — 대상과 마감을 확인하되 연령 설정을 자격 확정으로 오인하지 않는다

관점 P011: 취업 준비 지원을 찾는 안성 거주 청년

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&open=1"}`
2. `{"action":"ids","values":["sup-youth","sup-house","sup-business"],"ordered":false}`
3. `{"action":"click","selector":"h3 a[href=\"#/detail?id=sup-youth\"]"}`
4. `{"action":"text","selector":".detail-facts","contains":"11.30"}`
5. `{"action":"text","selector":".detail-copy","contains":"연령대 설정만으로 신청 자격을 확정하지 않습니다."}`

기대 결과: {"action":"ids","values":["sup-youth","sup-house","sup-business"],"ordered":false} / {"action":"text","selector":".detail-facts","contains":"11.30"} / {"action":"text","selector":".detail-copy","contains":"연령대 설정만으로 신청 자격을 확정하지 않습니다."}

## S012 — 가까운 접수 마감의 사업을 먼저 확인한다

관점 P012: 마감이 가까운 물품 지원을 찾는 1인 가구 시민

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&open=1&sort=deadline"}`
2. `{"action":"ids","values":["sup-house","sup-business","sup-youth"],"ordered":true}`
3. `{"action":"click","selector":"h3 a[href=\"#/detail?id=sup-house\"]"}`
4. `{"action":"text","selector":".detail-copy","contains":"제출 서류"}`

기대 결과: {"action":"ids","values":["sup-house","sup-business","sup-youth"],"ordered":true} / {"action":"text","selector":".detail-copy","contains":"제출 서류"}

## S013 — 무료 지원 프로그램과 행사성 교육 일정을 구분한다

관점 P013: 가게 홍보를 배우려는 소상공인

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&free=1&open=1"}`
2. `{"action":"ids","values":["sup-business"],"ordered":false}`
3. `{"action":"click","selector":"h3 a"}`
4. `{"action":"text","selector":".detail-facts","contains":"11.27"}`
5. `{"action":"text","selector":".detail-facts","contains":"12.02"}`

기대 결과: {"action":"ids","values":["sup-business"],"ordered":false} / {"action":"text","selector":".detail-facts","contains":"11.27"} / {"action":"text","selector":".detail-facts","contains":"12.02"}

## S014 — 마감된 지원의 접수 종료 표시를 확인한다

관점 P014: 지난 공지를 다시 찾는 교육비 신청 희망자

작성: AI / 핵심: S011 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=sup-closed"}`
2. `{"action":"text","selector":".detail-summary","contains":"접수 종료"}`
3. `{"action":"text","selector":".detail-facts","contains":"11.12"}`

기대 결과: {"action":"text","selector":".detail-summary","contains":"접수 종료"} / {"action":"text","selector":".detail-facts","contains":"11.12"}

## S015 — 모집 중 필터가 종료 사업을 제외한다

관점 P015: 지금 신청할 수 있는 사업만 보는 상담사

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&open=1"}`
2. `{"action":"ids","values":["sup-youth","sup-house","sup-business"],"ordered":false}`

기대 결과: {"action":"ids","values":["sup-youth","sup-house","sup-business"],"ordered":false}

## S016 — 알 수 없는 지원 금액을 0원으로 표시하지 않는다

관점 P016: 지원 금액을 비교하려는 경제적 지원 탐색자

작성: AI / 핵심: S011 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=sup-youth"}`
2. `{"action":"text","selector":".detail-facts","contains":"실제 공지 연결 후 안내"}`

기대 결과: {"action":"text","selector":".detail-facts","contains":"실제 공지 연결 후 안내"}

## S017 — 시 전체 지원사업은 동네 선택 후에도 노출된다

관점 P017: 보개면의 지역 한정 사업을 걱정하는 전입자

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&district=보개면"}`
2. `{"action":"ids","values":["sup-youth","sup-house","sup-business","sup-closed"],"ordered":false}`

기대 결과: {"action":"ids","values":["sup-youth","sup-house","sup-business","sup-closed"],"ordered":false}

## S018 — 7일 내 지원 마감은 11월19일 물품 지원만 포함한다

관점 P018: 일주일 안에 신청을 끝내려는 가족 돌봄자

작성: AI / 핵심: S011 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=support&period=deadline&open=1"}`
2. `{"action":"ids","values":["sup-house"],"ordered":false}`

기대 결과: {"action":"ids","values":["sup-house"],"ordered":false}

## S019 — 온라인 사업에 임의 장소나 진행 일정을 붙이지 않는다

관점 P019: 위치 정보가 없는 온라인 지원 이용자

작성: AI / 핵심: S011 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=sup-youth"}`
2. `{"action":"text","selector":".detail-facts","contains":"일정 확인 필요"}`
3. `{"action":"text","selector":".detail-facts","contains":"온라인 신청을 가정한 예시"}`

기대 결과: {"action":"text","selector":".detail-facts","contains":"일정 확인 필요"} / {"action":"text","selector":".detail-facts","contains":"온라인 신청을 가정한 예시"}

## S020 — 합성 공지의 원문 버튼이 실제 신청으로 가장하지 않는다

관점 P020: 실제 신청 링크를 찾는 서류 준비 시민

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=sup-house"}`
2. `{"action":"click","selector":"[data-action=\"demo-source\"]"}`
3. `{"action":"text","selector":"#toast","contains":"실제 원문·신청 링크가 없습니다."}`
4. `{"action":"text","selector":".source-disclaimer","contains":"실제 신청·원문 주소가 없습니다."}`

기대 결과: {"action":"text","selector":"#toast","contains":"실제 원문·신청 링크가 없습니다."} / {"action":"text","selector":".source-disclaimer","contains":"실제 신청·원문 주소가 없습니다."}

## S021 — 행사 장소 변경과 같은 날 교통 우회를 확인한다

관점 P021: 아이와 문화행사에 가려는 보호자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=evt-book"}`
2. `{"action":"text","selector":".history-box","contains":"야외 광장"}`
3. `{"action":"text","selector":".history-box","contains":"실내 문화공간"}`
4. `{"action":"text","selector":".detail-facts","contains":"11.21"}`
5. `{"action":"open","route":"#/detail?id=traffic-bus"}`
6. `{"action":"text","selector":".detail-facts","contains":"13:00–17:00"}`
7. `{"action":"text","selector":".detail-copy","contains":"방향·정류장별"}`

기대 결과: {"action":"text","selector":".history-box","contains":"야외 광장"} / {"action":"text","selector":".history-box","contains":"실내 문화공간"} / {"action":"text","selector":".detail-facts","contains":"11.21"} / {"action":"text","selector":".detail-facts","contains":"13:00–17:00"} / {"action":"text","selector":".detail-copy","contains":"방향·정류장별"}

## S022 — 판매자 모집을 관람객 무료 입장으로 혼동하지 않는다

관점 P022: 장터 관람과 판매 신청을 구별하려는 주민

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=evt-market"}`
2. `{"action":"text","selector":".detail-copy","contains":"판매자 모집과 관람 안내는 실제 운영 시 별도로 제공해야 합니다."}`
3. `{"action":"text","selector":".detail-facts","contains":"무료"}`

기대 결과: {"action":"text","selector":".detail-copy","contains":"판매자 모집과 관람 안내는 실제 운영 시 별도로 제공해야 합니다."} / {"action":"text","selector":".detail-facts","contains":"무료"}

## S023 — 지역과 무료 조건을 함께 적용해 음악회를 찾는다

관점 P023: 공도읍에서 무료 공연을 찾는 대학생

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=event&district=공도읍&free=1"}`
2. `{"action":"ids","values":["evt-music"],"ordered":false}`

기대 결과: {"action":"ids","values":["evt-music"],"ordered":false}

## S024 — 취소를 진행 예정 상태보다 우선 표시한다

관점 P024: 야외 영화 관람을 계획한 커플의 일정 담당자

작성: AI / 핵심: S021 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=evt-cancel"}`
2. `{"action":"text","selector":".detail-summary","contains":"행사 취소"}`
3. `{"action":"text","selector":".history-box","contains":"행사 취소"}`

기대 결과: {"action":"text","selector":".detail-summary","contains":"행사 취소"} / {"action":"text","selector":".history-box","contains":"행사 취소"}

## S025 — 이번 주 행사 목록에 취소 여부를 남긴다

관점 P025: 주말 문화 일정을 비교하는 여행 계획자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=event&period=week"}`
2. `{"action":"ids","values":["evt-book","evt-market","evt-cancel"],"ordered":false}`
3. `{"action":"text","selector":".results-grid","contains":"행사 취소"}`

기대 결과: {"action":"ids","values":["evt-book","evt-market","evt-cancel"],"ordered":false} / {"action":"text","selector":".results-grid","contains":"행사 취소"}

## S026 — 접수 기간 없는 무료 행사를 모집 중으로 분류하지 않는다

관점 P026: 사전 접수 가능한 행사만 찾는 단체 인솔자

작성: AI / 핵심: S021 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=event&open=1"}`
2. `{"action":"ids","values":[],"ordered":false}`

기대 결과: {"action":"ids","values":[],"ordered":false}

## S027 — 공사의 적용 기간과 평일 작업시간을 읽는다

관점 P027: 이동 전 공사 시간을 확인하는 보행자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=traffic-road"}`
2. `{"action":"text","selector":".detail-facts","contains":"적용 기간"}`
3. `{"action":"text","selector":".detail-facts","contains":"11.16"}`
4. `{"action":"text","selector":".detail-facts","contains":"11.20"}`
5. `{"action":"text","selector":".detail-facts","contains":"09:00–18:00"}`

기대 결과: {"action":"text","selector":".detail-facts","contains":"적용 기간"} / {"action":"text","selector":".detail-facts","contains":"11.16"} / {"action":"text","selector":".detail-facts","contains":"11.20"} / {"action":"text","selector":".detail-facts","contains":"09:00–18:00"}

## S028 — 운영시간 미확정 안내와 변경 이력을 확인한다

관점 P028: 도서관 방문을 계획하는 수험생

작성: AI / 핵심: S021 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=life-library"}`
2. `{"action":"text","selector":".detail-facts","contains":"자료실 운영시간 확인 필요"}`
3. `{"action":"text","selector":".history-box","contains":"시설별 운영시간 확인 필요"}`

기대 결과: {"action":"text","selector":".detail-facts","contains":"자료실 운영시간 확인 필요"} / {"action":"text","selector":".history-box","contains":"시설별 운영시간 확인 필요"}

## S029 — 누락된 일정·장소를 추정하지 않는다

관점 P029: 보개면 주민 공간을 방문하려는 동호회 운영자

작성: AI / 핵심: S021 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=life-unknown"}`
2. `{"action":"text","selector":".detail-summary","contains":"확인 필요"}`
3. `{"action":"text","selector":".detail-facts","contains":"일정 확인 필요"}`
4. `{"action":"text","selector":".detail-facts","contains":"장소 확인 필요"}`

기대 결과: {"action":"text","selector":".detail-summary","contains":"확인 필요"} / {"action":"text","selector":".detail-facts","contains":"일정 확인 필요"} / {"action":"text","selector":".detail-facts","contains":"장소 확인 필요"}

## S030 — 상시 생활 안내도 지역 필터에서 접근한다

관점 P030: 거주지별 분리배출을 확인하는 새 입주민

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=life&district=안성1동"}`
2. `{"action":"ids","values":["life-recycle"],"ordered":false}`
3. `{"action":"click","selector":"h3 a"}`
4. `{"action":"text","selector":".detail-copy","contains":"품목별 기준은 공식 안내 확인이 필요합니다."}`

기대 결과: {"action":"ids","values":["life-recycle"],"ordered":false} / {"action":"text","selector":".detail-copy","contains":"품목별 기준은 공식 안내 확인이 필요합니다."}

## S031 — 지역을 정한 뒤 위치와 개인정보 입력을 모두 건너뛴다

관점 P031: 가입 없이 둘러보려는 첫 방문 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start"}`
2. `{"action":"click","selector":"[data-action=\"province\"][data-value=\"경기도\"]"}`
3. `{"action":"click","selector":"[data-action=\"city\"][data-value=\"안성시\"]"}`
4. `{"action":"click","selector":"[data-action=\"onboard-next\"][data-step=\"3\"]"}`
5. `{"action":"click","selector":"[data-action=\"onboard-finish\"]"}`
6. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`
7. `{"action":"storage","key":"yeogi-settings-v1","contains":{"onboarded":true,"age":"","gender":"","locationEnabled":false}}`

기대 결과: {"action":"text","selector":"#page-title","contains":"안성시 소식"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"onboarded":true,"age":"","gender":"","locationEnabled":false}}

## S032 — 위치 허용 후에도 자동 거리 계산을 약속하지 않는다

관점 P032: 위치 사용에 동의하는 인근 정보 탐색자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {"geolocation":"granted","settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=2"}`
2. `{"action":"click","selector":"[data-action=\"location\"]"}`
3. `{"action":"text","selector":"#page-title","contains":"거의 다 됐어요"}`
4. `{"action":"click","selector":"[data-action=\"onboard-finish\"]"}`
5. `{"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":true}}`
6. `{"action":"no_coordinates"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"거의 다 됐어요"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":true}} / {"action":"no_coordinates"}

## S033 — 권한 거부 후 선택한 지역으로 계속 이용한다

관점 P033: 위치 제공을 거부하는 개인정보 중시 시민

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"geolocation":"denied","settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=2"}`
2. `{"action":"click","selector":"[data-action=\"location\"]"}`
3. `{"action":"text","selector":"#page-title","contains":"거의 다 됐어요"}`
4. `{"action":"text","selector":"#toast","contains":"위치 없이도 괜찮아요"}`
5. `{"action":"click","selector":"[data-action=\"onboard-finish\"]"}`
6. `{"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":false}}`

기대 결과: {"action":"text","selector":"#page-title","contains":"거의 다 됐어요"} / {"action":"text","selector":"#toast","contains":"위치 없이도 괜찮아요"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":false}}

## S034 — 위치 응답 시간 초과 후에도 온보딩을 완료한다

관점 P034: 실내에서 GPS 응답을 받지 못한 방문자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"geolocation":"timeout_stub","settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=2"}`
2. `{"action":"click","selector":"[data-action=\"location\"]"}`
3. `{"action":"text","selector":"#page-title","contains":"거의 다 됐어요"}`
4. `{"action":"click","selector":"[data-action=\"onboard-finish\"]"}`
5. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"거의 다 됐어요"} / {"action":"text","selector":"#page-title","contains":"안성시 소식"}

## S035 — 미지원 환경에서 지역 선택으로 진행한다

관점 P035: 위치 API 없는 브라우저를 쓰는 시민

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"geolocation":"missing_stub","settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=2"}`
2. `{"action":"click","selector":"[data-action=\"location\"]"}`
3. `{"action":"text","selector":"#page-title","contains":"거의 다 됐어요"}`
4. `{"action":"text","selector":"#toast","contains":"이 환경에서는 위치를 사용할 수 없어요."}`

기대 결과: {"action":"text","selector":"#page-title","contains":"거의 다 됐어요"} / {"action":"text","selector":"#toast","contains":"이 환경에서는 위치를 사용할 수 없어요."}

## S036 — 분야를 선택하지 않아도 최종 화면으로 진행한다

관점 P036: 관심사를 나중에 정하려는 신입 주민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=4"}`
2. `{"action":"click","selector":"[data-action=\"onboard-next\"][data-step=\"5\"]"}`
3. `{"action":"click","selector":"[data-action=\"onboard-skip-profile\"]"}`
4. `{"action":"storage","key":"yeogi-settings-v1","contains":{"interests":[],"age":"","gender":""}}`

기대 결과: {"action":"storage","key":"yeogi-settings-v1","contains":{"interests":[],"age":"","gender":""}}

## S037 — 복수 관심 분야를 선택하고 저장한다

관점 P037: 교육과 문화를 함께 찾는 퇴직 예정 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=4"}`
2. `{"action":"click","selector":"[data-action=\"onboard-interest\"][data-value=\"education\"]"}`
3. `{"action":"click","selector":"[data-action=\"onboard-interest\"][data-value=\"event\"]"}`
4. `{"action":"click","selector":"[data-action=\"onboard-next\"][data-step=\"5\"]"}`
5. `{"action":"click","selector":"[data-action=\"onboard-finish\"]"}`
6. `{"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education","event"]}}`

기대 결과: {"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education","event"]}}

## S038 — 같은 분야를 다시 눌러 선택을 해제한다

관점 P038: 관심 분야를 잘못 누른 터치 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=4"}`
2. `{"action":"click","selector":"[data-action=\"onboard-interest\"][data-value=\"support\"]"}`
3. `{"action":"click","selector":"[data-action=\"onboard-interest\"][data-value=\"support\"]"}`
4. `{"action":"attribute","selector":"[data-value=\"support\"]","name":"aria-pressed","value":"false"}`

기대 결과: {"action":"attribute","selector":"[data-value=\"support\"]","name":"aria-pressed","value":"false"}

## S039 — 입력 없이 시작하기가 선택했던 연령·성별도 비운다

관점 P039: 개인정보 입력 후 마음을 바꾼 신규 이용자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start?step=5"}`
2. `{"action":"click","selector":"[data-action=\"onboard-age\"][data-value=\"30대\"]"}`
3. `{"action":"click","selector":"[data-action=\"onboard-gender\"][data-value=\"여성\"]"}`
4. `{"action":"click","selector":"[data-action=\"onboard-skip-profile\"]"}`
5. `{"action":"storage","key":"yeogi-settings-v1","contains":{"age":"","gender":""}}`

기대 결과: {"action":"storage","key":"yeogi-settings-v1","contains":{"age":"","gender":""}}

## S040 — 이전 단계로 돌아가 시도를 변경한다

관점 P040: 초기 지역을 잘못 고른 가족 대리 설정자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"onboarded":false}}

조작·검증:

1. `{"action":"open","route":"#/start"}`
2. `{"action":"click","selector":"[data-action=\"province\"][data-value=\"서울특별시\"]"}`
3. `{"action":"click","selector":"[data-action=\"onboard-next\"][data-step=\"0\"]"}`
4. `{"action":"click","selector":"[data-action=\"province\"][data-value=\"경기도\"]"}`
5. `{"action":"click","selector":"[data-action=\"city\"][data-value=\"안성시\"]"}`
6. `{"action":"text","selector":"#page-title","contains":"내 주변 소식을"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"내 주변 소식을"}

## S041 — 지역 변경과 새로고침 후 동네 설정을 보존한다

관점 P041: 안성2동만 우선 보려는 이사 준비자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"select","selector":"#region-district","value":"안성2동"}`
4. `{"action":"click","selector":"#region-form button[type=\"submit\"]"}`
5. `{"action":"reload"}`
6. `{"action":"text","selector":".header-region","contains":"안성2동"}`
7. `{"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성2동"}}`

기대 결과: {"action":"text","selector":".header-region","contains":"안성2동"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성2동"}}

## S042 — 미지원 지역에서 안성 공지를 해당 지역 공지로 표시하지 않는다

관점 P042: 평택 소식을 찾는 인접 도시 거주자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"select","selector":"#region-city","value":"평택시"}`
4. `{"action":"click","selector":"#region-form button[type=\"submit\"]"}`
5. `{"action":"text","selector":".unsupported","contains":"평택시 소식은"}`
6. `{"action":"text","selector":".unsupported","contains":"아직 준비 중이에요."}`

기대 결과: {"action":"text","selector":".unsupported","contains":"평택시 소식은"} / {"action":"text","selector":".unsupported","contains":"아직 준비 중이에요."}

## S043 — 미지원 지역에서 안성 예시로 복귀한다

관점 P043: 시제품 지원 지역을 체험하려는 외지 방문자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"select","selector":"#region-city","value":"평택시"}`
4. `{"action":"click","selector":"#region-form button[type=\"submit\"]"}`
5. `{"action":"click","selector":"[data-action=\"try-anseong\"]"}`
6. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`
7. `{"action":"storage","key":"yeogi-settings-v1","contains":{"city":"안성시"}}`

기대 결과: {"action":"text","selector":"#page-title","contains":"안성시 소식"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"city":"안성시"}}

## S044 — 시도 선택이 시군구 목록을 함께 바꾼다

관점 P044: 서울로 거주지를 바꾸려는 전출 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"select","selector":"#region-province","value":"서울특별시"}`
4. `{"action":"count","selector":"#region-city option","value":3}`
5. `{"action":"attribute","selector":"#region-district","name":"disabled","value":""}`
6. `{"action":"select","selector":"#region-city","value":"마포구"}`
7. `{"action":"click","selector":"#region-form button[type=\"submit\"]"}`
8. `{"action":"text","selector":".unsupported","contains":"마포구 소식은"}`

기대 결과: {"action":"count","selector":"#region-city option","value":3} / {"action":"attribute","selector":"#region-district","name":"disabled","value":""} / {"action":"text","selector":".unsupported","contains":"마포구 소식은"}

## S045 — 닫기로 미저장 지역 선택을 폐기한다

관점 P045: 지역을 잠깐 비교하다 취소한 통근자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"select","selector":"#region-district","value":"공도읍"}`
4. `{"action":"click","selector":"[aria-label=\"지역 설정 닫기\"]"}`
5. `{"action":"dialog_closed","selector":"#region-dialog"}`
6. `{"action":"text","selector":".header-region","contains":"안성시"}`
7. `{"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성시 전체"}}`

기대 결과: {"action":"dialog_closed","selector":"#region-dialog"} / {"action":"text","selector":".header-region","contains":"안성시"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성시 전체"}}

## S046 — Escape로 지역 모달을 닫는다

관점 P046: 키보드로 지역 창을 연 데스크톱 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"click","selector":"[data-action=\"region\"]"}`
3. `{"action":"key","value":"Escape"}`
4. `{"action":"dialog_closed","selector":"#region-dialog"}`

기대 결과: {"action":"dialog_closed","selector":"#region-dialog"}

## S047 — 동네 정보가 없어도 시 전체 대상 정보는 남는다

관점 P047: 정보가 적은 기타 읍면을 찾는 주민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?district=기타 읍·면"}`
2. `{"action":"ids","values":["sup-youth","sup-house","sup-business","sup-closed","life-recycle"],"ordered":false}`

기대 결과: {"action":"ids","values":["sup-youth","sup-house","sup-business","sup-closed","life-recycle"],"ordered":false}

## S048 — 알 수 없는 지역 저장값을 기본 지역으로 되돌린다

관점 P048: 설정 파일이 손상된 재방문 시민

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"settings":{"province":"없는 시도","city":"없는 도시","district":"없는 동네"}}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"text","selector":".header-region","contains":"안성시"}`
3. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`

기대 결과: {"action":"text","selector":".header-region","contains":"안성시"} / {"action":"text","selector":"#page-title","contains":"안성시 소식"}

## S049 — 목록 필터 변경이 영구 관심 지역을 덮지 않는다

관점 P049: 설정을 바꾸지 않고 동네별 검색만 하는 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?district=공도읍&cat=education"}`
2. `{"action":"ids","values":["edu-digital"],"ordered":false}`
3. `{"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성시 전체"}}`

기대 결과: {"action":"ids","values":["edu-digital"],"ordered":false} / {"action":"storage","key":"yeogi-settings-v1","contains":{"district":"안성시 전체"}}

## S050 — 위치 사용 해제 후 저장값을 false로 바꾼다

관점 P050: 위치 허용을 되돌리려는 보안 담당 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"locationEnabled":true}}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"location-settings\"]"}`
3. `{"action":"text","selector":"#toast","contains":"브라우저 권한은 브라우저 설정에서"}`
4. `{"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":false}}`

기대 결과: {"action":"text","selector":"#toast","contains":"브라우저 권한은 브라우저 설정에서"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"locationEnabled":false}}

## S051 — 동네·분야·무료·모집 중의 교집합을 얻는다

관점 P051: 여러 조건을 한 번에 적용하는 시간 부족 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list"}`
2. `{"action":"click","selector":"[data-action=\"filters\"]"}`
3. `{"action":"select","selector":"#filter-category","value":"education"}`
4. `{"action":"select","selector":"#filter-district","value":"안성1동"}`
5. `{"action":"check","selector":"input[name=\"free\"]"}`
6. `{"action":"check","selector":"input[name=\"open\"]"}`
7. `{"action":"click","selector":"#filter-form button[type=\"submit\"]"}`
8. `{"action":"ids","values":["edu-pottery"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery"],"ordered":false}

## S052 — 필터 모달 초기화가 분야와 조건을 모두 해제한다

관점 P052: 조건이 너무 좁아진 강좌 탐색자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&free=1&open=1&district=공도읍"}`
2. `{"action":"click","selector":"[data-action=\"filters\"]"}`
3. `{"action":"click","selector":"#filter-form button[type=\"reset\"]"}`
4. `{"action":"click","selector":"#filter-form button[type=\"submit\"]"}`
5. `{"action":"count","selector":".results-grid article","value":16}`
6. `{"action":"text","selector":".results-caption","contains":"16개"}`

기대 결과: {"action":"count","selector":".results-grid article","value":16} / {"action":"text","selector":".results-caption","contains":"16개"}

## S053 — 조건 적용 뒤 신청 마감순 정렬을 보존한다

관점 P053: 정렬까지 고른 뒤 세부 필터를 여는 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?sort=deadline"}`
2. `{"action":"click","selector":"[data-action=\"filters\"]"}`
3. `{"action":"select","selector":"#filter-category","value":"support"}`
4. `{"action":"check","selector":"input[name=\"open\"]"}`
5. `{"action":"click","selector":"#filter-form button[type=\"submit\"]"}`
6. `{"action":"ids","values":["sup-house","sup-business","sup-youth"],"ordered":true}`

기대 결과: {"action":"ids","values":["sup-house","sup-business","sup-youth"],"ordered":true}

## S054 — 무료 칩 해제 후 유료 수업이 다시 보인다

관점 P054: 무료 여부만 잠깐 해제하는 탐색자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&free=1"}`
2. `{"action":"click","selector":".filter-chips a.selected[href*=\"cat=education\"]"}`
3. `{"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}

## S055 — 7일 내 마감에 접수일 기준 강좌와 지원만 포함한다

관점 P055: 마감과 행사 날짜를 혼동하기 쉬운 신규 신청자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?period=deadline"}`
2. `{"action":"ids","values":["edu-pottery","sup-house","edu-photo"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","sup-house","edu-photo"],"ordered":false}

## S056 — 이번 주 진행은 11월16~22일의 시작일로 계산한다

관점 P056: 주초 일정만 확인하는 자원봉사 인솔자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?period=week"}`
2. `{"action":"ids","values":["evt-book","evt-market","traffic-road","traffic-bus","evt-cancel","life-recycle"],"ordered":false}`

기대 결과: {"action":"ids","values":["evt-book","evt-market","traffic-road","traffic-bus","evt-cancel","life-recycle"],"ordered":false}

## S057 — 무료 필터는 금액 미상인 지원사업을 제외한다

관점 P057: 교육비가 없는 강좌를 찾는 알뜰 시민

작성: AI / 핵심: S011 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?free=1"}`
2. `{"action":"ids","values":["edu-pottery","evt-book","evt-market","edu-digital","sup-business","evt-music","evt-cancel"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","evt-book","evt-market","edu-digital","sup-business","evt-music","evt-cancel"],"ordered":false}

## S058 — 모집 중은 실제 접수 기간을 가진 여섯 건만 표시한다

관점 P058: 접수 가능한 모든 유형을 비교하는 상담 창구 직원

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?open=1"}`
2. `{"action":"ids","values":["edu-pottery","edu-digital","sup-youth","sup-house","sup-business","edu-photo"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital","sup-youth","sup-house","sup-business","edu-photo"],"ordered":false}

## S059 — 행사 목록 정렬에서 데이터 유실이 없다

관점 P059: 신청 마감 없는 행사부터 보려는 문화기획 보조자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=event&sort=deadline"}`
2. `{"action":"ids","values":["evt-book","evt-market","evt-music","evt-cancel"],"ordered":false}`

기대 결과: {"action":"ids","values":["evt-book","evt-market","evt-music","evt-cancel"],"ordered":false}

## S060 — 필터 닫기는 주소와 결과에 미적용 상태를 유지한다

관점 P060: 여러 필터를 실험하다 취소한 검색 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"click","selector":"[data-action=\"filters\"]"}`
3. `{"action":"select","selector":"#filter-category","value":"traffic"}`
4. `{"action":"click","selector":"[aria-label=\"필터 닫기\"]"}`
5. `{"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}`
6. `{"action":"url","contains":"cat=education"}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false} / {"action":"url","contains":"cat=education"}

## S061 — 검색 제출로 도예 한 건을 찾는다

관점 P061: 강좌명을 기억하는 도예 초보자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/search"}`
2. `{"action":"fill","selector":".search-large input","value":"도예"}`
3. `{"action":"click","selector":".search-large button"}`
4. `{"action":"ids","values":["edu-pottery"],"ordered":false}`
5. `{"action":"text","selector":"#page-title","contains":"도예"}`

기대 결과: {"action":"ids","values":["edu-pottery"],"ordered":false} / {"action":"text","selector":"#page-title","contains":"도예"}

## S062 — 검색어 앞뒤 공백을 제거한다

관점 P062: 앞뒤 공백을 복사한 모바일 사용자

작성: AI / 핵심: S011 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/search"}`
2. `{"action":"fill","selector":".search-large input","value":"  청년  "}`
3. `{"action":"click","selector":".search-large button"}`
4. `{"action":"ids","values":["sup-youth"],"ordered":false}`
5. `{"action":"url","contains":"q=%EC%B2%AD%EB%85%84"}`

기대 결과: {"action":"ids","values":["sup-youth"],"ordered":false} / {"action":"url","contains":"q=%EC%B2%AD%EB%85%84"}

## S063 — 없는 검색어에 0건과 회복 방법을 표시한다

관점 P063: 해당 정보를 찾지 못한 신규 검색자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?q=없는소식XYZ2026"}`
2. `{"action":"ids","values":[],"ordered":false}`
3. `{"action":"text","selector":".empty","contains":"선택한 조건을 줄이거나 다른 검색어"}`

기대 결과: {"action":"ids","values":[],"ordered":false} / {"action":"text","selector":".empty","contains":"선택한 조건을 줄이거나 다른 검색어"}

## S064 — 빈 검색은 오류 대신 전체 결과를 표시한다

관점 P064: 빈 검색을 실행한 급한 방문자

작성: AI / 핵심: S001 / 구분: boundary / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/search"}`
2. `{"action":"fill","selector":".search-large input","value":""}`
3. `{"action":"click","selector":".search-large button"}`
4. `{"action":"count","selector":".results-grid article","value":16}`

기대 결과: {"action":"count","selector":".results-grid article","value":16}

## S065 — 지역 문자열 검색이 두 공도읍 예시를 찾는다

관점 P065: 공도읍 정보를 검색창에서 찾는 통근자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?q=공도읍"}`
2. `{"action":"ids","values":["edu-digital","evt-music"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-digital","evt-music"],"ordered":false}

## S066 — 청년 대상 검색 결과가 자격 확정을 보장하지 않는다

관점 P066: 지원 대상을 검색하는 지역 상담 자원봉사자

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?q=청년"}`
2. `{"action":"ids","values":["sup-youth"],"ordered":false}`
3. `{"action":"click","selector":"h3 a"}`
4. `{"action":"text","selector":".detail-facts","contains":"세부 자격 확인 필요"}`

기대 결과: {"action":"ids","values":["sup-youth"],"ordered":false} / {"action":"text","selector":".detail-facts","contains":"세부 자격 확인 필요"}

## S067 — 검색어 HTML이 실행되지 않고 문자열로 표시된다

관점 P067: 특수문자를 붙여넣는 보안 점검 이용자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?q=%3Cimg%20src%3Dx%20onerror%3Dalert(1)%3E"}`
2. `{"action":"text","selector":"#page-title","contains":"<img src=x onerror=alert(1)>"}`
3. `{"action":"absent","selector":"#page-title img"}`
4. `{"action":"ids","values":[],"ordered":false}`

기대 결과: {"action":"text","selector":"#page-title","contains":"<img src=x onerror=alert(1)>"} / {"action":"absent","selector":"#page-title img"} / {"action":"ids","values":[],"ordered":false}

## S068 — 존재하지 않는 ID에서 복귀 안내를 제공한다

관점 P068: 오래된 공유 상세 링크를 여는 동료

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=missing-scenario-100"}`
2. `{"action":"text","selector":"#page-title","contains":"찾으시는 소식이 없어요."}`
3. `{"action":"click","selector":"main a.primary"}`
4. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"찾으시는 소식이 없어요."} / {"action":"text","selector":"#page-title","contains":"안성시 소식"}

## S069 — 미등록 경로에서 홈으로 회복한다

관점 P069: 잘못된 페이지 주소를 받은 방문자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/not-a-real-route"}`
2. `{"action":"text","selector":"#page-title","contains":"페이지를 찾을 수 없어요."}`
3. `{"action":"click","selector":"main a.primary"}`
4. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"페이지를 찾을 수 없어요."} / {"action":"text","selector":"#page-title","contains":"안성시 소식"}

## S070 — 상세에서 목록으로 돌아갈 때 기존 필터와 정렬을 복원한다

관점 P070: 뒤로가기를 자주 쓰는 목록 비교자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education&free=1&sort=deadline"}`
2. `{"action":"click","selector":"h3 a[href=\"#/detail?id=edu-pottery\"]"}`
3. `{"action":"click","selector":"[data-action=\"back\"]"}`
4. `{"action":"ids","values":["edu-pottery","edu-digital"],"ordered":true}`
5. `{"action":"url","contains":"sort=deadline"}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital"],"ordered":true} / {"action":"url","contains":"sort=deadline"}

## S071 — 목록 저장 후 관심 목록과 새로고침에서 유지된다

관점 P071: 강좌 신청을 나중에 결정할 직장인

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"click","selector":"[data-action=\"save\"][data-id=\"edu-pottery\"]"}`
3. `{"action":"click","selector":".header-links a[href=\"#/saved\"]"}`
4. `{"action":"ids","values":["edu-pottery"],"ordered":false}`
5. `{"action":"reload"}`
6. `{"action":"ids","values":["edu-pottery"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery"],"ordered":false} / {"action":"ids","values":["edu-pottery"],"ordered":false}

## S072 — 저장한 상세에서 저장 취소 후 관심 목록을 비운다

관점 P072: 후보 강좌를 취소한 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-pottery"}`
2. `{"action":"click","selector":"[data-action=\"save\"]"}`
3. `{"action":"click","selector":"[data-action=\"save\"]"}`
4. `{"action":"click","selector":".header-links a[href=\"#/saved\"]"}`
5. `{"action":"ids","values":[],"ordered":false}`
6. `{"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."}`

기대 결과: {"action":"ids","values":[],"ordered":false} / {"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."}

## S073 — 관심 목록 전체 개수가 고유 저장 건수와 맞는다

관점 P073: 마감 지원사업을 따로 모으는 신청 대리인

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=sup-house"}`
2. `{"action":"click","selector":"[data-action=\"save\"]"}`
3. `{"action":"open","route":"#/detail?id=sup-youth"}`
4. `{"action":"click","selector":"[data-action=\"save\"]"}`
5. `{"action":"open","route":"#/saved"}`
6. `{"action":"ids","values":["sup-youth","sup-house"],"ordered":false}`
7. `{"action":"text","selector":".saved-tabs .count","contains":"2"}`

기대 결과: {"action":"ids","values":["sup-youth","sup-house"],"ordered":false} / {"action":"text","selector":".saved-tabs .count","contains":"2"}

## S074 — 변경 있는 소식 탭은 변경 없는 장터를 제외한다

관점 P074: 관심 행사 변경만 확인하려는 일정 관리자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {"saved":["evt-book","evt-market"]}

조작·검증:

1. `{"action":"open","route":"#/saved"}`
2. `{"action":"click","selector":".saved-tabs a[href*=\"changed=1\"]"}`
3. `{"action":"ids","values":["evt-book"],"ordered":false}`

기대 결과: {"action":"ids","values":["evt-book"],"ordered":false}

## S075 — 취소 행사도 저장 목록에서 취소 상태를 유지한다

관점 P075: 저장한 영화의 취소를 확인하는 관람 예정자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {"saved":["evt-cancel"]}

조작·검증:

1. `{"action":"open","route":"#/saved?changed=1"}`
2. `{"action":"ids","values":["evt-cancel"],"ordered":false}`
3. `{"action":"text","selector":".results-grid","contains":"행사 취소"}`

기대 결과: {"action":"ids","values":["evt-cancel"],"ordered":false} / {"action":"text","selector":".results-grid","contains":"행사 취소"}

## S076 — 비어 있는 관심 목록에서 홈 탐색으로 이어진다

관점 P076: 관심 목록을 처음 여는 탐색자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/saved"}`
2. `{"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."}`
3. `{"action":"click","selector":".empty button"}`
4. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`

기대 결과: {"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."} / {"action":"text","selector":"#page-title","contains":"안성시 소식"}

## S077 — 알 수 없는 저장 ID를 목록·개수에서 제거한다

관점 P077: 삭제된 공지 ID가 남은 재방문자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"saved":["unknown-id","edu-digital","edu-digital"]}

조작·검증:

1. `{"action":"open","route":"#/saved"}`
2. `{"action":"ids","values":["edu-digital"],"ordered":false}`
3. `{"action":"text","selector":".saved-tabs .count","contains":"1"}`

기대 결과: {"action":"ids","values":["edu-digital"],"ordered":false} / {"action":"text","selector":".saved-tabs .count","contains":"1"}

## S078 — 문자열 형태의 잘못된 저장 목록을 안전하게 비운다

관점 P078: 공용 PC의 손상된 관심 데이터를 만난 시민

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"saved":"not-an-array"}

조작·검증:

1. `{"action":"open","route":"#/saved"}`
2. `{"action":"ids","values":[],"ordered":false}`
3. `{"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."}`

기대 결과: {"action":"ids","values":[],"ordered":false} / {"action":"text","selector":".empty","contains":"아직 저장한 소식이 없어요."}

## S079 — 관심 분야 변경이 저장 공지를 삭제하지 않는다

관점 P079: 설정을 바꾸어도 후보는 지키려는 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"saved":["edu-pottery"]}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"setting-interest\"][data-value=\"traffic\"]"}`
3. `{"action":"click","selector":"#settings-form button[type=\"submit\"]"}`
4. `{"action":"open","route":"#/saved"}`
5. `{"action":"ids","values":["edu-pottery"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery"],"ordered":false}

## S080 — 다른 기기로 자동 동기화되지 않는다는 제한을 읽는다

관점 P080: 관심 정보 저장 범위를 확인하는 다기기 사용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/saved"}`
2. `{"action":"text","selector":".page-heading","contains":"다른 기기와 자동 동기화되지 않습니다."}`

기대 결과: {"action":"text","selector":".page-heading","contains":"다른 기기와 자동 동기화되지 않습니다."}

## S081 — 분야·연령·성별 변경을 새로고침 후에도 보존한다

관점 P081: 새 관심사를 저장하려는 복귀 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"setting-interest\"][data-value=\"education\"]"}`
3. `{"action":"click","selector":"[data-action=\"setting-age\"][data-value=\"40대\"]"}`
4. `{"action":"click","selector":"[data-action=\"setting-gender\"][data-value=\"남성\"]"}`
5. `{"action":"click","selector":"#settings-form button[type=\"submit\"]"}`
6. `{"action":"reload"}`
7. `{"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education"],"age":"40대","gender":"남성"}}`

기대 결과: {"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education"],"age":"40대","gender":"남성"}}

## S082 — 추천은 순서만 바꾸고 다른 분야를 제거하지 않는다

관점 P082: 지원사업을 우선 읽고 싶은 학부모

작성: AI / 핵심: S011 / 구분: normal / 실행: automated

준비 조건: {"settings":{"interests":["support"]}}

조작·검증:

1. `{"action":"open","route":"#/list"}`
2. `{"action":"first_ids","values":["sup-youth","sup-house","sup-business","sup-closed"]}`
3. `{"action":"count","selector":".results-grid article","value":16}`

기대 결과: {"action":"first_ids","values":["sup-youth","sup-house","sup-business","sup-closed"]} / {"action":"count","selector":".results-grid article","value":16}

## S083 — 10대 설정을 이유로 다른 공지 접근을 차단하지 않는다

관점 P083: 미성년 가족을 대신 설정하는 보호자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"age":"10대"}}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-pottery","edu-digital","edu-photo"],"ordered":false}

## S084 — 선택 안 함으로 연령값을 삭제해 저장한다

관점 P084: 연령 입력을 철회하는 재방문 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"settings":{"age":"30대"}}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"setting-age\"][data-value=\"\"]"}`
3. `{"action":"click","selector":"#settings-form button[type=\"submit\"]"}`
4. `{"action":"storage","key":"yeogi-settings-v1","contains":{"age":""}}`

기대 결과: {"action":"storage","key":"yeogi-settings-v1","contains":{"age":""}}

## S085 — 잘못된 JSON 설정에서 화면을 계속 표시한다

관점 P085: 브라우저 데이터가 깨진 시민

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"raw_settings":"{broken-json"}

조작·검증:

1. `{"action":"open","route":"#/home"}`
2. `{"action":"text","selector":"#page-title","contains":"안성시 소식"}`
3. `{"action":"text","selector":".storage-warning","contains":"이번 방문 동안만 유지"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"안성시 소식"} / {"action":"text","selector":".storage-warning","contains":"이번 방문 동안만 유지"}

## S086 — 저장 실패를 알리면서 현재 방문의 저장 동작은 유지한다

관점 P086: 저장소가 차단된 공공기관 PC 이용자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"storage_blocked":true}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-pottery"}`
2. `{"action":"text","selector":".storage-warning","contains":"저장이 제한"}`
3. `{"action":"click","selector":"[data-action=\"save\"]"}`
4. `{"action":"text","selector":"#toast","contains":"관심 정보에 저장했어요."}`
5. `{"action":"click","selector":".header-links a[href=\"#/saved\"]"}`
6. `{"action":"ids","values":["edu-pottery"],"ordered":false}`
7. `{"action":"text","selector":".storage-warning","contains":"이번 방문 동안만 유지"}`

기대 결과: {"action":"text","selector":".storage-warning","contains":"저장이 제한"} / {"action":"text","selector":"#toast","contains":"관심 정보에 저장했어요."} / {"action":"ids","values":["edu-pottery"],"ordered":false} / {"action":"text","selector":".storage-warning","contains":"이번 방문 동안만 유지"}

## S087 — 알 수 없는 분야를 제거하고 유효한 분야를 보존한다

관점 P087: 지원하지 않는 관심값을 가진 이전 버전 사용자

작성: AI / 핵심: S001 / 구분: exception / 실행: automated

준비 조건: {"settings":{"interests":["unknown","all","education"]}}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"attribute","selector":"[data-action=\"setting-interest\"][data-value=\"education\"]","name":"aria-pressed","value":"true"}`
3. `{"action":"click","selector":"#settings-form button[type=\"submit\"]"}`
4. `{"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education"]}}`

기대 결과: {"action":"attribute","selector":"[data-action=\"setting-interest\"][data-value=\"education\"]","name":"aria-pressed","value":"true"} / {"action":"storage","key":"yeogi-settings-v1","contains":{"interests":["education"]}}

## S088 — 위치 허용 후 저장 데이터에 좌표가 남지 않는다

관점 P088: 위치 데이터를 최소화하려는 시민단체 검토자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"geolocation":"granted"}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"location-settings\"]"}`
3. `{"action":"text","selector":"#toast","contains":"위치 권한을 확인했어요."}`
4. `{"action":"no_coordinates"}`

기대 결과: {"action":"text","selector":"#toast","contains":"위치 권한을 확인했어요."} / {"action":"no_coordinates"}

## S089 — 첫 방문 설정을 다시 열어도 기존 저장 공지를 지킨다

관점 P089: 설정 방법을 다시 배우려는 오랜 미접속 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"saved":["evt-book"]}

조작·검증:

1. `{"action":"open","route":"#/settings"}`
2. `{"action":"click","selector":"[data-action=\"restart\"]"}`
3. `{"action":"text","selector":"#page-title","contains":"어느 지역 소식을"}`
4. `{"action":"storage","key":"yeogi-saved-v1","equals":["evt-book"]}`

기대 결과: {"action":"text","selector":"#page-title","contains":"어느 지역 소식을"} / {"action":"storage","key":"yeogi-saved-v1","equals":["evt-book"]}

## S090 — 두 번째 탭 진입 시 같은 브라우저의 저장 공지를 읽는다

관점 P090: 여러 탭에서 후보를 비교하는 데스크톱 사용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=edu-digital"}`
2. `{"action":"click","selector":"[data-action=\"save\"]"}`
3. `{"action":"new_tab","route":"#/saved"}`
4. `{"action":"ids","values":["edu-digital"],"ordered":false}`

기대 결과: {"action":"ids","values":["edu-digital"],"ordered":false}

## S091 — 작은 화면에서도 주요 화면에 가로 넘침이 없다

관점 P091: 320px 소형 화면으로 강좌를 찾는 시민

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {"viewport":{"width":320,"height":740}}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"overflow"}`
3. `{"action":"open","route":"#/detail?id=edu-photo"}`
4. `{"action":"overflow"}`

기대 결과: {"action":"overflow"} / {"action":"overflow"}

## S092 — 링크를 Enter로 열고 상세 제목에 초점이 간다

관점 P092: 키보드로만 상세를 여는 운동 제약 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"focus_element","selector":"h3 a[href=\"#/detail?id=edu-pottery\"]"}`
3. `{"action":"key","value":"Enter"}`
4. `{"action":"text","selector":"#page-title","contains":"생활 도예"}`
5. `{"action":"focus","selector":"#page-title"}`

기대 결과: {"action":"text","selector":"#page-title","contains":"생활 도예"} / {"action":"focus","selector":"#page-title"}

## S093 — 포스터 대체 텍스트가 공지 제목을 전달한다

관점 P093: 이미지를 읽을 수 없는 저시력 포스터 탐색자

작성: AI / 핵심: S001 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/list?cat=education"}`
2. `{"action":"image_alt","selector":".results-grid img"}`

기대 결과: {"action":"image_alt","selector":".results-grid img"}

## S094 — 기관 홈페이지 링크가 새 창의 opener 접근을 차단한다

관점 P094: 외부 링크를 별도 탭으로 여는 공공정보 검토자

작성: AI / 핵심: S021 / 구분: normal / 실행: automated

준비 조건: {}

조작·검증:

1. `{"action":"open","route":"#/detail?id=evt-book"}`
2. `{"action":"external_safe","selector":"a.detail-source"}`

기대 결과: {"action":"external_safe","selector":"a.detail-source"}

## S095 — 공식 원문·제출 서류·실제 신청 결과를 검증한다

관점 P095: 실제 신청을 완료하려는 구직 청년

작성: AI / 핵심: S011 / 구분: normal / 실행: unsupported

준비 조건: {}

조작·검증:


기대 결과: 공식 원문의 자격·제출 서류·신청 마감을 대조하고 실제 접수 결과를 확인한다.

미실행 사유: 시제품은 합성 공지이며 실제 원문·신청 URL과 백엔드를 제공하지 않는다.

## S096 — 마감 당일과 다음 날의 접수 경계를 검증한다

관점 P096: 마감 당일 늦은 시간에 접수하려는 근무자

작성: AI / 핵심: S011 / 구분: boundary / 실행: blocked

준비 조건: {}

조작·검증:


기대 결과: 마감 시각 직전·직후 상태가 명세와 일치한다. 날짜만 있는 마감은 해석 정책을 먼저 확정한다.

미실행 사유: 현재 고정 기준일은 2026-11-16이며 당일 마감·다음 날 전환 표본과 검증용 시계 계약이 없다.

## S097 — 실제 단말 위치 정확도와 거리순 결과를 검증한다

관점 P097: 실제 GPS로 주변 정보를 찾는 출장자

작성: AI / 핵심: S021 / 구분: normal / 실행: unsupported

준비 조건: {}

조작·검증:


기대 결과: 실제 기기 GPS 위치와 거리 결과를 독립 기준으로 대조한다.

미실행 사유: 시제품은 위치 권한 흐름만 제공하며 자동 지역 판별·거리순 계산을 지원하지 않는다. 가상 위치 허용 시험과 구분한다.

## S098 — 음성 읽기 순서와 과업 완료 가능성을 확인한다

관점 P098: 스크린리더로 정보를 탐색하는 시각장애 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: manual

준비 조건: {}

조작·검증:


기대 결과: 분야 선택→검색→상세→목록 복귀를 음성 안내로 완료하고 막힌 지점을 기록한다.

미실행 사유: 실제 보조공학 사용자 또는 스크린리더 세션이 필요하다. DOM 속성 검사로 사용성 통과를 대신하지 않는다.

## S099 — 실제 기관 자료의 금액·대상·변경 시각을 검증한다

관점 P099: 가계 지원 공지의 사실성을 확인하려는 시민

작성: AI / 핵심: S011 / 구분: normal / 실행: unsupported

준비 조건: {}

조작·검증:


기대 결과: 독립된 실제 원문과 사람이 검토한 정답으로 금액·대상·예외·최신성을 대조한다.

미실행 사유: 모든 공지가 합성 예시이며 실제 원문 확인 기록이 없으므로 사실성 정답을 만들 수 없다.

## S100 — 기기 간 관심 저장 동기화를 검증한다

관점 P100: 다른 휴대폰에서도 관심 정보를 이어보려는 이용자

작성: AI / 핵심: S001 / 구분: normal / 실행: unsupported

준비 조건: {}

조작·검증:


기대 결과: 동기화가 제품 범위로 확정되면 별도 기기에서 동일 저장 정보를 확인한다. 현재는 제한 고지 여부를 S080에서 검사한다.

미실행 사유: 시제품은 현재 브라우저 localStorage만 사용하며 기기 간 자동 동기화를 지원하지 않는다.

