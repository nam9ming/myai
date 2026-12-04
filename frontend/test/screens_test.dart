import 'dart:io';

import 'package:yeogi_it/core/browser.dart';

import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/main.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/features/notices/list_page.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/data/models.dart';

import 'package:yeogi_it/features/onboarding/korea_regions.dart';
import 'package:yeogi_it/features/onboarding/region_map.dart';

import 'support.dart';

Future<AppState> mount(
  WidgetTester tester,
  String path,
  double width, {
  double scale = 1,
  FakeBrowser? browser,
  String mode = 'prototype',
  FakeHistory? history,
}) async {
  tester.view.physicalSize = Size(width, 1000);
  tester.view.devicePixelRatio = 1;
  tester.binding.platformDispatcher.defaultRouteNameTestValue = path;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
    tester.binding.platformDispatcher.clearDefaultRouteNameTestValue();
  });
  // 브라우저 기록도 실제처럼 흉내 낸다(앱 뒤로·온보딩 되감기가 기록을 따라 움직인다).
  final fake = browser ?? FakeBrowser(),
      record = history ?? FakeHistory(tester);
  final state = AppState(prototype(), fake, mode: mode);
  await state.reload();
  await tester.pumpWidget(
    MediaQuery.fromView(
      view: tester.view,
      child: Builder(
        builder: (context) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(scale),
            disableAnimations: tester
                .binding
                .platformDispatcher
                .accessibilityFeatures
                .disableAnimations,
          ),
          child: YeogiApp(state: state),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  if (fake.onBack == null) record.attach(tester, fake);
  return state;
}

Future<void> tapText(WidgetTester tester, String text) async {
  final finder = find.text(text).last;
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

/// 온보딩 지도에서 지역을 고르고 자동 전환(선택 표시 뒤 280ms)까지 기다린다.
/// 단계가 막 바뀐 뒤 0.5초는 지도 누름을 받지 않으므로 먼저 그만큼 기다린다.
Future<void> choose(WidgetTester tester, String text) async {
  await tester.pump(const Duration(milliseconds: 500));
  await tapText(tester, text);
  await tester.pump(const Duration(milliseconds: 300));
  await tester.pumpAndSettle();
}

void main() {
  test('전국 지도에서 도시 연결선의 끝점은 해당 행정구역 안에 있다', () {
    for (final entry in koreaRegions.entries.where(
      (e) => e.key.endsWith('시'),
    )) {
      final (point, boundary) = entry.value;
      expect(boundary.contains(point), isTrue, reason: entry.key);
    }
  });
  testWidgets('모바일 큰 글씨에서도 카드 없이 지도에서 지역을 고르고 다음으로 간다', (tester) async {
    final state = await mount(tester, '/start', 320, scale: 2);
    expect(find.text('어느 지역 소식을 만나볼까요?'), findsOneWidget);
    expect(find.text('가까운 소식'), findsNothing);
    expect(find.text('보행로 공사와 버스 우회'), findsNothing);
    final cityLabel = tester.widget<Text>(find.text('광주시'));
    expect(
      cityLabel.textScaler!.scale(cityLabel.style!.fontSize!),
      greaterThan(15),
    );
    expect(
      find.ancestor(of: find.text('광주시'), matching: find.byType(FittedBox)),
      findsNothing,
    );
    // 넘어가기 전에 다시 고르면 마지막 지역으로 넘어간다.
    for (final (label, region) in [
      ('세종시', '세종특별자치시'),
      ('대전시', '대전광역시'),
      ('광주시', '광주광역시'),
    ]) {
      await tester.ensureVisible(find.text(label));
      await tester.pump();
      await tester.tap(find.text(label));
      await tester.pump();
      expect(state.onboardingProvinceSelection, region);
    }
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(state.onboarding.province, '광주광역시');
    expect(find.text('광주광역시의\n어디가 궁금하세요?'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('짧은 휴대폰에서도 전국 지도와 지역명은 화면 폭을 사용한다', (tester) async {
    await mount(tester, '/start', 375);
    for (final height in [667.0, 844.0]) {
      tester.view.physicalSize = Size(375, height);
      await tester.pumpAndSettle();
      final names = [
        '서울시',
        '부산시',
        '대구시',
        '인천시',
        '광주시',
        '대전시',
        '울산시',
        '세종시',
        '경기도',
        '강원도',
        '충청북도',
        '충청남도',
        '전라북도',
        '전라남도',
        '경상북도',
        '경상남도',
        '제주도',
      ];
      final labels = <Rect>[];
      for (final name in names) {
        final rect = tester.getRect(find.text(name));
        expect(labels.any(rect.overlaps), isFalse, reason: name);
        labels.add(rect);
      }
      final west = tester.getCenter(find.text('인천시'));
      final east = tester.getCenter(find.text('울산시'));
      final daejeonLabel = find.text('대전시');
      expect(
        tester.widget<Text>(daejeonLabel).style!.fontWeight,
        FontWeight.w600,
      );
      expect(
        tester.getRect(daejeonLabel).right,
        lessThan(
          tester.getRect(find.byKey(const ValueKey('region-area-대전광역시'))).left,
        ),
      );
      expect(east.dx - west.dx, greaterThan(375 * .7));
      expect(tester.getSize(find.text('광주시')).width, greaterThanOrEqualTo(28));
      expect(find.text('가까운 소식'), findsNothing);
    }
  });
  testWidgets('낮은 노트북 창에서 온보딩 패널 끝과 지도가 함께 보인다', (tester) async {
    final state = await mount(tester, '/start', 1280);
    for (final height in [640.0, 768.0, 960.0]) {
      tester.view.physicalSize = Size(1280, height);
      state.notifyListeners();
      await tester.pumpAndSettle();
      final story = tester.getRect(
        find.byKey(const ValueKey('onboarding-story')),
      );
      final next = tester.getRect(find.byType(RegionMap));
      final note = tester.getRect(find.text('지역과 관심사는 언제든 바꿀 수 있어요.'));
      expect(story.bottom, greaterThan(next.bottom));
      expect(story.bottom, lessThanOrEqualTo(height));
      expect(note.bottom, lessThan(story.bottom));
      if (height == 640) {
        final sejong = tester.getRect(find.text('세종시'));
        for (final name in ['충청남도', '충청북도', '대전시']) {
          expect(sejong.overlaps(tester.getRect(find.text(name))), isFalse);
        }
      }
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('마감 일정은 넓은 화면에서 가로로, 좁은 화면에서 세로로 읽는다', (tester) async {
    final state = await mount(tester, '/home', 1440);
    final first = find.text('1인 가구 생활안전 물품 지원 안내').first;
    final second = find.text('퇴근 후, 나를 위한 생활 도예').first;
    expect(
      tester.getTopLeft(first).dy,
      closeTo(tester.getTopLeft(second).dy, 1),
    );
    expect(tester.getTopLeft(first).dx, lessThan(tester.getTopLeft(second).dx));
    tester.view.physicalSize = const Size(390, 844);
    state.notifyListeners();
    await tester.pumpAndSettle();
    expect(
      tester.getTopLeft(first).dx,
      closeTo(tester.getTopLeft(second).dx, 1),
    );
    expect(tester.getTopLeft(first).dy, lessThan(tester.getTopLeft(second).dy));
    expect(tester.takeException(), isNull);
  });

  for (final total in [3, 4, 6]) {
    testWidgets('마감 공지 $total건 중 홈에는 세 건, 전체 목록에는 모두 표시한다', (tester) async {
      final state = await mount(tester, '/home', 390);
      state.items = [
        for (var i = total; i >= 1; i--)
          Notice(
            id: 'close-$i',
            category: 'education',
            title: '마감 검증 $i',
            applyStart: '2026-11-10',
            deadline: '2026-11-${16 + i}',
          ),
      ];
      state.notifyListeners();
      await tester.pumpAndSettle();
      final heading = find.text('7일 내 마감 ${total}건');
      expect(heading, findsOneWidget);
      final spans =
          (tester.widget<Text>(heading).textSpan! as TextSpan).children!;
      expect(spans.every((s) => s.style?.backgroundColor == null), isTrue);
      final highlighted = spans.where((s) => s.style?.color == Palette.accent);
      expect(highlighted.map((s) => s.toPlainText()), ['${total}']);
      final strip = find
          .ancestor(of: heading, matching: find.byType(Pressable))
          .first;
      for (final days in [1, 2, 3]) {
        expect(find.text('$days일 남음'), findsWidgets);
      }
      final deadlineEntries = tester
          .widgetList<Pressable>(
            find.descendant(
              of: find.byKey(const ValueKey('home-notice-strip')),
              matching: find.byType(Pressable),
            ),
          )
          .where((w) => w.label?.startsWith('마감 검증 ') == true);
      expect(deadlineEntries.map((entry) => entry.label).toList(), [
        for (final days in [1, 2, 3]) '마감 검증 $days, 상세 보기',
      ]);
      final action = total == 3 ? '전체 보기' : '외 ${total - 3}건 · 전체 보기';
      final open = find.descendant(of: strip, matching: find.text(action));
      await tester.tap(open);
      await tester.pumpAndSettle();
      expect(find.text('총 ${total}개의 소식'), findsOneWidget);
      expect(find.text('마감 검증 $total'), findsOneWidget);
    });
  }

  testWidgets('홈 마감 티켓은 가까운 날짜 순이며 공지 상세로 이동한다', (tester) async {
    await mount(tester, '/home', 390);
    final first = find.text('1인 가구 생활안전 물품 지원 안내').first;
    expect(
      tester.getTopLeft(first).dy,
      lessThan(tester.getTopLeft(find.text('퇴근 후, 나를 위한 생활 도예').first).dy),
    );
    await tester.tap(first);
    await tester.pumpAndSettle();
    expect(find.byType(NoticeListPage), findsNothing);
    expect(find.byType(NoticeCard), findsNothing);
    expect(find.text('1인 가구 생활안전 물품 지원 안내'), findsOneWidget);
  });

  for (final category in ['education', 'event']) {
    for (final width in [390.0, 1440.0]) {
      testWidgets('$category 목록은 ${width}px에서 첫 결과부터 같은 열 너비로 표시한다', (
        tester,
      ) async {
        await mount(tester, '/list?cat=$category', width);
        final cards = find.byType(NoticeCard);
        final ids = tester
            .widgetList<NoticeCard>(cards)
            .map((c) => c.notice.id);
        expect(ids.toSet().length, ids.length);
        final first = tester.getRect(cards.at(0));
        final columns = width < 760 ? 2 : 3;
        for (var i = 1; i < columns; i++) {
          final other = tester.getRect(cards.at(i));
          expect(other.top, closeTo(first.top, 1));
          expect(other.width, closeTo(first.width, 1));
        }
        if (columns == 2) {
          expect(tester.getRect(cards.at(2)).top, greaterThan(first.bottom));
        }
      });
    }
  }

  testWidgets('선택 지역의 마감 건수와 배지에서 연 목록이 일치한다', (tester) async {
    final state = await mount(tester, '/home', 390);
    state.savePreferences(state.settings.copyWith(district: '공도읍'));
    await tester.pumpAndSettle();
    final query = NoticeQuery(
      district: '공도읍',
      period: 'deadline',
      open: true,
      sort: 'deadline',
    );
    final count = filterNotices(
      state.items,
      query,
      state.settings,
      state.day,
    ).length;
    final heading = '7일 내 마감 ${count}건';
    expect(find.text(heading), findsOneWidget);
    await tapText(tester, heading);
    expect(
      tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.params,
      query.params,
    );
    expect(find.text('총 ${count}개의 소식'), findsOneWidget);
  });
  testWidgets('좁은 화면에서 시작 버튼이 같은 행에 있고 완료 알림은 하단에 뜬다', (tester) async {
    await mount(tester, '/start?step=5', 320);
    expect(
      tester.getCenter(find.text('시작하기')).dy,
      tester.getCenter(find.text('입력 없이 시작하기')).dy,
    );
    await tapText(tester, '입력 없이 시작하기');
    final toast = find.text('선택한 지역의 소식부터 살펴보세요.');
    expect(tester.getCenter(toast).dx, closeTo(160, 1));
    expect(tester.getCenter(toast).dy, greaterThan(700));
    await tester.pump(const Duration(seconds: 4));
    expect(toast, findsNothing);
  });
  testWidgets('PC 완료 알림은 우측 상단에 표시된다', (tester) async {
    await mount(tester, '/start?step=5', 1440);
    await tapText(tester, '시작하기');
    final position = tester.getCenter(find.text('선택한 지역의 소식부터 살펴보세요.'));
    expect(position.dx, greaterThan(1000));
    expect(position.dy, lessThan(100));
    await tester.pump(const Duration(seconds: 4));
  });
  testWidgets('가운데 내 주변 메뉴로 지도 예시·필터·선택·실패 복구를 사용한다', (tester) async {
    final browser = FakeBrowser();
    browser.responder = (url, method, body) async => HttpResult(
      200,
      File(
        url == 'nearby-config.json'
            ? 'web/nearby-config.json'
            : 'web/nearby-feed.json',
      ).readAsStringSync(),
    );
    await mount(tester, '/home', 390, browser: browser);
    final nearbyTab = find.byWidgetPredicate(
      (w) => w is Pressable && w.label == '내 주변',
    );
    Color? nearbyFill() {
      final circle = find.descendant(
        of: nearbyTab,
        matching: find.byWidgetPredicate(
          (w) =>
              w is Container &&
              w.decoration is BoxDecoration &&
              (w.decoration! as BoxDecoration).shape == BoxShape.circle,
        ),
      );
      return (tester.widget<Container>(circle).decoration! as BoxDecoration)
          .color;
    }

    expect(nearbyFill(), Palette.soft);
    await tester.tap(nearbyTab);
    await tester.pumpAndSettle();
    expect(nearbyFill(), Palette.marigold);
    expect(find.byType(DraggableScrollableSheet), findsOneWidget);
    await tester.drag(
      find.byKey(const ValueKey('nearby-sheet-handle')),
      const Offset(0, -300),
    );
    await tester.pumpAndSettle();
    final sheet = tester
        .widget<DraggableScrollableSheet>(find.byType(DraggableScrollableSheet))
        .controller!;
    expect(sheet.size, greaterThan(.16));
    await tapText(tester, '올려서 보기');
    expect(sheet.size, closeTo(.86, .01));
    expect(find.text('홈'), findsWidgets);
    expect(find.text('내 주변'), findsNWidgets(2));
    expect(find.text('안성천 주말 작은 음악회'), findsOneWidget);
    await tapText(tester, '안성천 주말 작은 음악회');
    await tester.pumpAndSettle();
    expect(find.text('소식 안내'), findsOneWidget);
    expect(find.text('장소와 일정'), findsOneWidget);
    await tapText(tester, '지도로 돌아가기');
    browser.responder = (url, method, body) async =>
        const HttpResult(503, 'unavailable');
    await tester.tap(find.byTooltip('새로고침'));
    await tester.pumpAndSettle();
    await tapText(tester, '올려서 보기');
    expect(find.text('소식을 불러오지 못했어요'), findsOneWidget);
    expect(find.text('안성천 주말 작은 음악회'), findsNothing);
    expect(tester.takeException(), isNull);
  });
  for (final width in [390.0, 1440.0]) {
    testWidgets('$width px 공지 상세는 안내와 신청 조건 다음에 변경 전후를 표시한다', (tester) async {
      await mount(tester, '/detail?id=edu-pottery', width);
      final change = find.byWidgetPredicate(
        (w) => w is DetailSection && w.highlight,
      );
      final before = find.descendant(of: change, matching: find.text('변경 전'));
      final after = find.descendant(of: change, matching: find.text('변경 후'));
      expect(
        find.descendant(of: change, matching: find.text('11.18(수) 접수 마감')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: change, matching: find.text('11.20(금) 접수 마감')),
        findsOneWidget,
      );
      final oldPoint = tester.getTopLeft(before),
          newPoint = tester.getTopLeft(after);
      if (width < 400) {
        expect(oldPoint.dy, lessThan(newPoint.dy));
      } else {
        expect(oldPoint.dx, lessThan(newPoint.dx));
      }
      final info = find.text('소식 안내'), conditions = find.text('신청 전에 확인해주세요');
      expect(
        tester.getBottomLeft(info).dy,
        lessThan(tester.getTopLeft(conditions).dy),
      );
      expect(
        tester.getBottomLeft(conditions).dy,
        lessThan(tester.getTopLeft(change).dy),
      );
      expect(tester.takeException(), isNull);
    });
  }
  final routes = [
    '/start',
    '/home',
    '/list',
    '/search',
    '/detail?id=edu-pottery',
    '/saved',
    '/settings',
  ];
  for (final width in [360.0, 390.0, 768.0, 1440.0]) {
    for (final path in routes) {
      testWidgets('$width px $path 화면에 레이아웃 오류가 없다', (tester) async {
        await mount(tester, path, width);
        expect(tester.takeException(), isNull);
        expect(find.byType(ErrorWidget), findsNothing);
      });
    }
  }
  testWidgets('위치 거부 뒤 온보딩을 선택 정보 없이 완료한다', (tester) async {
    final browser = FakeBrowser();
    final state = await mount(tester, '/start', 390, browser: browser);
    expect(find.text('위치로 시작할까요?'), findsOneWidget);
    expect(browser.locationRequests, 0);
    await tester.tap(find.byTooltip('현재 위치로 찾기'));
    await tester.pumpAndSettle();
    expect(browser.locationRequests, 1);
    expect(state.onboarding.locationEnabled, isFalse);
    expect(find.text('경기도 안성시 소식이 맞으세요?'), findsOneWidget);
    await tapText(tester, '아니오');
    expect(find.text('어느 지역 소식을 만나볼까요?'), findsOneWidget);
    await choose(tester, '경기도');
    expect(find.byTooltip('현재 위치로 찾기'), findsNothing);
    await choose(tester, '안성시');
    expect(find.text('거의 다 됐어요!'), findsOneWidget);
    await tapText(tester, '지금 바로 둘러보기');
    expect(state.settings.onboarded, isTrue);
    expect(state.settings.age, isEmpty);
    expect(state.settings.gender, isEmpty);
    expect(find.text('우리 동네 소식'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('위치 허용 뒤 지역 확인에서 지도로 돌아가거나 홈으로 간다', (tester) async {
    final browser = FakeBrowser()..locationAllowed = true;
    final state = await mount(tester, '/start', 390, browser: browser);
    Future<void> openConfirmation() async {
      await tester.tap(find.byTooltip('현재 위치로 찾기'));
      await tester.pumpAndSettle();
      expect(find.text('경기도 안성시 소식이 맞으세요?'), findsOneWidget);
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.byTooltip('현재 위치로 찾기'), findsNothing);
    }

    await openConfirmation();
    await tapText(tester, '아니오');
    expect(state.settings.onboarded, isFalse);
    expect(find.byTooltip('현재 위치로 찾기'), findsOneWidget);
    await openConfirmation();
    await tapText(tester, '네');
    expect(state.settings.onboarded, isFalse);
    expect(find.text('연령대 · 선택'), findsOneWidget);
    expect(find.text('성별 · 선택'), findsOneWidget);
    await tapText(tester, '이전');
    expect(find.text('경기도 안성시 소식이 맞으세요?'), findsOneWidget);
    await tapText(tester, '네');
    await tapText(tester, '시작하기');
    expect(state.settings.onboarded, isTrue);
    expect(state.settings.locationEnabled, isTrue);
    expect(find.text('우리 동네 소식'), findsOneWidget);
  });
  testWidgets('다른 도시에서는 안성 예시를 해당 도시 소식으로 표시하지 않는다', (tester) async {
    final state = await mount(tester, '/start', 390);
    await choose(tester, '서울시');
    await choose(tester, '종로구');
    await tapText(tester, '지금 바로 둘러보기');
    expect(state.settings.city, '종로구');
    expect(find.text('종로구 소식은 준비 중이에요.'), findsOneWidget);
    expect(find.text('퇴근 후, 나를 위한 생활 도예'), findsNothing);
  });
  testWidgets('필터 모달 취소와 적용을 구분한다', (tester) async {
    await mount(tester, '/list?cat=education&open=1', 390);
    await tapText(tester, '필터');
    await tester.tap(find.byType(CheckboxListTile).last);
    await tester.pumpAndSettle();
    await tester.tap(
      find.byWidgetPredicate((w) => w is IconAction && w.label == '필터 닫기'),
    );
    await tester.pumpAndSettle();
    expect(
      tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.free,
      isFalse,
    );
    await tapText(tester, '필터');
    await tester.tap(find.byType(CheckboxListTile).last);
    await tester.pumpAndSettle();
    await tapText(tester, '조건 적용');
    final q = tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query;
    expect(q.free, isTrue);
    expect(q.open, isTrue);
    expect(q.category, 'education');
    expect(find.text('총 2개의 소식'), findsOneWidget);
  });
  testWidgets('모바일 홈의 검색과 관심정보는 상단에만 표시한다', (tester) async {
    await mount(tester, '/home', 390);
    expect(find.text('검색'), findsNothing);
    expect(find.text('관심정보'), findsNothing);
    expect(find.byTooltip('검색'), findsOneWidget);
    expect(find.byTooltip('관심정보'), findsOneWidget);
  });
  testWidgets('상단 관심정보 배지는 저장과 해제를 반영한다', (tester) async {
    final state = await mount(tester, '/home', 390);
    final action = find.byTooltip('관심정보');
    final badge = find.descendant(of: action, matching: find.text('1'));
    expect(badge, findsNothing);
    final notice = state.items.first;
    state.toggleSaved(notice);
    await tester.pumpAndSettle();
    expect(badge, findsOneWidget);
    state.toggleSaved(notice);
    await tester.pumpAndSettle();
    expect(badge, findsNothing);
  });
  testWidgets('상세에서 원문 근거 접이식 항목을 표시하지 않는다', (tester) async {
    await mount(tester, '/detail?id=edu-pottery', 390);
    expect(find.text('원문 근거 확인'), findsNothing);
  });
  testWidgets('검색은 1건과 0건을 구분하고 무료 추천어를 필터로 연결한다', (tester) async {
    await mount(tester, '/search', 390);
    await tester.enterText(find.byType(TextField), '도예');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    expect(find.text('총 1개의 소식'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'zz-no-such-notice-987');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    expect(find.text('총 0개의 소식'), findsOneWidget);
    expect(find.text('조건에 맞는 소식이 없어요.'), findsOneWidget);
  });
  testWidgets('카드 저장은 화면 이동 없이 즉시 동기화된다', (tester) async {
    final state = await mount(tester, '/home', 390);
    await tester.tap(find.byType(SaveButton).first);
    await tester.pumpAndSettle();
    expect(state.saved, hasLength(1));
    expect(find.text('우리 동네 소식'), findsOneWidget);
    expect(AppState(prototype(), state.browser).saved.keys, state.saved.keys);
  });
  testWidgets('설정 draft는 취소하면 저장값에 반영되지 않는다', (tester) async {
    final state = await mount(tester, '/settings', 390);
    final interest = find.byWidgetPredicate(
      (w) => w is UiButton && w.label == '교육·배움',
    );
    await tester.ensureVisible(interest);
    await tester.tap(interest);
    await tester.pumpAndSettle();
    expect(state.settings.interests, isEmpty);
    await tapText(tester, '취소');
    expect(state.settings.interests, isEmpty);
  });
  testWidgets('직접 상세 진입의 목록 버튼은 앱 내부에 남는다', (tester) async {
    await mount(tester, '/detail?id=edu-pottery', 390);
    await tapText(tester, '목록으로');
    expect(find.byType(NoticeListPage), findsOneWidget);
  });
  testWidgets('모바일 상세는 아래 고정 줄에서 뒤로 가고 위쪽 목록 단추는 두지 않는다', (tester) async {
    await mount(tester, '/detail?id=edu-pottery', 390);
    final back = find.widgetWithText(UiButton, '목록으로');
    expect(back, findsOneWidget);
    expect(
      find.descendant(of: find.byType(DetailActions), matching: back),
      findsOneWidget,
    );
    expect(tester.getSize(back).height, greaterThanOrEqualTo(44));
    expect(tester.getSize(back).width, greaterThanOrEqualTo(44));
    expect(
      find.descendant(
        of: find.byType(DetailActions),
        matching: find.byType(SaveButton),
      ),
      findsNothing,
    );
    // 링크로 바로 들어와 앱 안 기록이 없으면 목록으로 간다.
    await tester.tap(back);
    await tester.pumpAndSettle();
    expect(find.byType(NoticeListPage), findsOneWidget);
  });
  testWidgets('모바일 상세 저장 단추는 요약 안에서 저장·해제하고 선택 상태와 이름이 머리글 관심정보와 다르다', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    final state = await mount(tester, '/detail?id=edu-pottery', 390);
    final save = find.byType(SaveButton);
    expect(save, findsOneWidget);
    expect(tester.getSize(save).height, greaterThanOrEqualTo(44));
    expect(tester.getSize(save).width, greaterThanOrEqualTo(44));
    // 요약 상자 안쪽 선에 있고, 스크롤 없이 아래 고정 줄 바로 위에서 닿는다.
    expect(
      tester.getTopLeft(save).dx,
      tester.getTopLeft(find.text('한눈에 보기')).dx,
    );
    expect(
      tester.getTopLeft(save).dy,
      greaterThan(tester.getTopLeft(find.text('한눈에 보기')).dy),
    );
    expect(
      tester.getBottomLeft(save).dy,
      lessThan(tester.getTopLeft(find.byType(DetailActions)).dy),
    );
    expect(find.bySemanticsLabel('관심정보에 저장'), findsOneWidget);
    expect(find.bySemanticsLabel('관심정보'), findsOneWidget);
    expect(find.text('저장'), findsOneWidget);
    // 접근성 선택 상태: 저장 전 false → 저장 뒤 true → 해제 뒤 false.
    SemanticsNode node(String label) =>
        find.semantics.byLabel(label).evaluate().single;
    expect(
      node('관심정보에 저장'),
      isSemantics(hasSelectedState: true, isSelected: false),
    );
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(state.saved.containsKey('edu-pottery'), isTrue);
    expect(find.bySemanticsLabel('관심정보 저장됨, 해제'), findsOneWidget);
    expect(
      node('관심정보 저장됨, 해제'),
      isSemantics(hasSelectedState: true, isSelected: true),
    );
    expect(find.bySemanticsLabel('관심정보 1개'), findsOneWidget);
    expect(find.text('저장됨'), findsOneWidget);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(state.saved.containsKey('edu-pottery'), isFalse);
    expect(
      node('관심정보에 저장'),
      isSemantics(hasSelectedState: true, isSelected: false),
    );
    semantics.dispose();
  });
  testWidgets('없는 상세 ID는 복구 동작을 제공한다', (tester) async {
    await mount(tester, '/detail?id=missing', 390);
    expect(find.text('소식을 찾을 수 없어요.'), findsOneWidget);
    // 위쪽 목록 단추가 없는 모바일에서도 아래 줄의 뒤로 가기는 남는다.
    expect(
      find.descendant(
        of: find.byType(DetailActions),
        matching: find.widgetWithText(UiButton, '목록으로'),
      ),
      findsOneWidget,
    );
  });
  testWidgets('200% 글자와 긴 제목에서도 주요 화면이 깨지지 않는다', (tester) async {
    final state = await mount(tester, '/list', 360, scale: 2);
    state.items = [
      const Notice(
        id: 'long',
        category: 'life',
        title: '아주 긴 한국어 공지 제목을 여러 줄로 읽을 때도 내용과 조작 버튼이 가려지지 않도록 확인하는 소식',
        description: '긴 본문',
      ),
    ];
    state.notifyListeners();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
  testWidgets('키보드로 필터를 닫고 focus를 돌려준다', (tester) async {
    await mount(tester, '/list', 390);
    await tapText(tester, '필터');
    expect(find.byType(Dialog), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(find.byType(Dialog), findsNothing);
    expect(tester.takeException(), isNull);
  });
  if (const bool.fromEnvironment('CAPTURE_QA')) {
    for (final path in ['/home', '/start', '/detail?id=edu-pottery']) {
      testWidgets('화면 제어 없이 위젯 캡처 $path', (tester) async {
        final svgFonts = FontLoader('sans-serif')
          ..addFont(rootBundle.load('assets/fonts/NotoSansKR.ttf'));
        await svgFonts.load();
        final serifFonts = FontLoader('serif')
          ..addFont(rootBundle.load('assets/fonts/NotoSerifKR.ttf'));
        await serifFonts.load();
        tester.view.physicalSize = const Size(390, 844);
        tester.view.devicePixelRatio = 1;
        tester.binding.platformDispatcher.defaultRouteNameTestValue = path;
        final state = AppState(prototype(), FakeBrowser());
        await state.reload();
        final key = GlobalKey();
        await tester.pumpWidget(
          RepaintBoundary(
            key: key,
            child: YeogiApp(state: state),
          ),
        );
        await tester.pumpAndSettle();
        final boundary =
            key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
        await tester.runAsync(() async {
          final image = await boundary.toImage();
          final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
          final dir = Directory('../.local/qa')..createSync(recursive: true);
          File(
            '${dir.path}/prototype-20261116-390-${path.split('?').first.substring(1)}.png',
          ).writeAsBytesSync(bytes!.buffer.asUint8List());
          image.dispose();
        });
        expect(tester.takeException(), isNull);
      });
    }
  }
}
