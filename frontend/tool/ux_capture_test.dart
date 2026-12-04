// 운영 공개 API 응답을 그대로 돌려주며 상세·온보딩 화면을 PNG로 찍는다(사용자 화면 제어 없음).
// UX_JSON_DIR=<notices.json·detail.json·places.json·changes.json 폴더> UX_OUT=<저장 폴더> UX_LABEL=before \
//   flutter test tool/ux_capture_test.dart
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
    addTearDown(() {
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
        child: YeogiApp(state: state),
      ),
    );
    for (var i = 0; i < 6; i++) {
      await tester.runAsync(() => Future<void>.delayed(Duration.zero));
      await tester.pumpAndSettle();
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
