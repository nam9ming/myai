import 'dart:async';
import 'dart:convert';

import 'package:flutter/semantics.dart';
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
// 최근에 끝난 순(지난 소식만 보기).
const pastOrder = ['신청 끝난 모집', '끝난 공도읍 행사', '끝난 대덕면 행사'];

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

/// 위 공지 8건과 그 장소를 돌려주는 시민 API. [current]·[ended]만큼 안성시 전체 공지를 더하고,
/// [lifecycle]은 제목별 진행·취소 원문이다. 나머지(상세·변경)는 기본 시험 자료다.
FakeBrowser pastBrowser({
  int current = 0,
  int ended = 0,
  Map<String, String> lifecycle = const {},
}) {
  final all = [
    for (final (id, title, schedule, application, district) in notices)
      (
        '20000000-0000-4000-8000-00000000$id',
        title,
        schedule,
        application,
        district,
      ),
    for (var i = 0; i < current + ended; i++)
      (
        '20000000-0000-4000-8000-${(0x900000 + i).toRadixString(16).padLeft(12, '0')}',
        i < current ? '추가 지금 소식 $i' : '추가 지난 소식 $i',
        i < current ? '2026-12-20' : '2026-11-0${1 + i % 9}',
        null,
        null,
      ),
  ];
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final json = fixture('citizen-list-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, title, schedule, application, _) in all)
            listNotice()
              ..['event_id'] = id
              ..['title'] = title
              ..['occurrences'] = fact(schedule)
              ..['application_period'] = fact(application)
              ..['lifecycle'] = fact(lifecycle[title]),
        ];
        return HttpResult(200, jsonEncode(json));
      }
      if (url.contains('/citizen/notices/places')) {
        final json = fixture('citizen-places-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, _, _, _, district) in all)
            {
              'event_id': id,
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

Finder button(String label) => find.byWidgetPredicate(
  (w) =>
      (w is UiButton && w.label == label) ||
      (w is IconAction && w.label == label),
);
Finder toggle() => button('지난 소식 포함');

NoticeQuery listQuery(WidgetTester tester) =>
    tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query;

double scrollOffset(WidgetTester tester) => tester
    .state<ScrollableState>(
      find.byWidgetPredicate(
        (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
      ),
    )
    .position
    .pixels;

Future<void> tapButton(WidgetTester tester, String label) async {
  await tester.ensureVisible(button(label));
  await tester.tap(button(label));
  await tester.pumpAndSettle();
}

/// 브라우저가 주소를 바꾼 것처럼 알린다(뒤로가기·주소 이동, 앱 상태는 그대로).
Future<bool> pushRoute(WidgetTester tester, String uri) {
  final router = tester
      .widgetList<Router<dynamic>>(
        find.byWidgetPredicate((w) => w is Router<dynamic>),
      )
      .first;
  final provider =
      router.routeInformationProvider! as PlatformRouteInformationProvider;
  return provider.didPushRouteInformation(
    RouteInformation(uri: Uri.parse(uri)),
  );
}

Future<void> browserTo(WidgetTester tester, String uri) async {
  await pushRoute(tester, uri);
  await tester.pumpAndSettle();
}

void main() {
  test('지난 소식은 판정된 공지만 최근에 끝난 순으로 고르고 날짜 미상은 넣지 않는다', () {
    Notice ended(String id, int day, {bool cancelled = false}) => Notice(
      id: id,
      category: 'event',
      title: id,
      lastDate: DateTime.utc(2026, 11, day),
      cancelled: cancelled,
    );
    final state = AppState(prototype(), FakeBrowser(), mode: 'api')
      ..items = [
        ended('b', 10),
        ended('cancelled', 1, cancelled: true),
        const Notice(id: 'unknown', category: 'event', title: '날짜 미상'),
        ended('a', 10),
        ended('c', 12),
        ended('today', 15),
      ];
    // 행사 취소 공지도 날짜가 지났으면 지난 소식이다(철회 공지는 items에 없다).
    expect(state.past.map((n) => n.id), ['b', 'cancelled', 'a', 'c']);
    // 같은 날 끝났으면 ID순.
    expect(state.pastOnly(const NoticeQuery(past: 'only')).map((n) => n.id), [
      'c',
      'a',
      'b',
      'cancelled',
    ]);
    expect(state.current.map((n) => n.id), ['unknown', 'today']);
    final prototypeState = AppState(prototype(), FakeBrowser())
      ..items = state.items;
    expect(prototypeState.past, isEmpty);
    expect(prototypeState.ended(state.items.first), isFalse);
  });

  test('목록 주소는 past=1·only만 읽고 다른 값은 기본 보기로 둔다', () {
    expect(
      AppRoute.parse(Uri.parse('/list?past=1&district=공도읍')).uri.toString(),
      Uri(
        path: '/list',
        queryParameters: {'district': '공도읍', 'past': '1'},
      ).toString(),
    );
    expect(AppRoute.parse(Uri.parse('/search?q=a&past=only')).params, {
      'q': 'a',
      'past': 'only',
    });
    for (final value in ['0', 'ONLY', 'yes', ''])
      expect(AppRoute.parse(Uri.parse('/list?past=$value')).params, isEmpty);
    // 조건 초기화는 보기 방식을 그대로 둔다.
    expect(
      const NoticeQuery(past: 'only', free: true).resetConditions().past,
      'only',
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

    await tapButton(tester, '지난 소식 포함');
    expect(listQuery(tester).past, '1');
    final titles = cardTitles(tester);
    expect(titles, hasLength(8));
    expect(titles.skip(5).toSet(), pastTitles);
    expect(pastBadges(tester), pastTitles);
    expect(find.text('현재 불러온 8건 내 결과 (지난 소식 3건 포함)'), findsOneWidget);
    expect(
      tester.getSemantics(toggle()),
      isSemantics(hasToggledState: true, isToggled: true),
    );

    await tapButton(tester, '지난 소식 포함');
    expect(listQuery(tester).past, '');
    expect(cardTitles(tester), hasLength(5));
    expect(pastBadges(tester), isEmpty);
    expect(tester.takeException(), isNull);
    semantics.dispose();
  });

  testWidgets('지금 소식이 335건이어도 홈 진입은 첫 화면부터 지난 소식만 보인다', (tester) async {
    await mount(
      tester,
      '/home',
      390,
      browser: pastBrowser(current: 330),
      mode: 'api',
    );
    await tapText(tester, '지난 소식 3건 보기');
    expect(listQuery(tester).past, 'only');
    expect(find.text('지난 소식 3건'), findsOneWidget);
    expect(cardTitles(tester), pastOrder);
    expect(pastBadges(tester), pastTitles);
    // 지난 소식만 보기는 정렬이 고정이고 '지난 소식 포함' 토글 대신 전환 단추를 둔다.
    expect(find.text('정렬'), findsNothing);
    expect(toggle(), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('홈 진입 건수와 목록 첫 화면 건수는 동네마다 같다', (tester) async {
    final state = await mount(
      tester,
      '/home',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    // 공개본에서 빠진(철회) 공지는 목록에 없어 세지 않는다.
    for (final (district, count) in [
      (citywide, 3),
      ('공도읍', 2),
      ('대덕면', 2),
      ('양성면', 1),
    ]) {
      state.savePreferences(state.settings.copyWith(district: district));
      await browserTo(tester, '/home');
      await tapText(tester, '지난 소식 $count건 보기');
      expect(listQuery(tester).district, district);
      expect(find.text('지난 소식 $count건'), findsOneWidget);
      expect(cardTitles(tester), hasLength(count));
      expect(pastBadges(tester), hasLength(count));
    }
  });

  testWidgets('지난 소식이 없으면 안내와 전환 단추를 보인다', (tester) async {
    await mount(
      tester,
      '/list?past=only&q=진행',
      390,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(find.text('지난 소식 0건'), findsOneWidget);
    expect(find.text('지난 소식이 없어요.'), findsOneWidget);
    expect(button('지난 소식만 보기 해제'), findsOneWidget);
    await tapText(tester, '지금 소식 보기');
    expect(listQuery(tester).past, '');
    expect(listQuery(tester).q, '진행');
    expect(cardTitles(tester), ['진행 예정 강좌']);
  });

  testWidgets('검색은 지난 소식만 보기와 함께 쓰고 전환해도 검색어를 지킨다', (tester) async {
    await mount(
      tester,
      '/search?past=only',
      390,
      browser: pastBrowser(),
      mode: 'api',
    );
    // 검색어가 없어도 추천 대신 지난 소식 목록을 보인다.
    expect(find.text('이런 소식은 어떠세요?'), findsNothing);
    expect(cardTitles(tester), pastOrder);
    await tester.enterText(find.byType(TextField), '모집');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, 'only');
    expect(cardTitles(tester), ['신청 끝난 모집']);
    await tapButton(tester, '지금 소식도 보기');
    expect(listQuery(tester).past, '1');
    expect(listQuery(tester).q, '모집');
    expect(cardTitles(tester), ['신청 중인 모집', '신청 끝난 모집']);
  });

  testWidgets('지난 소식만 보기 해제는 키보드로도 되고 화면 읽기 이름과 건수를 읽는다', (tester) async {
    final semantics = tester.ensureSemantics();
    await mount(
      tester,
      '/list?past=only&district=공도읍',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(
      tester.getSemantics(find.bySemanticsLabel('지난 소식만 보기 해제')),
      isSemantics(isButton: true),
    );
    expect(
      tester.getSemantics(find.text('지난 소식 2건')),
      isSemantics(isLiveRegion: true),
    );
    // 배지는 글자 그대로 '지난 소식'으로 읽는다.
    final badge = tester.widget<Text>(
      find
          .descendant(
            of: find.byWidgetPredicate((w) => w is NoticeBadge && w.past),
            matching: find.byType(Text),
          )
          .first,
    );
    expect((badge.data, badge.semanticsLabel), ('지난 소식', null));
    tester
        .widget<Focus>(
          find
              .descendant(
                of: button('지난 소식만 보기 해제'),
                matching: find.byType(Focus),
              )
              .first,
        )
        .focusNode!
        .requestFocus();
    await tester.pump();
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, '');
    expect(listQuery(tester).district, '공도읍');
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
    expect(listQuery(tester).past, '1');
    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, '');
  });

  for (final mode in ['1', 'only'])
    testWidgets('past=$mode 주소는 새로고침과 상세에서 돌아오기 후에도 그대로다', (tester) async {
      final browser = pastBrowser();
      final uri = '/list?past=$mode';
      await mount(tester, uri, 1200, browser: browser, mode: 'api');
      expect(listQuery(tester).past, mode);
      expect(pastBadges(tester), pastTitles);
      final card = find.widgetWithText(NoticeCard, '끝난 대덕면 행사');
      await tester.ensureVisible(card);
      await tester.tap(card);
      await tester.pumpAndSettle();
      expect(find.byType(NoticeListPage), findsNothing);
      browser.onBack = () => unawaited(pushRoute(tester, uri));
      // 목록에서 들어온 상세의 뒤로 단추는 '뒤로'다(직접 들어왔을 때만 '목록으로').
      await tapText(tester, '뒤로');
      expect(listQuery(tester).past, mode);
      expect(pastBadges(tester), pastTitles);
    });

  testWidgets('보기를 바꾸면 처음엔 맨 위에서, 돌아오면 그 보기의 위치에서 시작하고 분야를 지킨다', (
    tester,
  ) async {
    await mount(
      tester,
      '/list?past=only&cat=education',
      390,
      browser: pastBrowser(current: 30, ended: 30),
      mode: 'api',
    );
    await tester.drag(
      find.byType(NoticeCard).first,
      const Offset(0, -900),
      warnIfMissed: false,
    );
    await tester.pumpAndSettle();
    final before = scrollOffset(tester);
    expect(before, greaterThan(300));
    // 단추를 누르러 위로 스크롤하지 않도록 바로 실행한다.
    tester.widget<UiButton>(button('지금 소식도 보기')).onTap!();
    await tester.pumpAndSettle();
    expect(listQuery(tester).past, '1');
    expect(listQuery(tester).category, 'education');
    expect(scrollOffset(tester), 0);
    await browserTo(tester, '/list?past=only&cat=education');
    expect(listQuery(tester).past, 'only');
    expect(scrollOffset(tester), closeTo(before, 1));
  });

  testWidgets('한국 자정이 지나면 홈과 목록이 저절로 새 날짜 건수로 바뀐다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 11, 15, 14, 59);
    final state = await mount(
      tester,
      '/home',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(find.text('지난 소식 3건 보기'), findsOneWidget);
    // 다른 상태 변화 없이 한국 자정(15:00Z)이 지나기만 한다.
    appClock = () => DateTime.utc(2026, 11, 15, 15);
    // 다시 그리는 장치(main.dart의 _arm)는 경계를 1초 넘긴 뒤에 그린다.
    await tester.pump(const Duration(minutes: 1, seconds: 1));
    await tester.pumpAndSettle();
    expect(find.text('지난 소식 4건 보기'), findsOneWidget);
    await tapText(tester, '지난 소식 4건 보기');
    expect(find.text('지난 소식 4건'), findsOneWidget);
    expect(cardTitles(tester), ['오늘 끝나는 행사', ...pastOrder]);
    expect(state.current.map((n) => n.title), isNot(contains('오늘 끝나는 행사')));
  });

  testWidgets('행사 취소 원문이 있어도 추측하지 않고 홈과 목록이 같은 건수를 보인다', (tester) async {
    await mount(
      tester,
      '/home',
      1200,
      browser: pastBrowser(lifecycle: {'끝난 대덕면 행사': '우천으로 행사가 취소되었습니다'}),
      mode: 'api',
    );
    await tapText(tester, '지난 소식 3건 보기');
    expect(find.text('지난 소식 3건'), findsOneWidget);
    final card = tester.widget<NoticeCard>(
      find.widgetWithText(NoticeCard, '끝난 대덕면 행사'),
    );
    expect(card.notice.cancelled, isFalse);
    expect(pastBadges(tester), contains('끝난 대덕면 행사'));
  });

  testWidgets('상세도 목록 카드와 같은 기준으로 지난 소식을 표시한다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    // 기본 상세 자료: 신청 11-20~11-25, 진행 12-01~12-02.
    final state = await mount(
      tester,
      '/detail?id=20000000-0000-4000-8000-000000000004',
      390,
      browser: FakeBrowser(),
      mode: 'api',
    );
    Finder badge(String text) => find.descendant(
      of: find.byType(NoticeBadge),
      matching: find.text(text),
    );
    // 진행 일정이 남아 있으면 상태를 그대로 보인다.
    expect(find.byType(NoticeBadge), findsOneWidget);
    expect(badge('지난 소식'), findsNothing);
    // 마지막 날(12-02)이 지난 한국 자정부터 지난 소식이다.
    appClock = () => DateTime.utc(2026, 12, 2, 15);
    state.refresh();
    await tester.pumpAndSettle();
    expect(badge('지난 소식'), findsOneWidget);
  });

  testWidgets('취소로 확정된 공지는 지난 소식이어도 행사 취소 배지를 보인다', (tester) async {
    final state = await mount(
      tester,
      '/list?past=only',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    state.items = [
      ...state.items,
      Notice(
        id: '20000000-0000-4000-8000-0000000001ff',
        category: 'education',
        title: '취소된 지난 행사',
        lastDate: DateTime.utc(2026, 11, 12),
        cancelled: true,
        api: const {'citizen': true},
        scope: 'citywide',
      ),
    ];
    state.refresh();
    await tester.pumpAndSettle();
    final card = find.widgetWithText(NoticeCard, '취소된 지난 행사');
    expect(
      find.descendant(of: card, matching: find.text('행사 취소')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: card, matching: find.text('지난 소식')),
      findsNothing,
    );
  });

  testWidgets('카드의 화면 읽기 내용에 지난 소식은 있고 날짜 미상 공지에는 없다', (tester) async {
    final semantics = tester.ensureSemantics();
    await mount(
      tester,
      '/list?past=1',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    Future<String> read(String title) async {
      final labels = <String>[];
      void walk(SemanticsNode node) {
        labels.add(node.label);
        node.visitChildren((child) {
          walk(child);
          return true;
        });
      }

      final card = find.widgetWithText(NoticeCard, title);
      // 화면 밖 카드는 시맨틱 노드가 없으므로 먼저 보이게 한다.
      await tester.ensureVisible(card);
      await tester.pumpAndSettle();
      // 카드 위젯 자체에는 노드가 없으므로 카드를 누르는 영역(Pressable)의 노드를 읽는다.
      walk(
        tester.getSemantics(
          find.descendant(of: card, matching: find.byType(Pressable)).first,
        ),
      );
      final text = labels.join(' ');
      expect(text, isNot(contains('우리 동네 모든 소식')));
      // 그 카드의 노드를 읽었는지 제목으로 확인한다.
      expect(text, contains(title));
      return text;
    }

    expect(await read('끝난 대덕면 행사'), contains('지난 소식'));
    expect(await read('날짜 미상 안내'), isNot(contains('지난 소식')));
    expect(await read('매주 열리는 모임'), isNot(contains('지난 소식')));
    semantics.dispose();
  });

  testWidgets('검색어 없이 지금 소식도 보기를 눌러도 목록을 보인다', (tester) async {
    await mount(
      tester,
      '/search?past=only',
      390,
      browser: pastBrowser(),
      mode: 'api',
    );
    await tapButton(tester, '지금 소식도 보기');
    expect(listQuery(tester).past, '1');
    expect(find.text('이런 소식은 어떠세요?'), findsNothing);
    expect(cardTitles(tester), hasLength(8));
    expect(toggle(), findsOneWidget);
  });

  testWidgets('지난 소식만 보기는 주소에 남은 마감순 정렬로 막히지 않고 값은 지킨다', (tester) async {
    await mount(
      tester,
      '/list?past=only&sort=deadline',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    expect(find.text('지난 소식 3건'), findsOneWidget);
    expect(cardTitles(tester), pastOrder);
    await tapButton(tester, '지금 소식도 보기');
    expect(listQuery(tester).past, '1');
    expect(listQuery(tester).sort, 'deadline');
  });

  testWidgets('지난 소식 포함에서 지난 소식만 보기로 바로 간다', (tester) async {
    await mount(
      tester,
      '/list?past=1&district=공도읍',
      390,
      browser: pastBrowser(current: 40),
      mode: 'api',
    );
    // 지금 소식 44건 뒤라 첫 화면(24건)에는 지난 소식이 없다.
    expect(pastBadges(tester), isEmpty);
    await tapButton(tester, '지난 소식만 보기');
    expect(listQuery(tester).past, 'only');
    expect(listQuery(tester).district, '공도읍');
    expect(cardTitles(tester), ['신청 끝난 모집', '끝난 공도읍 행사']);
  });

  testWidgets('분야 탭을 바꿔도 지난 소식 보기를 지킨다', (tester) async {
    Finder tab(String label) =>
        find.byWidgetPredicate((w) => w is Pressable && w.label == label);
    await mount(
      tester,
      '/list?past=only',
      1200,
      browser: pastBrowser(),
      mode: 'api',
    );
    await tester.tap(tab('행사·문화 소식'));
    await tester.pumpAndSettle();
    expect(
      (listQuery(tester).category, listQuery(tester).past),
      ('event', 'only'),
    );
    await browserTo(tester, '/list?past=1&cat=event');
    await tester.tap(tab('전체 소식'));
    await tester.pumpAndSettle();
    expect((listQuery(tester).category, listQuery(tester).past), ('all', '1'));
  });

  testWidgets('저장한 지난 소식은 저장 화면에서도 지난 소식 배지를 단다', (tester) async {
    final browser = pastBrowser();
    final state = await mount(
      tester,
      '/list?past=only',
      1200,
      browser: browser,
      mode: 'api',
    );
    state.toggleSaved(state.past.first);
    await browserTo(tester, '/saved');
    expect(pastBadges(tester), {state.past.first.title});
  });

  testWidgets('지난 소식을 보여도 지도와 달라진 소식은 지난 소식을 뺀다', (tester) async {
    final state = await mount(
      tester,
      '/list?past=only',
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

  testWidgets('시제품 자료에는 토글과 홈 진입을 두지 않고 past 주소도 기본 보기로 연다', (tester) async {
    await mount(tester, '/list', 1200);
    expect(toggle(), findsNothing);
    final all = cardTitles(tester);
    expect(all, isNotEmpty);
    await browserTo(tester, '/list?past=only');
    expect(cardTitles(tester), all);
    expect(find.textContaining('지난 소식'), findsNothing);
    await browserTo(tester, '/search?past=only');
    expect(find.text('이런 소식은 어떠세요?'), findsOneWidget);
    await browserTo(tester, '/home');
    expect(find.byType(NoticeListPage), findsNothing);
    expect(find.textContaining('지난 소식'), findsNothing);
  });
}
