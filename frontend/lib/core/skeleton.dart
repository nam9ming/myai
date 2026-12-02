import 'package:material_ui/material_ui.dart';

import 'ui.dart';

/// 로딩 중 실제 화면 모양을 본뜬 자리 표시(스켈레톤).
/// 상자들이 한 박자로 은은하게 밝아졌다 어두워지며, 모션 줄이기 설정이면 멈춘다.
/// 화면 읽기에는 [label] 하나만 알리고 상자들은 읽지 않는다.
class Skeleton extends StatefulWidget {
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
    duration: const Duration(milliseconds: 1100),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (reducedMotion(context)) {
      controller
        ..stop()
        ..value = .5;
    } else if (!controller.isAnimating) {
      controller.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Semantics(
    label: widget.label,
    liveRegion: true,
    child: ExcludeSemantics(
      child: _SkeletonPulse(
        animation: CurvedAnimation(parent: controller, curve: Curves.easeInOut),
        child: widget.child,
      ),
    ),
  );
}

class _SkeletonPulse extends InheritedWidget {
  final Animation<double> animation;
  const _SkeletonPulse({required this.animation, required super.child});
  static Animation<double> of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<_SkeletonPulse>()?.animation ??
      const AlwaysStoppedAnimation(.5);
  @override
  bool updateShouldNotify(_SkeletonPulse old) => old.animation != animation;
}

/// 회색 자리 표시 상자. [width]가 없으면 가능한 폭을 채운다.
class SkeletonBox extends StatelessWidget {
  final double? width;
  final double height;
  final double radius;
  const SkeletonBox({super.key, this.width, this.height = 12, this.radius = 6});
  static const _dim = Color(0xffeceee8), _light = Color(0xfff6f6f2);
  @override
  Widget build(BuildContext context) {
    final pulse = _SkeletonPulse.of(context);
    return AnimatedBuilder(
      animation: pulse,
      builder: (context, _) => Container(
        width: width,
        height: height,
        decoration: BoxDecoration(
          color: Color.lerp(_dim, _light, pulse.value),
          borderRadius: BorderRadius.circular(radius),
        ),
      ),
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

/// 소식 목록·홈 로딩: 제목 두 줄과 카드 격자(실제 격자와 같은 열 수·간격).
class FeedSkeleton extends StatelessWidget {
  final int cards;
  const FeedSkeleton({super.key, this.cards = 6});
  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    return Padding(
      padding: EdgeInsets.only(top: small ? 24 : 40, bottom: 40),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SkeletonBox(width: small ? 120 : 160, height: 10),
          const SizedBox(height: 14),
          SkeletonBox(width: small ? 230 : 320, height: small ? 24 : 30),
          const SizedBox(height: 12),
          SkeletonBox(width: small ? 200 : 300, height: 12),
          SizedBox(height: small ? 28 : 40),
          LayoutBuilder(
            builder: (context, c) {
              final count = small ? 2 : 3;
              final gap = small ? 15.0 : 24.0;
              final width = (c.maxWidth - gap * (count - 1)) / count;
              return Wrap(
                spacing: gap,
                runSpacing: 30,
                children: [
                  for (var i = 0; i < cards; i++)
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
