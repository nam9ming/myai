import 'package:flutter/widgets.dart';

import 'app_state.dart';

class AppContext extends InheritedWidget {
  final AppState state;
  final void Function(String path, Map<String, String> params) navigate;
  // 지금 화면의 주소만 바꾼다(뒤로 가기 기록을 늘리지 않는다).
  final void Function(String path, Map<String, String> params) replace;
  final VoidCallback back;
  final void Function(String message) toast;
  final Future<void> Function() region;
  const AppContext({
    super.key,
    required this.state,
    required this.navigate,
    required this.replace,
    required this.back,
    required this.toast,
    required this.region,
    required super.child,
  });
  void go(String path, [Map<String, String> params = const {}]) =>
      navigate(path, params);
  static AppContext of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppContext>()!;
  @override
  bool updateShouldNotify(AppContext oldWidget) => true;
}
