import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'ui.dart';

/// 로딩 중 실제 화면 모양을 본뜬 자리 표시(스켈레톤). 페이스북식 시머를 쓴다.
/// - 0.3초 안에 끝나는 로딩은 깜빡임만 되므로 그동안은 자리만 잡고 보이지 않는다.
/// - 그 뒤에는 연회색 상자 위로 조금 진한 회색 띠가 1초 주기로 왼쪽에서 오른쪽으로 훑는다.
///   띠는 상자마다 같은 800px 무늬라, 한 카드의 그림·줄들이 함께 훑인다. 모션 줄이기 설정이면 멈춘다.
/// - 화면 읽기에는 [label] 하나만 알리고 상자들은 읽지 않는다.
class Skeleton extends StatefulWidget {
  static const delay = Duration(milliseconds: 300);
  final String label;
  final Widget child;
  const Skeleton({super.key, required this.label, required this.child});
  @override
  State<Skeleton> createState() => _SkeletonState();
}

class _SkeletonState extends State<Skeleton>
    with SingleTickerProviderStateMixin {
  late final controller = AnimationController(
    vsync: this,
    duration: const Duration(seconds: 1),
  );
  late final Timer timer;
  bool shown = false;

  @override
  void initState() {
    super.initState();
    timer = Timer(Skeleton.delay, () {
      setState(() => shown = true);
      _sync();
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  void _sync() {
    if (shown && !reducedMotion(context)) {
      if (!controller.isAnimating) controller.repeat();
    } else {
      controller.stop();
    }
  }

  @override
  void dispose() {
    timer.cancel();
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Semantics(
    label: widget.label,
    liveRegion: true,
    child: ExcludeSemantics(
      child: Opacity(
        opacity: shown ? 1 : 0,
        child: _Sweep(
          animation: reducedMotion(context) ? null : controller,
          child: widget.child,
        ),
      ),
    ),
  );
}

class _Sweep extends InheritedWidget {
  final Animation<double>? animation;
  const _Sweep({required this.animation, required super.child});
  static Animation<double>? of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<_Sweep>()?.animation;
  @override
  bool updateShouldNotify(_Sweep old) => old.animation != animation;
}

/// 800px 폭 무늬를 상자 왼쪽 기준 [offset]만큼 옮겨 그린다(상자 폭과 상관없이 같은 띠 두께).
class _Band extends GradientTransform {
  final double offset;
  const _Band(this.offset);
  @override
  Matrix4 transform(Rect bounds, {TextDirection? textDirection}) =>
      Matrix4.translationValues(bounds.left + offset, 0, 0)
        ..multiply(Matrix4.diagonal3Values(800 / bounds.width, 1, 1))
        ..multiply(Matrix4.translationValues(-bounds.left, 0, 0));
}

/// 회색 자리 표시 상자. [width]가 없으면 가능한 폭을 채운다.
class SkeletonBox extends StatelessWidget {
  static const color = Color(0xffeeeeee), band = Color(0xffdddddd);
  final double? width;
  final double height;
  final double radius;
  const SkeletonBox({super.key, this.width, this.height = 12, this.radius = 4});
  @override
  Widget build(BuildContext context) {
    final sweep = _Sweep.of(context);
    Widget box(double? offset) => Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(radius),
        gradient: offset == null
            ? null
            : LinearGradient(
                colors: const [color, band, color],
                stops: const [.08, .18, .33],
                tileMode: TileMode.repeated,
                transform: _Band(offset),
              ),
      ),
    );
    if (sweep == null) return box(null);
    // 한 주기에 무늬 한 칸(800px)만큼 움직여 반복이 끊기지 않는다.
    return AnimatedBuilder(
      animation: sweep,
      builder: (context, _) => box(sweep.value * 800 - 400),
    );
  }
}

/// 폭의 비율로 정하는 한 줄.
class SkeletonLine extends StatelessWidget {
  final double fraction;
  final double height;
  const SkeletonLine(this.fraction, {super.key, this.height = 12});
  @override
  Widget build(BuildContext context) => FractionallySizedBox(
    alignment: Alignment.centerLeft,
    widthFactor: fraction,
    child: SkeletonBox(height: height),
  );
}

/// 소식 카드 하나(그림 4:3 + 출처·제목·대상·일정 줄). 실제 카드와 같은 간격이다.
class NoticeCardSkeleton extends StatelessWidget {
  final bool image;
  const NoticeCardSkeleton({super.key, this.image = true});
  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (image) ...[
          AspectRatio(
            aspectRatio: 4 / 3,
            child: SkeletonBox(radius: small ? 9 : 12),
          ),
          const SizedBox(height: 13),
          const SkeletonLine(.42, height: 10),
          const SizedBox(height: 10),
        ],
        const SkeletonLine(.55, height: 10),
        const SizedBox(height: 10),
        SkeletonLine(.9, height: small ? 14 : 16),
        const SizedBox(height: 8),
        SkeletonLine(.62, height: small ? 14 : 16),
        const SizedBox(height: 14),
        const SkeletonLine(.48, height: 11),
        const SizedBox(height: 8),
        const SkeletonLine(.7, height: 11),
      ],
    );
  }
}

/// 소식 목록·홈 로딩. 실제 화면과 같은 순서·간격으로 자리를 잡는다.
/// 홈: 자료와 상관없이 늘 같은 자리인 공통 영역('우리 동네 소식' 제목 줄과 공개 공지 묶음 머리줄·3건)을 실제 크기로 잡고,
/// 그 아래는 구역 제목과 4열 격자. 목록: 결과 건수 줄과 3열 격자. 좁은 화면은 2열.
/// shortcut: 공통 영역 아래(달라진 소식·교육·행사·공개된 소식)는 자료를 받아야 정해져 구역 하나로만 둔다. 공지 묶음의 제목 줄 수는
/// 운영 공지 제목 길이(2026-12-05 698건 중앙값 23자)로 어림했다. 묶음 구성이 바뀌면 이 자리 표시와 web/index.html을 함께 고친다.
class FeedSkeleton extends StatelessWidget {
  final bool home;
  // 홈 제목 아래 관심 분야 문구가 있는지(설정에 관심 분야가 있을 때).
  final bool described;
  const FeedSkeleton({super.key, this.home = false, this.described = false});
  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    final count = small
        ? 2
        : home
        ? 4
        : 3;
    final gap = small
        ? (MediaQuery.sizeOf(context).width <= 370 ? 12.0 : 15.0)
        : home
        ? 20.0
        : 24.0;
    // 글줄 높이(slot) 안에 글자 크기만 한 상자(box)를 둔다.
    Widget line(double width, double box, double slot) => SizedBox(
      height: slot,
      child: Align(
        alignment: Alignment.centerLeft,
        child: SkeletonBox(width: width, height: box),
      ),
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: 40),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 글줄 높이는 글자 크기의 1.6배(type 기본값)다.
          if (home) ...[
            // 제목 줄: 큰 제목(줄 높이 1.3)과 관심 분야 문구. 오른쪽 '관심 분야 바꾸기' 단추 높이(46)보다 낮지 않다.
            ConstrainedBox(
              key: const ValueKey('home-skeleton-heading'),
              constraints: const BoxConstraints(minHeight: 46),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  line(small ? 150 : 180, small ? 24 : 29, small ? 31.2 : 37.7),
                  if (described) ...[
                    const SizedBox(height: 4),
                    line(small ? 230 : 300, 11, 19.2),
                  ],
                ],
              ),
            ),
            const SizedBox(height: 18),
            _HomeStripSkeleton(key: const ValueKey('home-skeleton-strip')),
            const SizedBox(height: 32),
            line(small ? 190 : 240, small ? 17 : 20, small ? 28.8 : 33.6),
            const SizedBox(height: 4),
            line(small ? 200 : 250, 11, 19.2),
            const SizedBox(height: 18),
          ] else ...[
            line(140, 11, 19.2),
            const SizedBox(height: 16),
          ],
          LayoutBuilder(
            builder: (context, c) {
              final width = (c.maxWidth - gap * (count - 1)) / count;
              return Wrap(
                spacing: gap,
                runSpacing: home ? 25 : 30,
                children: [
                  for (var i = 0; i < count * 2; i++)
                    SizedBox(width: width, child: const NoticeCardSkeleton()),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

/// 홈 공개 공지 묶음: 머리줄과 공지 3건. 실제 묶음처럼 넓으면 한 줄 3칸, 좁거나 글자가 크면 세로로 쌓는다.
class _HomeStripSkeleton extends StatelessWidget {
  const _HomeStripSkeleton({super.key});
  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    // 글줄(slot) 안에 글자 크기만 한 상자. 공지 제목은 줄 높이 1.55다.
    Widget slot(double fraction, double box, double height) => SizedBox(
      height: height,
      child: Align(
        alignment: Alignment.centerLeft,
        child: SkeletonLine(fraction, height: box),
      ),
    );
    Widget tile(int lines) => Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
      decoration: BoxDecoration(
        border: Border.all(color: Palette.line),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (var i = 0; i < lines; i++)
            slot(
              i == lines - 1 && lines > 1 ? .55 : .9,
              small ? 14 : 15,
              small ? 21.7 : 23.25,
            ),
          const SizedBox(height: 8),
          slot(.3, 11, 17.6),
        ],
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: slot(.4, small ? 18 : 21, small ? 28.8 : 33.6),
        ),
        LayoutBuilder(
          builder: (context, box) =>
              box.maxWidth < 820 ||
                  MediaQuery.textScalerOf(context).scale(16) > 21
              ? Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 7,
                  children: [tile(1), tile(2), tile(1)],
                )
              : Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: tile(2)),
                    const SizedBox(width: 16),
                    Expanded(child: tile(2)),
                    const SizedBox(width: 16),
                    Expanded(child: tile(2)),
                  ],
                ),
        ),
      ],
    );
  }
}

/// 소식 상세 로딩: 분야·제목·한 줄 요약과 사실 줄, 넓은 화면은 오른쪽 요약 상자.
class DetailSkeleton extends StatelessWidget {
  const DetailSkeleton({super.key});
  @override
  Widget build(BuildContext context) {
    final body = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SkeletonBox(width: 64, height: 11),
        const SizedBox(height: 16),
        const SkeletonLine(.78, height: 30),
        const SizedBox(height: 10),
        const SkeletonLine(.5, height: 30),
        const SizedBox(height: 22),
        const SkeletonLine(.6, height: 14),
        const SizedBox(height: 34),
        for (final width in const [.3, .7, .25, .55, .3, .82, .2, .5]) ...[
          SkeletonLine(width, height: width < .35 ? 13 : 15),
          SizedBox(height: width < .35 ? 8 : 22),
        ],
      ],
    );
    if (mobile(context)) return body;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(child: body),
        const SizedBox(width: 48),
        SizedBox(
          width: 340,
          child: Container(
            padding: const EdgeInsets.all(22),
            decoration: BoxDecoration(
              border: Border.all(color: Palette.line),
              borderRadius: BorderRadius.circular(12),
            ),
            child: const Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SkeletonLine(.4, height: 13),
                SizedBox(height: 18),
                SkeletonLine(.85),
                SizedBox(height: 12),
                SkeletonLine(.7),
                SizedBox(height: 12),
                SkeletonLine(.78),
                SizedBox(height: 24),
                SkeletonBox(height: 44, radius: 9),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// 지도 아래 목록 로딩: 분야·제목·한 줄짜리 행 몇 개.
class ListRowsSkeleton extends StatelessWidget {
  final int rows;
  const ListRowsSkeleton({super.key, this.rows = 3});
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      for (var i = 0; i < rows; i++)
        Container(
          margin: const EdgeInsets.only(top: 10),
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            border: Border.all(color: Palette.line),
            borderRadius: BorderRadius.circular(10),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const SkeletonBox(width: 54, height: 10),
              const SizedBox(height: 10),
              SkeletonLine(i.isEven ? .72 : .58, height: 15),
              const SizedBox(height: 10),
              const SkeletonLine(.45, height: 11),
            ],
          ),
        ),
    ],
  );
}
