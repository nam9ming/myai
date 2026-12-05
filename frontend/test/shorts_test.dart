import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/maintenance.dart';
import 'package:yeogi_it/core/skeleton.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/features/notices/list_page.dart';
import 'package:yeogi_it/features/shorts/page.dart';

import 'citizen_api_test.dart' show listNotice;
import 'past_toggle_test.dart' show fact, pushRoute;
import 'screens_test.dart' show mount;
import 'support.dart';

// 시험의 오늘은 2026-11-15(일, 한국 시각 12시)다.
const a = '20000000-0000-4000-8000-000000000201',
    b = '20000000-0000-4000-8000-000000000202',
    c = '20000000-0000-4000-8000-000000000203';
const titleA = '마감이 확인된 강좌', titleB = '사실이 비어 있는 안내', titleC = '열린 끝 모집';
const applyA = '2026-11-10 10:00 ~ 2026-11-16 18:00',
    applyC = '2026-11-10 ~ 모집 마감 시';
const path = '/shorts?ids=$a,$b,$c';

Map<String, dynamic> field(String knowledge, [dynamic value]) => {
  'value': value,
  'knowledge': knowledge,
  'evidence_ids': [],
  'reason': null,
};

/// 공지 세 건: A는 마감·일정·장소·비용이 모두 확인됨, B는 모두 미확인, C는 신청 끝이 열려 있음.
List<Map<String, dynamic>> threeNotices() => [
  listNotice()
    ..['event_id'] = a
    ..['title'] = titleA
    ..['application_period'] = fact(applyA)
    ..['cost'] = fact('무료'),
  listNotice()
    ..['event_id'] = b
    ..['title'] = titleB
    ..['application_period'] = field('not_stated')
    ..['occurrences'] = field('ambiguous')
    ..['locations'] = field('not_applicable')
    ..['cost'] = field('not_stated'),
  listNotice()
    ..['event_id'] = c
    ..['title'] = titleC
    ..['application_period'] = fact(applyC)
    ..['cost'] = field('known', []),
];

/// [notices]를 돌려주는 시민 API. [list]가 있으면 목록 응답을 대신한다(오류 시험).
FakeBrowser shortsBrowser({
  List<Map<String, dynamic>>? notices,
  Future<HttpResult?> Function()? list,
}) {
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final replaced = await list?.call();
        if (replaced != null) return replaced;
        final json = fixture('citizen-list-response.json');
        (json['data'] as Map)['notices'] = notices ?? threeNotices();
        return HttpResult(200, jsonEncode(json));
      }
      return fallback.request(url, method: method, body: body);
    };
}

HttpResult failure(int status, String code, {bool retryable = false}) =>
    HttpResult(
      status,
      jsonEncode({
        'error': {
          'code': code,
          'message': '안내 문구',
          'field_errors': [],
          'retryable': retryable,
        },
        'request_id': 'r1',
      }),
    );

/// 시민 API 모드로 쇼츠를 연다. 기본 높이는 카드가 화면에 다 들어오는 1400px이다.
Future<AppState> open(
  WidgetTester tester,
  String path, {
  FakeBrowser? browser,
  double height = 1400,
}) async {
  final state = await mount(
    tester,
    path,
    390,
    browser: browser ?? shortsBrowser(),
    mode: 'api',
  );
  tester.view.physicalSize = Size(390, height);
  await tester.pumpAndSettle();
  return state;
}

AppRouter routerOf(WidgetTester tester) =>
    tester
            .widgetList<Router<dynamic>>(
              find.byWidgetPredicate((w) => w is Router<dynamic>),
            )
            .first
            .routerDelegate
        as AppRouter;

Finder navButton(String label) => find.widgetWithText(UiButton, label);
bool enabled(WidgetTester tester, String label) =>
    tester.widget<UiButton>(navButton(label)).onTap != null;

Future<void> tapNav(WidgetTester tester, String label) async {
  await tester.tap(navButton(label));
  await tester.pumpAndSettle();
}

Future<void> press(WidgetTester tester, LogicalKeyboardKey key) async {
  await tester.sendKeyEvent(key);
  await tester.pumpAndSettle();
}

/// 마우스 휠·트랙패드 신호 하나를 [at] 시각에 보낸다. [over]가 없으면 카드 가운데에서 굴린다.
Future<void> wheel(
  WidgetTester tester,
  double dy,
  Duration at, {
  Offset? over,
}) async {
  final pointer = TestPointer(1, PointerDeviceKind.mouse);
  await tester.sendEventToBinding(
    pointer.hover(over ?? tester.getCenter(find.byType(PageView))),
  );
  await tester.sendEventToBinding(pointer.scroll(Offset(0, dy), timeStamp: at));
  await tester.pumpAndSettle();
}

/// 트랙패드로 한 번 쓸듯 [count]개의 휠 신호를 0.05초 간격으로 잇달아 보낸다(넘김 애니메이션 도중에도 계속 온다).
Future<void> swipe(
  WidgetTester tester,
  double dy,
  Duration from, {
  int count = 12,
}) async {
  final pointer = TestPointer(1, PointerDeviceKind.mouse);
  await tester.sendEventToBinding(
    pointer.hover(tester.getCenter(find.byType(PageView))),
  );
  for (var i = 0; i < count; i++) {
    await tester.sendEventToBinding(
      pointer.scroll(
        Offset(0, dy),
        timeStamp: from + Duration(milliseconds: 50 * i),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));
  }
  await tester.pumpAndSettle();
}

/// 지금 보이는 카드의 안쪽 스크롤 위치.
double innerOffset(WidgetTester tester) => tester
    .state<ScrollableState>(
      find.descendant(
        of: find.byType(SingleChildScrollView),
        matching: find.byType(Scrollable),
      ),
    )
    .position
    .pixels;

/// 지금 초점이 있는 단추의 글자.
String focusedButton(WidgetTester tester) {
  final button = FocusManager.instance.primaryFocus?.context
      ?.findAncestorWidgetOfExactType<Pressable>();
  if (button == null) return '';
  return find
      .descendant(of: find.byWidget(button), matching: find.byType(Text))
      .evaluate()
      .map((e) => (e.widget as Text).data)
      .join();
}

void main() {
  test('쇼츠 주소는 공지 순서와 처음 열 공지를 담고 겹친 ID는 한 번만 읽는다', () {
    final route = AppRoute.parse(
      Uri(
        path: '/shorts',
        queryParameters: shortsParams([a, b, a, c], at: b),
      ),
    );
    expect(shortsIds(route.params), [a, b, c]);
    expect(route.params['at'], b);
    expect(shortsParams([a]).containsKey('at'), isFalse);
    // 묶음을 만든 공개본은 줄 때만 싣는다.
    expect(shortsParams([a]).containsKey('snapshot_id'), isFalse);
    expect(shortsParams([a], snapshot: 's1')['snapshot_id'], 's1');
    expect(shortsIds(const {}), isEmpty);
    expect(shortsIds(const {'ids': ',,'}), isEmpty);
  });

  test('확인된 값만 원문 그대로 고르고 미기재·모호·해당 없음·빈 값은 만들지 않는다', () {
    final day = DateTime.utc(2026, 11, 15, 12);
    final list = fixture('citizen-list-response.json');
    final [first, second, third] = [
      for (final j in threeNotices())
        Notice.fromCitizen(
          j,
          sources: list['data']['sources'],
          snapshot: list['snapshot_id'],
          synthetic: true,
        ),
    ];
    // 마감 시각은 원문에 적힌 것만 붙고, 요일은 그 날짜의 요일이다.
    expect(shortsDeadline(first, day), '11월 16일(월) 18:00');
    expect(shortsFacts(first), [
      ('신청 기간', applyA),
      ('진행 일정', '2026-12-01~2026-12-02'),
      ('장소', '가상시민센터'),
      ('비용', '무료'),
    ]);
    expect(shortsDeadline(second, day), isNull);
    expect(shortsFacts(second), isEmpty);
    // 끝이 열린 신청은 마감 칸 없이 원문만 보인다. 값이 빈 비용은 줄을 만들지 않는다.
    expect(shortsDeadline(third, day), isNull);
    expect(shortsFacts(third), [
      ('신청 기간', applyC),
      ('진행 일정', '2026-12-01~2026-12-02'),
      ('장소', '가상시민센터'),
    ]);

    // 시각 없는 마감, 올해가 아닌 마감, 취소·확인 필요 공지.
    Notice dated(
      String deadline, {
      bool cancelled = false,
      bool unsure = false,
    }) => Notice(
      id: 'n',
      category: 'education',
      title: '제목',
      deadline: deadline,
      cancelled: cancelled,
      uncertain: unsure,
    );
    expect(shortsDeadline(dated('2026-11-20'), day), '11월 20일(금)');
    expect(shortsDeadline(dated('2027-01-05'), day), '2027년 1월 5일(화)');
    expect(shortsDeadline(dated('2026-11-20', cancelled: true), day), isNull);
    expect(shortsDeadline(dated('2026-11-20', unsure: true), day), isNull);
    // 시제품 공지는 가진 값만 쓴다(비용·일정이 없으면 줄이 없다).
    expect(
      shortsFacts(
        const Notice(
          id: 'n',
          category: 'education',
          title: '제목',
          start: '2026-11-25',
          end: '2026-12-16',
          hours: '수 19:00',
          cost: 0,
        ),
      ),
      [('진행 일정', '11.25 — 12.16 · 수 19:00'), ('비용', '무료')],
    );
    expect(
      shortsFacts(const Notice(id: 'n', category: 'life', title: '제목')),
      isEmpty,
    );
  });

  test('쇼츠에 쓴 글자·바탕 색 짝은 대비 4.5:1 이상이다', () {
    double contrast(Color text, Color background) {
      final a = text.computeLuminance(), b = background.computeLuminance();
      return (math.max(a, b) + .05) / (math.min(a, b) + .05);
    }

    for (final (text, background) in [
      // 마감 칸(연노랑 바탕)의 이름·날짜.
      (Palette.accent, Palette.butter),
      (Palette.ink, Palette.butter),
      // 흰 바탕: 제목·사실·분류 그림 표시, 보조 글자, 분야, 전체 내용 단추.
      (Palette.ink, Palette.paper),
      (Palette.sub, Palette.paper),
      (Palette.green, Palette.paper),
      (Palette.accent, Palette.paper),
    ])
      expect(
        contrast(text, background),
        greaterThanOrEqualTo(4.5),
        reason: '$text on $background',
      );
  });

  testWidgets('주소의 at 공지부터 열고 보이는 카드만 만든다', (tester) async {
    final browser = shortsBrowser();
    await open(tester, '$path&at=$b', browser: browser);
    expect(find.text(titleB), findsOneWidget);
    expect(find.text('2 / 3'), findsOneWidget);
    expect(find.text(titleA), findsNothing);
    expect(find.text(titleC), findsNothing);
    // 셸의 머리글·분야 탭 없이 화면 전체를 쓴다.
    expect(find.text('교육·배움 소식'), findsNothing);
    // 쇼츠는 받은 목록으로만 그린다(공지별 요청·개인 설정 전송 없음).
    final before = browser.requests.length;
    await tapNav(tester, '다음 공지');
    expect(find.text(titleC), findsOneWidget);
    expect(browser.requests.length, before);
    expect(
      browser.requests.every(
        (r) => r.body == null && !r.url.contains('ids=') && !r.url.contains(a),
      ),
      isTrue,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('이전·다음 단추로 넘기고 처음·마지막에서는 단추가 꺼진다', (tester) async {
    await open(tester, path);
    expect(find.text('1 / 3'), findsOneWidget);
    expect(find.text(titleA), findsOneWidget);
    expect((enabled(tester, '이전 공지'), enabled(tester, '다음 공지')), (false, true));
    await tapNav(tester, '다음 공지');
    expect(find.text('2 / 3'), findsOneWidget);
    expect((enabled(tester, '이전 공지'), enabled(tester, '다음 공지')), (true, true));
    await tapNav(tester, '다음 공지');
    expect(find.text('3 / 3'), findsOneWidget);
    expect(find.text(titleC), findsOneWidget);
    expect((enabled(tester, '이전 공지'), enabled(tester, '다음 공지')), (true, false));
    // 꺼진 단추를 눌러도 그대로다.
    await tester.tap(navButton('다음 공지'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.text('3 / 3'), findsOneWidget);
    await tapNav(tester, '이전 공지');
    await tapNav(tester, '이전 공지');
    expect(find.text('1 / 3'), findsOneWidget);
    expect(find.text(titleA), findsOneWidget);
  });

  testWidgets('확인된 마감·일정·장소·비용만 원문 그대로 보이고 없는 값은 줄을 만들지 않는다', (tester) async {
    await open(tester, path);
    // A: 모두 확인됨.
    expect(find.text('신청 마감'), findsOneWidget);
    expect(find.text('11월 16일(월) 18:00'), findsOneWidget);
    for (final text in [applyA, '2026-12-01~2026-12-02', '가상시민센터', '무료'])
      expect(find.text(text), findsOneWidget, reason: text);
    // 마감 날짜가 사실 글자보다 크다.
    double size(String text) =>
        tester.widget<Text>(find.text(text)).style!.fontSize!;
    expect(size('11월 16일(월) 18:00'), greaterThan(size('무료')));
    expect(size('무료'), greaterThanOrEqualTo(17));
    expect(size(titleA), greaterThanOrEqualTo(24));

    // B: 확인된 값이 없으면 이름도 안내 문구도 보이지 않는다.
    await tapNav(tester, '다음 공지');
    expect(find.text(titleB), findsOneWidget);
    for (final text in [
      '신청 마감',
      '신청 기간',
      '진행 일정',
      '장소',
      '비용',
      '확인한 자료에 미기재',
      '확인한 자료에 비용 미기재',
      '원문 확인 필요',
      '해당 없음',
      '비용 확인 필요',
      '장소 확인 필요',
      '일정 확인 필요',
    ])
      expect(find.text(text), findsNothing, reason: text);

    // C: 끝이 열린 신청은 마감 칸 없이 원문을 보인다. 빈 비용은 '없음'으로 쓰지 않는다.
    await tapNav(tester, '다음 공지');
    expect(find.text('신청 마감'), findsNothing);
    expect(find.text(applyC), findsOneWidget);
    expect(find.text('비용'), findsNothing);
    expect(find.text('없음 (명시됨)'), findsNothing);
  });

  testWidgets("원문이 '접수마감'이라고 밝힌 공지는 접수 중이나 다가올 신청 마감으로 보이지 않는다", (
    tester,
  ) async {
    // 운영 원문(영어독서수준진단프로그램): 신청 기간은 12월 31일까지인데 정원이 차 접수가 마감됐다.
    const period = '2026-07-01 09:00 ~ 2026-12-31 23:59';
    final browser = shortsBrowser(
      notices: [
        listNotice()
          ..['event_id'] = a
          ..['title'] = titleA
          ..['application_period'] = fact(period)
          ..['lifecycle'] = field('known', [
            '접수마감',
            '아래의 내용에 해당할 경우 신청이 취소되오니 반드시 참고 바랍니다.',
          ]),
      ],
    );
    await open(tester, '/shorts?ids=$a', browser: browser);
    // 배지는 출처를 밝힌 원문 낱말이고, 큰 글자의 신청 마감 칸은 만들지 않는다. 신청 기간 원문은 그대로 보인다.
    expect(
      find.descendant(
        of: find.byType(NoticeBadge),
        matching: find.text('원문 상태: 접수마감'),
      ),
      findsOneWidget,
    );
    expect(find.text('접수 중'), findsNothing);
    expect(find.text('신청 마감'), findsNothing);
    expect(find.text(period), findsOneWidget);
    // 검색·목록 카드도 같다.
    await pushRoute(tester, '/search?q=$titleA');
    await tester.pumpAndSettle();
    final card = find.widgetWithText(NoticeCard, titleA);
    expect(
      find.descendant(of: card, matching: find.text('원문 상태: 접수마감')),
      findsOneWidget,
    );
    expect(find.text('접수 중'), findsNothing);
    expect(find.textContaining('신청 마감 12월 31일'), findsNothing);
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('분류 그림은 원본이 아님을 그림 위 흰 바탕에 보이고 화면 읽기에도 알린다', (tester) async {
    final semantics = tester.ensureSemantics();
    await open(tester, path);
    final tag = find.text('분류 그림 · 공지 원본 아님');
    expect(tag, findsOneWidget);
    expect(
      find.bySemanticsLabel(RegExp(r'^분류 그림, .+\. 공지 원본 이미지가 아니에요\.$')),
      findsOneWidget,
    );
    // 그림 안에 있고 불투명한 흰 바탕 위에 있다.
    final art = find.ancestor(of: tag, matching: find.byType(AspectRatio));
    expect(tester.getRect(art.first).contains(tester.getCenter(tag)), isTrue);
    final plate = tester.widget<Container>(
      find.ancestor(of: tag, matching: find.byType(Container)).first,
    );
    expect((plate.decoration! as BoxDecoration).color, Palette.paper);
    expect(Palette.paper.a, 1);
    semantics.dispose();
  });

  testWidgets('제목은 제목으로, 현재/전체는 넘길 때마다 알리고 누르는 곳은 44px 이상이다', (tester) async {
    final semantics = tester.ensureSemantics();
    await open(tester, path);
    expect(
      tester.getSemantics(find.text(titleA)),
      isSemantics(isHeader: true, label: titleA),
    );
    expect(
      tester.getSemantics(find.bySemanticsLabel('공지 3건 중 1번째, $titleA')),
      isSemantics(isLiveRegion: true),
    );
    expect(
      tester.getSemantics(navButton('이전 공지')),
      isSemantics(isButton: true, hasEnabledState: true, isEnabled: false),
    );
    expect(
      tester.getSemantics(navButton('다음 공지')),
      isSemantics(isButton: true, hasEnabledState: true, isEnabled: true),
    );
    // 마감은 이름과 날짜를 한 번에 읽는다.
    expect(find.bySemanticsLabel('신청 마감\n11월 16일(월) 18:00'), findsOneWidget);
    final pressables = find.byType(Pressable).evaluate().toList();
    expect(pressables.length, greaterThanOrEqualTo(6));
    for (final element in pressables) {
      final size = (element.renderObject! as RenderBox).size;
      expect(size.width, greaterThanOrEqualTo(44), reason: '$element');
      expect(size.height, greaterThanOrEqualTo(44), reason: '$element');
    }
    await tapNav(tester, '다음 공지');
    expect(find.bySemanticsLabel('공지 3건 중 2번째, $titleB'), findsOneWidget);
    semantics.dispose();
  });

  testWidgets('키보드만으로 넘기고 Tab으로 단추에 닿는다', (tester) async {
    await open(tester, path);
    await press(tester, LogicalKeyboardKey.arrowDown);
    expect(find.text('2 / 3'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.pageDown);
    expect(find.text('3 / 3'), findsOneWidget);
    // 마지막에서 더 눌러도 그대로다.
    await press(tester, LogicalKeyboardKey.arrowDown);
    expect(find.text('3 / 3'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('2 / 3'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.pageUp);
    expect(find.text('1 / 3'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('1 / 3'), findsOneWidget);

    // Tab: 뒤로 가기 → 카드의 원문 보기·저장·전체 내용 → 아래 줄.
    final reached = <String>[];
    for (var i = 0; i < 6; i++) {
      await press(tester, LogicalKeyboardKey.tab);
      reached.add(focusedButton(tester));
    }
    expect(
      reached.toSet(),
      containsAll(['목록으로', '원문 보기', '전체 내용·근거 보기', '다음 공지']),
    );
    // 단추에 초점이 있어도 화살표는 계속 넘긴다.
    await press(tester, LogicalKeyboardKey.arrowDown);
    expect(find.text('2 / 3'), findsOneWidget);
    // 초점이 있던 카드가 넘겨져 사라져도 키 입력을 계속 받는다.
    await press(tester, LogicalKeyboardKey.arrowDown);
    expect(find.text('3 / 3'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('2 / 3'), findsOneWidget);
  });

  testWidgets('휠 한 번에 한 장만 넘기고 끌어서도 넘긴다', (tester) async {
    await open(tester, path);
    await wheel(tester, 120, const Duration(seconds: 1));
    expect(find.text('2 / 3'), findsOneWidget);
    // 같은 동작에서 이어지는 신호(트랙패드 관성)는 더 넘기지 않는다.
    await wheel(tester, 120, const Duration(milliseconds: 1100));
    await wheel(tester, 120, const Duration(milliseconds: 1300));
    expect(find.text('2 / 3'), findsOneWidget);
    // 장 사이에 멈추지 않는다.
    expect(find.text(titleA), findsNothing);
    expect(find.text(titleC), findsNothing);
    // 쉬었다가 다시 굴리면 넘긴다. 가로 휠은 넘기지 않는다.
    await wheel(tester, -120, const Duration(seconds: 2));
    expect(find.text('1 / 3'), findsOneWidget);
    final pointer = TestPointer(1, PointerDeviceKind.mouse);
    await tester.sendEventToBinding(
      pointer.hover(tester.getCenter(find.byType(PageView))),
    );
    await tester.sendEventToBinding(
      pointer.scroll(
        const Offset(120, 10),
        timeStamp: const Duration(seconds: 3),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('1 / 3'), findsOneWidget);
    // 화면에 다 들어오는 카드는 끌면 바로 넘어간다.
    await tester.fling(find.byType(PageView), const Offset(0, -300), 1200);
    await tester.pumpAndSettle();
    expect(find.text('2 / 3'), findsOneWidget);
  });

  testWidgets('쓸기 한 번의 이어지는 신호가 넘김 도중에 와도 한 장만 넘기고 새 카드는 맨 위에 둔다', (
    tester,
  ) async {
    // 실제 브라우저에서 찾은 문제: 넘기는 동안 온 신호가 넘김을 취소해 제자리로 돌아가거나 새 카드 안을 내렸다.
    await open(tester, path, height: 420);
    // 긴 카드: 첫 쓸기는 카드 안을 끝까지 내리고, 끝에 닿은 뒤 이어지는 신호로는 넘기지 않는다.
    final scrollable = tester.state<ScrollableState>(
      find.descendant(
        of: find.byType(SingleChildScrollView),
        matching: find.byType(Scrollable),
      ),
    );
    await swipe(tester, 120, const Duration(seconds: 1));
    expect(find.text('1 / 3'), findsOneWidget);
    expect(innerOffset(tester), scrollable.position.maxScrollExtent);
    expect(innerOffset(tester), lessThan(12 * 120));
    // 끝에서 다시 쓸면 한 장만 넘어가고 새 카드는 맨 위다.
    await swipe(tester, 40, const Duration(seconds: 3));
    expect(find.text('2 / 3'), findsOneWidget);
    expect(innerOffset(tester), 0);
    // 맨 위에서 위로 쓸면 한 장만 돌아간다.
    await swipe(tester, -40, const Duration(seconds: 5));
    expect(find.text('1 / 3'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    // 화면에 다 들어오는 카드도 한 번 쓸면 한 장만 넘어간다.
    await open(tester, path);
    await swipe(tester, 40, const Duration(seconds: 1));
    expect(find.text('2 / 3'), findsOneWidget);
    await swipe(tester, 40, const Duration(seconds: 3));
    expect(find.text('3 / 3'), findsOneWidget);
    await swipe(tester, -40, const Duration(seconds: 5));
    expect(find.text('2 / 3'), findsOneWidget);
  });

  testWidgets('화면보다 긴 카드는 안에서 먼저 움직이고 끝에서 다음 공지로 넘어간다', (tester) async {
    await open(tester, path, height: 420);
    final extent = tester
        .state<ScrollableState>(
          find.descendant(
            of: find.byType(SingleChildScrollView),
            matching: find.byType(Scrollable),
          ),
        )
        .position
        .maxScrollExtent;
    expect(extent, greaterThan(100));

    // 휠: 먼저 카드 안이 움직인다.
    await wheel(tester, 60, const Duration(seconds: 1));
    expect(innerOffset(tester), 60);
    expect(find.text('1 / 3'), findsOneWidget);
    // 끝에 닿은 뒤 이어지는 신호로는 넘기지 않고, 쉬었다가 굴리면 넘긴다.
    await wheel(tester, 5000, const Duration(milliseconds: 1100));
    expect(innerOffset(tester), extent);
    await wheel(tester, 120, const Duration(milliseconds: 1200));
    expect(find.text('1 / 3'), findsOneWidget);
    await wheel(tester, 120, const Duration(seconds: 2));
    expect(find.text('2 / 3'), findsOneWidget);
    // 넘긴 동작의 남은 신호(관성)는 새 카드 안을 움직이지 않는다. 새 카드는 맨 위에서 시작한다.
    await wheel(tester, 120, const Duration(milliseconds: 2050));
    // 글자·상자가 없는 빈 여백 위에서도 마찬가지다.
    const margin = Offset(5, 300);
    expect(tester.getRect(find.byType(PageView)).contains(margin), isTrue);
    await wheel(tester, 120, const Duration(milliseconds: 2150), over: margin);
    expect(find.text('2 / 3'), findsOneWidget);
    expect(innerOffset(tester), 0);
    // 쉬었다가 굴리면 그 카드 안이 움직인다.
    await wheel(tester, 60, const Duration(seconds: 3));
    expect(innerOffset(tester), 60);
    await wheel(tester, -60, const Duration(seconds: 4));
    expect(innerOffset(tester), 0);

    // 키보드: 카드 안을 먼저 움직이고 끝에서 넘긴다.
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('1 / 3'), findsOneWidget);
    expect(innerOffset(tester), 0);
    var presses = 0;
    while (find.text('1 / 3').evaluate().isNotEmpty && presses < 20) {
      await press(tester, LogicalKeyboardKey.arrowDown);
      presses++;
    }
    expect(presses, greaterThan(1));
    expect(find.text('2 / 3'), findsOneWidget);

    // 터치: 조금 끌면 카드 안이 움직이고, 끝을 지나 더 끌면 한 장만 넘어간다.
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('1 / 3'), findsOneWidget);
    await tester.drag(find.byType(PageView), const Offset(0, -80));
    await tester.pumpAndSettle();
    expect(innerOffset(tester), greaterThan(0));
    expect(find.text('1 / 3'), findsOneWidget);
    await tester.drag(find.byType(PageView), Offset(0, -extent - 400));
    await tester.pumpAndSettle();
    expect(find.text('2 / 3'), findsOneWidget);
    // 맨 위에서 아래로 더 끌면 이전 공지로 돌아간다.
    await tester.drag(find.byType(PageView), const Offset(0, 300));
    await tester.pumpAndSettle();
    expect(find.text('1 / 3'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('모션 줄이기 설정이면 넘길 때 움직이지 않고 바로 바뀐다', (tester) async {
    await open(tester, path);
    await tester.tap(navButton('다음 공지'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    // 기본은 미끄러지며 넘어가 두 장이 함께 보인다.
    expect(find.text(titleA), findsOneWidget);
    expect(find.text(titleB), findsOneWidget);
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox());

    tester.binding.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(
      tester.binding.platformDispatcher.clearAccessibilityFeaturesTestValue,
    );
    await open(tester, path);
    await tester.tap(navButton('다음 공지'));
    await tester.pump();
    expect(find.text(titleA), findsNothing);
    expect(find.text(titleB), findsOneWidget);
    expect(find.text('2 / 3'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pump();
    expect(find.text(titleB), findsNothing);
    expect(find.text('3 / 3'), findsOneWidget);
  });

  testWidgets('목록에서 열어 상세를 다녀와도 보던 공지·초점이 그대로고, 돌아가면 목록의 스크롤·초점이 복원된다', (
    tester,
  ) async {
    final browser = FakeBrowser();
    await mount(tester, '/list', 390, browser: browser);
    final vertical = find.byWidgetPredicate(
      (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
    );
    await tester.drag(vertical, const Offset(0, -350));
    await tester.pumpAndSettle();
    final before = tester.state<ScrollableState>(vertical).position.pixels;
    expect(before, greaterThan(100));
    final cards = tester
        .widgetList<NoticeCard>(find.byType(NoticeCard))
        .map((card) => card.notice)
        .take(3)
        .toList();
    final router = routerOf(tester);
    // 브라우저 기록을 흉내 낸다(앱 뒤로는 이전 주소를 알린다).
    final stack = ['/list'];
    browser.onBack = () {
      stack.removeLast();
      unawaited(pushRoute(tester, stack.last));
    };
    // 카드를 눌러 연 것처럼 누른 요소를 남긴다(Pressable.returnTag가 하는 일).
    router.markReturn('card:${cards[1].id}');
    router.go('/shorts', shortsParams(cards.map((n) => n.id), at: cards[1].id));
    await tester.pumpAndSettle();
    stack.add(router.route.uri.toString());
    expect(find.text('2 / 3'), findsOneWidget);
    expect(find.text(cards[1].title), findsOneWidget);
    // 앱 안에서 들어왔으므로 '뒤로'다.
    expect(navButton('뒤로'), findsOneWidget);
    expect(navButton('목록으로'), findsNothing);

    await tapNav(tester, '다음 공지');
    expect(find.text('3 / 3'), findsOneWidget);
    await tester.tap(find.text('전체 내용·근거 보기'));
    await tester.pumpAndSettle();
    stack.add(router.route.uri.toString());
    expect(
      tester.widget<NoticeDetailPage>(find.byType(NoticeDetailPage)).id,
      cards[2].id,
    );
    // 상세의 뒤로 → 보던 세 번째 공지와 그 단추로 돌아온다.
    await tester.tap(
      find.descendant(
        of: find.byType(DetailActions),
        matching: navButton('뒤로'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('3 / 3'), findsOneWidget);
    expect(find.text(cards[2].title), findsOneWidget);
    expect(focusedButton(tester), '전체 내용·근거 보기');

    // Esc → 목록: 스크롤과, 쇼츠를 연 공지 카드의 초점이 복원된다.
    await press(tester, LogicalKeyboardKey.escape);
    expect(find.byType(NoticeListPage), findsOneWidget);
    expect(stack, ['/list']);
    expect(
      tester.state<ScrollableState>(vertical).position.pixels,
      closeTo(before, 1),
    );
    expect(
      FocusManager.instance.primaryFocus!.context!
          .findAncestorWidgetOfExactType<NoticeCard>()
          ?.notice
          .id,
      cards[1].id,
    );

    // 같은 묶음을 새로 열면 지난번 상세에서 돌아온 자리가 아니라 at부터 시작한다.
    router.go('/shorts', shortsParams(cards.map((n) => n.id), at: cards[0].id));
    await tester.pumpAndSettle();
    expect(find.text('1 / 3'), findsOneWidget);
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('상세에서 돌아온 긴 카드는 초점을 받은 단추가 보이는 끝에서 시작한다', (tester) async {
    final browser = shortsBrowser();
    await open(tester, '$path&at=$a', browser: browser, height: 600);
    final shorts = routerOf(tester).route.uri.toString();
    browser.onBack = () => unawaited(pushRoute(tester, shorts));
    final more = find.text('전체 내용·근거 보기');
    await tester.ensureVisible(more);
    await tester.pumpAndSettle();
    await tester.tap(more);
    await tester.pumpAndSettle();
    expect(find.byType(NoticeDetailPage), findsOneWidget);
    await tester.tap(
      find.descendant(
        of: find.byType(DetailActions),
        matching: navButton('뒤로'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('1 / 3'), findsOneWidget);
    expect(focusedButton(tester), '전체 내용·근거 보기');
    // 맨 위에서 시작하면 화면보다 긴 카드에서 초점이 아래 줄 밑에 가린다.
    expect(innerOffset(tester), greaterThan(0));
    expect(
      tester.getRect(more).bottom,
      lessThanOrEqualTo(tester.getRect(navButton('다음 공지')).top),
    );
    // 그 카드를 떠났다 다시 오면 다른 카드처럼 맨 위에서 시작한다.
    await tapNav(tester, '다음 공지');
    await tapNav(tester, '이전 공지');
    expect(innerOffset(tester), 0);
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('앱 뒤로를 빠르게 두 번 눌러도 한 번만 돌아간다', (tester) async {
    var backs = 0;
    final browser = FakeBrowser()..onBack = () => backs++;
    await mount(tester, '/list', 390, browser: browser);
    routerOf(tester).go('/shorts', shortsParams(['edu-pottery', 'evt-book']));
    await tester.pumpAndSettle();
    await tester.tap(navButton('뒤로'));
    await tester.tap(navButton('뒤로'), warnIfMissed: false);
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    expect(backs, 1);
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('링크로 바로 들어오면 목록으로 나가고 시제품 공지도 가진 값만 보인다', (tester) async {
    await mount(
      tester,
      '/shorts?ids=edu-pottery,sup-youth&at=edu-pottery',
      390,
    );
    expect(find.text('퇴근 후, 나를 위한 생활 도예'), findsOneWidget);
    expect(find.text('1 / 2'), findsOneWidget);
    // 시제품 포스터는 분류 그림이 아니므로 표시를 붙이지 않는다.
    expect(find.text('분류 그림 · 공지 원본 아님'), findsNothing);
    expect(find.text('11월 20일(금)'), findsOneWidget);
    expect(find.text('11.25 — 12.16 · 매주 수요일 19:00–21:00'), findsOneWidget);
    expect(find.text('무료'), findsOneWidget);
    await tapNav(tester, '다음 공지');
    // 비용·일정이 없는 공지는 그 줄이 없다.
    expect(find.text('청년 구직활동 준비 지원'), findsOneWidget);
    expect(find.text('비용'), findsNothing);
    expect(find.text('진행 일정'), findsNothing);
    expect(find.text('비용 확인 필요'), findsNothing);
    // 앱 안 기록이 없으므로 '목록으로'이고 Esc도 목록으로 간다.
    expect(navButton('뒤로'), findsNothing);
    await press(tester, LogicalKeyboardKey.escape);
    expect(find.byType(NoticeListPage), findsOneWidget);
  });

  testWidgets('저장하면 알리고, 원문 안내창의 Esc는 쇼츠를 떠나지 않는다', (tester) async {
    final semantics = tester.ensureSemantics();
    var backs = 0;
    final browser = shortsBrowser()..onBack = () => backs++;
    final state = await open(tester, path, browser: browser);
    await tester.tap(find.byType(SaveButton));
    await tester.pumpAndSettle();
    expect(state.saved.containsKey(a), isTrue);
    expect(
      tester.getSemantics(find.text('관심정보에 저장했어요.')),
      isSemantics(isLiveRegion: true),
    );
    expect(find.bySemanticsLabel('관심정보 저장됨, 해제'), findsOneWidget);
    // 시험 자료는 예시 출처라 안내창이 뜬다.
    await tester.tap(navButton('원문 보기'));
    await tester.pumpAndSettle();
    expect(find.text('예시 소식 안내'), findsOneWidget);
    await press(tester, LogicalKeyboardKey.escape);
    expect(find.text('예시 소식 안내'), findsNothing);
    expect(find.text(titleA), findsOneWidget);
    expect(backs, 0);
    await tester.pump(const Duration(seconds: 4));
    semantics.dispose();
  });

  testWidgets('불러오는 동안 자리 표시와 뒤로 가기를 보이고, 받으면 at 공지를 연다', (tester) async {
    Completer<void>? gate;
    final browser = shortsBrowser(
      list: () async {
        await gate?.future;
        return null;
      },
    );
    final state = await open(tester, '$path&at=$c', browser: browser);
    gate = Completer<void>();
    unawaited(state.reload());
    await tester.pump();
    await tester.pump(Skeleton.delay);
    expect(find.bySemanticsLabel('소식을 불러오는 중'), findsOneWidget);
    expect(find.byType(PageView), findsNothing);
    expect(navButton('목록으로'), findsOneWidget);
    gate.complete();
    await tester.pumpAndSettle();
    expect(find.text('3 / 3'), findsOneWidget);
    expect(find.text(titleC), findsOneWidget);
    // 받은 뒤에도 키보드가 바로 듣는다.
    await press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.text('2 / 3'), findsOneWidget);
  });

  testWidgets('업데이트 안내(503)는 스스로 다시 불러와 쇼츠를 연다', (tester) async {
    var updating = true;
    MaintenancePanel.reset();
    final browser = shortsBrowser(
      list: () async =>
          updating ? failure(503, 'MAINTENANCE', retryable: true) : null,
    );
    await open(tester, path, browser: browser);
    expect(find.byType(MaintenancePanel), findsOneWidget);
    expect(find.text('자료를 불러오지 못했어요.'), findsNothing);
    expect(navButton('목록으로'), findsOneWidget);
    updating = false;
    await tester.pump(const Duration(seconds: 12));
    await tester.pumpAndSettle();
    expect(find.byType(MaintenancePanel), findsNothing);
    expect(find.text(titleA), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('공개본 교체(409)는 사용자가 고른 뒤 새로 읽고, 일시 오류는 다시 시도한다', (tester) async {
    HttpResult? answer = HttpResult(
      409,
      jsonEncode({
        'error': {
          'code': 'SNAPSHOT_RETIRED',
          'message': '공개본이 교체됐어요.',
          'field_errors': [],
          'retryable': false,
        },
        'current_snapshot_id': '30000000-0000-4000-8000-000000000009',
        'request_id': 'r9',
      }),
    );
    final browser = shortsBrowser(list: () async => answer);
    await open(tester, path, browser: browser);
    expect(find.text('새로운 공개본이 있어요.'), findsOneWidget);
    expect(find.byType(PageView), findsNothing);
    int lists() => browser.requests
        .where((r) => r.url.endsWith('/citizen/notices'))
        .length;
    // 스스로 다시 읽지 않는다.
    final before = lists();
    await tester.pump(const Duration(seconds: 30));
    expect(lists(), before);
    answer = failure(500, 'INTERNAL', retryable: true);
    await tester.tap(navButton('새 공개본으로 다시 보기'));
    await tester.pumpAndSettle();
    expect(find.text('자료를 불러오지 못했어요.'), findsOneWidget);
    answer = null;
    await tester.tap(navButton('다시 시도'));
    await tester.pumpAndSettle();
    expect(find.text(titleA), findsOneWidget);
    expect(find.text('1 / 3'), findsOneWidget);
  });

  testWidgets('묶음의 공개본이 지금 공개본과 다르면 묶음을 보이지 않고 홈 일정표로 안내한다', (tester) async {
    const current = '30000000-0000-4000-8000-000000000001',
        old = '30000000-0000-4000-8000-000000000000';
    // 같은 공개본이면 그대로 연다.
    final state = await open(tester, '$path&snapshot_id=$current');
    expect(state.repository.snapshot, current);
    expect(find.text('1 / 3'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    // 예전 공개본에서 만든 묶음은 같은 ID가 지금 목록에 있어도 보이지 않는다.
    await open(tester, '$path&snapshot_id=$old');
    expect(find.byType(PageView), findsNothing);
    expect(find.text(titleA), findsNothing);
    expect(find.text('공개 자료가 새로 바뀌었어요.'), findsOneWidget);
    expect(navButton('목록으로'), findsOneWidget);
    await tester.tap(navButton('홈 일정표로'));
    await tester.pumpAndSettle();
    expect(routerOf(tester).route.path, '/home');
    expect(tester.takeException(), isNull);
  });

  testWidgets('공개 목록에 없는 공지는 건너뛰고, 하나도 없으면 없음을 알린다', (tester) async {
    const gone = '20000000-0000-4000-8000-000000000999';
    await open(tester, '/shorts?ids=$gone,$b,$c&at=$gone');
    expect(find.text('1 / 2'), findsOneWidget);
    expect(find.text(titleB), findsOneWidget);
    await tester.pumpWidget(const SizedBox());

    for (final empty in ['/shorts?ids=$gone', '/shorts']) {
      await open(tester, empty);
      expect(find.text('소식을 찾을 수 없어요.'), findsOneWidget, reason: empty);
      expect(find.byType(PageView), findsNothing);
      expect(navButton('목록으로'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }
    await open(tester, '/shorts');
    await tester.tap(navButton('홈으로'));
    await tester.pumpAndSettle();
    expect(routerOf(tester).route.path, '/home');
  });

  for (final (width, scale) in [(320.0, 2.0), (390.0, 1.0), (1280.0, 1.0)]) {
    testWidgets('$width폭·글자 $scale배에서 넘치지 않는다', (tester) async {
      await mount(
        tester,
        path,
        width,
        scale: scale,
        browser: shortsBrowser(),
        mode: 'api',
      );
      expect(find.text(titleA), findsOneWidget);
      await tapNav(tester, '다음 공지');
      await tapNav(tester, '다음 공지');
      expect(find.text(titleC), findsOneWidget);
      // 넓은 화면에서는 가운데 한 단으로 둔다.
      expect(
        tester.getSize(find.byType(PageView)).width,
        lessThanOrEqualTo(480),
      );
      expect(tester.takeException(), isNull);
    });
  }
}
