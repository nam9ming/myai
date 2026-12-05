import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';

import 'citizen_api_test.dart' show listNotice;
import 'past_toggle_test.dart'
    show browserTo, button, cardTitles, fact, listQuery;
import 'screens_test.dart' show mount;
import 'support.dart';

// 시험의 지금은 2026-11-15(일) 12:00(한국 시각)이다.
const prefix = '20000000-0000-4000-8000-00000000';
const applying = [
  // (id 끝자리, 제목, 신청 기간, 진행 일정, 모집 원문)
  ('0301', '신청 중 내일 마감', '2026-11-10~2026-11-16', null, null),
  ('0302', '신청 중 엿새 뒤 마감', '2026-11-10~2026-11-21', null, null),
  (
    '0303',
    '방문 접수 시간 제한',
    // 운영 원문처럼 접수 가능한 요일·시간이 따로 적힌 공지(토요일 정오에는 접수할 수 없다).
    '2026. 11. 10.(화) ~ 11. 20.(금)\n평일 09:00~18:00(12:00~13:00 제외), 토·일 접수 불가, 방문 접수',
    null,
    null,
  ),
  ('0304', '접수 예정', '2026-11-20~2026-11-25', null, null),
  ('0305', '대기자 접수', '2026-11-01~2026-11-17', null, '대기자접수중'),
  ('0306', '접수 종료', '2026-11-01~2026-11-14', '2026-12-01', null),
  ('0307', '원문 접수마감', '2026-11-10~2026-11-30', null, '접수마감'),
  ('0308', '마감 미확인', null, '2026-12-05', null),
];

FakeBrowser applyBrowser([
  List<(String, String, String?, String?, String?)> items = applying,
]) {
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final json = fixture('citizen-list-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, title, application, schedule, recruitment) in items)
            listNotice()
              ..['event_id'] = '$prefix$id'
              ..['title'] = title
              ..['application_period'] = fact(application)
              ..['occurrences'] = fact(schedule)
              ..['recruitment'] = fact(recruitment),
        ];
        return HttpResult(200, jsonEncode(json));
      }
      if (url.contains('/citizen/notices/places')) {
        final json = fixture('citizen-places-response.json');
        (json['data'] as Map)['notices'] = [
          for (final (id, _, _, _, _) in items)
            {
              'event_id': '$prefix$id',
              'scope': 'citywide',
              'districts': [],
              'places': [],
            },
        ];
        return HttpResult(200, jsonEncode(json));
      }
      return fallback.request(url, method: method, body: body);
    };
}

/// 남풍저수지 계약 예시(신청 기간의 용도가 '열람 및 의견서 제출 기간', 2026-11-28~12-12)와
/// 용도가 없는 예전 공개본 공지(12-01~12-10)를 함께 주는 시민 API.
FakeBrowser namphungBrowser() {
  final fallback = FakeBrowser();
  final example = fixture('citizen-attachment-namphung.json')['data'] as Map;
  final ids = ['${(example['notice'] as Map)['event_id']}', '${prefix}0401'];
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices')) {
        final json = fixture('citizen-list-response.json');
        final data = json['data'] as Map;
        data['notices'] = [
          example['notice'],
          listNotice()
            ..['event_id'] = ids.last
            ..['title'] = '용도 없는 신청'
            ..['application_period'] = fact('2026-12-01~2026-12-10')
            ..['occurrences'] = fact(null),
        ];
        data['sources'] = [
          ...data['sources'] as List,
          ...example['sources'] as List,
        ];
        return HttpResult(200, jsonEncode(json));
      }
      if (url.contains('/citizen/notices/places')) {
        final json = fixture('citizen-places-response.json');
        (json['data'] as Map)['notices'] = [
          for (final id in ids)
            {
              'event_id': id,
              'scope': 'citywide',
              'districts': [],
              'places': [],
            },
        ];
        return HttpResult(200, jsonEncode(json));
      }
      return fallback.request(url, method: method, body: body);
    };
}

void main() {
  testWidgets("API 모드의 open=1은 '신청 기간 중'이고 접수 시간·방법은 원문에서 확인하라고 안내한다", (
    tester,
  ) async {
    await mount(tester, '/list', 1280, browser: applyBrowser(), mode: 'api');
    // 신청 기간을 확인한 공지라도 접수 시간이 정해져 있을 수 있어 '모집 중'이라 부르지 않는다.
    expect(button('모집 중'), findsNothing);
    expect(button('신청 기간 중'), findsOneWidget);
    await browserTo(tester, '/list?open=1&district=$citywide');
    expect(listQuery(tester).open, isTrue);
    // 접수 예정·대기자 접수·접수 종료·원문 접수마감·마감 미확인은 들지 않는다.
    expect(cardTitles(tester).toSet(), {
      '신청 중 내일 마감',
      '신청 중 엿새 뒤 마감',
      '방문 접수 시간 제한',
    });
    // 단추와 지우는 칩이 같은 이름이다.
    expect(button('신청 기간 중'), findsNWidgets(2));
    expect(find.textContaining('접수 시간과 방법은 원문에서 확인해 주세요'), findsOneWidget);
    expect(find.textContaining('모집 중'), findsNothing);
    // 필터 창의 같은 조건도 같은 이름이다.
    await tester.tap(button('필터'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(CheckboxListTile, '신청 기간 중'), findsOneWidget);
    expect(find.widgetWithText(CheckboxListTile, '모집 중'), findsNothing);
  });

  testWidgets('원문 상태 배지는 좁은 화면·큰 글자에서도 넘치지 않고 출처와 함께 보인다', (tester) async {
    await mount(
      tester,
      '/list?sort=deadline&district=$citywide',
      360,
      scale: 2,
      browser: applyBrowser(),
      mode: 'api',
    );
    final card = find.widgetWithText(NoticeCard, '대기자 접수');
    await tester.ensureVisible(card);
    await tester.pumpAndSettle();
    expect(
      find.descendant(of: card, matching: find.text('원문 상태: 대기자접수중')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('API 마감순은 신청 기간 중 → 접수 예정 → 대기자 접수·접수 종료 → 마감 미확인이다', (
    tester,
  ) async {
    await mount(
      tester,
      '/list?sort=deadline&district=$citywide',
      1280,
      browser: applyBrowser(),
      mode: 'api',
    );
    expect(cardTitles(tester), [
      // 신청 기간 중: 마감이 가까운 순.
      '신청 중 내일 마감',
      '방문 접수 시간 제한',
      '신청 중 엿새 뒤 마감',
      // 접수 예정.
      '접수 예정',
      // 대기자 접수·접수 종료(원문이 밝힌 접수마감 포함): 최신순(여기서는 같은 게시일이라 ID순).
      '대기자 접수',
      '접수 종료',
      '원문 접수마감',
      // 마감을 확인하지 못한 공지.
      '마감 미확인',
    ]);
    expect(
      find.textContaining('마감이 지나지 않은 공지부터 마감이 가까운 순으로 보여요'),
      findsOneWidget,
    );
    expect(find.textContaining('아직 신청할 수 있는 공지'), findsNothing);
  });

  testWidgets('신청 기간의 용도가 신청이 아니면 신청 기간 중에서 빼고, 마감을 그 용도로 부른다', (tester) async {
    final clock = appClock;
    addTearDown(() => appClock = clock);
    // 2026-12-07(월) 12:00(한국 시각). 남풍 예시는 의견서 제출 기간 중이고 5일 뒤 마감이다.
    appClock = () => DateTime.utc(2026, 12, 7, 3);
    final state = await mount(
      tester,
      '/home',
      390,
      browser: namphungBrowser(),
      mode: 'api',
    );
    final namphung = state.items.firstWhere((n) => n.title.contains('남풍저수지'));
    final plain = state.items.firstWhere((n) => n.title == '용도 없는 신청');
    // 마감일은 그대로 읽어 일정표에 든다. 신청이 아니라 의견서 제출이라 신청 기간 중은 아니다.
    expect(namphung.deadline, '2026-12-12');
    expect(namphung.applyPurpose, '열람 및 의견서 제출 기간');
    expect((namphung.applying, namphung.dueLabel), (false, '열람 및 의견서 제출 마감'));
    expect(namphung.isOpen(state.day), isFalse);
    // 용도가 없는 예전 공개본은 지금과 같다.
    expect((plain.applying, plain.dueLabel), (true, '신청 마감'));
    expect(plain.isOpen(state.day), isTrue);
    // 홈 일정표: 12월 12일 칸의 줄을 용도로 부른다.
    await tester.ensureVisible(find.byKey(const ValueKey('due-day-5')));
    await tester.tap(find.byKey(const ValueKey('due-day-5')));
    await tester.pumpAndSettle();
    final row = find.byWidgetPredicate(
      (w) =>
          w is Pressable && (w.label ?? '').startsWith('${namphung.title}, '),
    );
    expect(tester.widget<Pressable>(row).label, contains('열람 및 의견서 제출 마감'));
    expect(tester.widget<Pressable>(row).label, isNot(contains('신청 마감')));
    // 홈 머리줄: 신청이 아닌 마감이 섞였으므로 '신청 마감' 대신 '마감'이라 센다.
    final heading = find.byWidgetPredicate(
      (w) => w is Text && (w.semanticsLabel ?? '').startsWith('우리 동네 공개 공지'),
    );
    expect(
      tester.widget<Text>(heading).semanticsLabel,
      endsWith('오늘부터 7일간 마감이 확인된 2건'),
    );
    // 쇼츠의 큰 마감 칸과 기간 이름도 용도로 부른다.
    await tester.ensureVisible(row);
    await tester.tap(row);
    await tester.pumpAndSettle();
    expect(find.text('열람 및 의견서 제출 마감'), findsOneWidget);
    expect(find.text('신청 마감'), findsNothing);
    expect(find.text('열람 및 의견서 제출 기간'), findsOneWidget);
    expect(find.text('신청 기간'), findsNothing);
    // 신청 기간 중에는 들지 않는다.
    await browserTo(tester, '/list?open=1&district=$citywide');
    expect(cardTitles(tester), ['용도 없는 신청']);
    // 마감 조회 목록의 카드도 용도로 부른다(용도 없는 공지는 그대로 '신청 마감').
    await browserTo(tester, '/list?due=7d&district=$citywide');
    expect(find.text('열람 및 의견서 제출 마감 12월 12일'), findsOneWidget);
    expect(find.text('신청 마감 12월 10일'), findsOneWidget);
  });

  test('용도는 낱말 하나가 아니라 행위로 가른다(다른 행위가 섞이거나 모르면 신청 기간이 아니다)', () {
    final example = fixture('citizen-attachment-namphung.json')['data'] as Map;
    Notice withPurpose(String purpose) => Notice.fromCitizen(
      Map<String, dynamic>.from(example['notice'] as Map)
        ..['application_period'] = {
          ...(example['notice'] as Map)['application_period'] as Map,
          'purpose': purpose,
        },
      sources: example['sources'] as List,
      snapshot: 's',
      synthetic: true,
    );
    // 2026-12-07(월) 12:00: 기간(11-28~12-12) 안이다.
    final at = DateTime.utc(2026, 12, 7, 12);
    for (final (purpose, applying) in [
      ('모집 기간', true),
      ('수강 신청 기간', true),
      ('참가 접수 기간', true),
      ('신청 결과 발표 기간', false),
      ('이의신청 기간', false),
      ('접수 및 심사 기간', false),
      ('열람 및 의견서 제출 기간', false),
      ('안내 기간', false),
      // 마지막에 나오는 행위 낱말이 중심 행위다(우리말은 핵심어가 뒤에 온다).
      ('지원금 지급 신청 기간', true),
      ('신청자 면접 기간', false),
      ('신청서 제출 기간', true),
      // 사람·장소를 가리키는 말은 행위가 아니다.
      ('접수처 안내 기간', false),
      ('모집인원 확인 기간', false),
      // 나란히 놓인 행위에 신청이 아닌 것이 있으면 제외한다. 신청 행위끼리면 신청 기간이다.
      ('심사 및 접수 기간', false),
      ('모집 및 접수 기간', true),
    ]) {
      final n = withPurpose(purpose);
      expect(n.applying, applying, reason: purpose);
      expect(n.isOpen(at), applying, reason: purpose);
    }
  });

  test('신청이 아닌 기간의 배지는 접수라고 하지 않는다', () {
    final example = fixture('citizen-attachment-namphung.json')['data'] as Map;
    final n = Notice.fromCitizen(
      Map<String, dynamic>.from(example['notice'] as Map),
      sources: example['sources'] as List,
      snapshot: 's',
      synthetic: true,
    );
    // 12월 3일: 의견서 제출 기간 중이고 마감(12-12)까지 9일 남았다.
    expect(n.status(DateTime.utc(2026, 12, 3, 12)), '기간 중');
    expect(n.status(DateTime.utc(2026, 11, 20, 12)), '기간 시작 전');
    expect(n.status(DateTime.utc(2026, 12, 13, 12)), '기간 종료');
    expect(n.status(DateTime.utc(2026, 12, 7, 12)), '5일 남음');
  });

  test('신청·접수·모집 용도는 신청 기간으로 보고 그 이름으로 마감을 부른다', () {
    final example = fixture('citizen-attachment-partial.json')['data'] as Map;
    final notice = Notice.fromCitizen(
      Map<String, dynamic>.from(example['notice'] as Map),
      sources: example['sources'] as List,
      snapshot: 's',
      synthetic: true,
    );
    expect(notice.applyPurpose, '모집 기간');
    expect((notice.applying, notice.dueLabel), (true, '모집 마감'));
    // 이의신청은 신청 기간이 아니다.
    final objection = Notice.fromCitizen(
      Map<String, dynamic>.from(example['notice'] as Map)
        ..['application_period'] = {
          ...(example['notice'] as Map)['application_period'] as Map,
          'purpose': '이의신청 기간',
        },
      sources: example['sources'] as List,
      snapshot: 's',
      synthetic: true,
    );
    expect((objection.applying, objection.dueLabel), (false, '이의신청 마감'));
  });

  testWidgets('필터 창의 초기화도 목록의 조건 초기화처럼 안성시 전체를 지킨다', (tester) async {
    final state = await mount(
      tester,
      '/home',
      1280,
      browser: applyBrowser(),
      mode: 'api',
    );
    // 관심 동네가 공도읍이고, 지금 주소는 안성시 전체다.
    state.savePreferences(state.settings.copyWith(district: '공도읍'));
    await browserTo(tester, '/list?district=$citywide&open=1&sort=deadline');
    await tester.tap(button('필터'));
    await tester.pumpAndSettle();
    await tester.tap(button('초기화'));
    await tester.pumpAndSettle();
    await tester.tap(button('조건 적용'));
    await tester.pumpAndSettle();
    expect(listQuery(tester).district, citywide);
    expect(listQuery(tester).open, isFalse);
    expect(listQuery(tester).sort, 'latest');
    expect(listQuery(tester).params, {'district': citywide});
  });

  testWidgets("시제품 모드의 모집 중 이름은 그대로다", (tester) async {
    await mount(tester, '/list', 1280);
    expect(button('모집 중'), findsOneWidget);
    expect(button('신청 기간 중'), findsNothing);
    await tester.tap(button('필터'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(CheckboxListTile, '모집 중'), findsOneWidget);
  });
}
