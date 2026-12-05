// 배포 뒤 디자인·접근성 점검(2026-12-05)에서 고친 것: 대비·누르기 영역·큰 글자 배치·누를 수 있음 표시·그림 글자.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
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
}
