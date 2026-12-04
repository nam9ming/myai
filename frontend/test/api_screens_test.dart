import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/services.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/features/home/page.dart';

import 'screens_test.dart' show mount, tapText;
import 'support.dart';

void main() {
  testWidgets('주소 복사 실패도 선택 가능한 URL로 복구한다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/home', 390, browser: browser);
    const n = Notice(
      id: 'real',
      category: 'event',
      title: '공개 소식',
      synthetic: false,
      api: {
        'source_refs': [
          {'url': 'https://city.example.test/notice', 'is_fixture': false},
        ],
      },
    );
    unawaited(
      showSource(tester.element(find.byType(HomePage)), n, addressOnly: true),
    );
    await tester.pumpAndSettle();
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (call) async {
        if (call.method == 'Clipboard.setData')
          throw PlatformException(code: 'blocked');
        return null;
      },
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        null,
      ),
    );
    await tapText(tester, '주소 복사');
    expect(find.text('복사하지 못했어요. 표시된 주소를 선택해 복사해주세요.'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('공개 준비 중 503은 0건·예시 카드와 구분한다', (tester) async {
    final browser = FakeBrowser()
      ..responder = (url, method, body) async => HttpResult(
        503,
        jsonEncode({
          'error': {
            'code': 'PUBLIC_DATA_NOT_READY',
            'message': '공개 자료 미준비',
            'retryable': false,
          },
        }),
      );
    final state = await mount(
      tester,
      '/home',
      390,
      browser: browser,
      mode: 'api',
    );
    expect(find.text('공개 자료를 준비하고 있어요.'), findsOneWidget);
    expect(state.items, isEmpty);
    expect(find.byType(NoticeCard), findsNothing);
    expect(find.text('다시 시도'), findsNothing);
  });
  testWidgets('api 모드는 시민 목록만 GET으로 받고 matches를 보내지 않는다', (tester) async {
    final browser = FakeBrowser();
    await mount(
      tester,
      '/list?cat=education',
      390,
      browser: browser,
      mode: 'api',
    );
    // 목록과 같은 공개본의 장소, 최근 변경만 더 받는다. POST(matches)는 보내지 않는다.
    expect(browser.requests.map((r) => r.method).toSet(), {'GET'});
    expect(browser.requests.first.url, '/api/v1/citizen/notices');
    // 장소는 목록과 동시에 현재 공개본으로 받는다(응답 snapshot_id로 같은 공개본인지 확인).
    expect(
      browser.requests.map((r) => r.url),
      contains('/api/v1/citizen/notices/places'),
    );
    expect(find.byType(NoticeCard), findsOneWidget);
    expect(find.text('합성 시민 공지 😀'), findsOneWidget);
  });
  testWidgets('api 모드에서 해석이 필요한 무료·모집 중 조건은 제공하지 않는다', (tester) async {
    await mount(
      tester,
      '/list?free=1',
      390,
      browser: FakeBrowser(),
      mode: 'api',
    );
    expect(find.text('이 정보는 아직 준비 중이에요.'), findsOneWidget);
    expect(find.byType(NoticeCard), findsNothing);
  });
  testWidgets('예시 원문은 안내만 표시하고 실제 외부 탭을 열지 않는다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/detail?id=edu-pottery', 390, browser: browser);
    expect(browser.openedUrls, isEmpty);
    await tapText(tester, '원문 보기');
    expect(find.text('예시 소식 안내'), findsOneWidget);
    expect(browser.openedUrls, isEmpty);
  });
  testWidgets('유효한 실제 원문만 명시적 동작에서 연다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/home', 390, browser: browser);
    const n = Notice(
      id: 'real',
      category: 'event',
      title: '공개 소식',
      synthetic: false,
      api: {
        'source_refs': [
          {'url': 'https://city.example.test/notice', 'is_fixture': false},
        ],
      },
    );
    final context = tester.element(find.byType(HomePage));
    expect(browser.openedUrls, isEmpty);
    await showSource(context, n);
    expect(browser.openedUrls, ['https://city.example.test/notice']);
  });
  testWidgets('미상 URL이나 스크립트 주소는 원문으로 열지 않는다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/home', 390, browser: browser);
    const n = Notice(
      id: 'invalid',
      category: 'event',
      title: '주소 확인 필요',
      synthetic: false,
      api: {
        'source_refs': [
          {'url': 'javascript:alert(1)', 'is_fixture': false},
        ],
      },
    );
    unawaited(showSource(tester.element(find.byType(HomePage)), n));
    await tester.pumpAndSettle();
    expect(find.text('원문 미제공'), findsOneWidget);
    expect(browser.openedUrls, isEmpty);
  });
  const detailPath =
      '/detail?id=20000000-0000-4000-8000-000000000004&snapshot_id=30000000-0000-4000-8000-000000000001';
  double left(WidgetTester tester, String text) =>
      tester.getTopLeft(find.text(text).first).dx;
  testWidgets('모바일 상세는 뒤로 단추·상자 안 글자·하단 단추를 같은 세로선에 맞춘다', (tester) async {
    await mount(tester, detailPath, 390, browser: FakeBrowser(), mode: 'api');
    const gutter = 22.0, inner = gutter + 18;
    final back = find.widgetWithText(UiButton, '목록으로');
    expect(tester.getTopLeft(back).dx, gutter);
    expect(tester.getSize(back).height, greaterThanOrEqualTo(44));
    final arrow = find.descendant(of: back, matching: find.byType(UiIcon));
    expect(tester.widget<UiIcon>(arrow).name, 'back');
    expect(tester.getCenter(arrow).dx, lessThan(left(tester, '목록으로')));
    expect(left(tester, '합성 시민 공지 😀'), gutter);
    // 요약·사실·미기재·출처 상자와 글자 단추의 안쪽 글자 선이 같다.
    for (final text in [
      '한눈에 보기',
      '공지에서 확인한 내용',
      '확인한 자료에 기재되지 않은 항목',
      '게시일',
      '예시 출처 안내',
    ])
      expect(left(tester, text), inner, reason: text);
    expect(tester.getCenter(find.text('1')).dx, inner + 12);
    // 아래 고정 줄도 본문 좌우 여백을 따른다.
    final open = find.widgetWithText(UiButton, '원문 보기').last;
    expect(tester.getTopRight(open).dx, 390 - gutter);
    // 저장은 요약 상자 안쪽 선에 맞춘다.
    expect(tester.getTopLeft(find.byType(SaveButton)).dx, inner);
    expect(tester.takeException(), isNull);
  });
  testWidgets('데스크톱 상세의 왼쪽 열 상자들은 안쪽 글자 선이 같다', (tester) async {
    await mount(tester, detailPath, 1280, browser: FakeBrowser(), mode: 'api');
    final edge = left(tester, '합성 시민 공지 😀'), inner = edge + 22;
    expect(tester.getTopLeft(find.widgetWithText(UiButton, '목록으로')).dx, edge);
    for (final text in ['공지에서 확인한 내용', '확인한 자료에 기재되지 않은 항목', '게시일', '예시 출처 안내'])
      expect(left(tester, text), inner, reason: text);
    expect(tester.getCenter(find.text('1')).dx, inner + 12);
    // 오른쪽 요약 상자도 안쪽 22px.
    expect(
      left(tester, '한눈에 보기'),
      tester.getTopLeft(find.byType(SaveButton).first).dx,
    );
    expect(tester.takeException(), isNull);
  });
}
