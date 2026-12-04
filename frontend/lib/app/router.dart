import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'app_state.dart';
import 'shell.dart';
import '../data/models.dart';
import '../features/shorts/page.dart';

class AppRoute {
  final Uri uri;
  const AppRoute(this.uri);
  String get path => uri.path;
  Map<String, String> get params => uri.queryParameters;
  factory AppRoute.parse(Uri input) {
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
    );
  }
}

class AppRouteParser extends RouteInformationParser<AppRoute> {
  @override
  Future<AppRoute> parseRouteInformation(RouteInformation information) async =>
      AppRoute.parse(information.uri);
  @override
  RouteInformation restoreRouteInformation(AppRoute configuration) =>
      RouteInformation(uri: configuration.uri);
}

class AppRouter extends RouterDelegate<AppRoute>
    with ChangeNotifier, PopNavigatorRouterDelegateMixin<AppRoute> {
  final AppState state;
  @override
  final GlobalKey<NavigatorState> navigatorKey = GlobalKey<NavigatorState>();
  AppRoute route = AppRoute(Uri(path: '/'));
  final List<AppRoute> history = [];
  final Map<String, double> scrollOffsets = {};
  // 상세로 떠난 화면 주소 → 연 공지. 돌아오면 그 카드로 초점을 돌려준다.
  final Map<String, String> openedFrom = {};
  // 브라우저가 이전 화면을 알려 주기 전 앱 뒤로를 또 눌러도 두 번 가지 않게 잠근다.
  // 알림이 오지 않아도 잠시 뒤 저절로 풀려 앱 뒤로가 멈추지 않는다(타이머가 살아 있는 동안만 잠금).
  static const backLock = Duration(milliseconds: 800);
  Timer? _leaving;
  void _unlock() {
    _leaving?.cancel();
    _leaving = null;
  }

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
    _unlock();
    toastMessage.dispose();
    super.dispose();
  }

  @override
  AppRoute get currentConfiguration => route;
  void go(String path, [Map<String, String> params = const {}]) {
    final next = AppRoute.parse(
      Uri(path: path, queryParameters: params.isEmpty ? null : params),
    );
    if (next.uri == route.uri) return;
    // 상세·쇼츠로 떠나는 화면에는 돌아올 때 초점을 줄 공지를 남긴다(쇼츠는 처음 연 공지 at).
    final opened = switch (next.path) {
      '/detail' => next.params['id'],
      '/shorts' => next.params['at'],
      _ => null,
    };
    if (opened != null) openedFrom[route.uri.toString()] = opened;
    // 쇼츠를 새로 열면 지난번 상세에서 돌아온 자리 대신 at부터 시작한다.
    if (next.path == '/shorts') openedFrom.remove(next.uri.toString());
    _unlock();
    if (history.isEmpty) history.add(route);
    history.add(next);
    route = next;
    notifyListeners();
  }

  /// 앱 안에 돌아갈 이전 화면이 있는지. 없으면(링크 직접 진입·새로고침) 뒤로 가기는 목록으로 간다.
  bool get canGoBack => history.length > 1;

  void back() {
    if (_leaving?.isActive ?? false) return;
    if (canGoBack) {
      _leaving = Timer(backLock, () {});
      state.browser.back();
    } else {
      go('/list');
    }
  }

  @override
  Future<void> setNewRoutePath(AppRoute configuration) async {
    _unlock();
    if (configuration.path == '/') {
      route = AppRoute(
        Uri(path: state.settings.onboarded ? '/home' : '/start'),
      );
    } else {
      route = configuration;
    }
    final existing = history.lastIndexWhere((r) => r.uri == route.uri);
    if (existing >= 0) {
      history.removeRange(existing + 1, history.length);
    } else {
      history.add(route);
    }
  }

  @override
  Future<bool> popRoute() async {
    if (route.path == '/home' || route.path == '/start') return false;
    back();
    return true;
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
