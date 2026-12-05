import 'package:material_ui/material_ui.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../app/app_context.dart';
import '../data/models.dart';
import 'icons.dart';
import 'maintenance.dart';

abstract final class Palette {
  static const ink = Color(0xff302c24),
      sub = Color(0xff605b51),
      line = Color(0xffe4e0d7);
  static const paper = Color(0xffffffff), background = Color(0xfff8f7f3);
  static const accent = Color(0xff725215), soft = Color(0xfffff3d1);
  static const lemon = Color(0xffffdf32), navy = Color(0xff222952);
  static const butter = Color(0xfffae7a8), marigold = Color(0xfff4c64e);
  static const deadlineTint = Color(0xfff5c958), mist = Color(0xfff9f8f3);
  static const green = Color(0xff2d6950), greenBackground = Color(0xffeaf4ec);
  static const red = Color(0xffad493b), focus = Color(0xff3c3528);
}

ThemeData appTheme() => ThemeData(
  pageTransitionsTheme: PageTransitionsTheme(
    builders: {
      for (final platform in TargetPlatform.values)
        platform: const _NoPageTransitions(),
    },
  ),
  useMaterial3: false,
  fontFamily: 'sans-serif',
  scaffoldBackgroundColor: Palette.paper,
  colorScheme: const ColorScheme.light(
    primary: Palette.accent,
    secondary: Palette.green,
    surface: Palette.paper,
    onSurface: Palette.ink,
    error: Palette.red,
  ),
  textTheme: const TextTheme(
    bodyMedium: TextStyle(fontSize: 14, height: 1.6, color: Palette.ink),
    bodySmall: TextStyle(fontSize: 12, height: 1.7, color: Palette.sub),
  ),
  dividerColor: Palette.line,
  visualDensity: VisualDensity.standard,
  dialogTheme: const DialogThemeData(
    backgroundColor: Palette.paper,
    elevation: 0,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.all(Radius.circular(17)),
    ),
  ),
  inputDecorationTheme: InputDecorationTheme(
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
    border: OutlineInputBorder(
      borderRadius: BorderRadius.circular(9),
      borderSide: const BorderSide(color: Palette.line),
    ),
    enabledBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(9),
      borderSide: const BorderSide(color: Palette.line),
    ),
    focusedBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(9),
      borderSide: const BorderSide(color: Palette.focus, width: 2),
    ),
  ),
);

class _NoPageTransitions extends PageTransitionsBuilder {
  const _NoPageTransitions();
  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) => child;
}

bool mobile(BuildContext c) => MediaQuery.sizeOf(c).width <= 760;
bool reducedMotion(BuildContext c) => MediaQuery.disableAnimationsOf(c);

/// 본문 좌우 여백. 화면 아래 고정 줄도 같은 값을 써서 본문과 가장자리를 맞춘다.
double pageGutter(BuildContext c) =>
    mobile(c) ? (MediaQuery.sizeOf(c).width <= 370 ? 17 : 22) : 32;

/// 상세 상자의 가장자리에서 안쪽 글자까지 거리. 테두리가 있으면 1px을 빼서 넣는다.
double boxInset(BuildContext c) => mobile(c) ? 18 : 22;
TextStyle type(
  double size, {
  Color? color,
  FontWeight weight = FontWeight.w400,
  double height = 1.6,
  double spacing = 0,
}) => TextStyle(
  fontFamily: 'sans-serif',
  fontSize: size,
  fontWeight: weight,
  height: height,
  color: color ?? Palette.ink,
  letterSpacing: spacing,
);

class UiIcon extends StatelessWidget {
  final String name;
  final double size, strokeWidth;
  final Color? color;
  const UiIcon(
    this.name, {
    super.key,
    this.size = 20,
    this.strokeWidth = 1.7,
    this.color,
  });
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: SvgPicture.string(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${_hex(color ?? Palette.ink)}" stroke-width="$strokeWidth" stroke-linecap="round" stroke-linejoin="round"><path d="${iconPaths[name] ?? iconPaths['info']}"/></svg>',
      width: size,
      height: size,
    ),
  );
  String _hex(Color value) =>
      '#${value.toARGB32().toRadixString(16).substring(2)}';
}

class ButtonFocusScope extends InheritedNotifier<ValueNotifier<bool>> {
  const ButtonFocusScope({
    super.key,
    required super.notifier,
    required super.child,
  });

  static bool keyboardInputOf(BuildContext context) =>
      context
          .dependOnInheritedWidgetOfExactType<ButtonFocusScope>()
          ?.notifier
          ?.value ??
      true;
}

class Pressable extends StatefulWidget {
  final Widget child;
  final VoidCallback? onTap;
  final BorderRadius borderRadius;
  final bool? selected;
  final String? label;
  final Color? hoverColor;
  // 상세를 여는 요소의 이름('card:공지id'처럼 한 화면 안에서 겹치지 않게). 그 상세에서 뒤로 돌아오면 이 요소로 초점을 돌려준다.
  final String? returnTag;
  const Pressable({
    super.key,
    required this.child,
    this.onTap,
    this.selected,
    this.label,
    this.borderRadius = const BorderRadius.all(Radius.circular(9)),
    this.hoverColor,
    this.returnTag,
  });
  @override
  State<Pressable> createState() => _PressableState();
}

class _PressableState extends State<Pressable> {
  final focusNode = FocusNode();
  bool hover = false, pressed = false;
  @override
  void initState() {
    super.initState();
    focusNode.addListener(_focusChanged);
  }

  void _focusChanged() => setState(() {});

  @override
  void dispose() {
    focusNode.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final duration = Duration(milliseconds: reducedMotion(context) ? 0 : 180);
    final tag = widget.returnTag,
        env = tag == null ? null : AppContext.maybeOf(context);
    void tap() {
      if (tag != null) env?.markReturn(tag);
      widget.onTap?.call();
    }

    final activate = CallbackAction<Intent>(
      onInvoke: (_) {
        tap();
        return null;
      },
    );
    return Semantics(
      button: true,
      enabled: widget.onTap != null,
      selected: widget.selected,
      label: widget.label,
      child: FocusableActionDetector(
        focusNode: focusNode,
        autofocus: tag != null && env?.returnFocus == tag,
        enabled: widget.onTap != null,
        mouseCursor: widget.onTap == null
            ? SystemMouseCursors.basic
            : SystemMouseCursors.click,
        onShowHoverHighlight: (v) => setState(() => hover = v),
        actions: {ActivateIntent: activate, ButtonActivateIntent: activate},
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: widget.onTap == null
              ? null
              : () {
                  focusNode.requestFocus();
                  tap();
                },
          onTapDown: widget.onTap == null
              ? null
              : (_) => setState(() => pressed = true),
          onTapUp: (_) => setState(() => pressed = false),
          onTapCancel: () => setState(() => pressed = false),
          child: AnimatedScale(
            scale: pressed ? .97 : 1,
            duration: duration,
            child: AnimatedContainer(
              duration: duration,
              foregroundDecoration: BoxDecoration(
                borderRadius: widget.borderRadius,
                border: Border.all(
                  color:
                      focusNode.hasPrimaryFocus &&
                          ButtonFocusScope.keyboardInputOf(context)
                      ? Palette.accent
                      : Colors.transparent,
                  width: 2,
                ),
              ),
              decoration: BoxDecoration(
                borderRadius: widget.borderRadius,
                color: hover ? widget.hoverColor : null,
              ),
              child: widget.child,
            ),
          ),
        ),
      ),
    );
  }
}

class UiButton extends StatelessWidget {
  final String label;
  final VoidCallback? onTap;
  final bool primary, green, quiet, leftAligned, iconFirst;
  // 켜고 끄는 단추만 true/false를 준다. 없으면(null) 일반 단추로 읽혀 '선택 안 됨'이 붙지 않는다.
  final bool? selected;
  final String? icon, hint, returnTag;
  // 보이는 글자만으로 대상을 알 수 없을 때('파일 열기') 화면 읽기에 대신 들려줄 이름.
  final String? semanticLabel;
  final BorderRadius radius;
  const UiButton(
    this.label, {
    super.key,
    this.onTap,
    this.semanticLabel,
    this.primary = false,
    this.green = false,
    this.quiet = false,
    this.selected,
    this.leftAligned = false,
    this.hint,
    this.radius = const BorderRadius.all(Radius.circular(9)),
    this.icon,
    this.iconFirst = false,
    this.returnTag,
  });
  @override
  Widget build(BuildContext context) {
    final on = selected == true;
    final color = primary
        ? (onTap == null
              ? Palette.sub
              : green
              ? Colors.white
              : Palette.ink)
        : quiet
        ? Palette.sub
        : on
        ? (green ? const Color(0xff435b32) : Palette.accent)
        : Palette.ink;
    return Pressable(
      onTap: onTap,
      returnTag: returnTag,
      hoverColor: green ? const Color(0xfff4f6ec) : Palette.soft,
      selected: selected,
      borderRadius: radius,
      child: Container(
        constraints: const BoxConstraints(minHeight: 46),
        // 왼쪽 정렬한 글자 단추는 앞 여백 없이 본문 글자 선에 맞춘다.
        padding: EdgeInsets.fromLTRB(
          quiet ? (leftAligned ? 0 : 6) : 16,
          11,
          quiet ? 6 : 16,
          11,
        ),
        decoration: BoxDecoration(
          color: onTap == null
              ? const Color(0xffe3e3dc)
              : primary
              ? (green ? const Color(0xff3c5f42) : Palette.marigold)
              : on
              ? (green ? const Color(0xfff0f3e5) : Palette.soft)
              : null,
          borderRadius: radius,
          border: quiet || primary || on
              ? null
              : Border.all(color: Palette.line),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          mainAxisAlignment: leftAligned
              ? MainAxisAlignment.start
              : MainAxisAlignment.center,
          children: [
            if (icon != null && iconFirst) ...[
              UiIcon(icon!, size: 16, color: color),
              const SizedBox(width: 6),
            ],
            Flexible(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: leftAligned
                    ? CrossAxisAlignment.start
                    : CrossAxisAlignment.center,
                children: [
                  Text(
                    label,
                    semanticsLabel: semanticLabel,
                    style: type(
                      quiet ? 12 : 13,
                      color: color,
                      weight: primary || on ? FontWeight.w600 : FontWeight.w400,
                    ),
                    textAlign: leftAligned ? TextAlign.start : TextAlign.center,
                  ),
                  if (hint != null)
                    Text(hint!, style: type(11, color: Palette.sub)),
                ],
              ),
            ),
            if (icon != null && !iconFirst) ...[
              const SizedBox(width: 6),
              UiIcon(icon!, size: 16, color: color),
            ],
          ],
        ),
      ),
    );
  }
}

class IconAction extends StatelessWidget {
  final String icon, label;
  final VoidCallback? onTap;
  final Color? color;
  final bool selected;
  final int? count;
  const IconAction(
    this.icon,
    this.label, {
    super.key,
    this.onTap,
    this.color,
    this.selected = false,
    this.count,
  });
  @override
  Widget build(BuildContext context) => Tooltip(
    message: label,
    child: Pressable(
      label: (count ?? 0) > 0 ? '$label $count개' : label,
      selected: selected,
      onTap: onTap,
      hoverColor: Palette.soft,
      child: SizedBox(
        width: 44,
        height: 44,
        child: Stack(
          alignment: Alignment.center,
          children: [
            UiIcon(icon, size: 20, color: color),
            if (count != null)
              Positioned(
                right: 3,
                bottom: 5,
                child: ExcludeSemantics(child: _IconCount(count!)),
              ),
          ],
        ),
      ),
    ),
  );
}

class _IconCount extends StatefulWidget {
  final int count;
  const _IconCount(this.count);

  @override
  State<_IconCount> createState() => _IconCountState();
}

class _IconCountState extends State<_IconCount>
    with SingleTickerProviderStateMixin {
  late final controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 300),
    value: 1,
  );
  late final scale = TweenSequence<double>([
    TweenSequenceItem(
      tween: Tween(
        begin: .65,
        end: 1.32,
      ).chain(CurveTween(curve: Curves.easeOutCubic)),
      weight: 45,
    ),
    TweenSequenceItem(
      tween: Tween(
        begin: 1.32,
        end: 1.0,
      ).chain(CurveTween(curve: Curves.easeInOut)),
      weight: 55,
    ),
  ]).animate(controller);

  @override
  void didUpdateWidget(_IconCount oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.count == widget.count) return;
    if (oldWidget.count == 0 && widget.count == 1 && !reducedMotion(context)) {
      controller.forward(from: 0);
    } else if (controller.isAnimating) {
      controller.value = 1;
    }
  }

  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final count = widget.count;
    if (count == 0) return const SizedBox.shrink();
    final number = Text(
      count > 99 ? '99+' : '$count',
      textScaler: TextScaler.noScaling,
      style:
          type(
            count > 9 ? 10 : 12,
            color: const Color(0xffba4623),
            weight: FontWeight.w800,
            height: 1,
          ).copyWith(
            shadows: const [Shadow(color: Color(0x88ff8753), blurRadius: 5)],
          ),
    );
    return reducedMotion(context)
        ? number
        : ScaleTransition(scale: scale, child: number);
  }
}

class PageWidth extends StatelessWidget {
  final Widget child;
  final double? maxWidth;
  final EdgeInsets? padding;
  const PageWidth({
    super.key,
    required this.child,
    this.maxWidth,
    this.padding,
  });
  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: BoxConstraints(
        maxWidth:
            maxWidth ??
            (MediaQuery.sizeOf(context).width >= 1600 ? 1260 : 1160),
      ),
      child: Padding(
        padding:
            padding ?? EdgeInsets.symmetric(horizontal: pageGutter(context)),
        child: child,
      ),
    ),
  );
}

class DetailSection extends StatelessWidget {
  final String title;
  final List<Widget> children;
  final bool highlight;
  const DetailSection(
    this.title, {
    super.key,
    required this.children,
    this.highlight = false,
  });

  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    margin: const EdgeInsets.only(top: 16),
    padding: EdgeInsets.all(boxInset(context) - 1),
    decoration: BoxDecoration(
      color: Palette.paper,
      border: Border.all(color: highlight ? Palette.marigold : Palette.line),
      borderRadius: BorderRadius.circular(14),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            if (highlight) ...[
              const UiIcon('bell', size: 19, color: Palette.accent),
              const SizedBox(width: 8),
            ],
            Expanded(
              child: Semantics(
                header: true,
                child: Text(
                  title,
                  style: type(18, weight: FontWeight.w700, spacing: -.4),
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        ...children,
      ],
    ),
  );
}

class SectionHeading extends StatelessWidget {
  final String title;
  final bool prominent;
  final String? description, action;
  final VoidCallback? onTap;
  const SectionHeading(
    this.title, {
    super.key,
    this.description,
    this.prominent = false,
    this.action,
    this.onTap,
  });
  @override
  Widget build(BuildContext context) {
    // 글자가 크면(200% 등) 옆 단추가 제목 폭을 좁혀 '우리 동 / 네 소식'처럼 낱말 중간에서 끊기므로 단추를 제목 아래로 내린다.
    final stacked =
        action != null && MediaQuery.textScalerOf(context).scale(16) > 21;
    final heading = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // 화면 읽기가 구역 제목 단위로 건너뛸 수 있게 한다.
        Semantics(
          header: true,
          child: Text(
            title,
            style: type(
              prominent
                  ? (mobile(context) ? 24 : 29)
                  : mobile(context)
                  ? 18
                  : 21,
              color: Palette.ink,
              height: prominent ? 1.3 : 1.6,
              weight: prominent ? FontWeight.w700 : FontWeight.w600,
              spacing: -.7,
            ),
          ),
        ),
        if (description != null) ...[
          const SizedBox(height: 4),
          Text(description!, style: type(12, color: Palette.sub)),
        ],
      ],
    );
    final button = action == null
        ? null
        : UiButton(
            action!,
            quiet: true,
            leftAligned: stacked,
            onTap: onTap,
            icon: 'chevron',
          );
    return Padding(
      padding: const EdgeInsets.only(bottom: 18),
      child: stacked
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [heading, button!],
            )
          : Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(child: heading),
                ?button,
              ],
            ),
    );
  }
}

/// 홈 첫 줄의 큰 제목. 로딩 자리 표시(FeedSkeleton)가 같은 위젯을 보이지 않게 두어 높이를 맞춘다.
SectionHeading homeHeading(
  Preferences settings, {
  VoidCallback? onTap,
}) => SectionHeading(
  '우리 동네 소식',
  prominent: true,
  description: settings.interests.isEmpty
      ? null
      : '${settings.interests.map((c) => categories[c]).join(' · ')} 소식부터 모았어요.',
  action: '관심 분야 바꾸기',
  onTap: onTap,
);

class EmptyPanel extends StatelessWidget {
  final String title, message, action;
  final VoidCallback? onTap;
  const EmptyPanel(
    this.title,
    this.message, {
    super.key,
    this.action = '소식 둘러보기',
    this.onTap,
  });
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.symmetric(vertical: 48, horizontal: 20),
    decoration: BoxDecoration(
      color: Palette.background,
      borderRadius: BorderRadius.circular(12),
    ),
    child: Column(
      children: [
        const UiIcon('info', size: 34, color: Palette.sub),
        const SizedBox(height: 16),
        Text(
          title,
          style: type(17, weight: FontWeight.w600),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 8),
        Text(
          message,
          style: type(13, color: Palette.sub),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 20),
        if (onTap != null) UiButton(action, primary: true, onTap: onTap),
      ],
    ),
  );
}

class NoticeBadge extends StatelessWidget {
  final Notice notice;
  // 판정된 지난 소식이면 상태 대신 '지난 소식'을 보인다(진행 일정·신청 기간이 모두 끝남).
  final bool past;
  const NoticeBadge(this.notice, {super.key, this.past = false});
  @override
  Widget build(BuildContext context) {
    final day = AppContext.of(context).state.day;
    // '행사 취소'가 '지난 소식'에 덮이지 않게 취소를 먼저 본다.
    final past = this.past && !notice.cancelled;
    final days = notice.daysLeft(day);
    final urgent = !past && days != null && days <= 3 && notice.isOpen(day);
    final color = past
        ? Palette.sub
        : notice.cancelled
        ? Palette.red
        : notice.uncertain || urgent
        ? Palette.accent
        : notice.isOpen(day)
        ? Palette.green
        : Palette.sub;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: urgent ? Palette.butter : color.withValues(alpha: .08),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        past ? '지난 소식' : notice.status(day),
        style: type(
          11,
          color: color,
          weight: urgent ? FontWeight.w700 : FontWeight.w500,
        ),
      ),
    );
  }
}

class SaveButton extends StatefulWidget {
  final Notice notice;
  // 글자를 붙인 단추. 머리글의 '관심정보'(아이콘만, 목록 열기)와 구분한다.
  final bool labeled;
  const SaveButton(this.notice, {super.key, this.labeled = false});
  @override
  State<SaveButton> createState() => _SaveButtonState();
}

class _SaveButtonState extends State<SaveButton>
    with SingleTickerProviderStateMixin {
  late final AnimationController controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 300),
  );
  late final Animation<double> scale = TweenSequence<double>([
    TweenSequenceItem(tween: Tween(begin: .8, end: 1.22), weight: 50),
    TweenSequenceItem(tween: Tween(begin: 1.22, end: 1.0), weight: 50),
  ]).animate(controller);
  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context),
        active = env.state.saved.containsKey(widget.notice.id),
        tint = active ? Palette.accent : Palette.ink;
    Widget pop(Widget child) => AnimatedBuilder(
      animation: controller,
      builder: (_, child) => Transform.scale(
        scale: controller.isAnimating ? scale.value : 1,
        child: child,
      ),
      child: child,
    );
    return Tooltip(
      message: active ? '관심정보에서 해제' : '관심정보에 저장',
      child: Pressable(
        label: active ? '관심정보 저장됨, 해제' : '관심정보에 저장',
        selected: active,
        onTap: () {
          final added = env.state.toggleSaved(widget.notice);
          if (added && !reducedMotion(context)) controller.forward(from: 0);
          // 브라우저에 저장하지 못했으면 성공처럼 알리지 않는다(새로고침하면 달라진다).
          env.toast(
            !env.state.savedWriteFailed
                ? (added ? '관심정보에 저장했어요.' : '관심정보에서 해제했어요.')
                : added
                ? '관심정보에 담았지만 이 브라우저에 저장하지 못했어요. 새로고침하면 사라져요.'
                : '관심정보에서 뺐지만 이 브라우저에 반영하지 못했어요. 새로고침하면 다시 보일 수 있어요.',
          );
        },
        hoverColor: Palette.soft,
        borderRadius: BorderRadius.circular(30),
        child: widget.labeled
            ? Container(
                height: 44,
                padding: const EdgeInsets.symmetric(horizontal: 12),
                decoration: BoxDecoration(
                  color: active ? Palette.soft : null,
                  border: Border.all(color: Palette.line),
                  borderRadius: BorderRadius.circular(30),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    pop(UiIcon('bookmark', size: 16, color: tint)),
                    const SizedBox(width: 6),
                    // 화면 읽기 이름은 위 label 하나로 둔다.
                    ExcludeSemantics(
                      child: Text(
                        active ? '저장됨' : '저장',
                        style: type(
                          13,
                          color: tint,
                          weight: active ? FontWeight.w600 : FontWeight.w400,
                        ),
                      ),
                    ),
                  ],
                ),
              )
            : SizedBox(
                width: 44,
                height: 44,
                child: Center(
                  child: pop(
                    Container(
                      width: 32,
                      height: 32,
                      decoration: BoxDecoration(
                        color: active
                            ? Palette.soft
                            : Colors.white.withValues(alpha: .94),
                        shape: BoxShape.circle,
                        border: Border.all(color: Palette.line),
                      ),
                      child: Center(
                        child: UiIcon('bookmark', size: 16, color: tint),
                      ),
                    ),
                  ),
                ),
              ),
      ),
    );
  }
}

TextStyle noticeCardTitleStyle(BuildContext context) => type(
  mobile(context) ? 14 : 15,
  weight: FontWeight.w600,
  height: 1.55,
  spacing: -.45,
);

class NoticeCard extends StatefulWidget {
  final Notice notice;
  // 지금 고른·검색한 읍면동(여러 지역 공지에서 그 읍면동을 먼저 보인다).
  final String? focus;
  // 홈 미리보기: 좁은 화면에서 대상·일정·비용 글을 2줄로 줄인다(화면 읽기와 상세에는 전체 글이 남는다).
  final bool clamp;
  // 이 카드가 목록에 든 이유(검색 일치 위치·내 관심순 이유). 없으면 줄을 만들지 않는다.
  final String? note;
  const NoticeCard(
    this.notice, {
    super.key,
    this.focus,
    this.clamp = false,
    this.note,
  });
  @override
  State<NoticeCard> createState() => _NoticeCardState();
}

class _NoticeCardState extends State<NoticeCard> {
  bool hover = false;
  @override
  Widget build(BuildContext context) {
    final n = widget.notice,
        env = AppContext.of(context),
        small = mobile(context),
            // 시제품 포스터가 없으면 시민 공지의 분류 그림을 쓴다. 분류 그림은 공지 원본 이미지가 아니라 밖에 표시한다.
            image =
            n.poster ?? n.illustration?.asset,
        hasPoster = image != null;
    final open = () => env.go('/detail', {
      'id': n.id,
      if (n.snapshotId != null) 'snapshot_id': n.snapshotId!,
    });
    final deadline = n.cancelled || n.uncertain ? null : dateOnly(n.deadline);
    final lines = widget.clamp && small ? 2 : null;
    final cut = lines == null ? null : TextOverflow.ellipsis;
    final copy = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '${n.agency} · ${n.districtLabelFor(widget.focus)}',
          style: type(small ? 10 : 11, color: Palette.sub),
        ),
        const SizedBox(height: 6),
        ConstrainedBox(
          constraints: BoxConstraints(
            minHeight:
                MediaQuery.textScalerOf(context).scale(small ? 14 : 15) *
                1.55 *
                2,
          ),
          child: Text(n.title, style: noticeCardTitleStyle(context)),
        ),
        const SizedBox(height: 9),
        Wrap(
          spacing: 7,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            NoticeBadge(n, past: env.state.ended(n)),
            // 날짜가 신청 마감인지 진행 일정인지 글자로 밝힌다(신청 기간의 용도가 있으면 그 이름).
            if (deadline != null)
              Text(
                '${n.dueLabel} ${deadline.month}월 ${deadline.day}일',
                style: type(11, weight: FontWeight.w600, color: Palette.ink),
              ),
          ],
        ),
        // 있을 때만 붙는 줄(관련 분야·목록에 든 이유)은 제목·상태 줄 아래에 둔다.
        // 위에 두면 같은 줄의 옆 카드와 제목·상태 높이가 어긋난다.
        if (n.otherCategories.isNotEmpty || widget.note != null)
          const SizedBox(height: 6),
        if (n.otherCategories.isNotEmpty)
          Text(
            '관련 분야: ${n.allCategories.map((c) => categories[c] ?? c).join(', ')}',
            style: type(small ? 10 : 11, color: Palette.sub),
          ),
        if (widget.note != null)
          Text(
            widget.note!,
            style: type(small ? 10 : 11, color: Palette.green),
          ),
        const SizedBox(height: 8),
        // 분류 그림은 장식이라 신청 대상은 그대로 보여 준다(시제품 포스터 카드만 생략).
        if (n.poster == null) ...[
          Text(
            n.target,
            maxLines: lines,
            overflow: cut,
            style: type(12, color: Palette.sub),
          ),
          const SizedBox(height: 8),
        ],
        Wrap(
          spacing: 7,
          runSpacing: 4,
          children: [
            Text(
              n.scheduleText == null
                  ? dateRange(n.start, n.end)
                  : '진행 일정 ${n.scheduleText}',
              maxLines: lines,
              overflow: cut,
              style: type(small ? 10 : 12, color: Palette.sub),
            ),
            Text(
              n.costLabel,
              maxLines: lines,
              overflow: cut,
              style: type(11, color: Palette.sub),
            ),
          ],
        ),
      ],
    );
    return MouseRegion(
      onEnter: (_) => setState(() => hover = true),
      onExit: (_) => setState(() => hover = false),
      child: Pressable(
        onTap: open,
        returnTag: 'card:${n.id}',
        label: '${n.title}, 상세 보기',
        hoverColor: Palette.mist,
        child: hasPoster
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Stack(
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(small ? 9 : 12),
                        child: AspectRatio(
                          aspectRatio: 4 / 3,
                          child: AnimatedScale(
                            scale: hover && !reducedMotion(context) ? 1.035 : 1,
                            duration: Duration(
                              milliseconds: reducedMotion(context) ? 0 : 300,
                            ),
                            curve: const Cubic(.2, .8, .2, 1),
                            child: SvgPicture.asset(
                              'assets/posters/$image',
                              fit: BoxFit.cover,
                              excludeFromSemantics: n.poster == null,
                              errorBuilder: (_, __, ___) => const ColoredBox(
                                color: Palette.background,
                                child: Center(child: Text('포스터를 불러오지 못했어요.')),
                              ),
                            ),
                          ),
                        ),
                      ),
                      Positioned(top: 6, right: 6, child: SaveButton(n)),
                    ],
                  ),
                  // 분류 그림 고지는 그림 밖 별도 줄에 둔다(큰 글자에서도 그림·저장 버튼을 가리지 않게).
                  if (n.poster == null && n.illustration != null) ...[
                    const SizedBox(height: 7),
                    IllustrationTag(n.illustration!.label),
                    const SizedBox(height: 6),
                  ] else
                    const SizedBox(height: 13),
                  copy,
                ],
              )
            : Container(
                constraints: const BoxConstraints(minHeight: 230),
                padding: EdgeInsets.all(small ? 14 : 21),
                decoration: BoxDecoration(
                  border: Border.all(color: Palette.line),
                  borderRadius: BorderRadius.circular(small ? 9 : 12),
                ),
                child: Stack(
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 32),
                      child: copy,
                    ),
                    Align(
                      alignment: Alignment.topLeft,
                      child: Padding(
                        padding: const EdgeInsets.only(right: 35),
                        child: Text(
                          categories[n.category] ?? '공개 정보',
                          style: type(11, color: Palette.sub),
                        ),
                      ),
                    ),
                    Positioned(top: -10, right: -10, child: SaveButton(n)),
                  ],
                ),
              ),
      ),
    );
  }
}

/// 분류 그림 표시. 실제 행사 사진·포스터로 오해하지 않도록 그림 아래 별도 줄에 읽을 수 있는 크기로 둔다.
/// 모든 카드 경로(홈·목록·검색·저장)에 같이 붙고, 좁은 카드에서는 잘리지 않고 줄을 바꾼다.
class IllustrationTag extends StatelessWidget {
  final String label;
  const IllustrationTag(this.label, {super.key});
  @override
  Widget build(BuildContext context) => Text(
    '분류 그림 · 공지 원본 아님',
    semanticsLabel: '분류 그림, $label. 공지 원본 이미지가 아니에요.',
    // 흰 배경 대비 4.5:1 이상(본문 글자색).
    style: type(11, color: Palette.ink, height: 1.4),
  );
}

class NoticeGrid extends StatefulWidget {
  final List<Notice> notices;
  final bool home;
  // step이 있으면 처음 step개만 만들고 '더 보기'로 늘린다(수백 건을 한 번에 그리지 않게).
  // 조건이 바뀌면 부르는 쪽이 key를 바꿔 처음부터 다시 보인다.
  final int? step;
  // 같은 memory 값이면 '더 보기'로 펼친 건수를 앱 실행 동안 기억한다.
  final String? memory;
  // 지금 고른·검색한 읍면동. 카드가 여러 지역 공지에서 이 읍면동을 먼저 보인다.
  final String? focus;
  // 홈 미리보기 카드([NoticeCard.clamp]).
  final bool clamp;
  // 카드마다 덧붙일 한 줄(NoticeCard.note).
  final String? Function(Notice)? note;
  const NoticeGrid(
    this.notices, {
    super.key,
    this.home = false,
    this.step,
    this.memory,
    this.focus,
    this.clamp = false,
    this.note,
  });
  @override
  State<NoticeGrid> createState() => _NoticeGridState();
}

class _NoticeGridState extends State<NoticeGrid> {
  static final _shown = <String, int>{};
  late int shown =
      _shown[widget.memory] ?? widget.step ?? widget.notices.length;
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      // 글자가 크면(200% 등) 좁은 열에서 제목·기관이 낱말마다 끊기므로 열을 줄인다(휴대폰 1열, 넓은 화면 2열).
      final large = MediaQuery.textScalerOf(context).scale(16) > 21;
      final count = mobile(context)
          ? (large ? 1 : 2)
          : large
          ? 2
          : widget.home
          ? 4
          : 3;
      final gap = mobile(context)
          ? (MediaQuery.sizeOf(context).width <= 370 ? 12.0 : 15.0)
          : widget.home
          ? 20.0
          : 24.0;
      final width = (c.maxWidth - gap * (count - 1)) / count;
      final visible = widget.step == null
          ? widget.notices
          : widget.notices.take(shown).toList();
      final left = widget.notices.length - visible.length;
      return Column(
        children: [
          for (var start = 0; start < visible.length; start += count)
            Padding(
              padding: EdgeInsets.only(
                top: start == 0
                    ? 0
                    : widget.home
                    ? 25
                    : 30,
              ),
              child: IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (
                      var i = start;
                      i < start + count && i < visible.length;
                      i++
                    ) ...[
                      if (i > start) SizedBox(width: gap),
                      SizedBox(
                        width: width,
                        child: NoticeCard(
                          visible[i],
                          key: ValueKey(visible[i].id),
                          focus: widget.focus,
                          clamp: widget.clamp,
                          note: widget.note?.call(visible[i]),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          if (left > 0) ...[
            const SizedBox(height: 28),
            UiButton(
              '더 보기 (남은 $left건)',
              onTap: () => setState(() {
                shown += widget.step!;
                if (widget.memory != null) _shown[widget.memory!] = shown;
              }),
            ),
          ],
        ],
      );
    },
  );
}

class ApiErrorPanel extends StatelessWidget {
  final ApiFailure error;
  final VoidCallback? onRetry, onRefresh;
  // 업데이트 안내의 자동 확인 횟수를 따로 세는 조회 흐름(목록 'feed', 상세 'detail').
  final String flow;
  const ApiErrorPanel(
    this.error, {
    super.key,
    this.onRetry,
    this.onRefresh,
    this.flow = 'feed',
  });
  @override
  // 배포 중 백엔드 재시작(503 MAINTENANCE)은 오류가 아니라 업데이트 안내로 보이고 스스로 다시 불러온다.
  Widget build(BuildContext context) => error.code == 'MAINTENANCE'
      // 새 실패마다 새 카운트다운을 시작한다(같은 화면 위치라도 상태를 다시 만든다).
      ? MaintenancePanel(
          key: ObjectKey(error),
          onRetry: onRetry ?? onRefresh,
          flow: flow,
        )
      : Container(
          width: double.infinity,
          padding: const EdgeInsets.all(26),
          decoration: BoxDecoration(
            color: Palette.background,
            borderRadius: BorderRadius.circular(12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                error.code == 'PUBLIC_DATA_NOT_READY'
                    ? '공개 자료를 준비하고 있어요.'
                    : error.code == 'SNAPSHOT_RETIRED'
                    ? '새로운 공개본이 있어요.'
                    : error.code.startsWith('UNSUPPORTED')
                    ? '이 정보는 아직 준비 중이에요.'
                    : '자료를 불러오지 못했어요.',
                style: type(20, weight: FontWeight.w600),
              ),
              const SizedBox(height: 10),
              Text(error.message, style: type(13, color: Palette.sub)),
              if (error.currentSnapshotId != null) ...[
                const SizedBox(height: 12),
                Text(
                  '새 공개본: ${error.currentSnapshotId}',
                  style: type(11, color: Palette.sub),
                ),
              ],
              if (error.fieldErrors.isNotEmpty) ...[
                const SizedBox(height: 12),
                Text(
                  factText(error.fieldErrors),
                  style: type(12, color: Palette.red),
                ),
              ],
              if (error.requestId != null) ...[
                const SizedBox(height: 8),
                SelectableText(
                  '문의 번호: ${error.requestId}',
                  style: type(11, color: Palette.sub),
                ),
              ],
              // 교체된 공개본(409)과 없는 공개본(404) 모두 목록을 새로 받아 현재 공개본으로 연다.
              if ((error.code == 'SNAPSHOT_RETIRED' ||
                      error.code == 'SNAPSHOT_NOT_FOUND') &&
                  onRefresh != null) ...[
                const SizedBox(height: 18),
                UiButton('새 공개본으로 다시 보기', primary: true, onTap: onRefresh),
              ],
              if (error.retryable && onRetry != null) ...[
                const SizedBox(height: 18),
                UiButton('다시 시도', primary: true, onTap: onRetry),
              ],
            ],
          ),
        );
}
