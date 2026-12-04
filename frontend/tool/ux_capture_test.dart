// 운영 공개 API 응답을 그대로 돌려주며 홈·상세·온보딩 화면을 PNG로 찍는다(사용자 화면 제어 없음).
// UX_JSON_DIR=<notices.json·detail.json·places.json·changes.json 폴더> UX_OUT=<저장 폴더> UX_LABEL=before \
//   flutter test tool/ux_capture_test.dart
// UX_NOW=2026-12-05T03:00:00Z 처럼 주면 그 시각을 '지금'으로 본다(마감·지난 소식 판정). 없으면 실제 시각이다.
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
import 'package:yeogi_it/main.dart';

import '../test/support.dart';

void main() {
  final env = Platform.environment;
  final dir = env['UX_JSON_DIR'], out = env['UX_OUT'];
  final label = env['UX_LABEL'] ?? 'capture';
  String read(String name) => File('$dir/$name').readAsStringSync();

  Future<void> capture(
    WidgetTester tester,
    String path,
    Size size,
    String name, {
    String mode = 'api',
    // 본문 전체 길이에 맞춰 화면 높이를 늘린다.
    bool full = false,
    double scale = 1,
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
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    tester.binding.platformDispatcher.defaultRouteNameTestValue = path;
    final clock = appClock;
    if (env['UX_NOW'] != null) appClock = () => DateTime.parse(env['UX_NOW']!);
    addTearDown(() {
      appClock = clock;
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
      tester.binding.platformDispatcher.clearDefaultRouteNameTestValue();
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
    if (full) {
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
    testWidgets('상세 캡처 $name', (tester) => capture(tester, route, size, name));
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
