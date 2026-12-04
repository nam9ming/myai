import 'package:flutter/widgets.dart';

import 'app_state.dart';

class AppContext extends InheritedWidget {
  final AppState state;
  final void Function(String path, Map<String, String> params) navigate;
  final VoidCallback back;
  final void Function(String message) toast;
  final Future<void> Function() region;
  // 앱 안 이전 화면이 있으면 '뒤로', 없으면 '목록으로'라고 쓴다(동작은 back).
  final bool canGoBack;
  // 이 화면에서 연 상세에서 돌아왔을 때 초점을 돌려줄 공지.
  final String? returnFocus;
  const AppContext({
    super.key,
    required this.state,
    required this.navigate,
    required this.back,
    required this.toast,
    required this.region,
    this.canGoBack = false,
    this.returnFocus,
    required super.child,
  });
  void go(String path, [Map<String, String> params = const {}]) =>
      navigate(path, params);
  static AppContext of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppContext>()!;
  @override
  bool updateShouldNotify(AppContext oldWidget) => true;
}
