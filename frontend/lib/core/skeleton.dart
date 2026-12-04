import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../app/app_context.dart';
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
/// 홈: 큰 제목(과 관심 분야 설명)·일정표 블록(머리줄·링크 줄·요일 띠 상자·공지 3줄·링크)·'달라진 소식' 상자·구역 제목과 4열 격자.
/// 목록: 결과 건수 줄과 3열 격자. 좁은 화면은 2열.
/// shortcut: 홈은 운영 자료에서 늘 나오는 일정표, 변경을 확인하는 중인 '달라진 소식', 교육·행사 4열 구역을 따른다.
/// 7일 안 마감이 없어 공개 공지 띠로 바뀌거나, 변경을 받아 '달라진 소식'이 길어지거나, 글자가 커서 요일 띠가 세로 목록이 되면
/// 실제 배치가 달라진다(자료를 받기 전에는 알 수 없다). 그런 경우가 잦아지면 직전 홈 구성을 기억해 따르게 바꾼다.
class FeedSkeleton extends StatelessWidget {
  final bool home;
  const FeedSkeleton({super.key, this.home = false});
  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    // 홈 제목 아래 관심 분야 문구가 있는지(설정에 관심 분야가 있을 때).
    final described =
        home && AppContext.of(context).state.settings.interests.isNotEmpty;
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
            // '우리 동네 소식' 줄: 실제 제목 줄을 보이지 않게 두어 높이를 그대로 잡는다.
            // 관심 분야 설명은 고른 수와 화면 폭에 따라 여러 줄로 꺾이므로 고정 높이로는 맞지 않는다.
            Stack(
              children: [
                Visibility(
                  visible: false,
                  maintainSize: true,
                  maintainAnimation: true,
                  maintainState: true,
                  child: homeHeading(AppContext.of(context).state.settings),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    line(
                      small ? 150 : 190,
                      small ? 22 : 26,
                      small ? 31.2 : 37.7,
                    ),
                    if (described) ...[
                      const SizedBox(height: 4),
                      line(small ? 230 : 300, 11, 19.2),
                    ],
                  ],
                ),
              ],
            ),
            // 일정표 블록. 높이는 home/page.dart의 _DueCalendar와 같게 둔다(시험이 요일 띠 상자 위치를 맞춰 본다).
            LayoutBuilder(
              builder: (context, c) {
                final wide = c.maxWidth >= 820;
                final strip = SkeletonBox(
                  key: const ValueKey('skeleton-due-calendar'),
                  height: small ? 182.2 : 234.2,
                  radius: 14,
                );
                final rows = Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    line(150, 14, 24),
                    const SizedBox(height: 8),
                    for (var i = 0; i < 3; i++) ...[
                      // 좁은 화면은 제목 두 줄, 그 밖에는 한 줄 높이다.
                      SkeletonBox(height: small ? 89.6 : 82, radius: 12),
                      const SizedBox(height: 8),
                    ],
                    line(170, 11, 46),
                    line(small ? 290 : 330, 10, small ? 35.2 : 17.6),
                  ],
                );
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (wide)
                      line(520, 17, 46)
                    else ...[
                      line(small ? 210 : 240, small ? 15 : 17, small ? 24 : 27),
                      line(small ? 280 : 320, small ? 15 : 17, small ? 24 : 27),
                      line(90, 11, 46),
                    ],
                    const SizedBox(height: 4),
                    if (wide)
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(child: strip),
                          const SizedBox(width: 24),
                          Expanded(child: rows),
                        ],
                      )
                    else ...[
                      strip,
                      const SizedBox(height: 14),
                      rows,
                    ],
                    // '지난 소식 N건 보기' 줄.
                    SizedBox(
                      height: 46,
                      child: Align(
                        alignment: Alignment.centerRight,
                        child: SkeletonBox(width: 120, height: 11),
                      ),
                    ),
                  ],
                );
              },
            ),
            const SizedBox(height: 32),
            // '달라진 소식' 구역: 목록을 받은 직후의 '변경 내용을 확인하는 중' 높이
            // (안쪽 여백 40, 제목 25.6, 설명 한 줄 17.6(좁은 화면 두 줄), 상태 한 줄 29.2)다.
            SkeletonBox(
              key: const ValueKey('skeleton-changes'),
              height: small ? 134 : 116.4,
              radius: 12,
            ),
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
