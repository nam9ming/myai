import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../app/app_state.dart';
import '../../app/router.dart';
import '../../core/maintenance.dart';
import '../../core/skeleton.dart';
import '../../core/ui.dart';
import '../../data/citizen_detail.dart' show placeLines;
import '../../data/models.dart';
import '../notices/detail_page.dart' show showSource, sourceRefs;

/// 쇼츠 주소(`#/shorts?ids=a,b,c&at=b`)의 조건. [ids] 순서대로 넘겨 보고 [at] 공지부터 연다.
/// 부르는 화면은 `env.go('/shorts', shortsParams(ids, at: id))`로 연다.
/// 돌아오면 초점은 누른 요소(`Pressable.returnTag`)로, 스크롤은 주소별로 기억한 값으로 셸이 되돌린다.
/// [snapshot]은 묶음을 만든 공개본이다. 공개본이 바뀌면 그 묶음을 새 자료에 맞춰 보이지 않고 홈으로 안내한다.
Map<String, String> shortsParams(
  Iterable<String> ids, {
  String? at,
  String? snapshot,
}) => {'ids': ids.join(','), 'at': ?at, 'snapshot_id': ?snapshot};

/// 주소의 `ids`를 순서대로, 겹친 것은 한 번만 읽는다.
List<String> shortsIds(Map<String, String> params) =>
    {...(params['ids'] ?? '').split(',').where((id) => id.isNotEmpty)}.toList();

/// 확인된 신청 마감을 큰 글자로 쓸 글('12월 6일(일) 23:50'). 마감은 공지 변환 때 근거가 분명한 것만 읽어 둔 값이다.
/// 마감을 못 읽었거나 취소·확인 필요 공지는 null이라 칸을 만들지 않는다. 올해가 아니면 연도를 붙인다.
String? shortsDeadline(Notice n, DateTime day) {
  final due = n.cancelled || n.uncertain ? null : dateOnly(n.deadline);
  if (due == null) return null;
  return '${due.year == day.year ? '' : '${due.year}년 '}${due.month}월 ${due.day}일'
      '(${'월화수목금토일'[due.weekday - 1]})'
      '${n.deadline!.length == 16 ? ' ${n.deadline!.substring(11)}' : ''}';
}

/// 쇼츠에 큰 글자로 보이는 사실(이름, 값). 시민 공지는 확인된(known) 값만 원문 그대로 쓰고,
/// 미기재·모호·해당 없음·빈 값은 줄을 만들지 않는다(문구를 지어내지 않는다).
List<(String, String)> shortsFacts(Notice n) {
  String? known(String key) {
    final field = n.api?[key];
    if (field is! Map || field['knowledge'] != 'known') return null;
    final value = field['value'];
    if (value == null ||
        value is List && value.isEmpty ||
        '$value'.trim().isEmpty)
      return null;
    return citizenFactText(field);
  }

  final schedule = n.citizen
      ? known('occurrences')
      : n.start == null
      ? null
      : [dateRange(n.start, n.end), ?n.hours].join(' · ');
  return [
    // 신청이 아닌 기간이면 그 용도('열람 및 의견서 제출 기간')로 부른다(Notice.applying과 같은 판정).
    if (known('application_period') case final value?)
      (n.applying ? '신청 기간' : n.applyPurpose!, value),
    if (schedule != null) ('진행 일정', schedule),
    // 시민 공지의 장소는 상세와 같은 이름으로 나눈다(제출처·방문 접수처를 '장소'로 부르지 않는다).
    for (final (label, values)
        in n.citizen
            ? placeLines(n.api?['locations'])
            : [
                ('장소', [?n.place]),
              ])
      if (values.join(' · ') case final value when value.trim().isNotEmpty)
        (label, value),
    if ((n.citizen
            ? known('cost')
            : n.cost == null
            ? null
            : n.costLabel)
        case final value?)
      ('비용', value),
  ];
}

/// 쇼츠 화면의 틀. 세로 넘김이 화면 높이를 다 쓰도록 셸(머리글·분야 탭·바닥글·본문 스크롤) 밖에 둔다.
/// 화면이 쓰는 문맥(이동·뒤로·알림·돌아온 초점)은 셸과 같은 것을 준다.
class ShortsShell extends StatelessWidget {
  final AppState state;
  final AppRouter router;
  final AppRoute route;
  const ShortsShell({
    super.key,
    required this.state,
    required this.router,
    required this.route,
  });
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: state,
    builder: (context, _) => AppContext(
      state: state,
      navigate: (path, params) {
        var moved = false;
        Router.navigate(context, () => moved = router.go(path, params));
        return moved;
      },
      back: router.back,
      toast: router.toast,
      // 쇼츠에는 지역 선택이 없다.
      region: () async {},
      canGoBack: router.canGoBack,
      returnFocus: router.returnFocus,
      markReturn: router.markReturn,
      child: Scaffold(
        backgroundColor: Palette.background,
        body: Stack(
          fit: StackFit.expand,
          children: [
            NoticeShortsPage(
              ids: shortsIds(route.params),
              at: route.params['at'],
              snapshot: route.params['snapshot_id'],
            ),
            // 셸(shell.dart)의 알림과 같은 모양·읽기 방식이다.
            ValueListenableBuilder<String?>(
              valueListenable: router.toastMessage,
              builder: (context, message, _) => message == null
                  ? const SizedBox.shrink()
                  : SafeArea(
                      child: IgnorePointer(
                        child: Align(
                          alignment: mobile(context)
                              ? Alignment.bottomCenter
                              : Alignment.topRight,
                          child: Padding(
                            padding: EdgeInsets.all(mobile(context) ? 12 : 24),
                            child: Semantics(
                              liveRegion: true,
                              child: Container(
                                constraints: const BoxConstraints(
                                  maxWidth: 400,
                                ),
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 18,
                                  vertical: 12,
                                ),
                                decoration: BoxDecoration(
                                  color: Palette.ink,
                                  borderRadius: BorderRadius.circular(12),
                                ),
                                child: Text(
                                  message,
                                  textAlign: TextAlign.center,
                                  style: type(13, color: Colors.white),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
            ),
          ],
        ),
      ),
    ),
  );
}

/// 쇼츠형 상세: 공지를 한 장씩 세로로 넘겨 본다. 받은 목록([AppState.items])에서 [ids]를 찾아 보이고
/// 따로 요청하지 않는다. 지금 공개 목록에 없는 ID는 건너뛴다.
class NoticeShortsPage extends StatelessWidget {
  final List<String> ids;
  // snapshot은 묶음을 만든 공개본(없으면 따지지 않는다).
  final String? at, snapshot;
  const NoticeShortsPage({
    super.key,
    required this.ids,
    this.at,
    this.snapshot,
  });
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    // 뒤로 가기는 불러오는 중·오류·없음에도 둔다.
    Widget panel(Widget child) => _Frame(
      autofocus: true,
      body: SingleChildScrollView(
        padding: EdgeInsets.all(pageGutter(context)),
        child: child,
      ),
    );
    if (app.loading)
      return panel(
        const Skeleton(label: '소식을 불러오는 중', child: _ShortsSkeleton()),
      );
    if (app.error != null)
      return panel(
        // 업데이트 안내(503)·공개본 교체(409)·재시도는 목록과 같은 안내를 쓴다.
        ApiErrorPanel(
          app.error!,
          onRetry: () => unawaited(app.reload()),
          onRefresh: () => unawaited(app.reload()),
        ),
      );
    MaintenancePanel.reset('feed');
    // 묶음(이번 7일의 마감 공지)을 만든 공개본이 교체됐으면 마감이 미뤄지거나 새로 생긴 공지가 있을 수 있다.
    // 예전 묶음의 ID를 새 자료에서 찾아 보이지 않고 새 일정표로 안내한다.
    if (snapshot != null && snapshot != app.repository.snapshot)
      return panel(
        EmptyPanel(
          '공개 자료가 새로 바뀌었어요.',
          '마감 공지가 달라졌을 수 있어요. 홈 일정표에서 다시 확인해주세요.',
          action: '홈 일정표로',
          onTap: () => env.go('/home'),
        ),
      );
    final byId = {for (final n in app.items) n.id: n};
    final notices = [
      for (final id in ids)
        if (byId[id] case final n?) n,
    ];
    if (notices.isEmpty)
      return panel(
        EmptyPanel(
          '소식을 찾을 수 없어요.',
          '주소가 잘못되었거나 공개되지 않은 소식이에요.',
          action: '홈으로',
          onTap: () => env.go('/home'),
        ),
      );
    final returned = _returned(env, notices);
    return _Pager(
      // 다른 묶음 주소로 바뀌면 처음부터 다시 연다.
      key: ValueKey('${ids.join(',')}|$at'),
      notices: notices,
      // 이 화면에서 연 문서형 상세에서 돌아왔으면 그 공지부터, 아니면 주소의 at부터.
      start: returned ?? at,
      returned: returned != null,
    );
  }
}

// 문서형 상세를 여는 단추의 이름(Pressable.returnTag)과, 그 상세에서 돌아온 화면이면 그 공지 ID.
String _detailTag(String id) => 'shorts:$id';
String? _returned(AppContext env, List<Notice> notices) =>
    notices.where((n) => _detailTag(n.id) == env.returnFocus).firstOrNull?.id;

class _ShortsSkeleton extends StatelessWidget {
  const _ShortsSkeleton();
  @override
  Widget build(BuildContext context) => const Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      SkeletonBox(height: 220, radius: 12),
      SizedBox(height: 22),
      SkeletonLine(.8, height: 26),
      SizedBox(height: 10),
      SkeletonLine(.5, height: 26),
      SizedBox(height: 22),
      SkeletonBox(height: 84, radius: 12),
      SizedBox(height: 22),
      SkeletonLine(.3),
      SizedBox(height: 8),
      SkeletonLine(.7, height: 18),
      SizedBox(height: 22),
      SkeletonBox(height: 46, radius: 9),
    ],
  );
}

/// 위 줄(뒤로 가기·현재/전체), 본문, 아래 줄. 넓은 화면에서는 가운데 한 단으로 둔다.
/// Esc는 어느 상태에서나 뒤로 가고, [onMove]가 있으면 ↑↓·PageUp/PageDown을 넘긴다.
class _Frame extends StatelessWidget {
  final Widget body;
  final Widget? count, bottom;
  final FocusNode? focusNode;
  final bool autofocus;
  final void Function(int step)? onMove;
  const _Frame({
    required this.body,
    this.count,
    this.bottom,
    this.focusNode,
    this.autofocus = false,
    this.onMove,
  });
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    return Focus(
      focusNode: focusNode,
      autofocus: autofocus,
      onKeyEvent: (_, event) {
        if (event is! KeyDownEvent) return KeyEventResult.ignored;
        final key = event.logicalKey;
        if (key == LogicalKeyboardKey.escape) {
          env.back();
          return KeyEventResult.handled;
        }
        final step =
            key == LogicalKeyboardKey.arrowDown ||
                key == LogicalKeyboardKey.pageDown
            ? 1
            : key == LogicalKeyboardKey.arrowUp ||
                  key == LogicalKeyboardKey.pageUp
            ? -1
            : 0;
        if (step == 0 || onMove == null) return KeyEventResult.ignored;
        onMove!(step);
        return KeyEventResult.handled;
      },
      child: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 480),
            child: ColoredBox(
              color: Palette.paper,
              child: Column(
                children: [
                  DecoratedBox(
                    decoration: const BoxDecoration(
                      border: Border(bottom: BorderSide(color: Palette.line)),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 6,
                      ),
                      child: Row(
                        // 큰 글자·좁은 화면에서는 단추가 남은 폭 안에서 줄을 바꾼다.
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          // 문서형 상세와 같은 규칙: 앱 안 이전 화면이 있으면 '뒤로', 없으면(직접 진입) '목록으로'.
                          Flexible(
                            child: UiButton(
                              env.canGoBack ? '뒤로' : '목록으로',
                              icon: 'back',
                              iconFirst: true,
                              onTap: env.back,
                            ),
                          ),
                          if (count != null)
                            Padding(
                              padding: const EdgeInsets.only(
                                left: 12,
                                right: 8,
                              ),
                              child: count,
                            ),
                        ],
                      ),
                    ),
                  ),
                  Expanded(child: body),
                  ?bottom,
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _Pager extends StatefulWidget {
  final List<Notice> notices;
  final String? start;
  // 이 화면에서 연 문서형 상세에서 돌아왔는지.
  final bool returned;
  const _Pager({
    super.key,
    required this.notices,
    this.start,
    this.returned = false,
  });
  @override
  State<_Pager> createState() => _PagerState();
}

class _PagerState extends State<_Pager> {
  late int index = math.max(
    0,
    widget.notices.indexWhere((n) => n.id == widget.start),
  );
  late final pages = PageController(initialPage: index);
  final keys = FocusNode(debugLabel: '쇼츠');
  // 카드마다 안쪽 스크롤(화면보다 긴 카드). 카드는 보이는 것만 만들지만 조종기는 가볍게 남겨 둔다.
  final scrolls = <int, ScrollController>{};
  // 휠·트랙패드 동작 하나(관성 포함)의 상태: 마지막 신호 시각, 그 신호가 첫 신호였는지, 이번 동작으로 넘겼는지.
  Duration? wheelAt;
  bool wheelFresh = true, wheelTaken = false;
  double pull = 0;

  @override
  void initState() {
    super.initState();
    // 문서형 상세에서 돌아온 카드는 한 번만, 떠날 때 보던 끝('전체 내용·근거 보기')에서 시작한다.
    // 맨 위에서 시작하면 화면보다 긴 카드에서 초점을 받은 단추가 아래 줄 밑에 가린다.
    if (widget.returned)
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final inner = scrolls[index];
        if (mounted && inner != null && inner.hasClients)
          inner.jumpTo(inner.position.maxScrollExtent);
      });
  }

  @override
  void didUpdateWidget(_Pager oldWidget) {
    super.didUpdateWidget(oldWidget);
    // 목록이 새로 반영돼 줄었으면 마지막 장으로 맞춘다.
    index = index.clamp(0, widget.notices.length - 1);
  }

  @override
  void dispose() {
    pages.dispose();
    keys.dispose();
    for (final scroll in scrolls.values) {
      scroll.dispose();
    }
    super.dispose();
  }

  /// 이전(-1)·다음(1) 공지로 넘긴다. 처음·마지막에서는 그대로 둔다. 모션 줄이기면 바로 바꾼다.
  void _flip(int step) {
    final target = index + step;
    if (target < 0 || target >= widget.notices.length || !pages.hasClients)
      return;
    if (reducedMotion(context)) {
      pages.jumpToPage(target);
    } else {
      unawaited(
        pages.animateToPage(
          target,
          duration: const Duration(milliseconds: 280),
          curve: Curves.easeOutCubic,
        ),
      );
    }
  }

  /// 키보드: 화면보다 긴 카드는 먼저 카드 안을 움직이고, 끝에 닿아 있으면 이전·다음 공지로 넘긴다.
  void _move(int step) {
    final inner = scrolls[index];
    if (inner != null && inner.hasClients) {
      final p = inner.position;
      final target = (p.pixels + step * p.viewportDimension * .8).clamp(
        p.minScrollExtent,
        p.maxScrollExtent,
      );
      if (target != p.pixels) {
        if (reducedMotion(context)) {
          inner.jumpTo(target);
        } else {
          unawaited(
            inner.animateTo(
              target,
              duration: const Duration(milliseconds: 220),
              curve: Curves.easeOutCubic,
            ),
          );
        }
        return;
      }
    }
    _flip(step);
  }

  /// 휠·트랙패드 신호가 새 동작의 첫 신호인지. 0.25초 넘게 쉰 뒤의 첫 신호만 새 동작이다(관성 신호는 같은 동작).
  /// 한 신호를 두 곳(_hold·_wheel)에서 물어도 같은 답을 준다.
  bool _fresh(PointerScrollEvent event) {
    if (event.timeStamp != wheelAt) {
      wheelFresh =
          wheelAt == null ||
          event.timeStamp - wheelAt! > const Duration(milliseconds: 250);
      wheelAt = event.timeStamp;
      if (wheelFresh) wheelTaken = false;
    }
    return wheelFresh;
  }

  /// 휠·트랙패드(PageView 바깥에서 받는다). 카드 안을 더 움직일 수 있으면 더 깊은 안쪽 스크롤이 먼저 받아 가고,
  /// 끝에 닿았을 때만 여기서 넘긴다. 그래서 스크롤이 카드 안에 갇히지 않는다.
  /// 한 번의 동작에 한 장만 넘기도록 새 동작의 첫 신호에서만 넘긴다. 넘기는 동안(카드가 신호를 받지 않는다) 오는
  /// 신호도 여기서 받아 시각을 재고 버린다.
  void _wheel(PointerSignalEvent event) {
    if (event is! PointerScrollEvent) return;
    final fresh = _fresh(event), delta = event.scrollDelta;
    GestureBinding.instance.pointerSignalResolver.register(event, (_) {
      if (!fresh || delta.dy.abs() <= delta.dx.abs()) return;
      wheelTaken = true;
      _flip(delta.dy > 0 ? 1 : -1);
    });
  }

  /// 넘긴 동작의 남은 신호가 새로 들어온 카드 안을 움직이지 않게 카드 안쪽 스크롤보다 먼저 받아 버린다.
  void _hold(PointerSignalEvent event) {
    if (event is PointerScrollEvent && !_fresh(event) && wheelTaken)
      GestureBinding.instance.pointerSignalResolver.register(event, (_) {});
  }

  /// 끌기: 카드 안을 더 움직일 수 없는 쪽으로 56px 넘게 끌면 이전·다음 공지로 넘긴다(한 번 끌 때 한 장).
  void _pull(double by) {
    final before = pull.abs();
    pull += by;
    if (before <= 56 && pull.abs() > 56) _flip(pull > 0 ? 1 : -1);
  }

  /// 긴 카드는 끝에서 더 끄는 양(Overscroll)을 센다(터치 스크롤이 카드 안에 갇히지 않게).
  /// 카드 안 스크롤 알림은 여기서 끝내 바깥(장 넘김 끝을 보는 쪽)에 섞이지 않게 한다.
  bool _drag(ScrollNotification n) {
    if (n is ScrollStartNotification) pull = 0;
    if (n is OverscrollNotification && n.dragDetails != null)
      _pull(n.overscroll);
    return true;
  }

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), notices = widget.notices;
    final returning = _returned(env, notices) != null;
    return _Frame(
      focusNode: keys,
      // 문서형 상세에서 돌아왔으면 그 단추가 초점을 받는다(아래 _Card).
      autofocus: !returning,
      onMove: _move,
      count: Semantics(
        liveRegion: true,
        label:
            '공지 ${notices.length}건 중 ${index + 1}번째, ${notices[index].title}',
        child: ExcludeSemantics(
          child: Text(
            '${index + 1} / ${notices.length}',
            style: type(14, weight: FontWeight.w600),
          ),
        ),
      ),
      body: GestureDetector(
        // 화면에 다 들어오는 카드(안쪽 스크롤이 끌기를 받지 않는다)는 여기서 끌기를 센다.
        // 화면 읽기에는 이전·다음 단추만 내놓는다.
        excludeFromSemantics: true,
        supportedDevices: ScrollConfiguration.of(context).dragDevices,
        onVerticalDragStart: (_) => pull = 0,
        onVerticalDragUpdate: (details) => _pull(-details.delta.dy),
        child: Listener(
          onPointerSignal: _wheel,
          child: NotificationListener<ScrollEndNotification>(
            onNotification: (_) {
              // 넘겨져 사라진 카드나 꺼진 단추에 초점이 있었으면 화면으로 되돌려 키 입력을 계속 받는다.
              WidgetsBinding.instance.addPostFrameCallback((_) {
                if (mounted && !keys.hasFocus) keys.requestFocus();
              });
              return false;
            },
            // 보이는 카드만 만든다(PageView.builder). 장은 _flip으로만 움직인다: PageView가 휠·끌기를 직접 받으면
            // 넘기는 도중의 신호가 넘김을 취소해 제자리로 되돌린다.
            child: PageView.builder(
              controller: pages,
              scrollDirection: Axis.vertical,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: notices.length,
              onPageChanged: (i) => setState(() => index = i),
              itemBuilder: (context, i) =>
                  NotificationListener<ScrollNotification>(
                    onNotification: _drag,
                    child: SingleChildScrollView(
                      controller: scrolls.putIfAbsent(
                        i,
                        () => ScrollController(keepScrollOffset: false),
                      ),
                      // 끝에서 더 끄는 양(Overscroll)을 어느 기기에서나 같은 방식으로 받는다.
                      physics: const ClampingScrollPhysics(),
                      child: Listener(
                        // 글자 사이 여백·그림 위에서도 받도록 카드 전체를 덮는다.
                        behavior: HitTestBehavior.opaque,
                        onPointerSignal: _hold,
                        child: _Card(notices[i]),
                      ),
                    ),
                  ),
            ),
          ),
        ),
      ),
      bottom: DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: Palette.line)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          child: Row(
            children: [
              Expanded(
                child: UiButton(
                  '이전 공지',
                  onTap: index > 0 ? () => _flip(-1) : null,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: UiButton(
                  '다음 공지',
                  onTap: index < notices.length - 1 ? () => _flip(1) : null,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// 공지 한 장: 분류 그림 머리 영역 아래에 실제 공지 제목과 확인된 마감·일정·장소·비용.
class _Card extends StatelessWidget {
  final Notice n;
  // 이 공지의 문서형 상세에서 돌아왔으면 '전체 내용·근거 보기'로 초점을 돌려준다.
  const _Card(this.n);
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), small = mobile(context);
    // 시제품 포스터가 없으면 시민 공지의 분류 그림을 쓴다(공지 원본 이미지가 아니다).
    final image = n.poster ?? n.illustration?.asset;
    final deadline = shortsDeadline(n, env.state.day);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (image != null)
          Center(
            child: ConstrainedBox(
              // 낮은 화면에서도 제목과 마감이 첫 화면에 들어오게 그림 높이를 줄인다(줄면 가운데에 둔다).
              constraints: BoxConstraints(
                maxHeight: math.min(
                  360,
                  MediaQuery.sizeOf(context).height * .4,
                ),
              ),
              child: AspectRatio(
                aspectRatio: 4 / 3,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    SvgPicture.asset(
                      'assets/posters/$image',
                      excludeFromSemantics: n.poster == null,
                      errorBuilder: (_, __, ___) => const ColoredBox(
                        color: Palette.background,
                        child: Center(child: Text('그림을 불러오지 못했어요.')),
                      ),
                    ),
                    // 그림 위 글자는 흰 불투명 바탕에 둔다(대비 4.5:1 이상). 좁으면 줄을 바꾼다.
                    if (n.poster == null && n.illustration != null)
                      Positioned(
                        left: 12,
                        right: 12,
                        bottom: 12,
                        child: Align(
                          alignment: Alignment.bottomLeft,
                          child: Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 4,
                            ),
                            decoration: BoxDecoration(
                              color: Palette.paper,
                              borderRadius: BorderRadius.circular(6),
                            ),
                            child: IllustrationTag(n.illustration!.label),
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(
                    // 문서형 상세와 같이 관련 분야를 모두 보인다.
                    categories[n.category] == null
                        ? '공개 소식'
                        : n.allCategories
                              .map((c) => categories[c] ?? c)
                              .join(' · '),
                    style: type(
                      12,
                      color: Palette.green,
                      weight: FontWeight.w500,
                    ),
                  ),
                  NoticeBadge(n, past: env.state.ended(n)),
                  if (n.synthetic)
                    Text('예시 자료', style: type(11, color: Palette.sub)),
                ],
              ),
              const SizedBox(height: 10),
              Semantics(
                header: true,
                child: Text(
                  n.title,
                  style: type(
                    small ? 24 : 28,
                    weight: FontWeight.w700,
                    height: 1.4,
                    spacing: -.9,
                  ),
                ),
              ),
              const SizedBox(height: 8),
              Text(
                '${n.agency} · ${n.districtLabel}',
                style: type(13, color: Palette.sub),
              ),
              if (deadline != null)
                MergeSemantics(
                  child: Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(top: 18),
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: Palette.butter,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          // 신청 기간의 용도가 있으면 그 이름('열람 및 의견서 제출 마감').
                          n.dueLabel,
                          style: type(
                            12,
                            color: Palette.accent,
                            weight: FontWeight.w700,
                          ),
                        ),
                        Text(
                          deadline,
                          style: type(
                            small ? 26 : 30,
                            weight: FontWeight.w700,
                            height: 1.35,
                            spacing: -.6,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              for (final (label, value) in shortsFacts(n))
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: MergeSemantics(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(label, style: type(12, color: Palette.sub)),
                        // 긴 원문은 넉 줄까지만 보이고 전체는 문서형 상세에서 본다(화면 읽기는 전체를 읽는다).
                        Text(
                          value,
                          maxLines: 4,
                          overflow: TextOverflow.ellipsis,
                          style: type(
                            small ? 17 : 18,
                            weight: FontWeight.w600,
                            height: 1.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              const SizedBox(height: 22),
              Row(
                children: [
                  Expanded(
                    child: UiButton(
                      n.api != null && sourceRefs(n).isEmpty
                          ? '원문 미제공'
                          : '원문 보기',
                      primary: true,
                      icon: 'external',
                      onTap: () => unawaited(showSource(context, n)),
                    ),
                  ),
                  const SizedBox(width: 9),
                  SaveButton(n, labeled: true),
                ],
              ),
              const SizedBox(height: 10),
              Text(
                n.synthetic
                    ? '실제 신청 원문이 없는 예시 정보입니다.'
                    : '신청 자격과 최신 일정은 원문에서 확인해주세요.',
                style: type(11, color: Palette.sub),
              ),
              Pressable(
                returnTag: _detailTag(n.id),
                onTap: () => env.go('/detail', {
                  'id': n.id,
                  if (n.snapshotId != null) 'snapshot_id': n.snapshotId!,
                }),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 46),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Flexible(
                        child: Text(
                          '전체 내용·근거 보기',
                          style: type(
                            14,
                            color: Palette.accent,
                            weight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const SizedBox(width: 4),
                      const UiIcon('chevron', size: 16, color: Palette.accent),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
