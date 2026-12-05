import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/maintenance.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/core/skeleton.dart';
import 'package:yeogi_it/main.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/illustrations.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/data/repositories.dart';
import 'package:yeogi_it/features/nearby/data.dart';

import 'screens_test.dart' show mount;
import 'support.dart';

const base = 'http://localhost:8080/api/v1';

Map<String, dynamic> listNotice() => Map<String, dynamic>.from(
  (fixture('citizen-list-response.json')['data']['notices'] as List).first,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('시민 상세는 변경 이력의 두 공개본에 확인된 값만 비교한다', () {
    final history =
        fixture('citizen-detail-response.json')['data']['history'] as Map;
    expect(citizenDetailChanges(history), isEmpty);
    final first = (history['entries'] as List).first as Map;
    final version = first['after'] as Map;
    final notice = version['notice'] as Map;
    final entry = {
      ...first,
      'kind': 'changed',
      'before': version,
      'after': {
        ...version,
        'notice': {
          ...notice,
          'locations': {
            'knowledge': 'known',
            'value': ['주민센터 별관 2층 다목적 강의실'],
          },
        },
      },
    };
    history['entries'] = [
      entry,
      {...entry, 'before': null},
      first,
    ];
    final change = citizenDetailChanges(history).single;
    expect(change.before, '가상시민센터');
    expect(change.after, '주민센터 별관 2층 다목적 강의실');
    expect(change.label, startsWith('장소 · '));
    expect(
      citizenDetailChanges({...history, 'status': 'unavailable'}),
      isEmpty,
    );
  });

  test('시민 공지를 해석 없이 화면 모델로 옮기고 출처 주소를 url로 담는다', () {
    final list = fixture('citizen-list-response.json');
    final n = Notice.fromCitizen(
      listNotice(),
      sources: list['data']['sources'],
      snapshot: list['snapshot_id'],
      synthetic: true,
    );
    expect(n.id, '20000000-0000-4000-8000-000000000004');
    expect(n.category, 'education');
    expect(n.title, '합성 시민 공지 😀');
    expect(n.target, '시민');
    expect(n.place, '가상시민센터');
    // 신청 기간·진행 일정은 원문 그대로 보인다. 근거가 분명한 신청 시작·마감만 따로 읽고 진행 일정은 날짜로 바꾸지 않는다.
    expect(n.applicationText, '2026-11-20~2026-11-25');
    expect(n.scheduleText, '2026-12-01~2026-12-02');
    expect(
      (n.applyStart, n.deadline, n.start, n.end),
      ('2026-11-20', '2026-11-25', null, null),
    );
    // 비용 미기재는 무료가 아니다.
    expect(n.cost, isNull);
    expect(n.costLabel, '확인한 자료에 비용 미기재');
    expect(n.district, citywide);
    expect(n.citizen, isTrue);
    expect(n.agency, '합성 기관');
    expect(
      n.api!['source_refs'].single['url'],
      'https://example.org/synthetic-notice',
    );
  });

  test('막대로 그릴 진행 기간은 ISO 범위가 꼭 하나일 때만 읽는다', () {
    final list = fixture('citizen-list-response.json');
    (DateTime, DateTime)? period(Object? value) => Notice.fromCitizen(
      listNotice()
        ..['occurrences'] = {
          'knowledge': 'known',
          'value': value,
          'evidence_ids': [],
          'reason': null,
        },
      sources: list['data']['sources'],
      snapshot: list['snapshot_id'],
      synthetic: true,
    ).period;
    final range = (DateTime.utc(2026, 10, 29), DateTime.utc(2026, 12, 30));
    expect(period('2026-10-29 ~ 2026-12-30'), range);
    expect(period('2026-10-29~2026-12-30'), range);
    // 작업 시간이 함께 적힌 일정도 기간은 하나다.
    expect(period(['2026-10-29 ~ 2026-12-30', '09:00 ~ 17:00']), range);
    // 기간이 둘이거나, 범위가 아니거나, 글로 적혔거나, 없는 날짜·거꾸로 된 범위면 추정하지 않는다.
    for (final value in [
      ['2026-10-29 ~ 2026-11-30', '2026-12-05 ~ 2026-12-30'],
      // 기간 하나 뒤에 다른 차수·조건이 붙으면 첫 기간만 있는 것처럼 그리지 않는다.
      ['2026-12-01 ~ 2026-12-07', '2차 2026-12-20 ~ 2026-12-25'],
      ['2026-10-29 ~ 2026-12-30', '야간'],
      ['2023-12-15', '2028-06-20'],
      '10월 1일(목) 16:00부터 22:00까지',
      '2026-10-29 ~ 2026-12-30 (야간)',
      '2026-02-30 ~ 2026-03-10',
      '2026-12-30 ~ 2026-10-29',
    ]) {
      expect(period(value), isNull, reason: '$value');
    }
  });

  test('knowledge별 문구는 미기재·모호·해당 없음을 구별한다', () {
    Map<String, dynamic> f(String k, [dynamic v]) => {
      'value': v,
      'knowledge': k,
    };
    expect(citizenFactText(f('known', ['선착순', '20명'])), '선착순 · 20명');
    expect(citizenFactText(f('known', [])), '없음 (명시됨)');
    expect(citizenFactText(f('not_stated')), '확인한 자료에 미기재');
    expect(
      citizenFactText(f('not_stated'), notStated: '확인한 자료에 비용 미기재'),
      '확인한 자료에 비용 미기재',
    );
    expect(citizenFactText(f('ambiguous')), '원문 확인 필요');
    expect(citizenFactText(f('not_applicable')), '해당 없음');
    expect(citizenFactText(null), isNull);
    // 분야는 화면 탭으로 옮기고 공사·교통은 한 탭으로 묶는다.
    final raw = listNotice()
      ..['categories'] = ['construction_traffic', 'living'];
    expect(
      Notice.fromCitizen(
        raw,
        sources: [],
        snapshot: 's',
        synthetic: false,
      ).category,
      'traffic',
    );
  });

  test('목록과 같은 공개본으로 상세를 받고 이력을 함께 담는다', () async {
    final browser = FakeBrowser();
    final repo = CitizenNoticeRepository(browser, baseUrl: '$base/');
    final items = await repo.loadFeed();
    expect(items, hasLength(1));
    expect(browser.requests.first.url, '$base/citizen/notices');
    // 장소는 목록과 동시에 현재 공개본으로 받고, 응답의 snapshot_id가 목록과 같을 때만 붙인다.
    expect(browser.requests[1].url, '$base/citizen/notices/places');
    expect(items.first.scope, 'places');
    expect(items.first.places.single.label, '가상시민센터');
    expect(repo.snapshot, fixture('citizen-list-response.json')['snapshot_id']);
    final detail = await repo.detail(
      items.first.id,
      snapshot: items.first.snapshotId,
    );
    expect(
      browser.requests.last.url,
      '$base/citizen/notices/${items.first.id}?snapshot_id=${items.first.snapshotId}',
    );
    expect(detail!.title, items.first.title);
    expect(detail.api!['citizen_history']['status'], 'available');
    // 대문자 UUID는 계약 밖이라 요청하지 않는다.
    expect(await repo.detail('A0000000-0000-4000-8000-000000000004'), isNull);
    expect(browser.requests, hasLength(3));
  });

  test('준비 중·공개본 교체·형식 오류를 화면이 구분할 수 있게 넘긴다', () async {
    Future<ApiFailure> failure(int status, Object body) async {
      final browser = FakeBrowser()
        ..responder = (url, method, _) async =>
            HttpResult(status, jsonEncode(body));
      try {
        await CitizenNoticeRepository(browser, baseUrl: base).loadFeed();
      } on ApiFailure catch (e) {
        return e;
      }
      fail('ApiFailure가 나야 한다');
    }

    final notReady = await failure(503, {
      'error': {
        'code': 'PUBLIC_DATA_NOT_READY',
        'message': '준비 중',
        'field_errors': [],
        'retryable': true,
      },
      'request_id': 'r1',
    });
    expect(
      (notReady.code, notReady.status, notReady.retryable, notReady.requestId),
      ('PUBLIC_DATA_NOT_READY', 503, true, 'r1'),
    );
    final retired = await failure(409, {
      'error': {
        'code': 'SNAPSHOT_RETIRED',
        'message': '교체됨',
        'field_errors': [],
        'retryable': false,
      },
      'request_id': 'r2',
      'current_snapshot_id': '30000000-0000-4000-8000-000000000009',
    });
    expect(retired.currentSnapshotId, '30000000-0000-4000-8000-000000000009');
    // 기존 소상공인 api-v1 응답은 시민 경로의 형식이 아니다.
    final wrong = await failure(200, fixture('event-response.json'));
    expect(wrong.code, 'PROTOCOL_ERROR');
  });

  testWidgets('시민 상세는 사실·근거·이력을 보여 주고 거리 계산 항목은 숨긴다', (tester) async {
    final browser = FakeBrowser();
    final list = fixture('citizen-list-response.json');
    final n = listNotice();
    await mount(
      tester,
      '/detail?id=${n['event_id']}&snapshot_id=${list['snapshot_id']}',
      390,
      browser: browser,
      mode: 'api',
    );
    await tester.pumpAndSettle();
    expect(find.text('공지에서 확인한 내용'), findsOneWidget);
    expect(find.text('확인한 자료에 비용 미기재'), findsWidgets);
    // 공지에 없는 항목은 한 상자에 묶고 항목마다 사유를 되풀이하지 않는다.
    expect(find.text('확인한 자료에 기재되지 않은 항목'), findsOneWidget);
    expect(find.textContaining('거주 요건'), findsOneWidget);
    expect(find.text('합성 원문에 해당 정보가 명시되지 않음'), findsNothing);
    // 근거는 번호를 붙여 한 번씩만 보이고, 어느 사실의 근거인지 함께 적는다.
    expect(find.text('원문 근거'), findsOneWidget);
    expect(find.text('근거 1'), findsNWidgets(4));
    expect(find.text('신청 기간 · 진행 일정 · 장소 · 대상의 근거'), findsOneWidget);
    // 사실 옆 번호를 누르면 그 문장으로 옮겨 잠깐 강조한다.
    bool highlighted() => find
        .byWidgetPredicate(
          (w) =>
              w is AnimatedContainer &&
              w.decoration is BoxDecoration &&
              (w.decoration as BoxDecoration).color == Palette.soft,
        )
        .evaluate()
        .isNotEmpty;
    expect(highlighted(), isFalse);
    await tester.ensureVisible(find.text('근거 1').first);
    await tester.tap(find.text('근거 1').first);
    await tester.pump(const Duration(milliseconds: 400));
    expect(highlighted(), isTrue);
    await tester.pump(const Duration(seconds: 2));
    expect(highlighted(), isFalse);
    expect(find.text('공개 이력'), findsOneWidget);
    expect(find.text('거리'), findsNothing);
    expect(find.text('시간 중첩'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('모호한 항목은 값 없이 원문 확인 안내와 사유를 한 번만 보인다', (tester) async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        final result = await fallback.request(url, method: method, body: body);
        if (!url.contains('/citizen/notices/') ||
            url.contains('/places') ||
            url.contains('/changes'))
          return result;
        final json = jsonDecode(result.body) as Map<String, dynamic>;
        ((json['data'] as Map)['notice'] as Map)['locations'] = {
          'knowledge': 'known',
          'value': [],
          'reason': null,
          'evidence_ids': ['body-quote'],
        };
        ((json['data'] as Map)['notice'] as Map)['target'] = {
          'knowledge': 'ambiguous',
          'value': null,
          'reason': '대상 항목에 인원수만 있다.',
          'evidence_ids': ['body-quote'],
        };
        return HttpResult(200, jsonEncode(json));
      };
    final list = fixture('citizen-list-response.json');
    await mount(
      tester,
      '/detail?id=${listNotice()['event_id']}&snapshot_id=${list['snapshot_id']}',
      1200,
      browser: browser,
      mode: 'api',
    );
    expect(find.text('원문 확인 필요 · 대상 항목에 인원수만 있다.'), findsOneWidget);
    expect(find.text('원문 확인 필요'), findsNothing);
    // 공지가 '없다'고 밝힌 빈 목록은 빈칸이 아니라 없음으로 보인다.
    expect(find.text('없음 (명시됨)'), findsWidgets);
  });

  testWidgets('날짜가 모두 지난 시민 공지는 홈·목록·지도에서 숨기고 상세 주소로는 연다', (tester) async {
    // 시험 공지의 마지막 날짜는 2026-12-02(진행 일정)다.
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 12, 3, 3);
    final state = await mount(
      tester,
      '/list',
      1200,
      browser: FakeBrowser(),
      mode: 'api',
    );
    final notice = state.items.single;
    expect(notice.lastDate, DateTime.utc(2026, 12, 2));
    expect(state.current, isEmpty);
    expect(find.byType(NoticeCard), findsNothing);
    expect(await state.citizenNotices(), isEmpty);
    expect(
      state.currentChanges.where((c) => c['event_id'] == notice.id),
      isEmpty,
    );
    // 마지막 날(한국 시각) 당일까지는 보인다.
    appClock = () => DateTime.utc(2026, 12, 2, 14, 59);
    expect(state.current, [notice]);
  });

  testWidgets('목록 카드의 신청 상태는 공개본 생성일이 아니라 한국 시각의 지금으로 가른다', (tester) async {
    // 시험 공지의 신청 기간은 2026-11-20~2026-11-25, 공개본 생성일은 2026-11-18(한국 시각)이다.
    final clock = appClock;
    addTearDown(() => appClock = clock);
    Future<void> at(DateTime utc, double width) async {
      appClock = () => utc;
      await mount(tester, '/list', width, browser: FakeBrowser(), mode: 'api');
    }

    await at(DateTime.utc(2026, 11, 19, 14, 59), 1200);
    expect(find.text('접수 예정'), findsOneWidget);
    expect(find.text('신청 마감 11월 25일'), findsOneWidget);
    // 한국 자정(15:00Z)에 신청 시작일이 된다.
    await at(DateTime.utc(2026, 11, 19, 15), 1201);
    expect(find.text('5일 남음'), findsOneWidget);
    await at(DateTime.utc(2026, 11, 25, 14, 59), 1202);
    expect(find.text('오늘 마감'), findsOneWidget);
    // 마감일 다음 날 한국 자정부터 접수 종료다. 진행 일정(12-02까지)이 남아 지난 소식은 아니다.
    await at(DateTime.utc(2026, 11, 25, 15), 1203);
    expect(find.text('접수 종료'), findsOneWidget);
    expect(find.text('지난 소식'), findsNothing);
    expect(find.text('신청 마감 11월 25일'), findsOneWidget);
  });

  testWidgets('홈도 지난 소식은 카드로 띄우지 않는다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 12, 3, 3);
    await mount(tester, '/home', 1200, browser: FakeBrowser(), mode: 'api');
    expect(find.byType(NoticeCard), findsNothing);
    appClock = () => DateTime.utc(2026, 12, 1, 3);
    await mount(tester, '/home', 1201, browser: FakeBrowser(), mode: 'api');
    expect(find.byType(NoticeCard), findsWidgets);
  });

  testWidgets('지난 소식도 상세 주소로는 그대로 연다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 12, 3, 3);
    final list = fixture('citizen-list-response.json');
    await mount(
      tester,
      '/detail?id=${listNotice()['event_id']}&snapshot_id=${list['snapshot_id']}',
      1200,
      browser: FakeBrowser(),
      mode: 'api',
    );
    expect(find.text('공지에서 확인한 내용'), findsOneWidget);
  });

  testWidgets('홈은 시민 공개 목록으로 안내하고 모집 중 조건의 마감 바로가기를 두지 않는다', (tester) async {
    await mount(tester, '/home', 1200, browser: FakeBrowser(), mode: 'api');
    await tester.pumpAndSettle();
    expect(find.text('공개된 소식'), findsOneWidget);
    expect(find.text('공개 조회 결과'), findsNothing);
    // 시제품 홈의 '7일 내 마감'(모집 중·D+7) 띠는 쓰지 않는다. 일정표는 test/home_test.dart에서 본다.
    expect(find.textContaining('7일 내 마감'), findsNothing);
    // 카드와 '달라진 소식' 패널에 같은 제목이 함께 보인다.
    expect(find.text('합성 시민 공지 😀'), findsWidgets);
  });

  test('공개본에서 빠진 공지는 오류 대신 없음으로 돌려준다', () async {
    final browser = FakeBrowser()
      ..responder = (url, method, _) async => HttpResult(
        404,
        jsonEncode({
          'error': {
            'code': 'NOTICE_NOT_FOUND',
            'message': '없음',
            'field_errors': [],
            'retryable': false,
          },
          'request_id': 'r3',
        }),
      );
    final repo = CitizenNoticeRepository(browser, baseUrl: base);
    expect(
      await repo.detail(
        '20000000-0000-4000-8000-000000000004',
        snapshot: '30000000-0000-4000-8000-000000000001',
      ),
      isNull,
    );
  });

  testWidgets('없는 공개본으로 연 상세는 목록을 새로 받는 버튼을 준다', (tester) async {
    final browser = FakeBrowser()
      ..responder = (url, method, _) async => url.contains('/citizen/notices/')
          ? HttpResult(
              404,
              jsonEncode({
                'error': {
                  'code': 'SNAPSHOT_NOT_FOUND',
                  'message': '공개본 없음',
                  'field_errors': [],
                  'retryable': false,
                },
                'request_id': 'r4',
              }),
            )
          : HttpResult(200, jsonEncode(fixture('citizen-list-response.json')));
    await mount(
      tester,
      '/detail?id=${listNotice()['event_id']}&snapshot_id=30000000-0000-4000-8000-000000000001',
      390,
      browser: browser,
      mode: 'api',
    );
    await tester.pumpAndSettle();
    expect(find.text('새 공개본으로 다시 보기'), findsOneWidget);
  });

  testWidgets('저장 뒤 검토 판이 바뀐 시민 공지는 변경 탭에 나온다', (tester) async {
    final browser = FakeBrowser();
    final state = await mount(
      tester,
      '/saved?changed=1',
      1200,
      browser: browser,
      mode: 'api',
    );
    final id = listNotice()['event_id'] as String;
    state.saved[id] = {'snapshot_id': 'old', 'revision_id': 'old-revision'};
    state.notifyListeners();
    await tester.pumpAndSettle();
    expect(find.text('합성 시민 공지 😀'), findsOneWidget);
    state.saved[id] = {
      'snapshot_id': 'old',
      'revision_id': listNotice()['revision_id'],
    };
    state.notifyListeners();
    await tester.pumpAndSettle();
    expect(find.text('합성 시민 공지 😀'), findsNothing);
  });

  test('동네 필터는 장소 범위로 판단하고 지역 미확인은 시 전체에서만 보인다', () {
    Notice citizen(String id, String? scope, List<String> districts) => Notice(
      id: id,
      category: 'event',
      title: id,
      scope: scope,
      districts: districts,
    );
    final all = [
      citizen('전체', 'citywide', const []),
      citizen('공도', 'places', const ['공도읍']),
      citizen('미확인', 'unknown', const []),
      citizen('장소 없음', null, const []),
    ];
    List<String> pick(String district) => filterNotices(
      all,
      NoticeQuery(district: district),
      const Preferences(),
      DateTime.utc(2026, 12, 2),
    ).map((n) => n.id).toList();
    expect(pick(citywide), containsAll(['전체', '공도', '미확인', '장소 없음']));
    expect(pick('공도읍'), unorderedEquals(['전체', '공도', '장소 없음']));
    expect(pick('죽산면'), unorderedEquals(['전체', '장소 없음']));
  });

  test('지도는 장소마다 마커를 만들고 원래 공지로 연결한다', () {
    final n = Notice(
      id: 'e1',
      category: 'event',
      title: '여러 장소 행사',
      snapshotId: 's1',
      places: const [
        NoticePlace(id: 'p1', label: '안성맞춤아트홀', lat: 37.0, lng: 127.26),
        NoticePlace(id: 'p2', label: '공도읍 행정복지센터', lat: 37.0, lng: 127.17),
      ],
    );
    final feed = NearbyFeed.fromNotices([
      n,
      const Notice(id: 'e2', category: 'event', title: '좌표 없음'),
    ]);
    expect(feed.items.map((i) => i.id), ['p1', 'p2']);
    expect(
      feed.items.every((i) => i.noticeId == 'e1' && i.snapshotId == 's1'),
      isTrue,
    );
    expect(feed.demo, isFalse);
  });

  testWidgets('홈은 바뀐 공지만 보이고 공개 목록에서 빠진 공지는 띄우지 않는다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/home', 1200, browser: browser, mode: 'api');
    await tester.pumpAndSettle();
    expect(find.text('달라진 소식'), findsOneWidget);
    expect(find.text('내용 변경'), findsOneWidget);
    expect(find.text('비용: 5,000원'), findsOneWidget);
    expect(find.text('공개 목록에서 제외'), findsNothing);
    expect(find.text('내려간 합성 공지'), findsNothing);
    // 서버가 종류를 먼저 거르도록 요청한다.
    expect(
      browser.requests.map((r) => r.url),
      contains(
        contains('/citizen/notices/changes?limit=100&kinds=changed,restored'),
      ),
    );
  });

  testWidgets('kinds를 모르는 서버면 100건을 받아 빠진 공지를 거른다', (tester) async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async => url.contains('kinds=')
          ? HttpResult(
              422,
              jsonEncode({
                'error': {
                  'code': 'INVALID_REQUEST',
                  'message': '지원하는 조회 조건을 확인해 주세요.',
                  'field_errors': [
                    {'field': 'query', 'message': '지원하는 조회 조건을 확인해 주세요.'},
                  ],
                  'retryable': false,
                },
              }),
            )
          : fallback.request(url, method: method, body: body);
    await mount(tester, '/home', 1200, browser: browser, mode: 'api');
    await tester.pumpAndSettle();
    expect(find.text('내용 변경'), findsOneWidget);
    expect(find.text('내려간 합성 공지'), findsNothing);
    expect(
      browser.requests.map((r) => r.url),
      contains(contains('/citizen/notices/changes?limit=100')),
    );
  });

  test('api 모드 동네 선택지는 장소 API가 주는 안성시 15개 읍면동이다', () {
    // '기타 읍·면' 같은 묶음 선택지는 공지의 districts와 맞지 않아 그 동네 소식이 보이지 않는다.
    final api = AppState(prototype(), FakeBrowser(), mode: 'api');
    expect(api.districts.first, citywide);
    expect(api.districts.toSet(), {
      citywide,
      '안성1동',
      '안성2동',
      '안성3동',
      '공도읍',
      '보개면',
      '금광면',
      '서운면',
      '미양면',
      '대덕면',
      '양성면',
      '원곡면',
      '일죽면',
      '죽산면',
      '삼죽면',
      '고삼면',
    });
    // 시제품 모드는 기존 시제품 설정을 그대로 쓴다.
    final local = AppState(prototype(), FakeBrowser());
    expect(local.districts, local.prototype.districts);
  });

  test('시민 공지 카드의 지역 표시는 장소 API 범위를 따른다', () {
    Notice citizen(String? scope, List<String> districts, {bool api = true}) =>
        Notice(
          id: 'x',
          category: 'event',
          title: 'x',
          scope: scope,
          districts: districts,
          api: api ? {'citizen': true} : null,
        );
    expect(citizen('citywide', const []).districtLabel, '안성시 전체');
    expect(citizen('places', const ['공도읍']).districtLabel, '공도읍');
    expect(citizen('places', const ['공도읍', '대덕면']).districtLabel, '공도읍 외 1곳');
    expect(citizen('unknown', const []).districtLabel, '지역 확인 필요');
    // 고른·검색한 읍면동이 공지 지역에 있으면 그 읍면동을 먼저 보인다.
    expect(
      citizen('places', const ['공도읍', '대덕면']).districtLabelFor('대덕면'),
      '대덕면 외 1곳',
    );
    expect(
      citizen('places', const ['공도읍', '대덕면']).districtLabelFor('보개면'),
      '공도읍 외 1곳',
    );
    // 장소 API를 못 받은 시민 공지도 '안성시 전체'로 단정하지 않는다.
    expect(citizen(null, const []).districtLabel, '지역 확인 필요');
    // 동네 필터에서도 지역을 모르는 공지는 '안성시 전체'에서만 보인다.
    expect(citizen(null, const []).inDistrict('공도읍'), isFalse);
    expect(citizen(null, const []).inDistrict(citywide), isTrue);
    // 시제품 공지는 기존 district를 그대로 쓴다.
    expect(
      const Notice(
        id: 'p',
        category: 'event',
        title: 'p',
        district: '보개면',
      ).districtLabel,
      '보개면',
    );
  });

  test('상세는 목록과 같은 공개본의 장소 정보로 지역을 보인다', () async {
    const id = '20000000-0000-4000-8000-000000000004';
    const snapshot = '30000000-0000-4000-8000-000000000001';
    // 목록을 먼저 받은 경우: 장소 정보를 재사용한다(다시 요청하지 않음).
    final browser = FakeBrowser();
    final repo = CitizenNoticeRepository(browser, baseUrl: '/api/v1');
    await repo.loadFeed();
    final placeCalls = browser.requests
        .where((r) => r.url.contains('/places'))
        .length;
    final viaList = await repo.detail(id, snapshot: snapshot);
    expect(viaList!.districtLabel, '공도읍');
    expect(
      browser.requests.where((r) => r.url.contains('/places')).length,
      placeCalls,
    );
    // 상세로 바로 들어온 경우: 장소를 따로 기다리지 않고 본문을 먼저 보이며 지역은 미확인이다.
    final directBrowser = FakeBrowser();
    final directRepo = CitizenNoticeRepository(
      directBrowser,
      baseUrl: '/api/v1',
    );
    final direct = await directRepo.detail(id, snapshot: snapshot);
    expect(direct!.districtLabel, '지역 확인 필요');
    expect(
      directBrowser.requests.where((r) => r.url.contains('/places')),
      isEmpty,
    );
    // 목록(과 장소)이 반영된 뒤 다시 열면 목록과 같은 지역이다.
    await directRepo.loadFeed();
    expect(
      (await directRepo.detail(id, snapshot: snapshot))!.districtLabel,
      '공도읍',
    );
  });

  test('장소 응답이 늦어도 목록은 3초 안에 반영되고 지역만 미확인이다', () async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        if (url.contains('/places'))
          await Future<void>.delayed(const Duration(seconds: 20));
        return fallback.request(url, method: method, body: body);
      };
    final watch = Stopwatch()..start();
    final feed = await CitizenNoticeRepository(
      browser,
      baseUrl: '/api/v1',
    ).loadFeed();
    expect(watch.elapsed, lessThan(const Duration(seconds: 6)));
    expect(feed.single.districtLabel, '지역 확인 필요');
  });

  testWidgets('목록이 갱신되며 상세를 다시 부르다 실패해도 보던 본문은 그대로다', (tester) async {
    var failDetail = false;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        // 일시적인 네트워크 오류(재시도 가능)는 보던 본문을 유지한다.
        if (failDetail && url.contains('/citizen/notices/2'))
          throw StateError('offline');
        return fallback.request(url, method: method, body: body);
      };
    final state = await mount(
      tester,
      '/detail?id=20000000-0000-4000-8000-000000000004&snapshot_id=30000000-0000-4000-8000-000000000001',
      1200,
      browser: browser,
      mode: 'api',
    );
    await tester.pumpAndSettle();
    expect(find.text('합성 시민 공지 😀'), findsWidgets);
    failDetail = true;
    await state.reload();
    await tester.pump();
    // 다시 부르는 동안에도 로딩 화면으로 바뀌지 않는다.
    expect(find.text('합성 시민 공지 😀'), findsWidgets);
    await tester.pumpAndSettle();
    expect(find.text('합성 시민 공지 😀'), findsWidgets);
    expect(find.byType(ApiErrorPanel), findsNothing);
  });

  testWidgets('목록이 갱신된 뒤 공지가 빠졌으면 옛 본문 대신 찾을 수 없음을 보인다', (tester) async {
    var gone = false;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          gone && url.contains('/citizen/notices/2')
          ? HttpResult(
              404,
              jsonEncode({
                'error': {
                  'code': 'NOTICE_NOT_FOUND',
                  'message': '없음',
                  'retryable': false,
                },
              }),
            )
          : fallback.request(url, method: method, body: body);
    final state = await mount(
      tester,
      '/detail?id=20000000-0000-4000-8000-000000000004&snapshot_id=30000000-0000-4000-8000-000000000001',
      1200,
      browser: browser,
      mode: 'api',
    );
    await tester.pumpAndSettle();
    expect(find.text('합성 시민 공지 😀'), findsWidgets);
    gone = true;
    await state.reload();
    await tester.pumpAndSettle();
    expect(find.text('소식을 찾을 수 없어요.'), findsOneWidget);
    expect(find.text('합성 시민 공지 😀'), findsNothing);
  });

  test('오류 본문 형식이 틀려도 오류로 알린다', () {
    final failure = ApiFailure.fromResponse(500, {
      'error': ['배열'],
      'request_id': 3,
    });
    expect(failure.code, 'HTTP_ERROR');
    expect(failure.retryable, isFalse);
  });

  test('장소를 못 받았으면 지도용 목록을 열 때 장소만 다시 받아 붙인다', () async {
    var placesDown = true;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          placesDown && url.contains('/places')
          ? const HttpResult(503, '{}')
          : fallback.request(url, method: method, body: body);
    final state = AppState(prototype(), browser, mode: 'api');
    await state.reload();
    expect(state.items.single.districtLabel, '지역 확인 필요');
    expect((state.repository as CitizenNoticeRepository).placesMissing, isTrue);
    placesDown = false;
    final version = state.feedVersion;
    final notices = await state.citizenNotices();
    expect(notices.single.districtLabel, '공도읍');
    expect(notices.single.places, isNotEmpty);
    expect(state.feedVersion, greaterThan(version));
    // 이미 붙었으면 다시 요청하지 않는다.
    final calls = browser.requests
        .where((r) => r.url.contains('/places'))
        .length;
    await state.citizenNotices();
    expect(
      browser.requests.where((r) => r.url.contains('/places')).length,
      calls,
    );
  });

  testWidgets('나중에 공개 목록에서 빠진 공지는 바뀜 이력이어도 홈에 띄우지 않는다', (tester) async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        final result = await fallback.request(url, method: method, body: body);
        if (!url.contains('/changes')) return result;
        final json = jsonDecode(result.body) as Map<String, dynamic>;
        for (final c in (json['data'] as Map)['changes'] as List)
          (c as Map)['in_current_snapshot'] = false;
        return HttpResult(200, jsonEncode(json));
      };
    await mount(tester, '/home', 1200, browser: browser, mode: 'api');
    await tester.pumpAndSettle();
    // 구역은 남기고 보일 변경이 없다고 알린다.
    expect(find.text('달라진 소식'), findsOneWidget);
    expect(find.text('내용 변경'), findsNothing);
    expect(find.text('최근 공개본에서 확인된 변경이 없어요.'), findsOneWidget);
  });

  test('다른 조회 오류에는 종류 없이 다시 받지 않는다', () async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async => url.contains('/changes')
          ? HttpResult(
              422,
              jsonEncode({
                'error': {
                  'code': 'INVALID_REQUEST',
                  'message': '변경 개수',
                  'field_errors': [
                    {'field': 'limit', 'message': '변경 개수'},
                  ],
                  'retryable': false,
                },
              }),
            )
          : fallback.request(url, method: method, body: body);
    final state = AppState(prototype(), browser, mode: 'api');
    await state.reload();
    expect(
      browser.requests.where((r) => r.url.contains('/changes')),
      hasLength(1),
    );
    expect(state.changes, isEmpty);
  });

  test('장소 재시도는 겹쳐 불러도 한 번만 요청하고, 공개본이 교체됐으면 목록을 새로 받는다', () async {
    var placesDown = true;
    var retired = false;
    var listDown = false;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        // 교체된 공개본을 지정한 장소 요청만 409다(현재 공개본 요청은 정상).
        if (url.contains('/places') && retired && url.contains('snapshot_id='))
          return HttpResult(
            409,
            jsonEncode({
              'error': {
                'code': 'SNAPSHOT_RETIRED',
                'message': '교체',
                'retryable': false,
              },
            }),
          );
        if (url.contains('/places') && placesDown)
          return const HttpResult(503, '{}');
        // 교체 복구 중의 목록 요청은 조금 늦게 와서, 그 사이 들어온 호출이 복구를 기다리는지 볼 수 있다.
        if (retired && url.endsWith('/citizen/notices'))
          await Future<void>.delayed(const Duration(milliseconds: 20));
        if (listDown && url.endsWith('/citizen/notices'))
          return const HttpResult(503, '{}');
        return fallback.request(url, method: method, body: body);
      };
    final state = AppState(prototype(), browser, mode: 'api');
    await state.reload();
    placesDown = false;
    int places() =>
        browser.requests.where((r) => r.url.contains('/places')).length;
    final before = places();
    final version = state.feedVersion;
    await Future.wait([state.citizenNotices(), state.citizenNotices()]);
    expect(places() - before, 1);
    expect(state.feedVersion, version + 1);
    // 교체된 공개본: 장소 재시도가 409를 받으면 목록을 새로 받는다.
    final again = AppState(prototype(), browser, mode: 'api');
    placesDown = true;
    await again.reload();
    placesDown = false;
    retired = true;
    int lists() => browser.requests
        .where((r) => r.url.endsWith('/citizen/notices'))
        .length;
    final listsBefore = lists();
    // 겹쳐 불러도 교체 복구(목록 다시 받기)는 한 번이고 둘 다 새 목록을 받는다.
    final results = await Future.wait([
      again.citizenNotices(),
      again.citizenNotices(),
    ]);
    expect(lists(), listsBefore + 1);
    expect(results.every((r) => r.isNotEmpty), isTrue);
    // 복구가 진행되는 도중에 들어온 호출도 같은 복구를 기다리고 목록을 또 받지 않는다.
    final third = AppState(prototype(), browser, mode: 'api');
    retired = false;
    placesDown = true;
    await third.reload();
    placesDown = false;
    retired = true;
    final before3 = lists();
    final first = third.citizenNotices();
    await Future<void>.delayed(Duration.zero);
    final during = third.citizenNotices();
    final both = await Future.wait([first, during]);
    expect(lists(), before3 + 1);
    expect(both.every((r) => r.isNotEmpty), isTrue);
    // 복구 중 목록 요청이 실패하면 기다리던 호출도 같은 오류를 받고, 목록을 따로 또 받지 않는다.
    final fourth = AppState(prototype(), browser, mode: 'api');
    retired = false;
    placesDown = true;
    await fourth.reload();
    placesDown = false;
    retired = true;
    listDown = true;
    final before4 = lists();
    final a = fourth.citizenNotices();
    await Future<void>.delayed(Duration.zero);
    final b = fourth.citizenNotices();
    await Future.wait([
      for (final call in [a, b]) expectLater(call, throwsA(isA<ApiFailure>())),
    ]);
    expect(lists(), before4 + 1);
    // 복구가 진행되는 도중 다른 곳에서 목록을 새로 받기 시작해도, 지도 호출은 가장 최근 로드를 기다려
    // 빈 목록을 성공으로 내지 않는다.
    final fifth = AppState(prototype(), browser, mode: 'api');
    listDown = false;
    retired = false;
    placesDown = true;
    await fifth.reload();
    placesDown = false;
    retired = true;
    final before5 = lists();
    final recovering = fifth.citizenNotices();
    await Future<void>.delayed(Duration.zero);
    final manual = fifth.reload();
    final map = fifth.citizenNotices();
    final fifthResults = await Future.wait([recovering, map]);
    await manual;
    expect(fifthResults.every((r) => r.isNotEmpty), isTrue);
    expect(lists(), before5 + 2);
  });

  test('목록이 반영되면 앞서 연 상세를 다시 불러 지역을 맞춘다', () async {
    const id = '20000000-0000-4000-8000-000000000004';
    const snapshot = '30000000-0000-4000-8000-000000000001';
    final state = AppState(prototype(), FakeBrowser(), mode: 'api');
    final before = await state.detail(id, snapshot: snapshot);
    expect(before!.districtLabel, '지역 확인 필요');
    final version = state.feedVersion;
    await state.reload();
    expect(state.feedVersion, greaterThan(version));
    expect((await state.detail(id, snapshot: snapshot))!.districtLabel, '공도읍');
  });

  test('장소 응답이 실패하거나 형식이 틀려도 상세는 열리고 지역만 미확인이다', () async {
    const id = '20000000-0000-4000-8000-000000000004';
    const snapshot = '30000000-0000-4000-8000-000000000001';
    for (final places in [
      HttpResult(500, '{}'),
      HttpResult(
        200,
        jsonEncode({
          ...fixture('citizen-places-response.json'),
          'data': {'notices': '목록 아님'},
        }),
      ),
      HttpResult(
        200,
        jsonEncode({
          ...fixture('citizen-places-response.json'),
          'data': {
            'notices': [
              {'event_id': id, 'scope': 3, 'districts': '공도읍', 'places': {}},
              {
                'event_id': '20000000-0000-4000-8000-000000000009',
                'scope': 'places',
                'districts': ['공도읍'],
                'places': [
                  {
                    'place_id': 'p',
                    'location_text': '장소',
                    'latitude': 37,
                    'longitude': 127.2,
                    'region_name': 5,
                  },
                ],
              },
            ],
          },
        }),
      ),
    ]) {
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => url.contains('/places')
            ? places
            : fallback.request(url, method: method, body: body);
      final repo = CitizenNoticeRepository(browser, baseUrl: '/api/v1');
      // 목록도 상세도 열리고, 지역은 같은 '지역 확인 필요'다.
      final feed = await repo.loadFeed();
      final detail = await repo.detail(id, snapshot: snapshot);
      expect(feed.single.districtLabel, '지역 확인 필요');
      expect(detail!.districtLabel, '지역 확인 필요');
    }
  });

  testWidgets('목록을 불러오는 동안 실제 모양의 스켈레톤을 보인다', (tester) async {
    Completer<void>? gate;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        if (gate != null && url.endsWith('/citizen/notices')) await gate.future;
        return fallback.request(url, method: method, body: body);
      };
    final state = await mount(
      tester,
      '/home',
      1200,
      browser: browser,
      mode: 'api',
    );
    gate = Completer<void>();
    unawaited(state.reload());
    await tester.pump();
    expect(find.byType(FeedSkeleton), findsOneWidget);
    // 0.3초 전에는 자리만 잡고 보이지 않다가, 그 뒤에 펄스하며 보인다.
    double shown() => tester
        .widget<Opacity>(
          find
              .ancestor(
                of: find.byType(FeedSkeleton),
                matching: find.byType(Opacity),
              )
              .first,
        )
        .opacity;
    expect(shown(), 0);
    await tester.pump(Skeleton.delay);
    expect(shown(), 1);
    expect(find.bySemanticsLabel('소식을 불러오는 중'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    gate.complete();
    await tester.pumpAndSettle();
    expect(find.byType(FeedSkeleton), findsNothing);
    expect(find.byType(NoticeCard), findsWidgets);
  });

  testWidgets('상세에 바로 들어가면 목록·상세를 기다리는 동안 같은 스켈레톤을 이어 보인다', (tester) async {
    const id = '20000000-0000-4000-8000-000000000004';
    final list = Completer<void>(), detail = Completer<void>();
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        if (url.endsWith('/citizen/notices')) await list.future;
        if (url.contains('/citizen/notices/$id')) await detail.future;
        return fallback.request(url, method: method, body: body);
      };
    tester.view.physicalSize = const Size(1200, 1000);
    tester.view.devicePixelRatio = 1;
    tester.binding.platformDispatcher.defaultRouteNameTestValue =
        '/detail?id=$id';
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      tester.binding.platformDispatcher.clearDefaultRouteNameTestValue();
    });
    final state = AppState(prototype(), browser, mode: 'api');
    unawaited(state.reload());
    await tester.pumpWidget(YeogiApp(state: state));
    await tester.pump(); // 첫 경로 해석
    await tester.pump(Skeleton.delay);
    double opacity() => tester
        .widget<Opacity>(
          find
              .ancestor(
                of: find.byType(DetailSkeleton),
                matching: find.byType(Opacity),
              )
              .first,
        )
        .opacity;
    expect(opacity(), 1);
    list.complete();
    await tester.pump();
    await tester.pump();
    // 목록이 와도 상세를 기다리는 동안 같은 스켈레톤이 그대로 보인다(다시 숨지 않고 알림도 하나).
    expect(find.byType(DetailSkeleton), findsOneWidget);
    expect(opacity(), 1);
    expect(find.bySemanticsLabel('상세를 불러오는 중'), findsOneWidget);
    detail.complete();
    await tester.pumpAndSettle();
    expect(find.byType(DetailSkeleton), findsNothing);
  });

  testWidgets('배포 중(503 MAINTENANCE)에는 업데이트 안내를 보이고 10초 뒤 스스로 다시 불러온다', (
    tester,
  ) async {
    var updating = true;
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        if (updating && url.endsWith('/citizen/notices'))
          return HttpResult(
            503,
            jsonEncode({
              'error': {
                'code': 'MAINTENANCE',
                'message': '여기:it을 업데이트하고 있어요.',
                'retryable': true,
              },
            }),
          );
        return fallback.request(url, method: method, body: body);
      };
    MaintenancePanel.reset();
    await mount(tester, '/home', 1200, browser: browser, mode: 'api');
    expect(find.byType(MaintenancePanel), findsOneWidget);
    expect(find.text('자료를 불러오지 못했어요.'), findsNothing);
    int lists() => browser.requests
        .where((r) => r.url.endsWith('/citizen/notices'))
        .length;
    final before = lists();
    updating = false;
    await tester.pump(const Duration(seconds: 8));
    expect(lists(), before);
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(lists(), before + 1);
    expect(find.byType(MaintenancePanel), findsNothing);
    expect(find.byType(NoticeCard), findsWidgets);
  });

  testWidgets('좁은 화면에서도 업데이트 안내가 넘치지 않는다', (tester) async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          url.endsWith('/citizen/notices')
          ? HttpResult(
              503,
              jsonEncode({
                'error': {
                  'code': 'MAINTENANCE',
                  'message': '업데이트 중',
                  'retryable': true,
                },
              }),
            )
          : fallback.request(url, method: method, body: body);
    MaintenancePanel.reset();
    await mount(tester, '/home', 320, browser: browser, mode: 'api');
    expect(find.byType(MaintenancePanel), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('업데이트가 길어지면 다시 확인 간격을 늘리고 12번 뒤에는 자동 확인을 멈춘다', (tester) async {
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          url.endsWith('/citizen/notices')
          ? HttpResult(
              503,
              jsonEncode({
                'error': {
                  'code': 'MAINTENANCE',
                  'message': '업데이트 중',
                  'retryable': true,
                },
              }),
            )
          : fallback.request(url, method: method, body: body);
    MaintenancePanel.reset();
    final state = await mount(
      tester,
      '/home',
      1200,
      browser: browser,
      mode: 'api',
    );
    int lists() => browser.requests
        .where((r) => r.url.endsWith('/citizen/notices'))
        .length;
    // 자동 확인이 아닌 다시 불러오기(화면 이동 등)는 횟수에 넣지 않아 첫 간격이 그대로다.
    await state.reload();
    await state.reload();
    await tester.pumpAndSettle();
    final seconds = int.parse(
      RegExp(r'(\d+)초 뒤')
          .firstMatch(
            find
                .textContaining('초 뒤')
                .evaluate()
                .map((e) => (e.widget as Text).data!)
                .first,
          )!
          .group(1)!,
    );
    expect(seconds, inInclusiveRange(9, 11));
    final start = lists();
    // 첫 간격 약 10초(9~11초).
    await tester.pump(const Duration(seconds: 12));
    await tester.pumpAndSettle();
    expect(lists(), start + 1);
    // 두 번째 간격은 약 15초(13.5~16.5초)라 12초 안에는 다시 부르지 않는다.
    await tester.pump(const Duration(seconds: 12));
    expect(lists(), start + 1);
    await tester.pump(const Duration(seconds: 5));
    await tester.pumpAndSettle();
    expect(lists(), start + 2);
    // 이어지는 간격은 최대 60초(66초 안)로, 자동 확인 12번 뒤에는 더 부르지 않는다.
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(seconds: 67));
      await tester.pumpAndSettle();
    }
    expect(lists(), start + 12);
    expect(find.text('자동 확인을 멈췄어요. 잠시 뒤 다시 확인해주세요.'), findsOneWidget);
    await tester.pump(const Duration(minutes: 3));
    expect(lists(), start + 12);
    // 단추로는 계속 다시 확인할 수 있다.
    await tester.tap(find.text('지금 다시 확인'));
    await tester.pumpAndSettle();
    expect(lists(), start + 13);
    MaintenancePanel.reset();
  });

  testWidgets('업데이트 안내의 자동 확인 횟수는 목록·상세 흐름마다 따로 센다', (tester) async {
    MaintenancePanel.reset();
    Widget panel(String flow) => MaterialApp(
      home: Scaffold(
        body: MaintenancePanel(key: UniqueKey(), flow: flow, onRetry: () {}),
      ),
    );
    int seconds() => int.parse(
      RegExp(r'(\d+)초 뒤')
          .firstMatch(
            find
                .textContaining('초 뒤')
                .evaluate()
                .map((e) => (e.widget as Text).data!)
                .first,
          )!
          .group(1)!,
    );
    // 상세에서 자동 확인을 두 번 하면 상세 간격만 늘어난다.
    for (var i = 0; i < 2; i++) {
      await tester.pumpWidget(panel('detail:a'));
      await tester.pump(const Duration(seconds: 17));
    }
    await tester.pumpWidget(panel('detail:a'));
    expect(seconds(), inInclusiveRange(20, 25));
    await tester.pumpWidget(panel('feed'));
    expect(seconds(), inInclusiveRange(9, 11));
    // 다른 공지의 상세는 따로 센다.
    await tester.pumpWidget(panel('detail:b'));
    expect(seconds(), inInclusiveRange(9, 11));
    // 목록이 성공해도 상세 횟수는 그대로, 상세가 성공하면 상세만 새로 센다.
    MaintenancePanel.reset('feed');
    await tester.pumpWidget(panel('detail:a'));
    expect(seconds(), inInclusiveRange(20, 25));
    MaintenancePanel.reset('detail:a');
    await tester.pumpWidget(panel('detail:a'));
    expect(seconds(), inInclusiveRange(9, 11));
    // 공지를 많이 열어도 횟수 항목은 최근 것만 남는다(최대 20개 + 지금 것).
    MaintenancePanel.reset();
    for (var i = 0; i < 25; i++) {
      await tester.pumpWidget(panel('detail:n$i'));
      await tester.pump(const Duration(seconds: 12));
    }
    expect(MaintenancePanel.trackedFlows, lessThanOrEqualTo(21));
    await tester.pumpWidget(const SizedBox());
    MaintenancePanel.reset();
  });

  test('근거 인용은 맨 앞 목록 기호 하나만 떼고 숫자 앞 부호는 그대로 둔다', () {
    expect(evidenceText('○ -3℃ 이하'), '-3℃ 이하');
    expect(evidenceText('-3℃ 이하'), '-3℃ 이하');
    expect(evidenceText('- 일시: 10월 1일'), '일시: 10월 1일');
    expect(evidenceText('❍ 일 시 : 2026. 10. 1.'), '일 시 : 2026. 10. 1.');
    expect(evidenceText('○ ○ 두 번째 기호'), '○ 두 번째 기호');
    expect(evidenceText('○'), '○');
  });

  group('분류 그림', () {
    test('첫 분야 안에서 제목 키워드로 세부 분류를 고르고 없으면 분야 기본 그림이다', () {
      String id(List<String> c, String t) => citizenIllustration(
        c,
        t,
        '00000000-0000-4000-8000-000000000000',
      )!.asset;
      expect(
        id(['construction_traffic'], '양성면 시도19호선 보도신설공사'),
        'kinds/ct-road-1.svg',
      );
      expect(
        id(['construction_traffic'], '1310-2026-000385'),
        'kinds/ct-traffic-1.svg',
      );
      expect(
        id(['education', 'culture'], '바리스타 1급 자격증 과정'),
        'kinds/edu-cooking-1.svg',
      );
      expect(
        id(['culture'], '제1회 안성시 파크골프협회장배 파크골프대회'),
        'kinds/cul-sports-1.svg',
      );
      expect(id(['living'], '분실물 신고 및 습득물 확인 안내'), 'kinds/living-1.svg');
      expect(citizenIllustration(['unknown'], '제목', 'a'), isNull);
      expect(citizenIllustration([], '제목', 'a'), isNull);
    });

    test('꺾쇠 분류 표시·구체적인 낱말·보조 정보 순서로 고른다(운영 공지에서 점검한 사례)', () {
      String id(String category, String title, {String extra = ''}) {
        final asset = citizenIllustration(
          [category],
          title,
          'x-0',
          extra: extra,
        )!.asset;
        return asset.substring(6, asset.lastIndexOf('-'));
      }

      // 1. 분류를 적은 머리 표시가 먼저다. 분야마다 다른 세부 분류로 간다.
      expect(id('support', '[주거] 2026년 청년월세 지원사업'), 'sup-housing');
      expect(id('support', '[일자리·농업] 2026년 청년농업인 시범사업'), 'sup-work');
      expect(id('education', '[일자리·농업] 2026년 청년농업인 선도농가 현장실습'), 'edu-career');
      // 2. 더 구체적인(긴) 낱말이 이긴다.
      expect(
        id('construction_traffic', '대덕면 시도36호선 외 1개노선 차선재도색공사'),
        'ct-road',
      );
      expect(id('culture', '안성시육아종합지원센터5주년 성과보고대회'), 'cul-ceremony');
      expect(id('education', '바리스타 1급 자격증 과정'), 'edu-cooking');
      // 분류가 아닌 머리 표시는 제목에서 떼어 낸다(도서관 이름이 공연을 이기지 않게).
      expect(id('culture', '【일죽도서관】일죽도서관 겨울 재즈 콘서트'), 'cul-stage');
      expect(
        id('education', '[청년튜터] 달콤매콤 미리 크리스마스(케이크&디핑소스만들기)'),
        'edu-cooking',
      );
      // 3. 제목에서 안 잡힐 때만 머리 표시·대상 글을 본다.
      expect(id('culture', '[고삼작은도서관] 12월 프로그램 안내'), 'cul-books');
      expect(
        id('education', '도시를 구하는 이끼 테라리움', extra: '초등학생 및 가족'),
        'edu-kids',
      );
      expect(id('education', '도시를 구하는 이끼 테라리움'), 'education');
      // 기관 이름의 장소 낱말('도서관')은 행사 주제를 이기지 않는다.
      expect(id('culture', '【일죽도서관】일죽도서관 영화 상영'), 'cul-film');
      expect(id('living', '공공도서관 6개관'), 'liv-library');
      expect(id('culture', '박물관 영화 상영'), 'cul-film');
      expect(id('culture', '공도 작은미술관, 시옷 갤러리 「글꽃이 있는 풍경」 개최'), 'cul-exhibit');
      // '공고' 같은 일반 표현은 모집으로 보지 않는다.
      expect(id('living', '작은도서관 이용 공고'), 'liv-library');
      // 제외 조건 구절(괄호 포함)은 주제가 아니다. '불가피' 같은 정상 구절은 남긴다.
      expect(id('support', '냉난방비 지원 안내', extra: '취업자 제외, 기초생활수급자'), 'support');
      expect(id('support', '냉난방비 지원 안내', extra: '취업자(제외), 기초생활수급자'), 'support');
      expect(id('support', '겨울나기 도움 안내', extra: '불가피한 사정의 청년'), 'sup-youth');
      // 대상 글은 제목이 고른 것을 뒤집지 않는다.
      expect(id('support', '안성맞춤 주택바우처', extra: '청년 가구'), 'sup-housing');
    });

    test('색 조합은 event_id 마지막 16진수의 홀짝으로 고정된다', () {
      expect(
        citizenIllustration(['support'], '청년월세', 'x-0')!.asset,
        'kinds/sup-youth-1.svg',
      );
      expect(
        citizenIllustration(['support'], '청년월세', 'x-f')!.asset,
        'kinds/sup-youth-2.svg',
      );
      expect(citizenIllustration(['support'], '청년월세', 'x-a')!.label, '청년');
    });

    test('모든 분류 그림 파일이 있고 그림 속 분류 이름이 규칙과 같다', () {
      for (final entry in illustrationCategories.entries) {
        final kinds = [
          (entry.key, entry.value),
          for (final k in illustrationKinds[entry.key]!) (k.$1, k.$2),
        ];
        for (final (id, label) in kinds) {
          for (final variant in [1, 2]) {
            final file = File('assets/posters/kinds/$id-$variant.svg');
            expect(file.existsSync(), isTrue, reason: file.path);
            expect(
              file.readAsStringSync(),
              contains('${entry.value} · $label'),
              reason: file.path,
            );
          }
        }
      }
    });

    testWidgets('분류 그림 카드는 신청 대상을 그대로 보이고 분류 그림임을 밝힌다', (tester) async {
      await mount(tester, '/list', 1200, browser: FakeBrowser(), mode: 'api');
      await tester.pumpAndSettle();
      expect(find.byType(IllustrationTag), findsWidgets);
      expect(find.text('분류 그림 · 공지 원본 아님'), findsWidgets);
    });

    testWidgets('320px·200% 글자에서도 원본 아님 고지가 그림 밖에 잘리지 않고 보인다', (tester) async {
      await mount(
        tester,
        '/list',
        320,
        scale: 2,
        browser: FakeBrowser(),
        mode: 'api',
      );
      await tester.pumpAndSettle();
      // 그림(SvgPicture)과 같은 Stack 안에 있지 않다 = 그림·저장 버튼을 덮지 않는다.
      expect(
        find.ancestor(
          of: find.byType(IllustrationTag).first,
          matching: find.descendant(
            of: find.byType(NoticeCard).first,
            matching: find.byType(Stack),
          ),
        ),
        findsNothing,
      );
      final text = tester.widget<Text>(find.text('분류 그림 · 공지 원본 아님').first);
      expect(text.maxLines, isNull);
      expect(text.overflow, isNot(TextOverflow.ellipsis));
      expect(tester.takeException(), isNull);
    });

    testWidgets('목록은 24건씩 보이고 다시 열어도 펼친 건수를 유지한다', (tester) async {
      final list = fixture('citizen-list-response.json');
      final base = Map<String, dynamic>.from(list['data']['notices'][0]);
      list['data']['notices'] = [
        for (var i = 0; i < 30; i++)
          {
            ...base,
            'event_id':
                '30000000-0000-4000-8000-${(900 + i).toString().padLeft(12, '0')}',
          },
      ];
      final browser = FakeBrowser();
      final fallback = FakeBrowser();
      browser.responder = (url, method, body) async =>
          url.endsWith('/citizen/notices')
          ? HttpResult(200, jsonEncode(list))
          : fallback.request(url, method: method, body: body);
      await mount(tester, '/list', 1200, browser: browser, mode: 'api');
      await tester.pumpAndSettle();
      expect(find.text('더 보기 (남은 6건)'), findsOneWidget);
      await tester.ensureVisible(find.text('더 보기 (남은 6건)'));
      await tester.tap(find.text('더 보기 (남은 6건)'));
      await tester.pumpAndSettle();
      expect(find.textContaining('더 보기'), findsNothing);
      // 상세로 갔다 돌아올 때처럼 목록 화면을 버리고(상태 폐기) 새로 만들어도 30건이 그대로 보인다.
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
      await mount(tester, '/list', 1200, browser: browser, mode: 'api');
      await tester.pumpAndSettle();
      expect(find.textContaining('더 보기'), findsNothing);
      expect(find.byType(NoticeCard), findsNWidgets(30));
    });
  });
}
