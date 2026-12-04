// 운영 공개 API 응답을 그대로 돌려주며 홈·상세·온보딩 화면을 PNG로 찍는다(사용자 화면 제어 없음).
// UX_JSON_DIR=<notices.json·detail.json·places.json·changes.json 폴더> UX_OUT=<저장 폴더> UX_LABEL=before \
//   flutter test tool/ux_capture_test.dart
// UX_NOW=2026-12-05T03:00:00Z 처럼 주면 그 시각을 '지금'으로 본다(마감·지난 소식 판정). 없으면 실제 시각이다.
// 목록·검색·쇼츠·관심정보까지 한 번에 훑을 때는 --name 통합 을 붙인다(390px·1280px).
// detail.json만 두면 목록은 그 상세로 만들고 장소·변경은 빈 응답을 쓴다(계약 예시를 바로 찍을 때).
// UX_FIT=1이면 상세의 '-full' 이미지를 내용 높이에 맞추고, UX_SCALE=2면 상세 글자를 200%로 키운다.
// UX_TAP=<화면의 글자>면 상세에서 그 글자를 누른 직후(이동·강조 중)를 찍는다.
// 상세 한 건이 쇼츠·목록 카드·관심정보에서 어떻게 보이는지는 --name "한 건" 으로 찍는다(UX_Q=<검색어>면 검색 카드도).
// ignore_for_file: invalid_use_of_visible_for_testing_member
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/main.dart';

import '../test/support.dart';

void main() {
  final env = Platform.environment;
  final dir = env['UX_JSON_DIR'], out = env['UX_OUT'];
  final label = env['UX_LABEL'] ?? 'capture';
  final fit = env['UX_FIT'] == '1';
  final detailScale = double.tryParse(env['UX_SCALE'] ?? '') ?? 1;
  final detailTap = env['UX_TAP'];
  String read(String name) {
    final file = File('$dir/$name');
    if (file.existsSync()) return file.readAsStringSync();
    // 없는 파일은 상세 응답으로 만든다(장소·변경은 빈 응답).
    final detail = jsonDecode(
      File('$dir/detail.json').readAsStringSync(),
    ) as Map<String, dynamic>;
    return jsonEncode(
      name == 'notices.json'
          ? listFromDetail(detail)
          : {
              ...detail,
              'data': {'notices': [], 'changes': []},
            },
    );
  }

  Future<void> capture(
    WidgetTester tester,
    String path,
    Size size,
    String name, {
    String mode = 'api',
    // 본문 전체 길이에 맞춰 화면 높이를 늘린다.
    bool full = false,
    double scale = 1,
    // 화면의 이 글자를 누른 직후를 찍는다.
    String? tap,
    // 이 브라우저에 저장된 설정(관심 동네·분야).
    Preferences? settings,
    // 화면이 뜬 뒤 할 일(카드 누르기·저장 등). 끝나면 다시 그린 뒤 찍는다.
    Future<void> Function(WidgetTester tester, AppState state)? then,
  }) async {
    final sans = FontLoader('sans-serif')
      ..addFont(
        Future.value(
          ByteData.sublistView(
            File('assets/fonts/NotoSansKR.ttf').readAsBytesSync(),
          ),
        ),
      );
    await sans.load();
    // 내용 높이에 맞출 때는 낮은 화면에서 시작해 스크롤 길이만큼 늘린다.
    final fitted = fit && name.endsWith('-full');
    tester.view.physicalSize = fitted ? Size(size.width, 900) : size;
    tester.view.devicePixelRatio = 1;
    tester.binding.platformDispatcher.defaultRouteNameTestValue = path;
    final clock = appClock;
    if (env['UX_NOW'] != null) appClock = () => DateTime.parse(env['UX_NOW']!);
    tester.binding.platformDispatcher.textScaleFactorTestValue = scale;
    addTearDown(() {
      appClock = clock;
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      tester.binding.platformDispatcher.clearDefaultRouteNameTestValue();
      tester.binding.platformDispatcher.clearTextScaleFactorTestValue();
    });
    final browser = FakeBrowser()
      ..responder = (url, method, body) async {
        if (url.contains('/citizen/notices/places'))
          return HttpResult(200, read('places.json'));
        if (url.contains('/citizen/notices/changes'))
          return HttpResult(200, read('changes.json'));
        if (url.contains('/citizen/notices/'))
          return HttpResult(200, read('detail.json'));
        return HttpResult(200, read('notices.json'));
      };
    if (settings != null)
      browser.values['yeogi-settings-v2'] = jsonEncode({
        'version': 2,
        'value': settings.toJson(),
      });
    late AppState state;
    await tester.runAsync(() async {
      state = AppState(prototype(), browser, mode: mode);
      await state.reload();
    });
    final key = GlobalKey();
    await tester.pumpWidget(
      RepaintBoundary(
        key: key,
        child: MediaQuery.fromView(
          view: tester.view,
          child: Builder(
            builder: (context) => MediaQuery(
              data: MediaQuery.of(context)
                  .copyWith(textScaler: TextScaler.linear(scale)),
              child: YeogiApp(state: state),
            ),
          ),
        ),
      ),
    );
    Future<void> settle() async {
      for (var i = 0; i < 6; i++) {
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        await tester.pumpAndSettle();
      }
    }

    await settle();
    if (then != null) {
      await then(tester, state);
      await settle();
    }
    if (fitted) {
      final extra = tester
          .stateList<ScrollableState>(find.byType(Scrollable))
          .map((s) => s.position.maxScrollExtent)
          .fold<double>(0, (a, b) => a > b ? a : b);
      tester.view.physicalSize = Size(size.width, 900 + extra);
      await settle();
    } else if (full) {
      final extent = tester
          .state<ScrollableState>(
            find
                .byWidgetPredicate(
                  (w) =>
                      w is Scrollable && w.axisDirection == AxisDirection.down,
                )
                .first,
          )
          .position
          .maxScrollExtent;
      tester.view.physicalSize = Size(size.width, size.height + extent);
      await settle();
      // 화면 길이를 비교할 수 있게 남긴다.
      // ignore: avoid_print
      print('$label-$name 전체 높이 ${(size.height + extent).round()}px');
    }
    if (tap != null) {
      await tester.tap(find.text(tap).first, warnIfMissed: false);
      // 첫 프레임에서 강조가 시작되고, 다음 프레임에서 끝난 모습이 그려진다.
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
    }
    final boundary =
        key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    await tester.runAsync(() async {
      final image = await boundary.toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      Directory(out!).createSync(recursive: true);
      File('$out/$label-$name.png')
          .writeAsBytesSync(bytes!.buffer.asUint8List());
      image.dispose();
    });
    // 강조를 끄는 타이머(1.6초)를 마저 보낸다.
    if (tap != null) await tester.pump(const Duration(seconds: 2));
  }

  if (dir == null || out == null) {
    test('UX_JSON_DIR·UX_OUT 필요', () => fail('환경 변수를 지정해주세요.'));
    return;
  }
  final detail = jsonDecode(read('detail.json')) as Map;
  final id = ((detail['data'] as Map)['notice'] as Map)['event_id'];
  final route = '/detail?id=$id&snapshot_id=${detail['snapshot_id']}';
  for (final (name, size) in [
    ('detail-390x844', const Size(390, 844)),
    ('detail-390-full', const Size(390, 2600)),
    ('detail-1280x900', const Size(1280, 900)),
    ('detail-1280-full', const Size(1280, 1900)),
  ]) {
    testWidgets(
      '상세 캡처 $name',
      (tester) => capture(
        tester,
        route,
        size,
        name,
        scale: detailScale,
        tap: detailTap,
      ),
    );
  }
  for (final (name, width, full, scale) in [
    ('home-390x844', 390.0, false, 1.0),
    ('home-390-full', 390.0, true, 1.0),
    ('home-390-200pct-full', 390.0, true, 2.0),
    ('home-1280x900', 1280.0, false, 1.0),
    ('home-1280-full', 1280.0, true, 1.0),
  ]) {
    testWidgets(
      '홈 캡처 $name',
      (tester) => capture(
        tester,
        '/home',
        Size(width, width < 600 ? 844 : 900),
        name,
        full: full,
        scale: scale,
      ),
    );
  }
  // 상세 응답 한 건이 쇼츠·목록 카드·관심정보 변경 소식에서 어떻게 보이는지 찍는다(--name "한 건", 계약 예시용).
  // 저장한 판은 이력의 가장 이른 판으로 두어 그 뒤 달라진 값이 '변경 소식'에 나오게 한다. UX_Q=<검색어>면 검색 카드도 찍는다.
  final earliest =
      (((detail['data'] as Map)['history'] as Map?)?['entries'] as List? ?? [])
          .whereType<Map>()
          .map((e) => ((e['after'] as Map?)?['notice'] as Map?)?['revision_id'])
          .whereType<String>()
          .firstOrNull;
  for (final (name, path, then)
      in <(String, String, Future<void> Function(WidgetTester, AppState)?)>[
        ('one-shorts', '/shorts?ids=$id', null),
        ('one-list', '/list?district=$citywide', null),
        if (env['UX_Q'] != null)
          ('one-search', '/list?q=${env['UX_Q']}&district=$citywide', null),
        (
          'one-saved-changed',
          '/saved?changed=1',
          (tester, state) async {
            state.toggleSaved(state.items.firstWhere((n) => n.id == id));
            state.saved[id]!['revision_id'] = earliest ?? 'earlier';
            state.refresh();
          },
        ),
      ])
    for (final size in const [Size(390, 844), Size(1280, 900)])
      testWidgets(
        '한 건 캡처 $name-${size.width.round()}',
        (tester) => capture(
          tester,
          path,
          size,
          '$name-${size.width.round()}',
          full: true,
          then: then,
        ),
      );
  // 통합 점검: 목록의 조건 조합·검색·목록에서 연 상세·쇼츠·관심정보·달라진 소식·온보딩 3단계.
  const prefs = Preferences(
    onboarded: true,
    district: '공도읍',
    interests: ['education'],
  );
  Future<void> tapFirst(WidgetTester tester, Finder finder) async {
    await tester.ensureVisible(finder.first);
    await tester.pumpAndSettle();
    await tester.tap(finder.first);
  }

  // 홈 일정표의 공지 줄(쇼츠를 여는 곳).
  final dueRow = find.byWidgetPredicate(
    (w) =>
        w is Pressable &&
        (w.label ?? '').contains('신청 마감') &&
        w.label!.endsWith(', 상세 보기'),
  );
  final shots =
      <(String, String, Future<void> Function(WidgetTester, AppState)?, bool)>[
        ('list-relevant', '/list?sort=relevant', null, false),
        ('list-search', '/list?q=청년', null, false),
        ('list-past1', '/list?past=1&district=$citywide', null, false),
        ('list-pastonly', '/list?past=only', null, false),
        ('list-due7d', '/list?due=7d&district=$citywide', null, true),
        ('list-deadline-open', '/list?sort=deadline&open=1', null, false),
        ('search', '/search', null, false),
        ('search-q', '/search?q=교육 신청', null, false),
        (
          'detail-from-list',
          '/list',
          (tester, _) => tapFirst(tester, find.byType(NoticeCard)),
          false,
        ),
        ('shorts', '/home', (tester, _) => tapFirst(tester, dueRow), false),
        (
          'home-changes',
          '/home',
          (tester, _) => tester.ensureVisible(find.text('달라진 소식')),
          false,
        ),
        for (final (name, path) in [
          ('saved', '/saved'),
          ('saved-changed', '/saved?changed=1'),
        ])
          (
            name,
            path,
            // 저장 3건: 그대로인 공지, 저장 뒤 판이 바뀐 공지, 지금 공개 목록에 없는 공지.
            (tester, state) async {
              state.toggleSaved(state.items[0]);
              state.toggleSaved(state.items[1]);
              state.saved[state.items[1].id]!['revision_id'] = 'earlier';
              state.saved['00000000-0000-4000-8000-000000000000'] = {
                'title': '지금 공개 목록에서 찾지 못한 저장 소식',
              };
              state.refresh();
            },
            true,
          ),
        ('start3', '/start?step=3', null, false),
      ];
  for (final (name, path, then, full) in shots)
    for (final size in const [Size(390, 844), Size(1280, 900)])
      testWidgets(
        '통합 캡처 $name-${size.width.round()}',
        (tester) => capture(
          tester,
          path,
          size,
          '$name-${size.width.round()}',
          full: full,
          settings: name == 'start3' ? null : prefs,
          then: then,
        ),
      );
  for (final (name, path) in [
    ('start0-390x844', '/start?step=0'),
    ('start1-390x844', '/start?step=1'),
  ]) {
    testWidgets(
      '온보딩 캡처 $name',
      (tester) =>
          capture(tester, path, const Size(390, 844), name, mode: 'prototype'),
    );
  }
}
