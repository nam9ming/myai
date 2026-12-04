import 'dart:async';

import 'package:flutter/services.dart';

import 'dart:ui' show PointerDeviceKind;

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/features/notices/list_page.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';

import 'screens_test.dart' show choose, mount, tapText;
import 'support.dart';

Finder verticalScrollable() => find.byWidgetPredicate(
  (w) => w is Scrollable && w.axisDirection == AxisDirection.down,
);

PlatformRouteInformationProvider routeProvider(WidgetTester tester) =>
    tester
            .widgetList<Router<dynamic>>(
              find.byWidgetPredicate((w) => w is Router<dynamic>),
            )
            .first
            .routeInformationProvider!
        as PlatformRouteInformationProvider;

Finder barButton(String label) => find.descendant(
  of: find.byType(DetailActions),
  matching: find.widgetWithText(UiButton, label),
);

void main() {
  testWidgets('관심정보 숫자는 0에서 1이 될 때만 튀고 모션 감소 시 즉시 표시된다', (tester) async {
    Future<void> showCount(int count, {bool reduced = false}) =>
        tester.pumpWidget(
          MaterialApp(
            home: MediaQuery(
              data: MediaQueryData(disableAnimations: reduced),
              child: Center(
                child: IconAction(
                  'bookmark',
                  '관심정보',
                  count: count,
                  onTap: () {},
                ),
              ),
            ),
          ),
        );
    final numberScale = find.byWidgetPredicate(
      (w) => w is ScaleTransition && w.child is Text,
    );
    double scale() => tester.widget<ScaleTransition>(numberScale).scale.value;

    await showCount(1);
    expect(scale(), 1);
    await showCount(0);
    expect(find.text('0'), findsNothing);
    await showCount(1);
    expect(scale(), lessThan(1));
    await tester.pump(const Duration(milliseconds: 140));
    expect(scale(), greaterThan(1));
    await showCount(2);
    expect(find.text('2'), findsOneWidget);
    expect(scale(), 1);
    await showCount(1);
    expect(scale(), 1);
    await showCount(0);
    await showCount(1);
    expect(scale(), lessThan(1));
    await tester.pump(const Duration(milliseconds: 350));
    expect(scale(), 1);
    await showCount(0, reduced: true);
    await showCount(1, reduced: true);
    expect(find.text('1'), findsOneWidget);
    expect(numberScale, findsNothing);
  });
  testWidgets('분야 탭은 배경만 작게 칠하고 공통 버튼 테두리는 키보드 이동 시 표시한다', (tester) async {
    await mount(tester, '/list', 1440);
    Finder tab(String category) => find.byWidgetPredicate(
      (w) => w is Pressable && w.label == '$category 소식',
    );
    Color ring(Finder button) {
      final box = tester.widget<AnimatedContainer>(
        find
            .descendant(of: button, matching: find.byType(AnimatedContainer))
            .first,
      );
      return ((box.foregroundDecoration! as BoxDecoration).border! as Border)
          .top
          .color;
    }

    final education = tab('교육·배움'), support = tab('지원·혜택');
    Finder underline(Finder button) => find.descendant(
      of: button,
      matching: find.byWidgetPredicate(
        (w) =>
            w is Container &&
            w.foregroundDecoration ==
                const BoxDecoration(
                  border: Border(
                    bottom: BorderSide(color: Palette.marigold, width: 2),
                  ),
                ),
      ),
    );
    final bounds = tester.getRect(education);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.down(bounds.topCenter + const Offset(0, 3));
    await mouse.up();
    await tester.pumpAndSettle();
    expect(tester.widget<Pressable>(education).selected, isTrue);
    expect(underline(education), findsOneWidget);
    expect(underline(support), findsNothing);
    final fill = find.descendant(
      of: education,
      matching: find.byWidgetPredicate(
        (w) =>
            w is Container &&
            w.decoration is BoxDecoration &&
            (w.decoration! as BoxDecoration).color == Palette.soft,
      ),
    );
    expect(bounds.height, greaterThanOrEqualTo(44));
    expect(tester.getSize(fill).height, lessThan(bounds.height));
    expect(ring(education), Colors.transparent);

    final supportLabel = find.descendant(
      of: support,
      matching: find.byType(Text),
    );
    Color? supportInk() => tester.widget<Text>(supportLabel).style?.color;
    expect(supportInk(), Palette.sub);
    await mouse.moveTo(tester.getCenter(support));
    await tester.pumpAndSettle();
    expect(supportInk(), Palette.ink);
    expect(underline(support), findsNothing);
    expect(underline(education), findsOneWidget);
    await mouse.moveTo(Offset.zero);
    await tester.pumpAndSettle();
    expect(supportInk(), Palette.sub);

    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pumpAndSettle();
    await tester.pump();
    expect(ring(support), Palette.accent);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(tester.widget<Pressable>(support).selected, isTrue);
    expect(underline(education), findsNothing);
    expect(underline(support), findsOneWidget);
    await mouse.down(tester.getCenter(support));
    await mouse.up();
    await tester.pumpAndSettle();
    expect(ring(support), Colors.transparent);
  });

  testWidgets('PC 상세 요약은 재배치와 스크롤 중에도 표시된다', (tester) async {
    final state = await mount(tester, '/detail?id=edu-pottery', 1440);
    for (final width in [390.0, 1440.0, 850.0, 1440.0]) {
      tester.view.physicalSize = Size(width, 1000);
      state.notifyListeners();
      await tester.pump();
      await tester.pumpAndSettle();
      final position = tester
          .state<ScrollableState>(verticalScrollable().first)
          .position;
      position.jumpTo(position.maxScrollExtent.clamp(0, 160).toDouble());
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
    expect(find.text('퇴근 후, 나를 위한 생활 도예'), findsOneWidget);
    expect(find.byType(SaveButton), findsWidgets);
  });
  testWidgets('온보딩 카드는 호버와 초점에서 설명을 표시한다', (tester) async {
    await mount(tester, '/start', 1440);
    for (final label in [
      '가까운 소식',
      '새로운 기회',
      '배우는 일상',
      '챙기는 혜택',
      '달라진 소식',
      '이동 전 확인',
    ]) {
      expect(find.text(label), findsOneWidget);
    }
    final card = find.text('챙기는 혜택');
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.moveTo(tester.getCenter(card));
    await tester.pumpAndSettle();
    expect(find.textContaining('지원사업과 생활 혜택의 대상·신청 기간'), findsOneWidget);
    expect(
      tester
          .widgetList<AnimatedScale>(find.byType(AnimatedScale))
          .any((w) => w.scale == 1.04),
      isTrue,
    );
    await mouse.moveTo(Offset.zero);
    await tester.pumpAndSettle();
    expect(find.textContaining('지원사업과 생활 혜택의 대상·신청 기간'), findsNothing);
    final tooltip = find
        .ancestor(of: card, matching: find.byType(Tooltip))
        .first;
    final focus = find
        .ancestor(of: tooltip, matching: find.byType(Focus))
        .first;
    Focus.of(tester.element(tooltip)).requestFocus();
    await tester.pumpAndSettle();
    expect(find.textContaining('지원사업과 생활 혜택의 대상·신청 기간'), findsOneWidget);
    expect(focus, findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('온보딩 지도에서 지역을 확대하고 선택한다', (tester) async {
    final state = await mount(tester, '/start', 390);
    final province = find.byKey(const ValueKey('경기도'));
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.moveTo(tester.getCenter(find.text('경기도')));
    await tester.pumpAndSettle();
    expect(tester.widget<AnimatedScale>(province).scale, 1.07);
    await mouse.moveTo(Offset.zero);
    await tester.pumpAndSettle();
    expect(tester.widget<AnimatedScale>(province).scale, 1);
    expect(find.text('울릉도'), findsOneWidget);
    expect(find.text('독도'), findsOneWidget);
    await choose(tester, '서울시');
    expect(state.onboardingProvinceSelection, '서울특별시');
    expect(state.onboarding.province, '서울특별시');
    expect(find.text('서울특별시의\n어디가 궁금하세요?'), findsOneWidget);
  });
  testWidgets('온보딩 이전 단계로 돌아가도 지역 선택을 보존한다', (tester) async {
    final state = await mount(tester, '/start', 390);
    await choose(tester, '경기도');
    final labels = find.byWidgetPredicate(
      (widget) =>
          widget is Text &&
          widget.key is ValueKey<String> &&
          (widget.key! as ValueKey<String>).value.startsWith('region-label-'),
    );
    final rectangles = <Rect>[];
    for (final label in labels.evaluate()) {
      expect((label.widget as Text).style!.fontSize, 10);
      final rect = tester.getRect(find.byWidget(label.widget));
      expect(rectangles.any(rect.overlaps), isFalse);
      rectangles.add(rect);
    }
    final paju = tester.getRect(find.text('파주시'));
    final yeoncheon = tester.getRect(find.text('연천군'));
    final pocheon = tester.getRect(find.text('포천시'));
    expect(yeoncheon.center.dy, lessThan(paju.center.dy));
    expect(paju.center.dx, lessThan(pocheon.center.dx));
    expect(paju.overlaps(yeoncheon), isFalse);
    expect(yeoncheon.overlaps(pocheon), isFalse);
    await tester.tap(find.text('파주시'));
    await tester.pump();
    expect(state.onboardingCitySelection, '파주시');
    await choose(tester, '안성시');
    expect(find.text('거의 다 됐어요!'), findsOneWidget);
    await tapText(tester, '이전');
    expect(state.onboarding.province, '경기도');
    expect(state.onboarding.city, '안성시');
    expect(state.onboardingCitySelection, '안성시');
    expect(find.text('경기도의\n어디가 궁금하세요?'), findsOneWidget);
    await tapText(tester, '이전');
    expect(state.onboardingProvinceSelection, '경기도');
    expect(find.text('어느 지역 소식을 만나볼까요?'), findsOneWidget);
  });
  testWidgets('온보딩 지도 호버와 선택에서 지역 이름을 크게 표시한다', (tester) async {
    final state = await mount(tester, '/start', 390);
    await choose(tester, '경기도');
    expect(find.text('목록에서 선택'), findsNothing);
    final area = find.byKey(const ValueKey('파주시'));
    final label = find.byKey(const ValueKey('region-label-파주시'));
    final highlight = find.byKey(const ValueKey('highlighted-region-label'));
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.moveTo(tester.getCenter(label));
    await tester.pumpAndSettle();
    expect(tester.widget<AnimatedScale>(area).scale, 1.28);
    expect(tester.widget<RichText>(highlight).text.toPlainText(), '파주시');
    expect(tester.widget<RichText>(highlight).text.style!.fontSize, 16);
    await mouse.moveTo(Offset.zero);
    await tester.pumpAndSettle();
    expect(highlight, findsNothing);
    await tester.tapAt(tester.getCenter(label));
    await tester.pump();
    expect(state.onboardingCitySelection, '파주시');
    expect(tester.widget<RichText>(highlight).text.toPlainText(), '파주시');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
  });
  testWidgets('포스터 hover는 내부 이미지만 확대한다', (tester) async {
    await mount(tester, '/home', 1440);
    final card = find.byType(NoticeCard).first,
        before = tester.getSize(find.byType(NoticeCard).first);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: Offset.zero);
    addTearDown(mouse.removePointer);
    await mouse.moveTo(tester.getCenter(card));
    await tester.pumpAndSettle();
    final scales = tester.widgetList<AnimatedScale>(
      find.descendant(of: card, matching: find.byType(AnimatedScale)),
    );
    expect(scales.any((w) => w.scale == 1.035), isTrue);
    expect(tester.getSize(card), before);
  });
  testWidgets('필터 토글은 화면 진입 fade를 재시작하지 않는다', (tester) async {
    await mount(tester, '/list', 390);
    final finder = find.byType(TweenAnimationBuilder<double>),
        before = tester.stateList(finder).toList();
    await tester.tap(
      find.byWidgetPredicate((w) => w is UiButton && w.label == '무료'),
    );
    await tester.pumpAndSettle();
    expect(
      tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.free,
      isTrue,
    );
    expect(tester.stateList(finder).toList(), before);
  });
  for (final path in [
    '/start?step=5',
    '/home',
    '/detail?id=edu-pottery',
    '/saved',
    '/settings',
  ]) {
    testWidgets('200% 확대 $path 에서 가림·overflow가 없다', (tester) async {
      await mount(tester, path, 360, scale: 2);
      expect(tester.takeException(), isNull);
    });
  }
  for (final width in [369.0, 370.0, 760.0, 761.0]) {
    testWidgets('$width 반응형 경계 홈·상세 전환', (tester) async {
      await mount(tester, '/home', width);
      await tester.tap(find.byType(NoticeCard).first);
      await tester.pumpAndSettle();
      // 홈에서 들어왔으므로 목록이 아니라 '뒤로'다.
      expect(find.text('뒤로'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
  for (final path in ['/list?free=1', '/search?q=도예']) {
    testWidgets('$path→상세→아래 뒤로에서 조건·스크롤·초점을 복원한다', (tester) async {
      final browser = FakeBrowser();
      final state = await mount(tester, path, 390, browser: browser);
      await tester.drag(verticalScrollable(), const Offset(0, -350));
      await tester.pumpAndSettle();
      final before = tester
          .state<ScrollableState>(verticalScrollable())
          .position
          .pixels;
      if (path.startsWith('/list')) expect(before, greaterThan(100));
      final card = find.byType(NoticeCard).hitTestable().first;
      final id = tester.widget<NoticeCard>(card).notice.id;
      await tester.tap(card);
      await tester.pumpAndSettle();
      browser.onBack = () => unawaited(
        routeProvider(tester)
            .didPushRouteInformation(RouteInformation(uri: Uri.parse(path)))
            .then((_) {}),
      );
      // 목록·검색에서 들어왔으므로 아래 줄은 '뒤로'다.
      expect(barButton('뒤로'), findsOneWidget);
      await tester.tap(barButton('뒤로'));
      await tester.pumpAndSettle();
      expect(
        tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.params,
        NoticeQuery.fromParams(Uri.parse(path).queryParameters).params,
      );
      final restored = tester
          .state<ScrollableState>(verticalScrollable())
          .position
          .pixels;
      expect(restored, closeTo(before, 1));
      final focused = FocusManager.instance.primaryFocus!.context!;
      expect(
        focused.findAncestorWidgetOfExactType<NoticeCard>()?.notice.id,
        id,
      );
      expect(state.items, isNotEmpty);
    });
  }
  testWidgets('링크 직접 진입·새로고침 뒤 아래 뒤로는 목록으로 간다', (tester) async {
    await mount(tester, '/list', 390);
    await tester.tap(find.byType(NoticeCard).hitTestable().first);
    await tester.pumpAndSettle();
    expect(barButton('뒤로'), findsOneWidget);
    final id = tester
        .widget<NoticeDetailPage>(find.byType(NoticeDetailPage))
        .id;
    // 같은 주소를 새로 열면(새로고침·링크) 앱 안 기록이 없다. 앞 앱을 완전히 내린 뒤 다시 연다.
    await tester.pumpWidget(const SizedBox());
    await mount(tester, '/detail?id=$id', 390);
    expect(barButton('뒤로'), findsNothing);
    expect(barButton('목록으로'), findsOneWidget);
    await tester.tap(barButton('목록으로'));
    await tester.pumpAndSettle();
    expect(find.byType(NoticeListPage), findsOneWidget);
    expect(routeProvider(tester).value.uri.path, '/list');
  });
  testWidgets('앱 뒤로·시스템 뒤로·브라우저 뒤로를 섞어 눌러도 한 번씩만 이동한다', (tester) async {
    final browser = FakeBrowser();
    await mount(tester, '/home', 390, browser: browser);
    final provider = routeProvider(tester);
    // 브라우저 기록. 앱 뒤로(history.back)는 실제 브라우저처럼 잠시 뒤에 이전 주소를 알린다.
    final stack = ['/home'];
    var appBacks = 0;
    Future<void> browserBack() async {
      stack.removeLast();
      await provider.didPushRouteInformation(
        RouteInformation(uri: Uri.parse(stack.last)),
      );
    }

    browser.onBack = () {
      appBacks++;
      Timer(const Duration(milliseconds: 50), () => unawaited(browserBack()));
    };
    Future<void> openDetail() async {
      await tester.tap(find.byType(NoticeCard).hitTestable().first);
      await tester.pumpAndSettle();
      stack.add(provider.value.uri.toString());
      expect(find.byType(NoticeDetailPage), findsOneWidget);
    }

    Future<void> settle() async {
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pumpAndSettle();
    }

    void expectHome() {
      expect(find.byType(NoticeDetailPage), findsNothing);
      expect(provider.value.uri.path, '/home');
      expect(stack, ['/home']);
    }

    // 1) 아래 줄 뒤로를 빠르게 두 번 눌러도 한 번만 간다.
    await openDetail();
    await tester.tap(barButton('뒤로'));
    await tester.tap(barButton('뒤로'), warnIfMissed: false);
    expect(appBacks, 1);
    await settle();
    expectHome();
    // 2) 시스템 뒤로 직후 아래 줄 뒤로를 눌러도 한 번만 간다.
    await openDetail();
    await tester.binding.handlePopRoute();
    await tester.tap(barButton('뒤로'), warnIfMissed: false);
    expect(appBacks, 2);
    await settle();
    expectHome();
    // 3) 브라우저 자체 뒤로 뒤에도 앱 뒤로가 다시 동작한다.
    await openDetail();
    await browserBack();
    await settle();
    expectHome();
    await openDetail();
    await tester.tap(barButton('뒤로'));
    expect(appBacks, 3);
    await settle();
    expectHome();
  });
  testWidgets('브라우저가 이전 주소를 알리지 않아도 앱 뒤로 잠금은 잠시 뒤 풀린다', (tester) async {
    // 브라우저가 history.back을 받고도 주소 변경을 알리지 않는 경우.
    var appBacks = 0;
    final browser = FakeBrowser()..onBack = () => appBacks++;
    await mount(tester, '/list', 390, browser: browser);
    await tester.tap(find.byType(NoticeCard).hitTestable().first);
    await tester.pumpAndSettle();
    // 빠른 두 번 누름은 여전히 한 번만 보낸다.
    await tester.tap(barButton('뒤로'));
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(barButton('뒤로'));
    expect(appBacks, 1);
    // 잠금이 풀린 뒤 다시 누르면 정상 동작한다.
    await tester.pump(AppRouter.backLock);
    await tester.tap(barButton('뒤로'));
    expect(appBacks, 2);
    await tester.pump(AppRouter.backLock);
  });
  testWidgets('모바일 상세의 Tab·화면 읽기 순서는 본문→저장→아래 줄이고 저장·해제를 알린다', (tester) async {
    final semantics = tester.ensureSemantics();
    final state = await mount(tester, '/detail?id=edu-pottery', 390);
    final labels = tester.semantics
        .simulatedAccessibilityTraversal()
        .map((node) => '${node.label} ${node.value}')
        .toList();
    int at(String text) => labels.indexWhere((label) => label.contains(text));
    expect(at('퇴근 후, 나를 위한 생활 도예'), greaterThanOrEqualTo(0));
    expect(at('퇴근 후, 나를 위한 생활 도예'), lessThan(at('관심정보에 저장')));
    expect(at('관심정보에 저장'), lessThan(at('목록으로')));
    // 아래 줄 뒤로 가기는 탭(선택 상태)이 아니라 일반 단추로 읽힌다.
    expect(
      tester.getSemantics(barButton('목록으로')),
      isSemantics(isButton: true, hasSelectedState: false),
    );
    String zone() {
      final context = FocusManager.instance.primaryFocus?.context;
      if (context == null) return 'none';
      if (context.findAncestorWidgetOfExactType<DetailActions>() != null)
        return 'bar';
      if (context.findAncestorWidgetOfExactType<SaveButton>() != null)
        return 'save';
      if (context.findAncestorWidgetOfExactType<NoticeDetailPage>() != null)
        return 'content';
      return 'other';
    }

    final zones = <String>[];
    for (var i = 0; i < 80; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.pump();
      zones.add(zone());
      if (zones.contains('bar') && zones.last != 'bar') break;
    }
    final firstBar = zones.indexOf('bar');
    expect(firstBar, greaterThan(0), reason: '$zones');
    expect(zones.indexOf('save'), inInclusiveRange(0, firstBar - 1));
    // 아래 줄 다음에 본문으로 되돌아가지 않는다(본문을 다 지난 뒤 아래 줄).
    expect(zones.last, isNot(anyOf('content', 'save')), reason: '$zones');
    // Tab 이동으로 스크롤이 내려갔으므로 저장 단추를 다시 화면에 둔다.
    await tester.ensureVisible(find.byType(SaveButton));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(SaveButton));
    await tester.pumpAndSettle();
    expect(state.saved.containsKey('edu-pottery'), isTrue);
    expect(
      tester.getSemantics(find.text('관심정보에 저장했어요.')),
      isSemantics(isLiveRegion: true),
    );
    expect(find.bySemanticsLabel('관심정보 저장됨, 해제'), findsOneWidget);
    await tester.tap(find.byType(SaveButton));
    await tester.pumpAndSettle();
    expect(
      tester.getSemantics(find.text('관심정보에서 해제했어요.')),
      isSemantics(isLiveRegion: true),
    );
    expect(find.bySemanticsLabel('관심정보에 저장'), findsOneWidget);
    semantics.dispose();
  });
  testWidgets('저장 토글은 스크롤을 이동시키지 않는다', (tester) async {
    final state = await mount(tester, '/list', 390);
    await tester.drag(verticalScrollable(), const Offset(0, -350));
    await tester.pumpAndSettle();
    final before = tester
        .state<ScrollableState>(verticalScrollable())
        .position
        .pixels;
    await tester.tap(find.byType(SaveButton).hitTestable().first);
    await tester.pumpAndSettle();
    expect(state.saved, hasLength(1));
    expect(
      tester.state<ScrollableState>(verticalScrollable()).position.pixels,
      closeTo(before, 1),
    );
  });
  testWidgets('모달 Escape 후 트리거 버튼으로 키보드 focus가 돌아온다', (tester) async {
    await mount(tester, '/list', 390);
    await tapText(tester, '필터');
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    final focus = FocusManager.instance.primaryFocus;
    expect(focus, isNotNull);
    expect(
      focus!.context!.findAncestorWidgetOfExactType<Pressable>(),
      isNotNull,
    );
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(find.byType(Dialog), findsOneWidget);
  });
  testWidgets('홈 재방문은 완료한 온보딩을 강제하지 않는다', (tester) async {
    final browser = FakeBrowser();
    final stored = prototype();
    browser.write(
      'yeogi-settings-v2',
      '{"version":2,"value":{"onboarded":true}}',
    );
    await mount(tester, '/', 390, browser: browser);
    expect(stored.items, hasLength(16));
    expect(find.text('우리 동네 소식'), findsOneWidget);
  });
  testWidgets('모션 감소를 켜면 이동·확대 애니메이션을 사용하지 않는다', (tester) async {
    tester.binding.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(
      tester.binding.platformDispatcher.clearAccessibilityFeaturesTestValue,
    );
    await mount(tester, '/home', 390);
    final animations = tester.widgetList<TweenAnimationBuilder<double>>(
      find.byType(TweenAnimationBuilder<double>),
    );
    expect(animations.every((w) => w.duration == Duration.zero), isTrue);
  });
  testWidgets('온보딩 지도에서 고르면 다음 버튼 없이 넘어가고 새 제목으로 초점·안내를 옮긴다', (tester) async {
    final announced = <String>[];
    tester.binding.defaultBinaryMessenger.setMockDecodedMessageHandler<dynamic>(
      SystemChannels.accessibility,
      (message) async {
        final event = message as Map;
        if (event['type'] == 'announce')
          announced.add((event['data'] as Map)['message'] as String);
        return null;
      },
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger
          .setMockDecodedMessageHandler<dynamic>(
            SystemChannels.accessibility,
            null,
          ),
    );
    final state = await mount(tester, '/start', 390);
    expect(find.widgetWithText(UiButton, '다음'), findsNothing);
    await tapText(tester, '경기도');
    // 넘어가기 전 잠깐 선택한 지역을 보여 준다.
    expect(state.onboardingProvinceSelection, '경기도');
    expect(announced, ['경기도 선택']);
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    const title = '경기도의\n어디가 궁금하세요?';
    expect(find.text(title), findsOneWidget);
    final focused = FocusManager.instance.primaryFocus!;
    expect(focused.debugLabel, '온보딩 단계 제목');
    expect(
      find.descendant(
        of: find.byWidget(focused.context!.widget),
        matching: find.text(title),
      ),
      findsOneWidget,
    );
    await choose(tester, '안성시');
    expect(announced, ['경기도 선택', '안성시 선택']);
    expect(state.onboarding.city, '안성시');
    expect(find.text('거의 다 됐어요!'), findsOneWidget);
  });
  testWidgets('온보딩 이전 단추는 화살표가 앞에 오고 제목 왼쪽 선에 맞으며 44px 이상이다', (tester) async {
    await mount(tester, '/start', 390);
    await choose(tester, '경기도');
    final back = find.widgetWithText(UiButton, '이전');
    final size = tester.getSize(back);
    expect(size.height, greaterThanOrEqualTo(44));
    expect(size.width, greaterThanOrEqualTo(44));
    final arrow = find.descendant(of: back, matching: find.byType(UiIcon));
    expect(tester.widget<UiIcon>(arrow).name, 'back');
    expect(
      tester.getCenter(arrow).dx,
      lessThan(tester.getTopLeft(find.text('이전')).dx),
    );
    expect(
      tester.getTopLeft(back).dx,
      tester.getTopLeft(find.text('경기도의\n어디가 궁금하세요?')).dx,
    );
  });
  testWidgets('온보딩은 터치로 오른쪽으로 밀면 이전 단계로 돌아가고 선택을 유지한다', (tester) async {
    final state = await mount(tester, '/start', 390);
    await choose(tester, '경기도');
    const title = '경기도의\n어디가 궁금하세요?';
    // 마우스 끌기는 단계를 바꾸지 않는다.
    await tester.dragFrom(
      tester.getCenter(find.text(title)),
      const Offset(200, 0),
      kind: PointerDeviceKind.mouse,
    );
    await tester.pumpAndSettle();
    expect(find.text(title), findsOneWidget);
    // 짧게 민 터치도 단계를 바꾸지 않는다.
    await tester.dragFrom(
      tester.getCenter(find.text(title)),
      const Offset(40, 0),
    );
    await tester.pumpAndSettle();
    expect(find.text(title), findsOneWidget);
    await tester.fling(find.text(title), const Offset(200, 0), 800);
    await tester.pumpAndSettle();
    expect(find.text('어느 지역 소식을 만나볼까요?'), findsOneWidget);
    expect(state.onboardingProvinceSelection, '경기도');
  });
  testWidgets('모션 감소를 켜면 온보딩 자동 전환에 화면 전환 움직임이 없다', (tester) async {
    tester.binding.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(
      tester.binding.platformDispatcher.clearAccessibilityFeaturesTestValue,
    );
    await mount(tester, '/start', 390);
    await tapText(tester, '경기도');
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump();
    // 이전 단계가 서서히 사라지지 않고 바로 바뀐다.
    expect(find.text('어느 지역 소식을 만나볼까요?'), findsNothing);
    expect(find.text('경기도의\n어디가 궁금하세요?'), findsOneWidget);
  });
}
