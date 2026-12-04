import 'dart:async';
import 'dart:math' as math;

import 'package:flutter_svg/flutter_svg.dart';
import 'package:material_ui/material_ui.dart';

import 'ui.dart';

/// 배포 중 백엔드를 다시 띄우는 동안 시민 API가 주는 `503 MAINTENANCE`의 안내.
/// 스스로 다시 불러오되, 자동 확인이 실패로 이어질수록(점검이 길어지면) 간격을 10초부터 1.5배씩 최대 60초로 늘리고
/// ±10% 흔들어 열린 탭들이 한꺼번에 요청하지 않게 한다. 자동 확인 12번 뒤에는 멈추고 단추만 남긴다.
/// 횟수는 조회 흐름([flow]: 목록, 공지·공개본별 상세)마다 실제 자동 확인만 세며, 그 흐름이 성공하면([reset]) 또는
/// 마지막 자동 확인 뒤 2분이 지나면 새로 센다.
/// 그림·문구는 웹 파일을 못 찾을 때 보이는 정적 화면(deploy/noctide/maintenance.html)과 같다.
class MaintenancePanel extends StatefulWidget {
  static const interval = 10, maxAuto = 12;
  // 흐름별로 이어진 자동 확인 횟수와 마지막 자동 확인 시각.
  static final _streaks = <String, int>{};
  static final _lasts = <String, DateTime>{};

  @visibleForTesting
  static int get trackedFlows => _streaks.length;

  /// [flow]의 조회가 성공했을 때 부른다. 흐름을 주지 않으면 모두 지운다(시험용).
  static void reset([String? flow]) {
    if (flow == null) {
      _streaks.clear();
      _lasts.clear();
    } else {
      _streaks.remove(flow);
      _lasts.remove(flow);
    }
  }

  final VoidCallback? onRetry;
  final String flow;
  const MaintenancePanel({super.key, this.onRetry, this.flow = 'feed'});
  @override
  State<MaintenancePanel> createState() => _MaintenancePanelState();
}

class _MaintenancePanelState extends State<MaintenancePanel> {
  late int left;
  late final bool auto;
  Timer? timer;
  bool retried = false;

  @override
  void initState() {
    super.initState();
    final flow = widget.flow;
    // 2분 넘게 자동 확인이 없던 흐름은 모두 지우고, 남는 흐름은 최근 20개까지만 둔다(공지를 많이 열어도 쌓이지 않게).
    final now = DateTime.now();
    final lasts = MaintenancePanel._lasts;
    for (final key in [...lasts.keys])
      if (now.difference(lasts[key]!) > const Duration(minutes: 2))
        MaintenancePanel.reset(key);
    if (lasts.length > 20) {
      final oldest = lasts.keys.toList()
        ..sort((a, b) => lasts[a]!.compareTo(lasts[b]!));
      for (final key in oldest.take(lasts.length - 20))
        MaintenancePanel.reset(key);
    }
    final streak = MaintenancePanel._streaks[flow] ?? 0;
    auto = widget.onRetry != null && streak < MaintenancePanel.maxAuto;
    final base = math.min(
      MaintenancePanel.interval * math.pow(1.5, streak),
      60,
    );
    left = math.max(1, (base * (.9 + math.Random().nextDouble() * .2)).round());
    if (!auto) return;
    timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (left > 1) {
        setState(() => left--);
      } else {
        final flow = widget.flow;
        MaintenancePanel._streaks[flow] =
            (MaintenancePanel._streaks[flow] ?? 0) + 1;
        MaintenancePanel._lasts[flow] = DateTime.now();
        _retry();
      }
    });
  }

  // 자동·수동 재시도가 겹쳐도 한 번만 부른다(화면이 바뀌기 전 중복 요청 방지).
  void _retry() {
    timer?.cancel();
    if (retried) return;
    retried = true;
    widget.onRetry!();
  }

  @override
  void dispose() {
    timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    final art = ExcludeSemantics(
      child: ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: ColoredBox(
          color: Palette.soft,
          child: AspectRatio(
            aspectRatio: 3 / 2,
            child: SvgPicture.string(_scene),
          ),
        ),
      ),
    );
    final text = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          liveRegion: true,
          child: Text(
            '여기:it을 업데이트하고 있어요',
            style: type(small ? 19 : 21, weight: FontWeight.w600, spacing: -.7),
          ),
        ),
        const SizedBox(height: 8),
        Text(
          '동네 소식판을 새로 단장하는 중이에요. 보통 1분 안에 끝나고, 끝나면 자동으로 다시 불러올게요.',
          style: type(13, color: Palette.sub),
        ),
        const SizedBox(height: 18),
        // 한 줄에 다 담기지 않으면(좁은 화면·큰 글자) 단추를 아래로 내린다. 한 줄이면 단추는 오른쪽 끝에 고정한다.
        OverflowBar(
          alignment: MainAxisAlignment.spaceBetween,
          overflowSpacing: 10,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 8,
                  height: 8,
                  decoration: const BoxDecoration(
                    color: Palette.accent,
                    shape: BoxShape.circle,
                  ),
                ),
                const SizedBox(width: 10),
                Flexible(
                  // 1초마다 바뀌는 남은 시간만 화면 읽기에서 뺀다(멈춤·안내 문구는 읽는다).
                  child: widget.onRetry == null || !auto
                      ? Text(
                          widget.onRetry == null
                              ? '잠시 후 다시 시도해주세요.'
                              : '자동 확인을 멈췄어요. 잠시 뒤 다시 확인해주세요.',
                          style: type(12, color: Palette.sub),
                        )
                      : ExcludeSemantics(
                          child: Text(
                            '$left초 뒤 다시 확인해요',
                            style: type(12, color: Palette.sub),
                          ),
                        ),
                ),
              ],
            ),
            if (widget.onRetry != null)
              UiButton('지금 다시 확인', primary: true, onTap: _retry),
          ],
        ),
      ],
    );
    return Container(
      width: double.infinity,
      padding: EdgeInsets.all(small ? 20 : 26),
      decoration: BoxDecoration(
        color: Palette.background,
        borderRadius: BorderRadius.circular(12),
      ),
      child: small
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [art, const SizedBox(height: 20), text],
            )
          : Row(
              children: [
                SizedBox(width: 240, child: art),
                const SizedBox(width: 32),
                Expanded(child: text),
              ],
            ),
    );
  }
}

/// 마을 게시판에 새 소식지를 붙이는 그림(정적 화면과 같은 장면, 움직임 없음).
const _scene = '''
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 240">
<ellipse cx="180" cy="214" rx="122" ry="9" fill="#f6dccb"/>
<rect x="112" y="150" width="11" height="64" rx="3" fill="#24543f"/>
<rect x="237" y="150" width="11" height="64" rx="3" fill="#24543f"/>
<path d="M78 52 180 20l102 32z" fill="#ee663b"/>
<rect x="88" y="50" width="184" height="112" rx="8" fill="#2d6950"/>
<rect x="97" y="59" width="166" height="94" rx="5" fill="#357a5d"/>
<g transform="rotate(-4 140 104)">
<rect x="112" y="70" width="58" height="70" rx="3" fill="#ffffff"/>
<rect x="121" y="84" width="40" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="121" y="96" width="32" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="121" y="108" width="38" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="121" y="120" width="24" height="5" rx="2.5" fill="#e9eae5"/>
<circle cx="141" cy="74" r="4" fill="#24543f"/>
</g>
<g transform="rotate(-2 226 76)">
<rect x="196" y="72" width="60" height="74" rx="3" fill="#ffffff"/>
<rect x="196" y="72" width="60" height="14" rx="3" fill="#ee663b"/>
<rect x="196" y="80" width="60" height="6" fill="#ee663b"/>
<rect x="205" y="96" width="42" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="205" y="108" width="34" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="205" y="120" width="40" height="5" rx="2.5" fill="#e9eae5"/>
<rect x="205" y="132" width="22" height="5" rx="2.5" fill="#e9eae5"/>
<circle cx="226" cy="76" r="4.5" fill="#242724"/>
</g>
</svg>
''';
