import 'package:flutter/widgets.dart';

import 'app_state.dart';

class AppContext extends InheritedWidget {
  final AppState state;
  // 이동을 받았는지 돌려준다(앱 뒤로 직후에는 받지 않는다).
  final bool Function(String path, Map<String, String> params) navigate;
  // 지금 화면의 주소만 바꾼다(뒤로 가기 기록을 늘리지 않는다).
  final void Function(String path, Map<String, String> params) replace;
  final VoidCallback back;
  final void Function(String message) toast;
  final Future<void> Function() region;
  // 앱 안 이전 화면이 있으면 '뒤로', 없으면 '목록으로'라고 쓴다(동작은 back).
  final bool canGoBack;
  // 뒤로·앞으로로 돌아온 화면이면 상세를 열 때 누른 요소(Pressable.returnTag).
  final String? returnFocus;
  final void Function(String tag) markReturn;
  // 정해진 이전 단계로 돌아가기(온보딩). 바로 앞 기록이면 되감고 아니면 지금 기록을 바꿔 쓴다.
  final void Function(String path, Map<String, String> params) backTo;
  const AppContext({
    super.key,
    required this.state,
    required this.navigate,
    required this.back,
    required this.toast,
    required this.region,
    this.canGoBack = false,
    this.returnFocus,
    this.markReturn = _ignore,
    this.backTo = _ignoreBack,
    this.replace = _ignoreBack,
    required super.child,
  });
  bool go(String path, [Map<String, String> params = const {}]) =>
      navigate(path, params);
  static AppContext of(BuildContext context) => maybeOf(context)!;
  // 대화상자처럼 셸 밖에서 그려지는 위젯은 없을 수 있다.
  static AppContext? maybeOf(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppContext>();
  static void _ignore(String _) {}
  static void _ignoreBack(String _, Map<String, String> _) {}
  @override
  bool updateShouldNotify(AppContext oldWidget) => true;
}
