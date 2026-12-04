import 'dart:async';

import 'package:yeogi_it/app/app_state.dart';

/// 모든 시험의 '오늘'을 고정한다. 시험 자료(합성 공지 2026-12-01~02)가 실제 날짜에 따라 지난 소식으로 숨지 않게 한다.
Future<void> testExecutable(FutureOr<void> Function() testMain) async {
  appClock = () => DateTime.utc(2026, 11, 15, 3);
  await testMain();
}
