import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'app_state.dart';
import 'shell.dart';
import '../data/models.dart';
import '../features/shorts/page.dart';

class AppRoute {
  final Uri uri;
  // 이 탭에서 앱이 쌓은 브라우저 기록 속 위치. 기록 상태(state)에 적어 두어 뒤로·앞으로 때 그대로 돌아온다.
  final int? at;
  const AppRoute(this.uri, {this.at});
  String get path => uri.path;
  Map<String, String> get params => uri.queryParameters;
  bool get isList => path == '/list' || path == '/search';
  AppRoute withAt(int value) => AppRoute(uri, at: value);
  factory AppRoute.parse(Uri input, {int? at}) {
    var uri = input;
    if (uri.fragment.startsWith('/')) uri = Uri.parse(uri.fragment);
    final path = uri.path.isEmpty ? '/' : uri.path;
    final params = Map<String, String>.from(uri.queryParameters);
    if (path == '/start') {
      final step = int.tryParse(params['step'] ?? '0') ?? 0;
      params['step'] = step.clamp(0, 7).toString();
    }
    if (path == '/list' || path == '/search') {
      final parsed = NoticeQuery.fromParams(params);
      params
        ..clear()
        ..addAll(parsed.params);
    }
    return AppRoute(
      Uri(path: path, queryParameters: params.isEmpty ? null : params),
      at: at,
    );
  }
}

class AppRouteParser extends RouteInformationParser<AppRoute> {
  @override
  Future<AppRoute> parseRouteInformation(RouteInformation information) async {
    final state = information.state;
    final at = state is Map && state['at'] is num
        ? (state['at'] as num).toInt()
        : null;
    return AppRoute.parse(information.uri, at: at);
  }

  @override
  RouteInformation restoreRouteInformation(AppRoute configuration) =>
      RouteInformation(
        uri: configuration.uri,
        state: configuration.at == null ? null : {'at': configuration.at},
      );
}

class AppRouter extends RouterDelegate<AppRoute>
    with ChangeNotifier, PopNavigatorRouterDelegateMixin<AppRoute> {
  final AppState state;
  @override
  final GlobalKey<NavigatorState> navigatorKey = GlobalKey<NavigatorState>();
  AppRoute route = AppRoute(Uri(path: '/'));
  final Map<String, double> scrollOffsets = {};
  // 위치(at)별 화면과, 그 화면에서 상세를 열 때 누른 요소(Pressable.returnTag).
  final Map<int, AppRoute> _entries = {};
  final Map<int, String> _tapped = {};
  String? _tap;

  /// 뒤로·앞으로로 돌아온 화면이면 그 화면에서 상세를 열 때 누른 요소. 그 요소로 초점을 돌려준다.
  String? returnFocus;

  // 앱 뒤로·목록으로를 누른 뒤 잠깐 다른 이동을 받지 않는다. 바뀐 화면의 같은 자리(아래 탭 '홈')를
  // 이어 누르거나 시스템 뒤로가 겹쳐도 한 번만 움직인다.
  static const backSettle = Duration(milliseconds: 350);
  // 브라우저가 이 시간 안에 이전 화면을 알리지 않으면 앱이 같은 목표로 직접 옮긴다. 그동안 앱 뒤로를 다시 보내지 않는다.
  static const backTimeout = Duration(seconds: 1);
  Timer? _settle, _waiting;
  bool get _busy =>
      (_settle?.isActive ?? false) || (_waiting?.isActive ?? false);

  final toastMessage = ValueNotifier<String?>(null);
  Timer? _toastTimer;
  AppRouter(this.state);

  void toast(String message) {
    _toastTimer?.cancel();
    toastMessage.value = message;
    _toastTimer = Timer(
      const Duration(milliseconds: 3300),
      () => toastMessage.value = null,
    );
  }

  @override
  void dispose() {
    _toastTimer?.cancel();
    _settle?.cancel();
    _waiting?.cancel();
    toastMessage.dispose();
    super.dispose();
  }

  @override
  AppRoute get currentConfiguration => route;
  int get _at => route.at ?? 0;

  /// 앱 안에 돌아갈 이전 화면이 있는지. 없으면(링크 직접 진입·새로고침) 뒤로 가기는 목록으로 간다.
  bool get canGoBack => _at > 0;

  /// 상세를 여는 요소를 누를 때 부른다. 다음 이동이 그 요소를 이 화면 기록에 붙인다.
  void markReturn(String tag) => _tap = tag;

  /// 이동을 받았는지 돌려준다. 앱 뒤로 직후에는 받지 않는다(false).
  bool go(String path, [Map<String, String> params = const {}]) {
    if (_settle?.isActive ?? false) {
      _tap = null;
      return false;
    }
    _push(
      AppRoute.parse(
        Uri(path: path, queryParameters: params.isEmpty ? null : params),
      ),
    );
    return true;
  }

  void _push(AppRoute next, {String? focus}) {
    final tapped = _tap;
    _tap = null;
    if (next.uri == route.uri) return;
    // 목록·검색에서 연 상세는 그 목록 주소를 함께 적는다. 새로고침 뒤 '목록으로'가 같은 보기·조건으로 간다.
    final from = route.path == '/detail' ? route.params['from'] : null;
    if (next.path == '/detail' && next.params['from'] == null) {
      final origin = route.isList ? route.uri.toString() : from;
      if (origin != null)
        next = AppRoute(
          next.uri.replace(queryParameters: {...next.params, 'from': origin}),
        );
    }
    final at = _at + 1;
    if (tapped != null) {
      _tapped[_at] = tapped;
    } else {
      _tapped.remove(_at);
    }
    // 브라우저처럼 새 기록을 쌓으면 그 뒤(앞으로 가기) 기록은 버린다.
    _entries.removeWhere((key, _) => key >= at);
    _tapped.removeWhere((key, _) => key >= at);
    route = next.withAt(at);
    _entries[at] = route;
    returnFocus = focus;
    notifyListeners();
  }

  // 기록이 없을 때 '목록으로'가 갈 곳: 상세 주소에 적힌 목록·검색, 없거나 다른 곳이면 전체 목록.
  AppRoute _listFor(AppRoute current) {
    final from = Uri.tryParse(current.params['from'] ?? '');
    final origin = from == null || from.path.isEmpty
        ? null
        : AppRoute.parse(from);
    return origin != null && origin.isList
        ? origin
        : AppRoute(Uri(path: '/list'));
  }

  void back() {
    if (_busy) return;
    _settle = Timer(backSettle, () {});
    if (!canGoBack) return _push(_listFor(route));
    final from = _at, target = _entries[from - 1];
    _waiting = Timer(backTimeout, () {
      if (_at != from) return;
      // 브라우저 기록도 새로 쌓지 않고, 방금 떠난 화면의 항목을 바꿔 쓴다(Router.neglect). 쌓으면 브라우저의
      // 뒤로가 그 화면을 다시 연다. 브라우저가 늦게 뒤로를 처리해도 앞 항목(같은 화면)에 닿을 뿐이다.
      void move() {
        if (target == null) return _push(_listFor(route));
        // 앱 기록도 쌓지 않고 위치를 되감는다. 쌓으면 다음 뒤로의 목표가 방금 떠난 화면이 된다.
        _tap = null;
        _entries.removeWhere((key, _) => key >= from);
        _tapped.removeWhere((key, _) => key >= from);
        route = target;
        returnFocus = _tapped[from - 1];
        notifyListeners();
      }

      final context = navigatorKey.currentContext;
      context == null ? move() : Router.neglect(context, move);
    });
    state.browser.back();
  }

  /// 정해진 이전 단계로 돌아갈 때(온보딩). 바로 앞 기록이 그 단계면 브라우저 뒤로로 되감고,
  /// 아니면(단계 주소로 바로 들어온 경우 등) 지금 기록을 그 단계로 바꿔 쓴다(Router.neglect로 감싸 부른다).
  void backTo(String path, Map<String, String> params) {
    final target = AppRoute.parse(Uri(path: path, queryParameters: params));
    if (_entries[_at - 1]?.uri == target.uri) return back();
    if (_busy) return;
    _settle = Timer(backSettle, () {});
    route = target.withAt(_at);
    _entries[_at] = route;
    returnFocus = null;
    notifyListeners();
  }

  @override
  Future<void> setNewRoutePath(AppRoute configuration) async {
    _waiting?.cancel();
    final next = configuration.path == '/'
        ? AppRoute(Uri(path: state.settings.onboarded ? '/home' : '/start'))
        : configuration;
    // 브라우저가 돌려준 위치를 따른다. 위치가 없으면(첫 화면·주소창 입력) 바로 앞뒤 기록과 견주어 정한다.
    final at =
        configuration.at ??
        (route.path == '/' || next.uri == route.uri
            ? _at
            : _entries[_at - 1]?.uri == next.uri
            ? _at - 1
            : _entries[_at + 1]?.uri == next.uri
            ? _at + 1
            : _at + 1);
    final known = _entries[at]?.uri == next.uri;
    if (!known) {
      _entries.removeWhere((key, _) => key > at);
      _tapped.removeWhere((key, _) => key >= at);
    }
    returnFocus = known ? _tapped[at] : null;
    route = next.withAt(at);
    _entries[at] = route;
  }

  @override
  Future<bool> popRoute() async {
    if (route.path == '/home' || route.path == '/start') return false;
    back();
    return true;
  }

  /// 지금 화면의 주소만 바꾼다. 기록을 늘리지 않아 뒤로 가기가 바꾸기 전 주소에 멈추지 않는다.
  void replace(String path, Map<String, String> params) {
    final next = AppRoute.parse(
      Uri(path: path, queryParameters: params.isEmpty ? null : params),
    );
    if (next.uri == route.uri) return;
    // 같은 기록 위치(at)의 주소만 바꾼다. 돌아온 초점(returnFocus)과 앞뒤 기록은 그대로 둔다.
    route = next.withAt(_at);
    _entries[_at] = route;
    notifyListeners();
  }

  @override
  Widget build(BuildContext context) => Navigator(
    key: navigatorKey,
    pages: [
      MaterialPage<void>(
        key: ValueKey(route.path),
        // 쇼츠는 세로 넘김이 화면 높이를 다 쓰도록 셸 밖 화면으로 연다.
        child: route.path == '/shorts'
            ? ShortsShell(state: state, router: this, route: route)
            : AppShell(state: state, router: this, route: route),
      ),
    ],
    onDidRemovePage: (_) {},
  );
}
