import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import 'app/app_state.dart';
import 'app/router.dart';
import 'core/browser.dart';
import 'core/ui.dart';
import 'data/repositories.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // 본문과 SVG 포스터가 같은 글꼴 등록을 공유해 중복 해석을 피한다.
  final fontData = rootBundle.load('assets/fonts/NotoSansKR.woff2');
  final fonts = (FontLoader('sans-serif')..addFont(fontData)).load();
  final (_, prototype) = await (fonts, PrototypeData.load()).wait;
  final state = AppState(
    prototype,
    createBrowserServices(),
    mode: const String.fromEnvironment('DATA_MODE', defaultValue: 'prototype'),
    apiBaseUrl: const String.fromEnvironment(
      'API_BASE_URL',
      defaultValue: '/api/v1',
    ),
  );
  unawaited(state.reload());
  runApp(YeogiApp(state: state));
}

class YeogiApp extends StatefulWidget {
  final AppState state;
  const YeogiApp({super.key, required this.state});
  @override
  State<YeogiApp> createState() => _YeogiAppState();
}

class _YeogiAppState extends State<YeogiApp> with WidgetsBindingObserver {
  late final router = AppRouter(widget.state);
  final keyboardInput = ValueNotifier(false);
  StreamSubscription<bool>? motionSubscription;
  Timer? _clock;

  /// 화면이 다음에 달라지는 때(한국 자정, 명시된 신청 시작·마감 시각)에 다시 그리도록 맞춘다.
  /// 열어 둔 화면의 건수·배지가 그 뒤에 여는 목록과 어긋나지 않게 한다.
  void _arm() {
    _clock?.cancel();
    final state = widget.state, now = state.day;
    final next = state.changeAfter(now);
    if (next == null) return;
    // 경계를 확실히 넘긴 뒤에 그리도록 1초 늦춘다.
    _clock = Timer(
      next.difference(now) + const Duration(seconds: 1),
      state.refresh,
    );
  }

  /// 탭·앱으로 돌아오면(잠든 동안 타이머가 밀렸을 수 있다) 바로 다시 그린다.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) widget.state.refresh();
  }

  KeyEventResult _handleKey(KeyEvent event) {
    if (event is KeyDownEvent) keyboardInput.value = true;
    return KeyEventResult.ignored;
  }

  @override
  void initState() {
    super.initState();
    FocusManager.instance.addEarlyKeyEventHandler(_handleKey);
    WidgetsBinding.instance.addObserver(this);
    // 목록이 새로 오거나 다시 그릴 때마다 다음 경계로 다시 맞춘다.
    widget.state.addListener(_arm);
    _arm();
    motionSubscription = widget.state.browser.reducedMotionChanges.listen((_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    FocusManager.instance.removeEarlyKeyEventHandler(_handleKey);
    WidgetsBinding.instance.removeObserver(this);
    widget.state.removeListener(_arm);
    _clock?.cancel();
    keyboardInput.dispose();
    unawaited(motionSubscription?.cancel());
    router.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp.router(
    title: '여기:it — 내 동네에 필요한 정보',
    debugShowCheckedModeBanner: false,
    theme: appTheme(),
    routerDelegate: router,
    routeInformationParser: AppRouteParser(),
    builder: (context, child) {
      final media = MediaQuery.of(context);
      return MediaQuery(
        data: media.copyWith(
          disableAnimations:
              media.disableAnimations || widget.state.browser.reducedMotion,
        ),
        child: Listener(
          onPointerDown: (_) => keyboardInput.value = false,
          child: ButtonFocusScope(notifier: keyboardInput, child: child!),
        ),
      );
    },
  );
}
