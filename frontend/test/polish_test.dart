// 배포 뒤 디자인·접근성 점검(2026-12-05)에서 고친 것: 대비·누르기 영역·큰 글자 배치·누를 수 있음 표시·그림 글자.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';

import 'attachment_evidence_test.dart' show example, highlighted, openDetail;
import 'screens_test.dart' show mount;
import 'support.dart';

double contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return ((x > y ? x : y) + 0.05) / ((x > y ? y : x) + 0.05);
}

Finder pressable(bool Function(String label) test) => find.byWidgetPredicate(
  (w) => w is Pressable && w.label != null && test(w.label!),
);

void main() {
  testWidgets('맨 위 안내 띠 글자는 띠 바탕과 대비 4.5:1 이상이다', (tester) async {
    await mount(tester, '/home', 390, browser: FakeBrowser(), mode: 'api');
    final text = find.text('공개 자료 조회 · 제공 범위와 원문을 확인해주세요');
    final band = tester
        .widget<Container>(
          find.ancestor(of: text, matching: find.byType(Container)).first,
        )
        .color!;
    final ink = tester.widget<Text>(text).style!.color!;
    expect(contrast(ink, band), greaterThanOrEqualTo(4.5));
  });

  for (final width in [390.0, 1280.0])
    testWidgets('폭 $width 머리의 관심 지역 단추는 누르기 영역이 44px 이상이다', (tester) async {
      await mount(tester, '/home', width);
      final button = pressable((label) => label == '관심 지역 변경');
      expect(tester.getSize(button).height, greaterThanOrEqualTo(44));
    });

  for (final width in [390.0, 1280.0])
    testWidgets('폭 $width 근거 단추는 알약 모양은 두고 누르기 영역만 44px 이상으로 넓힌다', (
      tester,
    ) async {
      await openDetail(tester, example('partial'), width);
      final chips = pressable(
        (label) => label.startsWith('근거 ') && label.contains(' 보기'),
      );
      expect(chips, findsWidgets);
      for (final chip in chips.evaluate()) {
        final size = tester.getSize(find.byWidget(chip.widget));
        expect(size.height, greaterThanOrEqualTo(44), reason: '$chip');
        expect(size.width, greaterThanOrEqualTo(44), reason: '$chip');
      }
      final pill = find.descendant(
        of: chips.first,
        matching: find.byWidgetPredicate(
          (w) =>
              w is Container &&
              w.decoration is BoxDecoration &&
              (w.decoration as BoxDecoration).color == Palette.soft,
        ),
      );
      expect(tester.getSize(pill).height, lessThan(32));
      // 알약 위쪽 여백(보이는 알약 바깥)을 눌러도 근거 문장으로 옮겨 간다.
      final area = tester.getRect(chips.first);
      expect(highlighted(), findsNothing);
      await tester.tapAt(Offset(area.center.dx, area.top + 3));
      await tester.pumpAndSettle();
      expect(highlighted(), findsOneWidget);
    });

  testWidgets('관심정보 변경 소식 카드는 제목 옆 화살표로 상세가 열린다는 것을 보이고 누르면 연다', (
    tester,
  ) async {
    const id = '20000000-0000-4000-8000-000000000004';
    final browser = FakeBrowser()
      ..values['yeogi-saved-v2-api'] = jsonEncode({
        'version': 2,
        'items': {
          id: {
            'snapshot_id': '30000000-0000-4000-8000-000000000001',
            'revision_id': 'earlier',
            'title': '합성 시민 공지 😀',
          },
        },
      });
    await mount(tester, '/saved?changed=1', 390, browser: browser, mode: 'api');
    final card = pressable((label) => label == '합성 시민 공지 😀, 상세 보기');
    expect(card, findsOneWidget);
    expect(
      find.descendant(
        of: card,
        matching: find.byWidgetPredicate(
          (w) => w is UiIcon && w.name == 'chevron',
        ),
      ),
      findsOneWidget,
    );
    await tester.tap(card);
    await tester.pumpAndSettle();
    expect(find.byType(NoticeDetailPage), findsOneWidget);
  });

  for (final scale in [1.0, 2.0])
    testWidgets('글자 $scale배 휴대폰 홈 제목 옆 단추 자리', (tester) async {
      await mount(tester, '/home', 390, scale: scale);
      final title = find.text('우리 동네 소식'), action = find.text('관심 분야 바꾸기');
      // 큰 글자에서는 단추를 제목 아래로 내려 제목이 낱말 중간에서 끊기지 않게 한다.
      if (scale > 1) {
        expect(
          tester.getTopLeft(action).dy,
          greaterThanOrEqualTo(tester.getBottomLeft(title).dy),
        );
        // 내려온 단추는 제목 왼쪽 선에 맞춘다.
        expect(tester.getTopLeft(action).dx, tester.getTopLeft(title).dx);
      } else {
        expect(
          tester.getTopLeft(action).dy,
          lessThan(tester.getBottomLeft(title).dy),
        );
      }
      expect(tester.takeException(), isNull);
    });

  for (final (scale, columns) in [(1.0, 2), (2.0, 1)])
    testWidgets('휴대폰 목록 카드는 글자 $scale배에서 $columns열이다', (tester) async {
      await mount(tester, '/list', 390, scale: scale);
      final cards = find.byType(NoticeCard);
      final first = tester.getTopLeft(cards.at(0));
      final second = tester.getTopLeft(cards.at(1));
      expect(first.dy == second.dy, columns == 2);
      if (columns == 1)
        expect(tester.getSize(cards.at(0)).width, greaterThan(300));
      expect(tester.takeException(), isNull);
    });

  test('분류 그림에는 영문 머리말 없이 한글 문구 두 줄만 있다', () {
    final files = Directory('assets/posters/kinds')
        .listSync()
        .whereType<File>()
        .where((file) => file.path.endsWith('.svg'))
        .toList();
    expect(files, hasLength(74));
    for (final file in files) {
      final texts = RegExp(r'<text[^>]*>([^<]*)</text>')
          .allMatches(file.readAsStringSync())
          .map((m) => m[1]!)
          .toList();
      expect(texts, hasLength(2), reason: file.path);
      expect(
        texts.where((t) => RegExp('[A-Za-z]').hasMatch(t)),
        isEmpty,
        reason: file.path,
      );
    }
  });

  testWidgets('api 목록 머리에는 그림 안내 문장이 없고 카드마다 그림 표시와 화면 읽기 이름은 남는다', (
    tester,
  ) async {
    await mount(tester, '/list', 390, browser: FakeBrowser(), mode: 'api');
    expect(find.textContaining('그림은 분류를 나타내는'), findsNothing);
    final tag = find.byType(IllustrationTag);
    expect(tag, findsWidgets);
    final text = tester.widget<Text>(
      find.descendant(of: tag.first, matching: find.byType(Text)),
    );
    expect(text.data, '분류 그림 · 공지 원본 아님');
    expect(text.semanticsLabel, contains('공지 원본 이미지가 아니에요'));
  });

  // 조건 설명은 짧게 쓰되 뜻(무엇만 보이고 무엇이 빠지며 무엇을 원문에서 확인하는지)을 모두 담는다.
  for (final (path, parts) in [
    (
      '/list?open=1',
      [
        '지금 신청 기간 안인 공지만',
        '접수 예정',
        '대기자 접수',
        '기간 미확인',
        '접수 시간과 방법은 원문에서 확인해 주세요',
      ],
    ),
    (
      '/list?sort=deadline',
      ['마감이 지나지 않은 공지부터 마감이 가까운 순', '접수 예정·대기자 접수·접수 종료·마감 미확인은 그 뒤'],
    ),
    ('/list?due=7d', ['신청 기간을 확인한 공지만', '확인하지 못한 공지는 빠져']),
  ])
    testWidgets('$path 조건 설명의 뜻', (tester) async {
      await mount(tester, path, 390, browser: FakeBrowser(), mode: 'api');
      final note = tester
          .widget<Text>(
            find
                .byWidgetPredicate(
                  (w) => w is Text && (w.data ?? '').contains('보여요'),
                )
                .first,
          )
          .data!;
      for (final part in parts) expect(note, contains(part));
    });

  testWidgets('공개본 교체(409) 안내는 식별자를 보이지 않고 다시 보기 단추와 문의 번호는 둔다', (
    tester,
  ) async {
    const id = '20000000-0000-4000-8000-000000000004',
        snapshot = '30000000-0000-4000-8000-000000000009';
    final fallback = FakeBrowser();
    final browser = FakeBrowser()
      ..responder = (url, method, body) async =>
          url.contains('/citizen/notices/$id')
          ? HttpResult(
              409,
              jsonEncode({
                'error': {
                  'code': 'SNAPSHOT_RETIRED',
                  'message': '교체됨',
                  'field_errors': [],
                  'retryable': false,
                },
                'request_id': 'r9',
                'current_snapshot_id': snapshot,
              }),
            )
          : fallback.request(url, method: method, body: body);
    await mount(
      tester,
      '/detail?id=$id&snapshot_id=30000000-0000-4000-8000-000000000001',
      390,
      browser: browser,
      mode: 'api',
    );
    expect(find.text('새로운 공개본이 있어요.'), findsOneWidget);
    expect(find.textContaining(snapshot), findsNothing);
    expect(find.textContaining('새 공개본:'), findsNothing);
    expect(find.text('새 공개본으로 다시 보기'), findsOneWidget);
    expect(find.textContaining('문의 번호: r9'), findsOneWidget);
  });
}
