import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/skeleton.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/home/page.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/features/shorts/page.dart';

import 'citizen_api_test.dart' show listNotice;
import 'past_toggle_test.dart'
    show
        browserTo,
        button,
        cardTitles,
        fact,
        listQuery,
        pushRoute,
        scrollOffset;
import 'screens_test.dart' show mount, tapText;
import 'shorts_test.dart' show navButton, routerOf;
import 'support.dart';

// 시험의 오늘은 2026-11-15(일, 한국 시각)이다. 일정표는 11-15(일)~11-21(토)를 보인다.
const prefix = '20000000-0000-4000-8000-00000000';
const longTarget =
    '안성시에 주소를 둔 만 19세 이상 시민 가운데 최근 3년 안에 같은 과정을 수료하지 않았고 '
    '주 2회 평일 저녁 수업에 모두 참석할 수 있는 분';
const notices = [
  // (id 끝자리, 제목, API 분야, 신청 기간, 진행 일정, 읍면동(null이면 안성시 전체))
  // 0004는 기본 변경 자료('달라진 소식')에 들어 있는 공지다.
  (
    '0004',
    '내일 마감 강좌',
    'education',
    '2026-11-10~2026-11-16',
    '2026-12-01',
    null,
  ),
  ('0201', '내일 마감 행사', 'culture', '2026-11-10~2026-11-16', '2026-12-05', '공도읍'),
  ('0202', '내일 마감 지원', 'support', '2026-11-01~2026-11-16', null, null),
  (
    '0203',
    '내일 마감 넷째',
    'education',
    '2026-11-12~2026-11-16',
    '2026-12-10',
    null,
  ),
  (
    '0204',
    '엿새 뒤 마감 강좌',
    'education',
    '2026-11-10~2026-11-21',
    '2026-12-03',
    null,
  ),
  (
    '0205',
    '이레 뒤 마감 강좌',
    'education',
    '2026-11-10~2026-11-22',
    '2026-12-04',
    null,
  ),
  ('0206', '긴 글 안내 교육', 'education', null, '2026-12-20', null),
  ('0207', '열린 마감 행사', 'culture', '2026-11-01 ~ 선착순 마감', '2026-12-21', null),
  (
    '0210',
    '도로 공사 하나',
    'construction_traffic',
    null,
    '2026-11-01~2026-12-31',
    null,
  ),
  (
    '0211',
    '도로 공사 둘',
    'construction_traffic',
    null,
    '2026-11-01~2026-12-31',
    '공도읍',
  ),
  (
    '0212',
    '도로 공사 셋',
    'construction_traffic',
    null,
    '2026-11-01~2026-12-31',
    null,
  ),
  (
    '0213',
    '도로 공사 넷',
    'construction_traffic',
    null,
    '2026-11-01~2026-12-31',
    null,
  ),
  (
    '0214',
    '도로 공사 다섯',
    'construction_traffic',
    null,
    '2026-11-01~2026-12-31',
    null,
  ),
  ('0220', '생활 안내', 'living', null, null, null),
  ('0230', '끝난 행사', 'culture', null, '2026-11-01~2026-11-10', null),
];
const tomorrow = ['내일 마감 강좌', '내일 마감 행사', '내일 마감 지원', '내일 마감 넷째'];

/// 위 공지와 그 장소를 돌려주는 시민 API. 나머지(상세·변경)는 기본 시험 자료다.
FakeBrowser homeBrowser([
  List<(String, String, String, String?, String?, String?)> items = notices,
]) {
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final json = fixture('citizen-list-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, title, category, application, schedule, _) in items)
            listNotice()
              ..['event_id'] = '$prefix$id'
              ..['title'] = title
              ..['categories'] = [category]
              ..['target'] = fact(title.startsWith('긴 글') ? longTarget : '시민')
              ..['occurrences'] = fact(schedule)
              ..['application_period'] = fact(application),
        ];
        return HttpResult(200, jsonEncode(json));
      }
      if (url.contains('/citizen/notices/places')) {
        final json = fixture('citizen-places-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, _, _, _, _, district) in items)
            {
              'event_id': '$prefix$id',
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

final calendar = find.byKey(const ValueKey('home-due-calendar'));
final strip = find.byKey(const ValueKey('home-notice-strip'));
Finder day(int i) => find.byKey(ValueKey('due-day-$i'));

/// 요일 칸의 화면 읽기 이름과 거기 적힌 건수.
String dayLabel(WidgetTester tester, int i) =>
    tester.widget<Pressable>(day(i)).label!;
int dayCount(WidgetTester tester, int i) => int.parse(
  RegExp(r'마감 (\d+)건').firstMatch(dayLabel(tester, i))?.group(1) ?? '0',
);
List<int> dayCounts(WidgetTester tester) => [
  for (var i = 0; i < 7; i++) dayCount(tester, i),
];

/// 일정표 머리줄(화면 읽기 이름은 한 문장이다).
final headline = find.byWidgetPredicate(
  (w) => w is Text && (w.semanticsLabel ?? '').startsWith('우리 동네 공개 공지'),
);
String headlineText(WidgetTester tester) =>
    tester.widget<Text>(headline).semanticsLabel!;

/// 일정표 아래 공지 줄의 제목(위에서부터).
List<String> rowTitles(WidgetTester tester) => tester
    .widgetList<Pressable>(
      find.byWidgetPredicate(
        (w) =>
            w is Pressable &&
            (w.label ?? '').contains('신청 마감') &&
            w.label!.endsWith(', 상세 보기'),
      ),
    )
    .map((p) => p.label!.split(', ').first)
    .toList();

Future<void> tapFirst(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder.first);
  await tester.tap(finder.first);
  await tester.pumpAndSettle();
}

Future<AppState> home(
  WidgetTester tester,
  double width, {
  double scale = 1,
  FakeBrowser? browser,
}) async {
  // 같은 시험에서 다시 열 때는 앞 앱을 완전히 내린다(라우터가 처음 받은 상태를 붙들고 있다).
  await tester.pumpWidget(const SizedBox());
  return mount(
    tester,
    '/home',
    width,
    scale: scale,
    browser: browser ?? homeBrowser(),
    mode: 'api',
  );
}

double top(WidgetTester tester, Finder finder) =>
    tester.getTopLeft(finder.first).dy;

double contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return ((x > y ? x : y) + .05) / ((x > y ? y : x) + .05);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  // 줄바꿈과 칸 크기를 실제 화면처럼 재려고 본문 글꼴을 쓴다.
  setUpAll(
    () =>
        (FontLoader('sans-serif')..addFont(
              Future.value(
                ByteData.sublistView(
                  File('assets/fonts/NotoSansKR.ttf').readAsBytesSync(),
                ),
              ),
            ))
            .load(),
  );

  testWidgets('목록의 7일 내 마감·신청 기간 중·마감순은 확인된 신청 기간으로 동작하고 홈 건수와 맞는다', (
    tester,
  ) async {
    await home(tester, 1280);
    expect(headlineText(tester), endsWith('확인된 5건'));
    const unsure = '신청 기간을 확인한 공지만 보여요. 확인하지 못한 공지는 빠져 있어요.';
    // 필터·옛 링크의 '7일 내 마감'(period=deadline)은 홈 일정표와 같은 마감 조회로 읽는다.
    await browserTo(tester, '/list?period=deadline');
    expect(find.text('이 정보는 아직 준비 중이에요.'), findsNothing);
    expect(button('7일간 신청 마감'), findsOneWidget);
    expect(cardTitles(tester), [...tomorrow, '엿새 뒤 마감 강좌']);
    expect(find.text(unsure), findsOneWidget);
    // 마감 조회에는 지난 소식이 들 수 없어 토글을 두지 않는다.
    expect(button('지난 소식 포함'), findsNothing);
    // 필터 창은 마감 조회를 '7일 내 신청 마감'으로 보이고, 다른 기간을 고르면 푼다.
    await tapFirst(tester, button('필터'));
    expect(tester.widget<UiButton>(button('7일 내 신청 마감')).selected, isTrue);
    await tester.tap(button('전체').last);
    await tapFirst(tester, button('조건 적용'));
    expect(listQuery(tester).due, isEmpty);
    expect(cardTitles(tester), hasLength(14));
    // 신청 기간 중: 지금 신청 기간 안이라고 확인된 공지만(D+7 마감 포함, 선착순·기간 없는 공지는 빠진다).
    // 접수 시간·방법은 원문에서 확인하라고 덧붙인다(test/apply_period_test.dart).
    await browserTo(tester, '/list?open=1');
    expect(cardTitles(tester).toSet(), {
      ...tomorrow,
      '엿새 뒤 마감 강좌',
      '이레 뒤 마감 강좌',
    });
    expect(find.textContaining('접수 시간과 방법은 원문에서 확인해 주세요'), findsOneWidget);
    // 마감순: 마감이 지나지 않은 공지가 마감이 가까운 순으로 앞에 오고, 마감을 확인하지 못한 공지는 뒤에 남는다.
    await browserTo(tester, '/list?sort=deadline');
    expect(cardTitles(tester), hasLength(14));
    expect(cardTitles(tester).take(6), [
      ...tomorrow,
      '엿새 뒤 마감 강좌',
      '이레 뒤 마감 강좌',
    ]);
    expect(find.textContaining('마감이 지나지 않은 공지부터'), findsOneWidget);
    expect(find.text(unsure), findsNothing);
    // 비용·진행 일정을 읽어야 하는 조건은 아직 준비 중으로 알린다.
    for (final path in ['/list?period=week', '/list?free=1']) {
      await browserTo(tester, path);
      expect(find.text('이 정보는 아직 준비 중이에요.'), findsOneWidget);
      expect(find.textContaining('무료·이번 주 진행은'), findsOneWidget);
    }
  });

  testWidgets('목록에서 연 상세를 새로고침해도 목록으로는 보던 동네·정렬·검색·지난 소식 보기·마감 조회로 돌아간다', (
    tester,
  ) async {
    for (final path in [
      '/list?q=마감&district=공도읍&sort=deadline&past=1',
      '/list?district=$citywide&past=only',
      '/search?district=$citywide&due=7d',
      // 동네 없이 들어와 관심 동네(안성시 전체)가 주소에 적힌 뒤 연 상세.
      '/list?cat=education&sort=relevant',
    ]) {
      await home(tester, 390);
      await browserTo(tester, path);
      final before = listQuery(tester).params;
      expect(before['district'], isNotNull, reason: path);
      await tapFirst(tester, find.byType(NoticeCard));
      expect(find.byType(NoticeDetailPage), findsOneWidget, reason: path);
      final uri = routerOf(tester).route.uri.toString();
      // 새로고침: 앱을 내리고 같은 주소로 다시 연다(앱 안 기록 없음).
      await tester.pumpWidget(const SizedBox());
      await mount(tester, uri, 390, browser: homeBrowser(), mode: 'api');
      await tester.tap(
        find.descendant(
          of: find.byType(DetailActions),
          matching: navButton('목록으로'),
        ),
      );
      await tester.pumpAndSettle();
      expect(routerOf(tester).route.path, Uri.parse(path).path, reason: path);
      expect(listQuery(tester).params, before, reason: path);
      await tester.pump(AppRouter.backTimeout);
    }
  });

  testWidgets(
    '동네·정렬·검색, 지난 소식 보기, 마감 조회는 주소에 함께 남고 초기화·분야 탭·검색에서 같은 규칙으로 움직인다',
    (tester) async {
      final state = await home(tester, 1280);
      state.savePreferences(
        state.settings.copyWith(district: '공도읍', interests: ['education']),
      );
      await tester.pumpAndSettle();
      const full = '/list?q=마감&sort=relevant&past=1&due=7d';
      // 동네 없이 들어오면 적용한 관심 동네만 주소에 더하고 나머지 값은 그대로 둔다.
      await browserTo(tester, full);
      expect(listQuery(tester).params, {
        'q': '마감',
        'district': '공도읍',
        'sort': 'relevant',
        'past': '1',
        'due': '7d',
      });
      // 조건 초기화: 검색어와 지난 소식 보기는 남기고, 마감 조회·정렬은 풀며 안성시 전체로 넓힌다.
      await tapFirst(tester, button('조건 초기화'));
      expect(listQuery(tester).params, {
        'q': '마감',
        'district': citywide,
        'past': '1',
      });
      // 분야 탭: 동네와 지난 소식 보기는 따라가고 검색어·정렬·마감 조회는 두고 간다.
      await browserTo(tester, '$full&district=공도읍');
      await tester.tap(find.text('교육·배움').first);
      await tester.pumpAndSettle();
      expect(listQuery(tester).params, {
        'cat': 'education',
        'district': '공도읍',
        'past': '1',
      });
      // 검색 아이콘: 동네만 따라가고, 검색 전 화면에 적용한 동네가 보인다.
      await tester.tap(find.byTooltip('검색'));
      await tester.pumpAndSettle();
      expect(listQuery(tester).params, {'district': '공도읍'});
      expect(find.text('이런 소식은 어떠세요?'), findsOneWidget);
      expect(find.text('동네: 공도읍'), findsOneWidget);
      // 검색 화면도 지난 소식 보기가 주소에 있으면 추천 대신 목록을 보이고, 검색해도 그 값을 지킨다.
      await browserTo(tester, '/search?district=$citywide&past=1');
      expect(find.text('이런 소식은 어떠세요?'), findsNothing);
      await tester.enterText(find.byType(TextField), '강좌');
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pumpAndSettle();
      expect(listQuery(tester).params, {
        'q': '강좌',
        'district': citywide,
        'past': '1',
      });
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('요일별 합·머리줄 건수·연결된 목록 건수가 동네마다 같다', (tester) async {
    final state = await home(tester, 390);
    for (final district in [citywide, '공도읍', '대덕면']) {
      state.savePreferences(state.settings.copyWith(district: district));
      await browserTo(tester, '/home');
      final area = NoticeQuery(district: district);
      final total = state.current.where((n) => n.inDistrict(district)).length;
      final counts = dayCounts(tester);
      final week = counts.reduce((a, b) => a + b);
      expect(week, greaterThan(0), reason: district);
      expect(
        headlineText(tester),
        '우리 동네 공개 공지 $total건 중 오늘부터 7일간 신청 마감이 확인된 $week건',
      );
      // 건수 M은 마감 조회 목록으로 간다(모집 중 조건 없이, 미지원 안내 없이).
      await tapFirst(tester, button('마감 $week건 모두 보기'));
      expect(listQuery(tester).params, area.copyWith(due: '7d').params);
      expect(find.text('이 정보는 아직 준비 중이에요.'), findsNothing);
      expect(find.text('현재 불러온 $week건 내 결과'), findsOneWidget);
      expect(cardTitles(tester), hasLength(week));
      expect(find.text('정렬'), findsNothing);
      // 요일 칸의 건수는 그날 마감 목록의 건수와 같다.
      for (var i = 0; i < 7; i++) {
        if (counts[i] == 0) continue;
        await browserTo(tester, '/home');
        await tapFirst(tester, day(i));
        expect(dayLabel(tester, i), endsWith('마감 ${counts[i]}건, 선택됨'));
        final date = DateTime.utc(2026, 11, 15 + i);
        await tapFirst(
          tester,
          button(
            '${date.month}월 ${date.day}일(${'일월화수목금토'[i]}) 마감 ${counts[i]}건 모두 보기',
          ),
        );
        expect(
          listQuery(tester).params,
          area.copyWith(due: date.toIso8601String().substring(0, 10)).params,
        );
        expect(cardTitles(tester), hasLength(counts[i]));
        expect(find.text('현재 불러온 ${counts[i]}건 내 결과'), findsOneWidget);
      }
      // 건수 N과 '전체 보기'는 그 동네의 전체 목록이다.
      await browserTo(tester, '/home');
      await tapFirst(tester, button('전체 보기'));
      expect(listQuery(tester).params, area.params);
      expect(find.text('현재 불러온 $total건 내 결과'), findsOneWidget);
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('오늘부터 D+6까지만 세고 한국 자정에 하루씩 넘어간다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 11, 15, 14, 59, 59);
    final state = await home(tester, 390);
    expect(dayLabel(tester, 0), '11월 15일 일요일, 오늘, 마감 없음');
    expect(dayLabel(tester, 1), '11월 16일 월요일, 마감 4건, 선택됨');
    expect(dayLabel(tester, 6), '11월 21일 토요일, 마감 1건');
    // D+7(11-22) 마감은 아직 세지 않는다.
    expect(dayCounts(tester), [0, 4, 0, 0, 0, 0, 1]);
    expect(headlineText(tester), endsWith('확인된 5건'));
    final tallies = HomePage.tallies;
    // 한국 자정(15:00Z). 화면을 다시 그리면 기준일이 바뀌어 다시 센다.
    appClock = () => DateTime.utc(2026, 11, 15, 15);
    state.toggleSaved(state.items.first);
    await tester.pumpAndSettle();
    expect(HomePage.tallies, tallies + 1);
    expect(dayLabel(tester, 0), '11월 16일 월요일, 오늘, 마감 4건, 선택됨');
    expect(dayLabel(tester, 6), '11월 22일 일요일, 마감 1건');
    expect(dayCounts(tester), [4, 0, 0, 0, 0, 1, 1]);
    expect(headlineText(tester), endsWith('확인된 6건'));
  });

  testWidgets('열어 둔 홈은 한국 자정을 넘기거나 앱으로 돌아오면 스스로 다시 그려 목록 건수와 맞춘다', (
    tester,
  ) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    appClock = () => DateTime.utc(2026, 11, 15, 14, 59, 59);
    await home(tester, 390);
    expect(dayCounts(tester), [0, 4, 0, 0, 0, 0, 1]);
    // 한국 자정(15:00Z)이 지나면 누르거나 저장하지 않아도 요일 띠가 넘어간다.
    appClock = () => DateTime.utc(2026, 11, 15, 15, 0, 1);
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
    expect(dayLabel(tester, 0), '11월 16일 월요일, 오늘, 마감 4건, 선택됨');
    expect(dayCounts(tester), [4, 0, 0, 0, 0, 1, 1]);
    // 홈의 건수와 거기서 여는 목록의 건수가 같다.
    expect(headlineText(tester), endsWith('확인된 6건'));
    await tapFirst(tester, button('마감 6건 모두 보기'));
    expect(cardTitles(tester), hasLength(6));
    // 잠들었다 돌아온 탭(타이머가 밀린 경우)은 돌아오는 즉시 다시 그린다.
    await browserTo(tester, '/home');
    appClock = () => DateTime.utc(2026, 11, 16, 15, 0, 1);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(dayLabel(tester, 0), startsWith('11월 17일 화요일, 오늘, 마감 없음'));
    expect(dayCounts(tester), [0, 0, 0, 0, 1, 1, 0]);
    expect(tester.takeException(), isNull);
  });

  testWidgets('집계는 공개본·지역·기준일이 바뀔 때만 다시 센다', (tester) async {
    final state = await home(tester, 390);
    final tallies = HomePage.tallies;
    // 저장·해제처럼 화면만 다시 그리는 변화는 공지를 다시 훑지 않는다.
    state.toggleSaved(state.items.first);
    await tester.pumpAndSettle();
    await tapFirst(tester, day(6));
    await browserTo(tester, '/list');
    await browserTo(tester, '/home');
    expect(HomePage.tallies, tallies);
    state.savePreferences(state.settings.copyWith(district: '공도읍'));
    await tester.pumpAndSettle();
    expect(HomePage.tallies, tallies + 1);
    await state.reload();
    await tester.pumpAndSettle();
    expect(HomePage.tallies, greaterThan(tallies + 1));
  });

  testWidgets('오늘 마감 시각이 지난 공지는 그날 칸에 남고 접수 종료로 적는다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    const evening = (
      '0301',
      '저녁에 닫는 모집',
      'support',
      '2026-11-10 10:00 ~ 2026-11-15 18:00',
      null,
      null,
    );
    const midnight = (
      '0302',
      '오늘까지 받는 모집',
      'support',
      '2026-11-10~2026-11-15',
      null,
      null,
    );
    const next = (
      '0303',
      '내일까지 받는 모집',
      'support',
      '2026-11-10~2026-11-16',
      null,
      null,
    );
    // 한국 시각 17:59 — 오늘 마감 둘 다 신청할 수 있다.
    appClock = () => DateTime.utc(2026, 11, 15, 8, 59);
    var state = await home(
      tester,
      390,
      browser: homeBrowser([evening, midnight, next]),
    );
    expect(state.items.first.deadline, '2026-11-15T18:00');
    expect(dayLabel(tester, 0), '11월 15일 일요일, 오늘, 마감 2건, 선택됨');
    expect(rowTitles(tester), ['저녁에 닫는 모집', '오늘까지 받는 모집']);
    expect(find.textContaining('접수 종료'), findsNothing);
    expect(find.text('18:00 신청 마감 · 지원·혜택 · 안성시 전체'), findsOneWidget);
    // 마감 시각 전에는 다시 그려도 날짜별 목록을 다시 훑거나 정렬하지 않는다(집계 때 나눠 둔 목록을 쓴다).
    final tallies = HomePage.tallies;
    state.toggleSaved(state.items.first);
    await tester.pumpAndSettle();
    expect(HomePage.tallies, tallies);
    expect(rowTitles(tester), ['저녁에 닫는 모집', '오늘까지 받는 모집']);
    // 18:00 — 누르지 않아도 마감 시각을 넘기면 한 번 다시 세어 순서와 글자를 바꾼다.
    // 건수는 그대로이고, 끝난 공지는 뒤로 간다.
    appClock = () => DateTime.utc(2026, 11, 15, 9, 0, 1);
    await tester.pump(const Duration(minutes: 1, seconds: 2));
    await tester.pumpAndSettle();
    expect(HomePage.tallies, tallies + 1);
    expect(dayLabel(tester, 0), '11월 15일 일요일, 오늘, 마감 2건, 선택됨');
    expect(rowTitles(tester), ['오늘까지 받는 모집', '저녁에 닫는 모집']);
    expect(find.text('접수 종료 · 18:00 신청 마감 · 지원·혜택 · 안성시 전체'), findsOneWidget);
    await tapFirst(tester, button('11월 15일(일) 마감 2건 모두 보기'));
    expect(cardTitles(tester), ['오늘까지 받는 모집', '저녁에 닫는 모집']);
    // 오늘 마감이 모두 끝났으면 다음 마감일을 고른 채로 연다. 오늘 칸은 건수와 함께 남아 있다.
    state = await home(tester, 390, browser: homeBrowser([evening, next]));
    expect(dayLabel(tester, 0), '11월 15일 일요일, 오늘, 마감 1건');
    expect(dayLabel(tester, 1), '11월 16일 월요일, 마감 1건, 선택됨');
    expect(rowTitles(tester), ['내일까지 받는 모집']);
    expect(headlineText(tester), endsWith('확인된 2건'));
    await tapFirst(tester, day(0));
    expect(rowTitles(tester), ['저녁에 닫는 모집']);
    expect(find.textContaining('접수 종료 · 18:00 신청 마감'), findsOneWidget);
  });

  testWidgets('확인된 마감이 없으면 일정표 대신 공개 공지 띠를 보인다', (tester) async {
    // 기본 시험 공지의 신청 마감은 11-25(D+10)다.
    final state = await mount(
      tester,
      '/home',
      390,
      browser: FakeBrowser(),
      mode: 'api',
    );
    expect(state.items.single.deadline, '2026-11-25');
    expect(calendar, findsNothing);
    expect(strip, findsOneWidget);
    expect(find.text('오늘부터 7일 안에 신청 마감이 확인된 공지는 없어요.'), findsOneWidget);
    // 띠의 공지가 이 동네의 전부면(3건 이하) 채울 공지가 없으므로 아래 카드에도 그대로 둔다.
    expect(cardTitles(tester), ['합성 시민 공지 😀']);
    expect(tester.takeException(), isNull);
  });

  testWidgets('공개 공지 띠에 나온 공지도 아래 미리보기에서 빼고 다음 공지로 채운다', (tester) async {
    // 신청 마감이 확인된 공지가 없는 7건(끝난 행사 1건은 지난 소식이라 빠진다).
    await home(
      tester,
      390,
      browser: homeBrowser(notices.where((n) => n.$4 == null).toList()),
    );
    expect(calendar, findsNothing);
    final above = tester
        .widgetList<Pressable>(
          find.descendant(of: strip, matching: find.byType(Pressable)),
        )
        .map((p) => p.label ?? '')
        .where((label) => label.endsWith(', 상세 보기'))
        .map((label) => label.split(', ').first)
        .toList();
    expect(above, ['긴 글 안내 교육', '도로 공사 하나', '도로 공사 둘']);
    final traffic = tester
        .widgetList<SupportRow>(find.byType(SupportRow))
        .map((r) => r.notice.title)
        .toList();
    // 띠에 나온 3건은 아래에 다시 나오지 않고, 그 자리는 다음 공지가 채운다.
    expect(traffic, ['도로 공사 셋', '도로 공사 넷']);
    expect(cardTitles(tester), ['도로 공사 다섯', '생활 안내']);
    // 건수와 전체 목록에는 띠의 공지도 들어 있다.
    await tapFirst(tester, button('전체 보기'));
    expect(cardTitles(tester), containsAll(above));
    expect(cardTitles(tester), hasLength(7));
  });

  testWidgets('API 오류는 0건 안내가 아니라 다시 시도로 보이고 성공하면 일정표가 나온다', (tester) async {
    var failing = true;
    final ok = homeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          failing && url.endsWith('/citizen/notices')
          ? HttpResult(
              503,
              jsonEncode({
                'error': {
                  'code': 'TEMPORARILY_UNAVAILABLE',
                  'message': '잠시 뒤 다시 시도해주세요.',
                  'retryable': true,
                },
              }),
            )
          : ok.request(url, method: method, body: body);
    await home(tester, 390, browser: browser);
    expect(find.text('자료를 불러오지 못했어요.'), findsOneWidget);
    expect(calendar, findsNothing);
    expect(strip, findsNothing);
    expect(find.textContaining('신청 마감이 확인된 공지는 없어요'), findsNothing);
    expect(find.byType(NoticeCard), findsNothing);
    failing = false;
    await tapText(tester, '다시 시도');
    expect(find.text('자료를 불러오지 못했어요.'), findsNothing);
    expect(calendar, findsOneWidget);
    expect(dayCounts(tester), [0, 4, 0, 0, 0, 0, 1]);
  });

  testWidgets('공사·교통 줄은 이달에 걸친 기간을 막대로 보이고 읽지 못한 일정은 글만 남긴다', (tester) async {
    // 시험 시계의 오늘은 2026년 11월 15일(30일까지 있는 달)이다. 앞의 세 건은 상단 띠에 나온다.
    await home(
      tester,
      1280,
      browser: homeBrowser([
        for (final id in ['0291', '0292', '0293'])
          (id, '생활 안내 $id', 'living', null, null, null),
        // 목록에서는 맨 앞이지만 막대를 그릴 수 없어 구역에서는 뒤로 간다.
        ('0300', '글로 적힌 공사', 'construction_traffic', null, '11월 중 야간', null),
        (
          '0301',
          '달 안 공사',
          'construction_traffic',
          null,
          '2026-11-10 ~ 2026-11-20',
          null,
        ),
        (
          '0302',
          '걸친 공사',
          'construction_traffic',
          null,
          '2026-10-01~2026-12-31',
          null,
        ),
        (
          '0303',
          '다음 달 공사',
          'construction_traffic',
          null,
          '2026-12-01 ~ 2026-12-31',
          null,
        ),
      ]),
    );
    // 막대를 그릴 수 있는 공사가 먼저 나오고, 남는 자리를 다른 공사·교통 공지가 채운다.
    expect(
      tester
          .widgetList<SupportRow>(find.byType(SupportRow))
          .map((r) => r.notice.title),
      ['달 안 공사', '걸친 공사', '글로 적힌 공사', '다음 달 공사'],
    );
    Finder inRow(String title, Finder what) => find.descendant(
      of: find.widgetWithText(SupportRow, title),
      matching: what,
    );
    const bar = ValueKey('period-bar'), mark = ValueKey('period-today');
    // 다음 달에 시작하는 공사와 글로 적힌 일정은 막대 없이 글만 보인다.
    expect(find.byType(PeriodBar), findsNWidgets(2));
    expect(inRow('다음 달 공사', find.byType(PeriodBar)), findsNothing);
    expect(inRow('글로 적힌 공사', find.byType(PeriodBar)), findsNothing);
    expect(find.textContaining('진행 일정 11월 중 야간'), findsOneWidget);

    // 달 안 공사: 10일~20일이 한 달 눈금(1일=왼쪽 끝, 30일=오른쪽 끝) 위에 놓이고 양 끝이 둥글다.
    final track = tester.getRect(inRow('달 안 공사', find.byType(PeriodBar)));
    final inside = tester.getRect(inRow('달 안 공사', find.byKey(bar)));
    expect(inside.left, closeTo(track.left + track.width * 9 / 29, .5));
    expect(inside.right, closeTo(track.left + track.width * 19 / 29, .5));
    final today = tester.getRect(inRow('달 안 공사', find.byKey(mark)));
    expect(today.center.dx, closeTo(track.left + track.width * 14 / 29, .5));
    BorderRadius radius(String title) =>
        (tester.widget<DecoratedBox>(inRow(title, find.byKey(bar))).decoration
                    as BoxDecoration)
                .borderRadius!
            as BorderRadius;
    expect(radius('달 안 공사').topLeft, isNot(Radius.zero));
    expect(radius('달 안 공사').topRight, isNot(Radius.zero));

    // 걸친 공사: 이달 앞뒤로 이어지므로 눈금 전체를 채우고 양 끝이 곧다.
    final wide = tester.getRect(inRow('걸친 공사', find.byType(PeriodBar)));
    final across = tester.getRect(inRow('걸친 공사', find.byKey(bar)));
    expect(across.left, closeTo(wide.left, .5));
    expect(across.right, closeTo(wide.right, .5));
    expect(radius('걸친 공사').topLeft, Radius.zero);
    expect(radius('걸친 공사').topRight, Radius.zero);

    // 읽는 법을 한 번 알리고, 막대와 설명은 화면 읽기에서 뺀다(기간은 줄의 글에 있다).
    final semantics = tester.ensureSemantics();
    await tester.pump();
    expect(find.textContaining('막대는 11월 한 달 가운데 공사 기간'), findsOneWidget);
    expect(find.bySemanticsLabel(RegExp('막대는')), findsNothing);
    expect(
      find.bySemanticsLabel(RegExp('진행 일정 2026-11-10 ~ 2026-11-20')),
      findsOneWidget,
    );
    semantics.dispose();
  });

  testWidgets('구역 순서는 일정표·달라진 소식·교육 행사·공사 교통·공개된 소식이다', (tester) async {
    final state = await home(tester, 390);
    final past = button('지난 소식 1건 보기');
    final order = [
      top(tester, find.text('우리 동네 소식')),
      top(tester, headline),
      top(tester, calendar),
      top(tester, find.text('11월 16일(월) 마감 4건')),
      // 지난 소식 진입은 일정표 블록의 끝에 보조 링크 하나로 둔다.
      top(tester, past),
      top(tester, find.text('달라진 소식')),
      top(tester, find.text('가까운 곳에서 배우고, 즐겨요')),
      top(tester, find.text('이동 전에 확인해요')),
      top(tester, find.text('공개된 소식')),
    ];
    expect(order, [...order]..sort());
    expect(find.textContaining('지난 소식'), findsOneWidget);
    // 좁은 화면은 공사·교통 2행, 교육·행사 4건, 공개된 소식은 남은 공지다.
    expect(find.byType(SupportRow), findsNWidgets(2));
    final grids = tester.widgetList<NoticeGrid>(find.byType(NoticeGrid));
    expect(grids.first.notices, hasLength(4));
    expect(
      grids.first.notices.every(
        (n) => n.category == 'education' || n.category == 'event',
      ),
      isTrue,
    );
    // 집계 줄('오늘 공사 N건' 등)은 넣지 않는다.
    expect(find.textContaining('야간'), findsNothing);
    // 구역의 '보기' 링크는 고른 동네의 그 분야 목록으로 간다.
    state.savePreferences(state.settings.copyWith(district: '공도읍'));
    await tester.pumpAndSettle();
    for (final (label, category) in [
      ('교육 보기', 'education'),
      ('행사 보기', 'event'),
      ('공사·교통 더보기', 'traffic'),
    ]) {
      await browserTo(tester, '/home');
      await tapFirst(tester, button(label));
      expect(listQuery(tester).params, {'cat': category, 'district': '공도읍'});
    }
    await browserTo(tester, '/home');
    await tester.ensureVisible(button('전체 보기').last);
    await tester.tap(button('전체 보기').last);
    await tester.pumpAndSettle();
    expect(listQuery(tester).params, {'district': '공도읍'});
    await browserTo(tester, '/home');
    await tapFirst(tester, past);
    expect(listQuery(tester).params, {'district': '공도읍', 'past': 'only'});
    expect(find.text('지난 소식 1건'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('넓은 화면은 공사·교통 4행이고 공개된 소식은 최대 12건이다', (tester) async {
    final many = [
      ...notices,
      for (var i = 0; i < 20; i++)
        (
          '04${i.toString().padLeft(2, '0')}',
          '추가 생활 안내 $i',
          'living',
          null,
          null,
          null,
        ),
    ];
    final state = await home(tester, 1280, browser: homeBrowser(many));
    expect(find.byType(SupportRow), findsNWidgets(4));
    final grids = tester
        .widgetList<NoticeGrid>(find.byType(NoticeGrid))
        .toList();
    expect(grids, hasLength(2));
    expect(grids.last.notices, hasLength(12));
    // 전체 건수에는 홈에 나오지 않은 공지도 모두 들어 있다.
    expect(
      headlineText(tester),
      startsWith('우리 동네 공개 공지 ${state.current.length}건 중'),
    );
    expect(state.current.length, many.length - 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('위 구역에 나온 공지는 아래 미리보기에서 빼고 다음 공지로 채운다', (tester) async {
    final state = await home(tester, 390);
    Set<String> below() => {
      ...cardTitles(tester),
      ...tester
          .widgetList<SupportRow>(find.byType(SupportRow))
          .map((r) => r.notice.title),
    };
    // 내일 마감 4건 가운데 3건이 위에 보이고, 넷째는 아래 교육·행사 구역에 남는다.
    expect(rowTitles(tester), tomorrow.take(3));
    expect(below().intersection(tomorrow.take(3).toSet()), isEmpty);
    final learn = tester.widget<NoticeGrid>(find.byType(NoticeGrid).first);
    expect(learn.notices.map((n) => n.title), [
      '내일 마감 넷째',
      '엿새 뒤 마감 강좌',
      '이레 뒤 마감 강좌',
      '긴 글 안내 교육',
    ]);
    // 같은 공지가 구역 사이에 두 번 나오지 않는다.
    final all = [...rowTitles(tester), ...cardTitles(tester)];
    expect(all.toSet(), hasLength(all.length));
    // 달라진 소식의 변경 내용은 위에 나온 공지(0004)라도 그대로 보인다.
    expect(state.currentChanges.single['event_id'], '${prefix}0004');
    expect(find.text('비용: 5,000원'), findsOneWidget);
    // 다른 날을 고르면 그날 공지가 위로 올라가고, 내려간 공지는 아래에 다시 보인다.
    await tapFirst(tester, day(6));
    expect(rowTitles(tester), ['엿새 뒤 마감 강좌']);
    expect(below(), isNot(contains('엿새 뒤 마감 강좌')));
    expect(below(), containsAll(['내일 마감 강좌', '내일 마감 행사']));
    // 건수와 전체 목록에는 위에 나온 공지도 들어 있다.
    expect(headlineText(tester), '우리 동네 공개 공지 14건 중 오늘부터 7일간 신청 마감이 확인된 5건');
    await tapFirst(tester, button('전체 보기'));
    expect(cardTitles(tester), containsAll(['엿새 뒤 마감 강좌', ...tomorrow]));
  });

  testWidgets('공지 줄은 쇼츠로 열고 상세까지 다녀와도 고른 날·스크롤·초점을 되돌린다', (tester) async {
    final browser = homeBrowser();
    final state = await home(tester, 390, browser: browser);
    final router = routerOf(tester);
    // 브라우저 기록을 흉내 낸다(앱 뒤로는 이전 주소를 알린다).
    final stack = ['/home'];
    browser.onBack = () {
      stack.removeLast();
      unawaited(pushRoute(tester, stack.last));
    };
    await tapFirst(tester, day(6));
    final row = find.text('엿새 뒤 마감 강좌');
    await tester.ensureVisible(row);
    await tester.pumpAndSettle();
    final before = scrollOffset(tester);
    expect(before, greaterThan(100));
    await tester.tap(row);
    await tester.pumpAndSettle();
    stack.add(router.route.uri.toString());

    // 쇼츠는 이번 7일의 마감 공지를 마감 가까운 순(목록의 due=7d와 같은 순서)으로 받고 누른 공지부터 연다.
    final shorts = tester.widget<NoticeShortsPage>(
      find.byType(NoticeShortsPage),
    );
    expect(shorts.ids, [
      for (final id in ['0004', '0201', '0202', '0203', '0204']) '$prefix$id',
    ]);
    expect(shorts.at, '${prefix}0204');
    // 묶음을 만든 공개본도 함께 넘긴다(공개본이 바뀌면 예전 묶음을 쓰지 않는다).
    expect(shorts.snapshot, state.repository.snapshot);
    expect(find.text('5 / 5'), findsOneWidget);
    expect(find.text('엿새 뒤 마감 강좌'), findsOneWidget);
    expect(find.text('11월 21일(토)'), findsOneWidget);
    expect(navButton('뒤로'), findsOneWidget);

    // 다른 공지로 넘겨 문서형 상세를 다녀와도 보던 공지로 돌아온다.
    await tester.tap(navButton('이전 공지'));
    await tester.pumpAndSettle();
    expect(find.text('4 / 5'), findsOneWidget);
    final more = find.text('전체 내용·근거 보기');
    await tester.ensureVisible(more);
    await tester.tap(more);
    await tester.pumpAndSettle();
    stack.add(router.route.uri.toString());
    final detail = tester.widget<NoticeDetailPage>(
      find.byType(NoticeDetailPage),
    );
    expect(detail.id, '${prefix}0203');
    expect(detail.snapshot, state.repository.snapshot);
    await tester.tap(
      find.descendant(
        of: find.byType(DetailActions),
        matching: navButton('뒤로'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('4 / 5'), findsOneWidget);
    expect(find.text('내일 마감 넷째'), findsOneWidget);

    // 키보드(Esc)로 홈에 돌아오면 고른 날·스크롤과, 쇼츠를 연 공지 줄의 초점이 그대로다.
    await tester.pump(AppRouter.backTimeout);
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(stack, ['/home']);
    expect(dayLabel(tester, 6), endsWith('선택됨'));
    expect(rowTitles(tester), ['엿새 뒤 마감 강좌']);
    expect(scrollOffset(tester), closeTo(before, 1));
    expect(
      FocusManager.instance.primaryFocus!.context!
          .findAncestorWidgetOfExactType<Pressable>()!
          .label,
      startsWith('엿새 뒤 마감 강좌, '),
    );
    // 공개본을 새로 받으면 가장 가까운 마감일로 돌아간다.
    await state.reload();
    await tester.pumpAndSettle();
    expect(dayLabel(tester, 1), endsWith('선택됨'));
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('쇼츠를 보는 동안 공개본이 바뀌면 예전 묶음 대신 새 일정표로 안내한다', (tester) async {
    var replaced = false;
    final before = homeBrowser();
    // 새 공개본: '내일 마감 강좌'(0004)는 다음 달로 미뤄지고 '새로 생긴 마감'이 이번 주에 들어온다.
    final after = homeBrowser([
      for (final n in notices)
        n.$1 == '0004'
            ? (n.$1, n.$2, n.$3, '2026-11-10~2026-12-16', n.$5, n.$6)
            : n,
      ('0299', '새로 생긴 마감', 'support', '2026-11-10~2026-11-17', null, null),
    ]);
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        final result = await (replaced ? after : before).request(
          url,
          method: method,
          body: body,
        );
        if (!replaced || result.status != 200) return result;
        final json = jsonDecode(result.body) as Map<String, dynamic>;
        if (json['snapshot_id'] is String)
          json['snapshot_id'] = '30000000-0000-4000-8000-000000000002';
        return HttpResult(200, jsonEncode(json));
      };
    final state = await home(tester, 390, browser: browser);
    await tapFirst(tester, find.text('내일 마감 강좌'));
    expect(find.text('1 / 5'), findsOneWidget);
    // 공개본 교체(409 안내에서 새 공개본을 고른 뒤와 같다).
    replaced = true;
    await state.reload();
    await tester.pumpAndSettle();
    expect(state.repository.snapshot, '30000000-0000-4000-8000-000000000002');
    // 주소의 예전 ID를 새 자료에서 찾아 보이지 않는다(미뤄진 0004가 남고 새 공지가 빠진다).
    expect(find.byType(PageView), findsNothing);
    expect(find.text('내일 마감 강좌'), findsNothing);
    expect(find.text('공개 자료가 새로 바뀌었어요.'), findsOneWidget);
    expect(navButton('뒤로'), findsOneWidget);
    await tester.tap(navButton('홈 일정표로'));
    await tester.pumpAndSettle();
    expect(routerOf(tester).route.path, '/home');
    expect(dayCounts(tester), [0, 3, 1, 0, 0, 0, 1]);
    expect(rowTitles(tester), ['내일 마감 행사', '내일 마감 지원', '내일 마감 넷째']);
    // 새 일정표에서 연 쇼츠는 새 묶음이다.
    await tapFirst(tester, find.text('내일 마감 행사'));
    final shorts = tester.widget<NoticeShortsPage>(
      find.byType(NoticeShortsPage),
    );
    expect(shorts.ids, [
      for (final id in ['0201', '0202', '0203', '0299', '0204']) '$prefix$id',
    ]);
    expect(find.text('1 / 5'), findsOneWidget);
    await tester.pump(AppRouter.backTimeout);
  });

  testWidgets('쇼츠는 일정표 공지 줄에서만 열고 아래 구역 카드와 공개 공지 띠는 그대로다', (tester) async {
    await home(tester, 390);
    // 아래 구역의 카드는 문서형 상세로 연다.
    final card = find.widgetWithText(NoticeCard, '생활 안내');
    await tester.ensureVisible(card);
    await tester.tap(card);
    await tester.pumpAndSettle();
    expect(
      tester.widget<NoticeDetailPage>(find.byType(NoticeDetailPage)).id,
      '${prefix}0220',
    );
    expect(find.byType(NoticeShortsPage), findsNothing);
    // 확인된 마감이 없어 공개 공지 띠가 나오면 띠는 예전처럼 목록으로 간다.
    await home(
      tester,
      390,
      browser: homeBrowser(notices.where((n) => n.$4 == null).toList()),
    );
    expect(calendar, findsNothing);
    await tapFirst(
      tester,
      find.descendant(of: strip, matching: find.byType(Pressable)),
    );
    expect(find.byType(NoticeShortsPage), findsNothing);
    expect(listQuery(tester).due, '');
  });

  testWidgets('일정표는 화면 읽기 이름·제목·알림 영역을 갖추고 조작 영역이 44px 이상이다', (tester) async {
    final semantics = tester.ensureSemantics();
    await home(tester, 390);
    const sentence = '우리 동네 공개 공지 14건 중 오늘부터 7일간 신청 마감이 확인된 5건';
    expect(
      tester.getSemantics(find.bySemanticsLabel(sentence)),
      isSemantics(isHeader: true, label: sentence),
    );
    // 구역 제목은 화면 읽기의 제목 이동에 잡히고 한 번씩만 나온다.
    for (final title in [
      '우리 동네 소식',
      '달라진 소식',
      '가까운 곳에서 배우고, 즐겨요',
      '이동 전에 확인해요',
      '공개된 소식',
    ]) {
      expect(
        tester.getSemantics(find.text(title)),
        isSemantics(isHeader: true),
        reason: title,
      );
      expect(find.bySemanticsLabel(title), findsOneWidget, reason: title);
    }
    // 요일 칸은 이름 하나로 읽히고(선택 여부도 이름에 한 번), 마감이 없는 날은 누를 수 없다.
    expect(
      tester.getSemantics(day(1)),
      isSemantics(
        label: '11월 16일 월요일, 마감 4건, 선택됨',
        isButton: true,
        hasEnabledState: true,
        isEnabled: true,
        hasTapAction: true,
      ),
    );
    expect(tester.getSemantics(day(1)).flagsCollection.isSelected.name, 'none');
    expect(
      tester.getSemantics(day(0)),
      isSemantics(
        label: '11월 15일 일요일, 오늘, 마감 없음',
        isButton: true,
        hasEnabledState: true,
        isEnabled: false,
      ),
    );
    expect(find.bySemanticsLabel(RegExp(r'^11월 \d+일 .요일, ')), findsNWidgets(7));
    // 고른 날의 제목 줄은 바뀌면 알린다.
    expect(
      tester.getSemantics(find.text('11월 16일(월) 마감 4건')),
      isSemantics(isLiveRegion: true),
    );
    await tapFirst(tester, day(6));
    expect(
      tester.getSemantics(find.text('11월 21일(토) 마감 1건')),
      isSemantics(isLiveRegion: true),
    );
    expect(
      tester.getSemantics(day(6)),
      isSemantics(label: '11월 21일 토요일, 마감 1건, 선택됨'),
    );
    expect(
      tester.getSemantics(day(1)),
      isSemantics(label: '11월 16일 월요일, 마감 4건'),
    );
    // 공지 줄은 제목·마감일·마감 종류를 한 이름으로 읽는다.
    expect(
      find.bySemanticsLabel(
        '엿새 뒤 마감 강좌, 11월 21일 신청 마감 · 교육·배움 · 안성시 전체, 상세 보기',
      ),
      findsOneWidget,
    );
    // 조작 영역.
    for (var i = 0; i < 7; i++) {
      final size = tester.getSize(day(i));
      expect(size.width, greaterThanOrEqualTo(44), reason: '$i');
      expect(size.height, greaterThanOrEqualTo(44), reason: '$i');
    }
    for (final label in [
      '전체 보기',
      '마감 5건 모두 보기',
      '11월 21일(토) 마감 1건 모두 보기',
      '지난 소식 1건 보기',
      '교육 보기',
      '행사 보기',
      '공사·교통 더보기',
    ])
      expect(
        tester.getSize(button(label).first).height,
        greaterThanOrEqualTo(44),
        reason: label,
      );
    semantics.dispose();
  });

  testWidgets('고른 날과 막대는 색만이 아니라 테두리와 글자로도 구분한다', (tester) async {
    await home(tester, 390);
    // 비텍스트 대비 3:1 이상인 테두리 색.
    for (final background in [Palette.paper, Palette.soft, Palette.marigold])
      expect(contrast(Palette.accent, background), greaterThanOrEqualTo(3));
    BoxDecoration box(Finder of) => tester
        .widgetList<Container>(
          find.descendant(of: of, matching: find.byType(Container)),
        )
        .map((c) => c.decoration)
        .whereType<BoxDecoration>()
        .firstWhere((d) => d.border != null);
    expect((box(day(1)).border! as Border).top.color, Palette.accent);
    expect((box(day(6)).border! as Border).top.color, Colors.transparent);
    // 노란 막대마다 테두리가 있고, 건수는 글자로도 적는다.
    final bars = tester
        .widgetList<Container>(
          find.descendant(of: calendar, matching: find.byType(Container)),
        )
        .map((c) => c.decoration)
        .whereType<BoxDecoration>()
        .where((d) => d.color == Palette.marigold)
        .toList();
    expect(bars, hasLength(2));
    for (final bar in bars)
      expect((bar.border! as Border).top.color, Palette.accent);
    expect(
      find.descendant(of: day(1), matching: find.text('4건')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: day(0), matching: find.text('없음')),
      findsOneWidget,
    );
    expect(find.text('오늘 11월 15일'), findsOneWidget);
    expect(find.text('고른 날'), findsOneWidget);
    // 본문 글자색 대비 4.5:1 이상.
    for (final (text, background) in [
      (Palette.ink, Palette.soft),
      (Palette.sub, Palette.soft),
      (Palette.sub, Palette.paper),
      (Palette.accent, Palette.butter),
      (Palette.green, Palette.greenBackground),
      (Palette.paper, Palette.ink),
    ])
      expect(contrast(text, background), greaterThanOrEqualTo(4.5));
  });

  testWidgets('글자 200%나 좁은 화면에서는 요일 띠를 세로 목록으로 바꾼다', (tester) async {
    // 기본 크기 390px: 가로 7열.
    await home(tester, 390);
    expect(tester.getTopLeft(day(0)).dy, tester.getTopLeft(day(6)).dy);
    expect(
      tester.getTopLeft(day(6)).dx,
      greaterThan(tester.getTopLeft(day(0)).dx),
    );
    for (final (width, scale) in [(390.0, 2.0), (320.0, 1.0), (1280.0, 2.0)]) {
      await home(tester, width, scale: scale);
      for (var i = 1; i < 7; i++) {
        expect(
          tester.getTopLeft(day(i)).dx,
          tester.getTopLeft(day(0)).dx,
          reason: '$width $scale',
        );
        expect(
          tester.getTopLeft(day(i)).dy,
          greaterThan(tester.getTopLeft(day(i - 1)).dy),
        );
        expect(tester.getSize(day(i)).height, greaterThanOrEqualTo(44));
      }
      // 세로 목록에서도 날짜·요일·건수·고른 날을 글자와 표시로 보인다.
      expect(find.text('11월 15일(일) · 오늘'), findsOneWidget);
      expect(
        find.descendant(of: day(1), matching: find.text('4건')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: day(1), matching: find.byType(UiIcon)),
        findsOneWidget,
      );
      expect(dayLabel(tester, 1), '11월 16일 월요일, 마감 4건, 선택됨');
      await tapFirst(tester, day(6));
      expect(rowTitles(tester), ['엿새 뒤 마감 강좌']);
      expect(tester.takeException(), isNull, reason: '$width $scale');
    }
  });

  testWidgets('좁은 화면의 홈 카드는 대상·일정·비용을 2줄로 줄이고 화면 읽기에는 전체 글을 둔다', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    Text target(WidgetTester tester) => tester.widget<Text>(
      find.descendant(
        of: find.byType(NoticeCard),
        matching: find.text(longTarget),
      ),
    );
    await home(tester, 390);
    expect(target(tester).maxLines, 2);
    expect(target(tester).overflow, TextOverflow.ellipsis);
    final card = find.byWidgetPredicate(
      (w) => w is NoticeCard && w.notice.title == '긴 글 안내 교육',
    );
    expect(
      tester
          .getSemantics(
            find.descendant(of: card, matching: find.byType(Pressable)).first,
          )
          .label,
      contains(longTarget),
    );
    // 날짜가 무엇인지 글자로 밝힌다.
    expect(find.text('진행 일정 2026-12-20'), findsOneWidget);
    expect(find.text('신청 마감 11월 16일'), findsOneWidget);
    // 목록과 넓은 화면은 줄이지 않는다.
    await browserTo(tester, '/list');
    expect(target(tester).maxLines, isNull);
    await home(tester, 1280);
    expect(target(tester).maxLines, isNull);
    semantics.dispose();
  });

  testWidgets('로딩 스켈레톤의 일정표 자리는 실제 일정표와 같은 위치·크기다', (tester) async {
    for (final width in [390.0, 800.0, 1280.0]) {
      Completer<void>? gate, hold;
      final ok = homeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async {
          if (gate != null && url.endsWith('/citizen/notices'))
            await gate.future;
          // 스켈레톤은 변경을 확인하는 중인 '달라진 소식'을 따른다(목록을 받은 직후의 모습).
          if (url.contains('/citizen/notices/changes')) {
            if (hold != null) await hold.future;
            final json = fixture('citizen-changes-response.json');
            (json['data'] as Map)['changes'] = [];
            return HttpResult(200, jsonEncode(json));
          }
          return ok.request(url, method: method, body: body);
        };
      final state = await home(tester, width, browser: browser);
      final real = tester.getRect(calendar);
      // 목록을 받은 직후처럼 변경 응답을 기다리는 동안의 자리를 잰다.
      hold = Completer<void>();
      unawaited(state.loadChanges());
      await tester.pump();
      expect(find.text('변경 내용을 확인하는 중이에요.'), findsOneWidget);
      final changes = tester.getRect(
        find.byKey(const ValueKey('home-changes')),
      );
      final card = top(tester, find.byType(NoticeCard));
      hold.complete();
      hold = null;
      await tester.pumpAndSettle();
      gate = Completer<void>();
      unawaited(state.reload());
      await tester.pump();
      final box = find.byKey(const ValueKey('skeleton-due-calendar'));
      final skeleton = tester.getRect(box);
      expect(skeleton.left, moreOrLessEquals(real.left, epsilon: 1));
      expect(skeleton.top, moreOrLessEquals(real.top, epsilon: 1));
      expect(skeleton.width, moreOrLessEquals(real.width, epsilon: 1));
      expect(skeleton.height, moreOrLessEquals(real.height, epsilon: 1));
      // '달라진 소식' 자리도 같은 높이이고, 그 아래 첫 카드도 거의 같은 높이에서 시작한다
      // (공지 제목이 한 줄이냐 두 줄이냐만큼만 다르다).
      final placeholder = tester.getRect(
        find.byKey(const ValueKey('skeleton-changes')),
      );
      expect(
        placeholder.height,
        moreOrLessEquals(changes.height, epsilon: 1),
        reason: '$width',
      );
      expect(placeholder.top, moreOrLessEquals(changes.top, epsilon: 24));
      expect(
        top(tester, find.byType(NoticeCardSkeleton)),
        moreOrLessEquals(card, epsilon: 24),
        reason: '$width',
      );
      gate.complete();
      await tester.pumpAndSettle();
      expect(box, findsNothing);
      expect(tester.takeException(), isNull);
    }
  });
}
