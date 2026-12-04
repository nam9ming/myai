// 운영 공개 API 응답을 그대로 돌려주며 상세·온보딩 화면을 PNG로 찍는다(사용자 화면 제어 없음).
// UX_JSON_DIR=<notices.json·detail.json·places.json·changes.json 폴더> UX_OUT=<저장 폴더> UX_LABEL=before \
//   flutter test tool/ux_capture_test.dart
// detail.json만 두면 목록은 그 상세로 만들고 장소·변경은 빈 응답을 쓴다(계약 예시를 바로 찍을 때).
// UX_FIT=1이면 '-full' 이미지를 내용 높이에 맞추고, UX_SCALE=2면 글자를 200%로 키운다.
// UX_TAP=<화면의 글자>면 그 글자를 누른 직후(이동·강조 중)를 찍는다.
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
  final fit = env['UX_FIT'] == '1';
  final scale = double.tryParse(env['UX_SCALE'] ?? '') ?? 1;
  final tap = env['UX_TAP'];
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
    tester.binding.platformDispatcher.textScaleFactorTestValue = scale;
    addTearDown(() {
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
    Future<void> settle() async {
      for (var i = 0; i < 6; i++) {
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        await tester.pumpAndSettle();
      }
    }

    await settle();
    if (fitted) {
      final extra = tester
          .stateList<ScrollableState>(find.byType(Scrollable))
          .map((s) => s.position.maxScrollExtent)
          .fold<double>(0, (a, b) => a > b ? a : b);
      tester.view.physicalSize = Size(size.width, 900 + extra);
      await settle();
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
