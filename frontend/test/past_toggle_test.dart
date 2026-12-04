import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/list_page.dart';

import 'citizen_api_test.dart' show listNotice;
import 'screens_test.dart' show mount, tapText;
import 'support.dart';

// 시험의 오늘은 2026-11-15(한국 시각, flutter_test_config.dart)다.
const gongdoPast = '20000000-0000-4000-8000-000000000004';
const notices = [
  // (id 끝자리, 제목, 진행 일정, 신청 기간, 읍면동(null이면 안성시 전체))
  ('0101', '진행 예정 강좌', '2026-12-01~2026-12-02', null, null),
  ('0004', '끝난 공도읍 행사', '2026-11-01~2026-11-10', null, '공도읍'),
  ('0103', '끝난 대덕면 행사', '2026-11-03', null, '대덕면'),
  ('0104', '신청 끝난 모집', null, '2026-11-01~2026-11-14', null),
  ('0105', '신청 중인 모집', null, '2026-11-10~2026-11-20', null),
  ('0106', '매주 열리는 모임', '매주 화요일 오전 10시', null, null),
  ('0107', '날짜 미상 안내', null, null, null),
  ('0108', '오늘 끝나는 행사', '2026-11-15', null, null),
];
const pastTitles = {'끝난 공도읍 행사', '끝난 대덕면 행사', '신청 끝난 모집'};

Map<String, dynamic> fact(String? value) => value == null
    ? {
        'value': null,
        'knowledge': 'not_stated',
        'evidence_ids': [],
        'reason': '미기재',
      }
    : {
        'value': value,
        'knowledge': 'known',
        'evidence_ids': ['body-quote'],
        'reason': null,
      };

/// 위 공지 8건과 그 장소를 돌려주는 시민 API. 나머지(상세·변경)는 기본 시험 자료다.
FakeBrowser pastBrowser() {
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final json = fixture('citizen-list-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, title, schedule, application, _) in notices)
            listNotice()
              ..['event_id'] = '20000000-0000-4000-8000-00000000$id'
              ..['title'] = title
              ..['occurrences'] = fact(schedule)
              ..['application_period'] = fact(application),
        ];
        return HttpResult(200, jsonEncode(json));
      }
      if (url.contains('/citizen/notices/places')) {
        final json = fixture('citizen-places-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, _, _, _, district) in notices)
            {
              'event_id': '20000000-0000-4000-8000-00000000$id',
              'scope': district == null ? 'citywide' : 'places',
              'districts': [?district],
              'places': [],
            },
        ];
        return HttpResult(200, jsonEncode(json));
      }
      return fallback.request(url, method: method, body: body);
    };
}

List<String> cardTitles(WidgetTester tester) => tester
    .widgetList<NoticeCard>(find.byType(NoticeCard))
    .map((c) => c.notice.title)
    .toList();

Set<String> pastBadges(WidgetTester tester) => tester
    .widgetList<NoticeBadge>(find.byType(NoticeBadge))
    .where((b) => b.past)
    .map((b) => b.notice.title)
    .toSet();

Finder toggle() =>
    find.byWidgetPredicate((w) => w is UiButton && w.label == '지난 소식 포함');

NoticeQuery listQuery(WidgetTester tester) =>
    tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query;

Future<void> tapToggle(WidgetTester tester) async {
  await tester.ensureVisible(toggle());
  await tester.tap(toggle());
  await tester.pumpAndSettle();
}

void main() {
  test('지난 소식은 판정된 공지만 고르고 취소된 공지와 시제품 자료는 넣지 않는다', () {
    final state = AppState(prototype(), FakeBrowser(), mode: 'api')
      ..items = [
        Notice(
          id: 'past',
          category: 'event',
          title: '끝남',
          lastDate: DateTime.utc(2026, 11, 14),
        ),
        Notice(
          id: 'cancelled',
          category: 'event',
          title: '취소',
          lastDate: DateTime.utc(2026, 11, 1),
          cancelled: true,
        ),
        const Notice(id: 'unknown', category: 'event', title: '날짜 미상'),
        Notice(
          id: 'today',
          category: 'event',
          title: '오늘',
          lastDate: DateTime.utc(2026, 11, 15),
        ),
      ];
    expect(state.past.map((n) => n.id), ['past']);
    expect(state.current.map((n) => n.id), ['unknown', 'today']);
    final prototypeState = AppState(prototype(), FakeBrowser())
      ..items = state.items;
    expect(prototypeState.past, isEmpty);
    expect(prototypeState.ended(state.items.first), isFalse);
  });

  test('목록 주소의 past=1을 읽고 다른 값은 버린다', () {
    expect(
      AppRoute.parse(Uri.parse('/list?past=1&district=공도읍')).uri.toString(),
      Uri(
        path: '/list',
        queryParameters: {'district': '공도읍', 'past': '1'},
      ).toString(),
    );
    expect(AppRoute.parse(Uri.parse('/search?q=a&past=1')).params['past'], '1');
    expect(AppRoute.parse(Uri.parse('/list?past=0')).params, isEmpty);
    // 조건 초기화는 보기 방식인 지난 소식 포함을 그대로 둔다.
    expect(
      const NoticeQuery(past: true, free: true).resetConditions().past,
      isTrue,
    );
  });

  testWidgets('지난 소식 포함을 켜면 지난 소식이 표시와 함께 뒤에 붙고 끄면 빠진다', (tester) async {
    final semantics = tester.ensureSemantics();
    final state = await mount(
      tester,
      '/list',
      390,
      browser: pastBrowser(),
      mode: 'api',
    );
    // 신청 기간만 있는 공지도 신청이 끝났으면 지난 소식이다.
    final byTitle = {for (final n in state.items) n.title: n};
    expect(byTitle['신청 끝난 모집']!.lastDate, DateTime.utc(2026, 11, 14));
    expect(byTitle['신청 중인 모집']!.lastDate, DateTime.utc(2026, 11, 20));
    // 반복·날짜 미상 공지는 끝을 모르므로 기본 목록에 그대로 보이고 표시도 붙지 않는다.
    expect(byTitle['매주 열리는 모임']!.lastDate, isNull);
    expect(byTitle['날짜 미상 안내']!.lastDate, isNull);
    expect(cardTitles(tester).toSet(), {
      '진행 예정 강좌',
      '신청 중인 모집',
      '매주 열리는 모임',
      '날짜 미상 안내',
      '오늘 끝나는 행사',
    });
    expect(pastBadges(tester), isEmpty);
    expect(
      tester.getSemantics(toggle()),
      isSemantics(hasToggledState: true, isToggled: false),
    );

    await tapToggle(tester);
    expect(listQuery(tester).past, isTrue);
    final titles = cardTitles(tester);
    expect(titles, hasLength(8));
    expect(titles.skip(5).toSet(), pastTitles);
    expect(pastBadges(tester), pastTitles);
    expect(find.text('현재 불러온 8건 내 결과 (지난 소식 3건 포함)'), findsOneWidget);
    expect(
      tester.getSemantics(toggle()),
      isSemantics(hasToggledState: true, isToggled: true),
    );

    await tapToggle(tester);
    expect(listQuery(tester).past, isFalse);
    expect(cardTitles(tester), hasLength(5));
    expect(pastBadges(tester), isEmpty);
    expect(tester.takeException(), isNull);
    semantics.dispose();
  });

  testWidgets('토글은 키보드로 켜고 끈다', (tester) async {
    await mount(tester, '/list', 1200, browser: pastBrowser(), mode: 'api');
    await tester.ensureVisible(toggle());
    // 토글에 키보드 초점을 두고 Enter로 켜고 Space로 끈다.
    final focus = tester
        .widget<Focus>(
          find.descendant(of: toggle(), matching: find.byType(Focus)).first,
        )
        .focusNode;
    focus!.requestFocus();
    await tester.pump();
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, isTrue);
    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, isFalse);
  });

  testWidgets('past=1 주소는 새로고침과 상세에서 돌아오기 후에도 켜진 채다', (tester) async {
    final browser = pastBrowser();
    await mount(tester, '/list?past=1', 1200, browser: browser, mode: 'api');
    expect(listQuery(tester).past, isTrue);
    expect(pastBadges(tester), pastTitles);
    final card = find.widgetWithText(NoticeCard, '끝난 대덕면 행사');
    await tester.ensureVisible(card);
    await tester.tap(card);
    await tester.pumpAndSettle();
    expect(find.byType(NoticeListPage), findsNothing);
    final router = tester
        .widgetList<Router<dynamic>>(
          find.byWidgetPredicate((w) => w is Router<dynamic>),
        )
        .first;
    final provider =
        router.routeInformationProvider! as PlatformRouteInformationProvider;
    browser.onBack = () => unawaited(
      provider
          .didPushRouteInformation(
            RouteInformation(uri: Uri.parse('/list?past=1')),
          )
          .then((_) {}),
    );
    await tapText(tester, '목록으로');
    expect(listQuery(tester).past, isTrue);
    expect(pastBadges(tester), pastTitles);
  });

  testWidgets('한국 시각 자정이 지나면 그날 끝난 공지가 지난 소식으로 옮겨진다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 11, 15, 14, 59);
    final state = await mount(
      tester,
      '/list?past=1',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(pastBadges(tester), isNot(contains('오늘 끝나는 행사')));
    appClock = () => DateTime.utc(2026, 11, 15, 15);
    await tapToggle(tester);
    await tapToggle(tester);
    expect(pastBadges(tester), contains('오늘 끝나는 행사'));
    expect(cardTitles(tester).skip(4).toSet(), {...pastTitles, '오늘 끝나는 행사'});
    expect(state.current.map((n) => n.title), isNot(contains('오늘 끝나는 행사')));
  });

  testWidgets('홈 진입은 같은 지역의 지난 소식 수를 보이고 그 목록으로 간다', (tester) async {
    final state = await mount(
      tester,
      '/home',
      390,
      browser: pastBrowser(),
      mode: 'api',
    );
    // 공개본에서 빠진(철회) 공지는 목록에 없어 세지 않는다.
    expect(find.text('지난 소식 3건 보기'), findsOneWidget);
    state.savePreferences(state.settings.copyWith(district: '공도읍'));
    await tester.pumpAndSettle();
    expect(find.text('지난 소식 2건 보기'), findsOneWidget);
    await tapText(tester, '지난 소식 2건 보기');
    expect(listQuery(tester).past, isTrue);
    expect(listQuery(tester).district, '공도읍');
    expect(pastBadges(tester), {'끝난 공도읍 행사', '신청 끝난 모집'});
    expect(tester.takeException(), isNull);
  });

  testWidgets('지난 소식 포함을 켜도 지도와 달라진 소식은 지난 소식을 빼고 보인다', (tester) async {
    final state = await mount(
      tester,
      '/list?past=1',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(pastBadges(tester), contains('끝난 공도읍 행사'));
    final mapped = (await state.citizenNotices()).map((n) => n.title).toSet();
    expect(mapped.intersection(pastTitles), isEmpty);
    expect(mapped, contains('매주 열리는 모임'));
    // 변경 자료의 'changed' 항목은 지난 소식(끝난 공도읍 행사)이라 보이지 않는다.
    expect(state.changes.map((c) => c['event_id']), contains(gongdoPast));
    expect(state.currentChanges, isEmpty);
  });

  testWidgets('시제품 자료에는 토글과 홈 진입을 두지 않는다', (tester) async {
    await mount(tester, '/list', 1200);
    expect(toggle(), findsNothing);
    await mount(tester, '/home', 1201);
    expect(find.textContaining('지난 소식'), findsNothing);
  });
}
