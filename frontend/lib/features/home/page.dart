import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../app/app_state.dart';
import '../../core/keep_focus.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/changes.dart' show otherPeriodsLabel, otherPeriodsText;
import '../../data/citizen_detail.dart' show placeLabel;
import '../../data/models.dart';
import '../../core/skeleton.dart';
import '../shorts/page.dart' show shortsParams;

class UnsupportedRegion extends StatelessWidget {
  const UnsupportedRegion({super.key});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    final prototype = env.state.isPrototype;
    return EmptyPanel(
      '${env.state.settings.city} 소식은 준비 중이에요.',
      prototype
          ? '현재 시제품은 안성시 예시 정보를 제공합니다. 다른 지역의 실제 소식으로 표시하지 않아요.'
          : '여기:it은 지금 경기도 안성시 소식만 제공해요. 다른 지역 소식을 안성시 소식으로 바꿔 보여주지 않아요.',
      action: prototype ? '안성시 예시 둘러보기' : '안성시 소식 보기',
      onTap: () {
        env.state.savePreferences(
          env.state.settings.copyWith(
            province: '경기도',
            city: '안성시',
            district: citywide,
          ),
        );
        env.go('/home');
      },
    );
  }
}

class FeedGate extends StatelessWidget {
  final Widget child;
  final bool home;
  // 이 화면이 거르는 동네. 없으면 홈은 관심 동네, 목록은 안성시 전체다.
  final String? district;
  // 장소 실패 안내의 '안성시 전체에서 보기'. 없으면 안성시 전체 목록을 연다(목록은 지금 조건을 지킨 채 넓힌다).
  final VoidCallback? onCitywide;
  const FeedGate({
    super.key,
    required this.child,
    this.home = false,
    this.district,
    this.onCitywide,
  });
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    if (app.settings.city != '안성시') return const UnsupportedRegion();
    // 로딩 중에는 실제 목록 모양의 자리 표시를 보인다(첫 화면 스켈레톤과 이어지게).
    if (app.loading)
      return Skeleton(
        label: '소식을 불러오는 중',
        child: FeedSkeleton(home: home),
      );
    if (app.error != null)
      return ApiErrorPanel(
        app.error!,
        onRetry: () => unawaited(app.reload()),
        onRefresh: () => unawaited(app.reload()),
      );
    // 목록을 받았으면(오류 없음) 목록 흐름의 업데이트 안내 자동 확인 횟수를 새로 센다.
    MaintenancePanel.reset('feed');
    final area = district ?? (home ? app.settings.district : citywide);
    // 장소만 못 받으면 동네로 거른 결과가 비므로 '결과 없음'과 구분해 알린다(시 전체는 그대로 보인다).
    if (area == citywide || !app.placesMissing) return child;
    // 목록은 동네로 거른 결과뿐이라 '0건·결과 없음' 대신 안내만 둔다. 홈은 동네와 무관한 묶음이 있어 남기고 빈 띠만 숨긴다.
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _PlacesMissing(
          area,
          onCitywide ??
              () =>
                  env.go('/list', const NoticeQuery(district: citywide).params),
        ),
        if (home) ...[const SizedBox(height: 20), child],
      ],
    );
  }
}

/// 동네 정보를 다시 받고, 여전히 받지 못했으면 알린다(홈·목록의 장소 실패 안내가 함께 쓴다).
Future<void> retryPlaces(AppContext env) async {
  try {
    await env.state.retryPlaces();
  } catch (_) {
    // 실패하면 아래에서 아직 받지 못했다고 알린다.
  }
  if (env.state.placesMissing) env.toast('동네 정보를 아직 받지 못했어요. 잠시 뒤 다시 시도해주세요.');
}

class _PlacesMissing extends StatelessWidget {
  final String district;
  final VoidCallback onCitywide;
  const _PlacesMissing(this.district, this.onCitywide);
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(18, 14, 12, 14),
      decoration: BoxDecoration(
        color: Palette.soft,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Wrap(
        spacing: 12,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Semantics(
            liveRegion: true,
            child: Text(
              '동네 정보를 받지 못해 $district 소식을 고를 수 없어요. 안성시 전체 소식은 그대로 볼 수 있어요.',
              style: type(13),
            ),
          ),
          UiButton(
            '동네 정보 다시 받기',
            quiet: true,
            icon: 'chevron',
            onTap: () => unawaited(retryPlaces(env)),
          ),
          // 문구대로 안성시 전체 소식으로 바로 간다.
          UiButton(
            '안성시 전체에서 보기',
            quiet: true,
            icon: 'chevron',
            onTap: onCitywide,
          ),
        ],
      ),
    );
  }
}

/// 홈 집계. 공개본·설정(지역·관심)·변경 목록이 바뀌거나 시각이 다음 경계(한국 자정, 명시된 신청 시작·마감 시각)를
/// 넘길 때만 다시 만든다.
typedef _HomeData = ({
  // 선택 지역의 지금 소식(관련순).
  List<Notice> local,
  // 오늘부터 7일 동안 신청 마감이 확인된 공지와 날짜별(오늘~D+6) 목록. 둘 다 목록의 마감 조회와 같은 순서다.
  List<Notice> week,
  List<List<Notice>> days,
  // 가장 가까운 마감일(아직 신청할 수 있는 공지가 있는 날부터). 마감이 없으면 -1.
  int nearest,
  int past,
  List<Map<String, dynamic>> changes,
});

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  /// 집계를 다시 만든 횟수(화면을 다시 그릴 때마다 공지를 다시 훑지 않는지 시험이 확인한다).
  @visibleForTesting
  static int tallies = 0;
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  // 홈을 떠났다 돌아와도 다시 세지 않도록 앱 실행 동안 하나만 둔다.
  static Object? _key;
  static late _HomeData _data;
  // 고른 마감일(공개본, 날짜). 상세에서 돌아와도 그대로이고, 공개본이 바뀌면 가장 가까운 마감일로 돌아간다.
  static (List<Notice>, String)? _picked;

  /// [now]는 한 번 읽은 기준 시각이다(집계 안에서 시계를 다시 읽지 않는다).
  static _HomeData _tally(AppState app, DateTime now) {
    HomePage.tallies++;
    final api = app.mode == 'api';
    final today = api ? DateTime.utc(now.year, now.month, now.day) : app.today;
    // 홈은 관심 분야·확인된 관심 동네를 먼저, 같으면 최신 게시일 순으로 모은다.
    final area = NoticeQuery(district: app.settings.district, sort: 'relevant');
    final local = filterNotices(
      app.currentAt(today),
      app.isPrototype || api ? area : const NoticeQuery(sort: 'relevant'),
      app.settings,
      now,
    );
    // 목록의 마감 조회(due=7d)와 같은 계산이라 요일별 합과 목록 건수가 같다.
    final week = api
        ? filterNotices(local, area.copyWith(due: '7d'), app.settings, now)
        : const <Notice>[];
    // 날짜별 목록은 여기서 한 번만 나눈다(다시 그릴 때마다 훑고 정렬하지 않는다).
    // week가 이미 마감 조회 순서라 그날 마감 조회(due=날짜)와 건수·순서가 같다.
    final days = [for (var i = 0; i < 7; i++) <Notice>[]];
    for (final n in week) days[n.daysLeft(now)!].add(n);
    final open = days.indexWhere((d) => d.any((n) => !n.closed(now)));
    return (
      local: local,
      week: week,
      days: days,
      // 오늘 마감이 모두 끝났으면 다음 마감일이다.
      nearest: open >= 0 ? open : days.indexWhere((d) => d.isNotEmpty),
      // 지난 소식만 보기 목록과 같은 계산으로 센다(같은 공개본·지역·한국 날짜).
      past: api ? app.pastOnly(area.copyWith(past: 'only'), now).length : 0,
      changes: api ? app.changesAt(today) : const [],
    );
  }

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    // 기준 시각은 한 번만 읽는다(읽는 사이에 자정이나 마감 시각을 넘겨도 집계와 화면이 어긋나지 않게).
    final now = app.day;
    final key = (
      app,
      app.items,
      app.settings,
      app.changeAfter(now) ?? app.today,
      app.changes,
    );
    if (key != _key) {
      _data = _tally(app, now);
      _key = key;
    }
    final heading = homeHeading(app.settings, onTap: () => env.go('/settings'));
    if (app.mode == 'api') return _citizen(context, heading, now);
    final local = _data.local;
    if (!app.isPrototype)
      return FeedGate(
        home: true,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            heading,
            const SectionHeading(
              '공개 조회 결과',
              description: '고정 예시 조건의 후보 결과입니다. 시민 전체 목록과 구분해주세요.',
            ),
            NoticeGrid(local, focus: app.settings.district),
          ],
        ),
      );
    final deadlineQuery = NoticeQuery(
      district: app.settings.district,
      period: 'deadline',
      open: true,
      sort: 'deadline',
    );
    final closing = filterNotices(
      app.items,
      deadlineQuery,
      app.settings,
      app.day,
    );
    final features = local
        .where((n) => n.poster != null && !n.cancelled && !n.uncertain)
        .take(4)
        .toList();
    final support = filterNotices(
      local,
      const NoticeQuery(category: 'support', open: true, sort: 'deadline'),
      app.settings,
      app.day,
    ).take(3).toList();
    final changes = local
        .where((n) => n.change != null && !n.cancelled)
        .take(mobile(context) ? 2 : 3)
        .toList();
    final traffic = local
        .where((n) => n.category == 'traffic')
        .take(2)
        .toList();
    return FeedGate(
      home: true,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          heading,
          _HomeNoticeStrip(
            notices: closing,
            showDeadlines: true,
            onOpen: () => env.go('/list', deadlineQuery.params),
          ),
          const SizedBox(height: 32),
          SectionHeading(
            '가까운 곳에서 배우고, 즐겨요',
            description: '교육과 행사에서 새로운 일상을 발견해보세요.',
            action: '전체 보기',
            onTap: () => env.go('/list'),
          ),
          if (features.isNotEmpty)
            NoticeGrid(features, home: true)
          else
            EmptyPanel(
              '선택한 지역의 예시 소식이 없어요.',
              '지역을 안성시 전체로 바꿔보세요.',
              action: '지역 변경',
              onTap: () => unawaited(env.region()),
            ),
          const SizedBox(height: 42),
          LayoutBuilder(
            builder: (context, c) {
              final left = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SectionHeading(
                    '신청 전에 챙겨보세요',
                    description: '대상과 접수 조건을 먼저 확인해요.',
                    action: '더보기',
                    onTap: () => env.go('/list', {
                      'cat': 'support',
                      'open': '1',
                      'sort': 'deadline',
                    }),
                  ),
                  if (support.isEmpty)
                    Text(
                      '현재 조건의 지원사업 예시가 없습니다.',
                      style: type(12, color: Palette.sub),
                    ),
                  for (final n in support) SupportRow(n),
                ],
              );
              final right = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(20),
                    decoration: BoxDecoration(
                      color: Palette.mist,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            const UiIcon(
                              'bell',
                              size: 17,
                              color: Palette.green,
                            ),
                            const SizedBox(width: 8),
                            Semantics(
                              header: true,
                              child: Text(
                                '달라진 소식',
                                style: type(16, weight: FontWeight.w600),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        for (final n in changes) _change(context, n),
                      ],
                    ),
                  ),
                  const SizedBox(height: 12),
                  Text(
                    '신청 자격과 세부 사항은 원문 확인이 필요해요.\n맞춤 정렬이 신청 자격을 보장하지는 않아요.',
                    style: type(11, color: Palette.sub),
                  ),
                ],
              );
              return mobile(context)
                  ? Column(children: [left, const SizedBox(height: 28), right])
                  : Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: left),
                        SizedBox(
                          width: MediaQuery.sizeOf(context).width <= 1020
                              ? 24
                              : 40,
                        ),
                        SizedBox(
                          width: MediaQuery.sizeOf(context).width <= 1020
                              ? 270
                              : 310,
                          child: right,
                        ),
                      ],
                    );
            },
          ),
          const SizedBox(height: 40),
          SectionHeading(
            '이동 전에 확인해요',
            description: '공사 구간과 교통 변경 안내',
            action: '더보기',
            onTap: () => env.go('/list', {'cat': 'traffic'}),
          ),
          _TrafficRows(traffic),
        ],
      ),
    );
  }

  /// 시민 공개 API 홈: 일정표 → 달라진 소식 → 교육·행사 → 공사·교통 → 공개된 소식.
  Widget _citizen(BuildContext context, Widget heading, DateTime now) {
    final env = AppContext.of(context), app = env.state, d = _data;
    final district = app.settings.district;
    final area = NoticeQuery(district: district);
    final today = DateTime.utc(now.year, now.month, now.day);
    final days = [
      for (var i = 0; i < 7; i++)
        today.add(Duration(days: i)).toIso8601String().substring(0, 10),
    ];
    // 고른 날이 이번 7일의 마감일이면 그날, 아니면 가장 가까운 마감일. 마감이 없으면 -1.
    final remembered = identical(_picked?.$1, app.items)
        ? days.indexOf(_picked!.$2)
        : -1;
    final at = remembered >= 0 && d.days[remembered].isNotEmpty
        ? remembered
        : d.nearest;
    // 고른 날의 공지(집계 때 나눠 둔 목록).
    final rows = at < 0 ? const <Notice>[] : d.days[at];
    // 위 구역(일정표의 공지 줄, 마감이 없을 때는 공개 공지 띠)에 나온 공지는 아래 미리보기에서 빼고
    // 다음 공지로 채운다(건수·전체 목록에는 그대로 있다). 띠의 공지가 그 동네의 전부면(3건 이하)
    // 채울 공지가 없으므로 아래가 비지 않게 그대로 둔다.
    final above = at >= 0
        ? rows
        : d.local.length > 3
        ? d.local
        : const <Notice>[];
    final shown = {for (final n in above.take(3)) n.id};
    List<Notice> pick(bool Function(Notice) test, int count) {
      final found = d.local
          .where((n) => !shown.contains(n.id) && test(n))
          .take(count)
          .toList();
      shown.addAll(found.map((n) => n.id));
      return found;
    }

    // 여러 분야 공지는 관련 분야 어느 쪽 구역에도 들 수 있다(분야 탭과 같은 기준, 위에서 나온 공지는 빼므로 한 번만 나온다).
    final learn = pick(
      (n) => n.allCategories.any(const ['education', 'event'].contains),
      4,
    );
    // 이달에 걸친 공사 기간을 막대로 그릴 수 있는 공지를 먼저 보이고, 모자라면 다른 공사·교통 공지로 채운다.
    final limit = mobile(context) ? 2 : 4;
    final traffic = pick(
      (n) =>
          n.allCategories.contains('traffic') &&
          PeriodBar.shows(n.period, today),
      limit,
    );
    traffic.addAll(
      pick((n) => n.allCategories.contains('traffic'), limit - traffic.length),
    );
    final rest = pick((n) => true, 12);
    // 장소를 못 받아 관심 동네의 공지를 고를 수 없는 상태(안내는 FeedGate가 한다).
    final unplaced = district != citywide && app.placesMissing;
    void list(NoticeQuery query) => env.go('/list', query.params);
    return FeedGate(
      home: true,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          heading,
          if (at >= 0)
            _DueCalendar(
              total: d.local.length,
              today: today,
              now: now,
              counts: [for (final day in d.days) day.length],
              selected: at,
              rows: rows,
              focus: district,
              applyingOnly: d.week.every((n) => n.applying),
              onSelect: (i) => setState(() => _picked = (app.items, days[i])),
              onOpenAll: () => list(area),
              onOpenWeek: () => list(area.copyWith(due: '7d')),
              onOpenDay: () => list(area.copyWith(due: days[at])),
              // 공지 줄만 쇼츠형 상세로 연다(아래 구역의 카드는 문서형 상세 그대로).
              // 이번 7일의 마감 공지를 마감 가까운 순으로 넘겨 보고, 누른 공지부터 시작한다.
              onOpenNotice: (n) => env.go(
                '/shorts',
                shortsParams(
                  d.week.map((w) => w.id),
                  at: n.id,
                  snapshot: app.repository.snapshot,
                ),
              ),
            )
          // 장소를 못 받아 동네 공지를 고를 수 없으면 '0건·없어요' 띠 대신 위 안내(FeedGate)만 둔다.
          else if (!unplaced) ...[
            // 확인된 마감이 없으면 일정표 대신 공개 공지 띠를 보인다.
            _HomeNoticeStrip(
              notices: d.local,
              showDeadlines: false,
              // 띠에 보인 순서(내 관심순) 그대로 이어 본다.
              onOpen: () => list(area.copyWith(sort: 'relevant')),
            ),
            const SizedBox(height: 8),
            Text(
              '오늘부터 7일 안에 신청 마감이 확인된 공지는 없어요.',
              style: type(12, color: Palette.sub),
            ),
          ],
          if (d.past > 0)
            Align(
              alignment: Alignment.centerRight,
              child: UiButton(
                '지난 소식 ${d.past}건 보기',
                quiet: true,
                icon: 'chevron',
                onTap: () => list(area.copyWith(past: 'only')),
              ),
            ),
          const SizedBox(height: 32),
          _CitizenChanges(d.changes),
          const SizedBox(height: 32),
          if (learn.isNotEmpty) ...[
            const SectionHeading(
              '가까운 곳에서 배우고, 즐겨요',
              description: '교육과 행사에서 새로운 일상을 발견해보세요.',
            ),
            NoticeGrid(learn, home: true, clamp: true, focus: district),
            Align(
              alignment: Alignment.centerRight,
              child: Wrap(
                children: [
                  for (final c in const ['education', 'event'])
                    UiButton(
                      '${categories[c]!.split('·').first} 보기',
                      quiet: true,
                      icon: 'chevron',
                      onTap: () => list(area.copyWith(category: c)),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 30),
          ],
          if (traffic.isNotEmpty) ...[
            SectionHeading(
              '이동 전에 확인해요',
              description: '공사 구간과 교통 변경 안내',
              action: '공사·교통 더보기',
              onTap: () => list(area.copyWith(category: 'traffic')),
            ),
            _TrafficRows(traffic, today: today),
            const SizedBox(height: 40),
          ],
          // 장소를 못 받아 고를 공지가 없으면 빈 구역의 제목만 남기지 않는다.
          if (!unplaced) ...[
            SectionHeading(
              '공개된 소식',
              description:
                  '공지 원문을 AI로 정리한 내용이에요. 그림은 분류를 나타내는 그림이며 공지 원본 이미지가 아니에요.',
              action: '전체 보기',
              onTap: () => list(area),
            ),
            // 홈은 일부만 보이고 나머지는 목록에서 본다(수백 건을 홈에서 한 번에 그리지 않게).
            NoticeGrid(rest, clamp: true, focus: district),
          ],
        ],
      ),
    );
  }

  Widget _change(BuildContext context, Notice n) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 3),
    child: Pressable(
      returnTag: 'change:${n.id}',
      onTap: () => AppContext.of(context).go('/detail', {'id': n.id}),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${n.change!['kind']} · 예시',
            style: type(10, color: Palette.green),
          ),
          const SizedBox(height: 5),
          Text(n.title, style: type(12, weight: FontWeight.w600)),
          const SizedBox(height: 5),
          _ChangeValues(n.change!['before'], n.change!['after']),
        ],
      ),
    ),
  );
}

/// 공사·교통 행. 넓은 화면은 2열, 좁은 화면은 1열이다.
class _TrafficRows extends StatelessWidget {
  final List<Notice> notices;
  // 오늘(한국 날짜). 주면 이달에 걸친 공사 기간을 막대로 함께 보인다(시민 API 홈).
  final DateTime? today;
  const _TrafficRows(this.notices, {this.today});
  @override
  Widget build(BuildContext context) {
    final day = today;
    final legend =
        day == null || !notices.any((n) => PeriodBar.shows(n.period, day))
        ? null
        : '막대는 ${day.month}월 한 달 가운데 공사 기간이에요. '
              '세로선이 오늘(${day.day}일)이고, 끝이 곧은 쪽은 이달 밖으로 이어져요.';
    return LayoutBuilder(
      builder: (context, c) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 18,
            runSpacing: 12,
            children: [
              for (final n in notices)
                SizedBox(
                  width: mobile(context) ? c.maxWidth : (c.maxWidth - 18) / 2,
                  child: SupportRow(n, traffic: true, today: today),
                ),
            ],
          ),
          // 막대를 읽는 법. 막대와 함께 화면 읽기에서는 뺀다(기간은 각 줄의 글에 있다).
          if (legend != null)
            ExcludeSemantics(
              child: Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(legend, style: type(11, color: Palette.sub)),
              ),
            ),
        ],
      ),
    );
  }
}

/// 공사 기간 막대. 오늘이 든 달 한 달을 눈금으로 삼아 그 달에 걸친 기간을 채운다.
/// 기간은 바로 위 글에 원문 그대로 있으므로 화면 읽기에서는 뺀다.
class PeriodBar extends StatelessWidget {
  final (DateTime, DateTime) period;
  final DateTime today;
  const PeriodBar(this.period, this.today, {super.key});

  /// 이달에 걸친 기간만 그린다.
  static bool shows((DateTime, DateTime)? period, DateTime today) =>
      period != null &&
      !period.$2.isBefore(DateTime.utc(today.year, today.month)) &&
      !period.$1.isAfter(DateTime.utc(today.year, today.month + 1, 0));

  @override
  Widget build(BuildContext context) {
    final first = DateTime.utc(today.year, today.month);
    final last = DateTime.utc(today.year, today.month + 1, 0);
    double at(DateTime d) => d.isBefore(first)
        ? 0
        : d.isAfter(last)
        ? 1
        : (d.day - 1) / (last.day - 1);
    final (start, end) = period;
    Radius edge(bool open) => open ? Radius.zero : const Radius.circular(5);
    return ExcludeSemantics(
      child: LayoutBuilder(
        builder: (context, c) {
          final w = c.maxWidth;
          // 막대를 그릴 폭이 없으면 그리지 않는다(아래 최소 폭 계산이 성립하지 않는다).
          if (w < 12) return const SizedBox.shrink();
          // 하루짜리 공사도 보이게 최소 폭을 둔다.
          final width = (w * (at(end) - at(start))).clamp(6.0, w);
          final left = (w * at(start)).clamp(0.0, w - width);
          final mark = (w * at(today)).clamp(2.0, w - 2);
          return SizedBox(
            height: 20,
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                const Positioned.fill(
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      color: Palette.paper,
                      borderRadius: BorderRadius.all(Radius.circular(5)),
                    ),
                  ),
                ),
                Positioned(
                  left: left,
                  width: width,
                  top: 3,
                  bottom: 3,
                  child: DecoratedBox(
                    key: const ValueKey('period-bar'),
                    decoration: BoxDecoration(
                      color: Palette.green,
                      borderRadius: BorderRadius.horizontal(
                        left: edge(start.isBefore(first)),
                        right: edge(end.isAfter(last)),
                      ),
                    ),
                  ),
                ),
                // 오늘 선은 색에 기대지 않게 흰 테두리를 두른 짙은 선으로 그린다(막대 위에서도 보인다).
                Positioned(
                  left: mark - 2,
                  width: 4,
                  top: -3,
                  bottom: -3,
                  child: const ColoredBox(color: Palette.paper),
                ),
                Positioned(
                  left: mark - 1,
                  width: 2,
                  top: -3,
                  bottom: -3,
                  child: const ColoredBox(
                    key: ValueKey('period-today'),
                    color: Palette.ink,
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

const _weekdays = ['월', '화', '수', '목', '금', '토', '일'];

/// 홈 상단 일정표. 오늘부터 7일 동안 신청 마감이 확인된 공지를 날짜별로 세어 보이고,
/// 고른 날의 공지를 최대 3건 보인다. 건수는 목록의 마감 조회(due)와 같은 계산이다.
class _DueCalendar extends StatelessWidget {
  // 선택 지역의 공개 공지 수.
  final int total;
  // today는 한국 날짜(0시), now는 한국 시각의 지금(신청 종료 여부를 가른다).
  final DateTime today, now;
  final List<int> counts;
  final int selected;
  final List<Notice> rows;
  final String? focus;
  // 이번 7일의 마감이 모두 신청 마감인지. 의견서 제출 같은 다른 용도가 섞이면 머리줄을 '마감'이라 센다.
  final bool applyingOnly;
  final ValueChanged<int> onSelect;
  final VoidCallback onOpenAll, onOpenWeek, onOpenDay;
  final ValueChanged<Notice> onOpenNotice;
  const _DueCalendar({
    required this.total,
    required this.today,
    required this.now,
    required this.counts,
    required this.selected,
    required this.rows,
    required this.focus,
    required this.applyingOnly,
    required this.onSelect,
    required this.onOpenAll,
    required this.onOpenWeek,
    required this.onOpenDay,
    required this.onOpenNotice,
  });

  Widget _day(int i, bool vertical, double bar) {
    final date = today.add(Duration(days: i)), count = counts[i];
    final on = i == selected, weekday = _weekdays[date.weekday - 1];
    final most = counts.reduce((a, b) => a > b ? a : b);
    final box = BoxDecoration(
      color: on ? Palette.soft : null,
      // 고른 날은 색과 함께 테두리로도 구분한다(배경 대비 3:1 이상).
      border: Border.all(
        color: on ? Palette.accent : Colors.transparent,
        width: 1.5,
      ),
      borderRadius: BorderRadius.circular(10),
    );
    final number = Text(
      count == 0 ? '없음' : '$count건',
      style: type(
        12,
        height: 1.4,
        color: count == 0 ? Palette.sub : Palette.ink,
        weight: count == 0 ? FontWeight.w400 : FontWeight.w700,
      ),
    );
    return Pressable(
      key: ValueKey('due-day-$i'),
      // 화면 읽기는 칸 하나를 이름 하나로 읽는다(선택 여부도 이름에 넣어 한 번만 읽는다).
      label:
          '${date.month}월 ${date.day}일 $weekday요일, ${i == 0 ? '오늘, ' : ''}'
          '${count == 0 ? '마감 없음' : '마감 $count건'}${on ? ', 선택됨' : ''}',
      borderRadius: BorderRadius.circular(10),
      onTap: count == 0 ? null : () => onSelect(i),
      child: ExcludeSemantics(
        child: vertical
            ? Container(
                constraints: const BoxConstraints(minHeight: 44),
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 7,
                ),
                decoration: box,
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        '${date.month}월 ${date.day}일($weekday)${i == 0 ? ' · 오늘' : ''}',
                        style: type(
                          14,
                          height: 1.4,
                          weight: on ? FontWeight.w700 : FontWeight.w400,
                        ),
                      ),
                    ),
                    if (on) ...[
                      const UiIcon('check', size: 16, color: Palette.accent),
                      const SizedBox(width: 6),
                    ],
                    number,
                  ],
                ),
              )
            : Container(
                padding: const EdgeInsets.symmetric(vertical: 6),
                decoration: box,
                child: Column(
                  children: [
                    Text(
                      weekday,
                      style: type(12, height: 1.4, color: Palette.sub),
                    ),
                    const SizedBox(height: 2),
                    // 오늘은 채운 동그라미로 표시한다(아래 범례에 글로도 적는다).
                    Container(
                      constraints: const BoxConstraints(
                        minWidth: 32,
                        minHeight: 32,
                      ),
                      alignment: Alignment.center,
                      decoration: i == 0
                          ? const BoxDecoration(
                              color: Palette.ink,
                              shape: BoxShape.circle,
                            )
                          : null,
                      child: Text(
                        '${date.day}',
                        style: type(
                          17,
                          height: 1,
                          weight: FontWeight.w600,
                          color: i == 0 ? Palette.paper : Palette.ink,
                        ),
                      ),
                    ),
                    SizedBox(
                      height: bar + 6,
                      child: count == 0
                          ? null
                          : Align(
                              alignment: Alignment.bottomCenter,
                              // 막대 높이는 그날 건수(가장 많은 날이 가득). 노란 막대는 테두리로 배경과 구분한다.
                              child: Container(
                                width: bar > 60 ? 22 : 16,
                                height: 8 + (bar - 8) * count / most,
                                decoration: BoxDecoration(
                                  color: Palette.marigold,
                                  border: Border.all(color: Palette.accent),
                                  borderRadius: BorderRadius.circular(4),
                                ),
                              ),
                            ),
                    ),
                    const SizedBox(height: 4),
                    number,
                  ],
                ),
              ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final small = mobile(context);
    final large = MediaQuery.textScalerOf(context).scale(16) > 21;
    final week = counts.fold(0, (a, b) => a + b);
    final day = today.add(Duration(days: selected));
    final dayLabel = '${day.month}월 ${day.day}일(${_weekdays[day.weekday - 1]})';
    const strong = TextStyle(fontWeight: FontWeight.w800);
    final strip = Container(
      key: const ValueKey('home-due-calendar'),
      padding: const EdgeInsets.fromLTRB(4, 8, 4, 10),
      decoration: BoxDecoration(
        border: Border.all(color: Palette.line),
        borderRadius: BorderRadius.circular(14),
      ),
      child: LayoutBuilder(
        builder: (context, box) {
          // 7열이 좁거나(칸 44px 미만) 글자가 크면 날짜를 세로 목록으로 보인다.
          final vertical = large || box.maxWidth / 7 < 44;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (vertical)
                for (var i = 0; i < 7; i++) _day(i, true, 0)
              else ...[
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (var i = 0; i < 7; i++)
                      Expanded(child: _day(i, false, small ? 44 : 96)),
                  ],
                ),
                const SizedBox(height: 8),
                // 범례는 칸 이름(오늘·선택됨·건수)과 같은 내용이라 화면 읽기에서는 뺀다.
                ExcludeSemantics(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    child: Wrap(
                      spacing: 12,
                      runSpacing: 2,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        _legend(
                          const BoxDecoration(
                            color: Palette.ink,
                            shape: BoxShape.circle,
                          ),
                          '오늘 ${today.month}월 ${today.day}일',
                        ),
                        _legend(
                          BoxDecoration(
                            color: Palette.soft,
                            border: Border.all(color: Palette.accent),
                            borderRadius: BorderRadius.circular(3),
                          ),
                          '고른 날',
                        ),
                        Text(
                          '막대 높이 = 그날 마감 건수',
                          style: type(11, color: Palette.sub),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ],
          );
        },
      ),
    );
    final list = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              // 고른 날이 바뀌면 화면 읽기가 새 날짜와 건수를 알린다.
              child: Semantics(
                liveRegion: true,
                child: Text(
                  '$dayLabel 마감 ${rows.length}건',
                  style: type(15, weight: FontWeight.w600),
                ),
              ),
            ),
            if (!large) Text('마감 가까운 순', style: type(12, color: Palette.sub)),
          ],
        ),
        const SizedBox(height: 8),
        for (final n in rows.take(3))
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: _DueRow(
              n,
              now: now,
              focus: focus,
              onTap: () => onOpenNotice(n),
            ),
          ),
        Align(
          alignment: Alignment.centerLeft,
          child: UiButton(
            '$dayLabel 마감 ${rows.length}건 모두 보기',
            quiet: true,
            leftAligned: true,
            icon: 'chevron',
            onTap: onOpenDay,
          ),
        ),
        Text(
          '신청 기간 원문에서 끝 날짜가 분명한 공지만 셌어요. 신청 전에 원문을 확인해주세요.',
          style: type(11, color: Palette.sub),
        ),
      ],
    );
    final what = applyingOnly ? '신청 마감' : '마감';
    final sentence = '우리 동네 공개 공지 $total건 중 오늘부터 7일간 $what이 확인된 $week건';
    final all = UiButton(
      '전체 보기',
      quiet: true,
      leftAligned: true,
      icon: 'chevron',
      onTap: onOpenAll,
    );
    final due = UiButton(
      '마감 $week건 모두 보기',
      quiet: true,
      icon: 'chevron',
      onTap: onOpenWeek,
    );
    return LayoutBuilder(
      builder: (context, box) {
        final wide = box.maxWidth >= 820 && !large;
        final heading = Semantics(
          header: true,
          child: Text.rich(
            TextSpan(
              text: '우리 동네 공개 공지 ',
              children: [
                TextSpan(text: '$total건', style: strong),
                // 좁은 화면은 낱말 중간에서 끊기지 않게 두 줄로 나눈다(화면 읽기 이름은 한 문장).
                TextSpan(
                  text: ' 중${wide || large ? ' ' : '\n'}오늘부터 7일간 $what이 확인된 ',
                ),
                TextSpan(text: '$week건', style: strong),
              ],
            ),
            semanticsLabel: sentence,
            style: type(
              small ? 16 : 18,
              height: 1.5,
              weight: FontWeight.w600,
              spacing: -.5,
            ),
          ),
        );
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (wide)
              Row(
                children: [
                  Expanded(child: heading),
                  all,
                  due,
                ],
              )
            else ...[
              heading,
              Wrap(alignment: WrapAlignment.spaceBetween, children: [all, due]),
            ],
            const SizedBox(height: 4),
            if (wide)
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: strip),
                  const SizedBox(width: 24),
                  Expanded(child: list),
                ],
              )
            else ...[
              strip,
              const SizedBox(height: 14),
              list,
            ],
          ],
        );
      },
    );
  }

  Widget _legend(BoxDecoration mark, String text) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Container(width: 10, height: 10, decoration: mark),
      const SizedBox(width: 4),
      Text(text, style: type(11, color: Palette.sub)),
    ],
  );
}

/// 일정표 아래 공지 한 줄: 남은 날·마감일 상자와 제목, 마감 시각·분야·지역.
class _DueRow extends StatelessWidget {
  final Notice notice;
  final DateTime now;
  final String? focus;
  final VoidCallback onTap;
  const _DueRow(
    this.notice, {
    required this.now,
    required this.focus,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final date = dateOnly(notice.deadline)!, left = notice.daysLeft(now)!;
    final hot = left <= 3;
    final ink = hot ? Palette.accent : Palette.green;
    // 날짜가 신청 마감임을 글자로 밝히고, 신청할 수 없는 상태(접수 종료·예정·확인 필요)도 글자로 적는다.
    final meta = [
      if (!notice.isOpen(now)) notice.status(now),
      notice.deadline!.length == 16
          ? '${notice.deadline!.substring(11)} ${notice.dueLabel}'
          : notice.dueLabel,
      ?categories[notice.category],
      notice.districtLabelFor(focus),
    ].join(' · ');
    return Pressable(
      // 이 줄로 연 쇼츠에서 돌아오면 줄로 초점을 돌려준다.
      returnTag: 'due:${notice.id}',
      label: '${notice.title}, ${date.month}월 ${date.day}일 $meta, 상세 보기',
      hoverColor: Palette.mist,
      borderRadius: BorderRadius.circular(12),
      onTap: onTap,
      child: ExcludeSemantics(
        child: Container(
          padding: const EdgeInsets.all(11),
          decoration: BoxDecoration(
            border: Border.all(color: Palette.line),
            borderRadius: BorderRadius.circular(12),
          ),
          child: Row(
            children: [
              Container(
                constraints: const BoxConstraints(minWidth: 58, minHeight: 58),
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
                decoration: BoxDecoration(
                  color: hot ? Palette.butter : Palette.greenBackground,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      left == 0 ? '오늘' : 'D-$left',
                      style: type(
                        17,
                        height: 1.2,
                        color: ink,
                        weight: FontWeight.w800,
                      ),
                    ),
                    Text(
                      '${date.month}.${date.day} ${_weekdays[date.weekday - 1]}',
                      style: type(11, height: 1.3, color: ink),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      notice.title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: noticeCardTitleStyle(context),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      meta,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: type(12, color: Palette.sub),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 6),
              const UiIcon('chevron', size: 16, color: Palette.sub),
            ],
          ),
        ),
      ),
    );
  }
}

class _HomeNoticeStrip extends StatelessWidget {
  final List<Notice> notices;
  final bool showDeadlines;
  final VoidCallback onOpen;
  const _HomeNoticeStrip({
    required this.notices,
    required this.showDeadlines,
    required this.onOpen,
  });

  @override
  Widget build(BuildContext context) {
    final title = showDeadlines ? '7일 내 마감' : '우리 동네 공개 공지';
    final tiles = [
      for (final notice in notices.take(3))
        _StripEntry(notice: notice, showDeadline: showDeadlines),
    ];
    final remaining = notices.length - tiles.length;
    final action = remaining > 0 ? '외 $remaining건 · 전체 보기' : '전체 보기';
    return Column(
      key: const ValueKey('home-notice-strip'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Pressable(
          label: '$title ${notices.length}건 보기',
          onTap: onOpen,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(
              children: [
                Expanded(
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: showDeadlines
                        ? _DeadlineLabel(count: notices.length)
                        : Text.rich(
                            TextSpan(
                              text: '$title ',
                              children: [
                                TextSpan(
                                  text: '${notices.length}건',
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ],
                            ),
                            style: type(
                              mobile(context) ? 18 : 21,
                              height: 1.6,
                              weight: FontWeight.w600,
                              spacing: -.7,
                            ),
                          ),
                  ),
                ),
                const SizedBox(width: 8),
                Text(action, style: type(12, color: Palette.sub)),
                const SizedBox(width: 4),
                const UiIcon('chevron', size: 13, color: Palette.sub),
              ],
            ),
          ),
        ),
        if (tiles.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Text(
              showDeadlines
                  ? '지금 선택한 지역에는 7일 안에 마감하는 공지가 없어요.'
                  : '현재 이 지역의 공개 공지가 없어요.',
              style: type(13, color: Palette.sub),
            ),
          )
        else
          LayoutBuilder(
            builder: (context, box) {
              if (box.maxWidth < 820 ||
                  MediaQuery.textScalerOf(context).scale(16) > 21) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 7,
                  children: tiles,
                );
              }
              return Table(
                defaultVerticalAlignment:
                    TableCellVerticalAlignment.intrinsicHeight,
                columnWidths: {
                  for (var i = 1; i < tiles.length * 2 - 1; i += 2)
                    i: const FixedColumnWidth(16),
                },
                children: [
                  TableRow(
                    children: [
                      for (final (i, tile) in tiles.indexed) ...[
                        if (i > 0) const SizedBox.shrink(),
                        tile,
                      ],
                    ],
                  ),
                ],
              );
            },
          ),
      ],
    );
  }
}

class _DeadlineLabel extends StatelessWidget {
  final int count;
  const _DeadlineLabel({required this.count});

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: Palette.soft,
      borderRadius: BorderRadius.circular(6),
    ),
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      child: Text.rich(
        TextSpan(
          text: '7일 내 마감 ',
          children: [
            TextSpan(
              text: '$count',
              style: const TextStyle(
                color: Palette.accent,
                fontWeight: FontWeight.w800,
              ),
            ),
            const TextSpan(text: '건'),
          ],
        ),
        style: type(
          mobile(context) ? 15 : 16,
          color: Palette.ink,
          weight: FontWeight.w600,
          height: 1.35,
          spacing: -.5,
        ),
      ),
    ),
  );
}

class _StripEntry extends StatelessWidget {
  final Notice notice;
  final bool showDeadline;
  const _StripEntry({required this.notice, required this.showDeadline});

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    final date = showDeadline ? dateOnly(notice.deadline) : null;
    final category = categories[notice.category];
    return Pressable(
      label: '${notice.title}, 상세 보기',
      returnTag: 'strip:${notice.id}',
      onTap: () => env.go('/detail', {
        'id': notice.id,
        if (notice.snapshotId != null) 'snapshot_id': notice.snapshotId!,
      }),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        decoration: BoxDecoration(
          border: Border.all(color: Palette.line),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(notice.title, style: noticeCardTitleStyle(context)),
            const SizedBox(height: 8),
            Wrap(
              spacing: 7,
              runSpacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (date != null) ...[
                  NoticeBadge(notice),
                  Text(
                    '${date.month}월 ${date.day}일 마감',
                    style: type(11, weight: FontWeight.w600),
                  ),
                ] else if (category != null)
                  Text(category, style: type(11, color: Palette.sub)),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _ChangeValues extends StatelessWidget {
  final String before, after;
  const _ChangeValues(this.before, this.after);

  @override
  Widget build(BuildContext context) => Semantics(
    label: '변경 전 $before, 변경 후 $after',
    excludeSemantics: true,
    child: Wrap(
      spacing: 8,
      runSpacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          before,
          style: type(
            12,
            color: Palette.sub,
          ).copyWith(decoration: TextDecoration.lineThrough),
        ),
        const Icon(Icons.arrow_forward_rounded, size: 16, color: Palette.green),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
          decoration: BoxDecoration(
            color: Palette.greenBackground,
            border: Border.all(color: Palette.green),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Text(
            after,
            style: type(12, color: Palette.green, weight: FontWeight.w600),
          ),
        ),
      ],
    ),
  );
}

class SupportRow extends StatelessWidget {
  final Notice notice;
  final bool traffic;
  // 오늘(한국 날짜). 공사·교통 줄에 주면 이달에 걸친 진행 기간을 막대로 보인다.
  final DateTime? today;
  const SupportRow(this.notice, {super.key, this.traffic = false, this.today});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    final day = today, period = notice.period;
    return Container(
      decoration: BoxDecoration(
        color: traffic ? Palette.greenBackground : null,
        border: traffic
            ? Border.all(color: Palette.line)
            : const Border(bottom: BorderSide(color: Palette.line)),
        borderRadius: traffic ? BorderRadius.circular(10) : null,
      ),
      child: Pressable(
        returnTag: 'support:${notice.id}',
        onTap: () => env.go('/detail', {
          'id': notice.id,
          if (notice.snapshotId != null) 'snapshot_id': notice.snapshotId!,
        }),
        child: Padding(
          padding: EdgeInsets.symmetric(
            vertical: 18,
            horizontal: traffic ? 18 : 0,
          ),
          child: Row(
            children: [
              if (traffic || !mobile(context)) ...[
                UiIcon(
                  traffic ? 'traffic' : 'gift',
                  size: 24,
                  color: Palette.green,
                ),
                const SizedBox(width: 15),
              ],
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      notice.title,
                      style: type(14, weight: FontWeight.w600),
                    ),
                    const SizedBox(height: 5),
                    Text(
                      '${notice.districtLabel} · ${!traffic
                          ? notice.target
                          : notice.scheduleText == null
                          ? dateRange(notice.start, notice.end)
                          : '진행 일정 ${notice.scheduleText}'}',
                      // 홈의 공사·교통 줄은 좁은 화면에서 2줄까지만 보인다(전체 글은 상세와 화면 읽기에 남는다).
                      maxLines: traffic && mobile(context) ? 2 : null,
                      overflow: traffic && mobile(context)
                          ? TextOverflow.ellipsis
                          : null,
                      style: type(11, color: Palette.sub),
                    ),
                    if (traffic && notice.hours != null)
                      Text(notice.hours!, style: type(11, color: Palette.sub)),
                    if (traffic &&
                        day != null &&
                        period != null &&
                        PeriodBar.shows(period, day)) ...[
                      const SizedBox(height: 10),
                      PeriodBar(period, day),
                    ],
                  ],
                ),
              ),
              if (!traffic) ...[
                const SizedBox(width: 10),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    NoticeBadge(notice),
                    if (notice.deadline != null) ...[
                      const SizedBox(height: 4),
                      Text(
                        '${dateLabel(notice.deadline)} 마감',
                        style: type(11, color: Palette.sub),
                      ),
                    ],
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

const _changeKinds = {
  'changed': '내용 변경',
  'withdrawn': '공개 목록에서 제외',
  'restored': '다시 공개',
};

/// 시민 API 변경 피드(홈 '달라진 소식'). 지금 공개된 공지의 바뀐 첫 필드 전후와 다시 공개를 보여 준다.
/// 0건·조회 실패·공개본 교체(409)·조회 범위 제한도 이 구역 안에서 알린다. 처음 공개는 변경이 아니다.
class _CitizenChanges extends StatelessWidget {
  // 지난 소식을 뺀 변경(홈 집계가 한 번 읽은 날짜로 고른 AppState.changesAt).
  final List<Map<String, dynamic>> changes;
  const _CitizenChanges(this.changes);

  static String _text(String field, dynamic value) {
    if (value == null) return '안내 없음';
    if (value is List) {
      final parts = value
          .map(
            (v) => field == 'categories'
                ? categories[citizenCategories[v]] ?? v
                : v,
          )
          .join(' · ');
      return parts.isEmpty ? '없음' : parts;
    }
    return value.toString();
  }

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    final shown = mobile(context) ? 3 : 6;
    final error = app.changesError;
    final publications = app.changesWindow?['publications'];
    // 확인 중·실패·0건 같은 상태 문구는 화면 읽기에 바로 알린다.
    Widget note(String text, {Color color = Palette.sub}) => Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Semantics(
        liveRegion: true,
        child: Text(text, style: type(12, color: color)),
      ),
    );
    // 다시 시도를 누르면 기다리는 동안 버튼이 사라진다. 초점은 이 구역이 지킨다(keepFocus).
    // 구역 자체는 화면 읽기에 내놓지 않는다(내놓으면 제목과 설명이 한 덩어리 제목으로 합쳐진다).
    return Focus(
      skipTraversal: true,
      includeSemantics: false,
      child: Builder(
        builder: (area) => Container(
          key: const ValueKey('home-changes'),
          width: double.infinity,
          padding: const EdgeInsets.all(20),
          decoration: BoxDecoration(
            color: Palette.mist,
            borderRadius: BorderRadius.circular(12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const UiIcon('bell', size: 17, color: Palette.green),
                  const SizedBox(width: 8),
                  // 화면 읽기의 제목 이동에 잡히게 제목으로 표시한다.
                  Semantics(
                    header: true,
                    child: Text(
                      '달라진 소식',
                      style: type(16, weight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                publications is int
                    ? '최근 공개본 $publications개를 차례로 비교한 변경이에요. 신청 전 원문을 확인해주세요.'
                    : '최근 공개본끼리 비교한 변경이에요. 신청 전 원문을 확인해주세요.',
                style: type(11, color: Palette.sub),
              ),
              if (app.changesLoading)
                note('변경 내용을 확인하는 중이에요.')
              else if (error != null) ...[
                note(
                  error.code == 'SNAPSHOT_RETIRED'
                      ? '새 공개본이 나와 지금 목록과 변경 내용을 맞춰 볼 수 없어요.'
                      : '변경 내용을 불러오지 못했어요. 공지 목록은 그대로 볼 수 있어요.',
                ),
                const SizedBox(height: 10),
                error.code == 'SNAPSHOT_RETIRED'
                    ? UiButton(
                        '새 공개본으로 다시 보기',
                        onTap: () => unawaited(app.reload()),
                      )
                    : UiButton(
                        '다시 시도',
                        onTap: () =>
                            unawaited(keepFocus(area, app.loadChanges())),
                      ),
              ] else ...[
                // 한도에 찼어도 보일 변경이 화면 수만큼 있으면 잘린 것은 그보다 오래돼 어차피 보이지 않는다.
                if (app.changesLimited && changes.length < shown)
                  note(
                    '조회 범위 제한 · 최근 변경 100건까지만 확인했어요. 그보다 앞선 변경은 빠졌을 수 있어요.',
                    color: Palette.red,
                  )
                else if (changes.isEmpty) ...[
                  note('최근 공개본에서 확인된 변경이 없어요.', color: Palette.ink),
                  note('처음 공개된 소식은 변경으로 세지 않아요.'),
                ],
              ],
              if (!app.changesLoading && error == null)
                for (final c in changes.take(shown)) _item(env, c),
            ],
          ),
        ),
      ),
    );
  }

  Widget _item(AppContext env, Map<String, dynamic> c) {
    final fields = (c['fields'] as List? ?? [])
        .whereType<Map>()
        .where((f) => f['field'] is String)
        .toList();
    final field = fields.isEmpty ? null : fields.first['field'] as String;
    final label = switch (field) {
      null => null,
      'title' => '제목',
      'categories' => '분야',
      'other_periods' => otherPeriodsLabel,
      // 장소가 한 가지 용도뿐이면 상세와 같은 이름(제출처·방문 접수처 등)으로 부른다.
      'locations' =>
        placeLabel(
              env.state.items
                  .where((n) => n.id == c['event_id'])
                  .firstOrNull
                  ?.api?['locations'],
            ) ??
            citizenFactLabels[field]!,
      _ => citizenFactLabels[field] ?? field,
    };
    // 그 밖의 기간의 값은 이미 '용도: 값' 줄이라 이름 뒤에 쌍점을 겹쳐 쓰지 않는다.
    String line(dynamic value) =>
        field == 'other_periods' && value is List && value.isNotEmpty
        ? '$label · ${otherPeriodsText(value)}'
        : '$label: ${_text(field!, value)}';
    return Pressable(
      returnTag: 'citizen-change:${c['event_id']}',
      // visibleChanges가 지금 목록에 있는 공지만 남기므로 같은 공개본으로 상세를 연다.
      onTap: () => env.go('/detail', {
        'id': c['event_id'] as String,
        if (env.state.repository.snapshot != null)
          'snapshot_id': env.state.repository.snapshot!,
      }),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _changeKinds[c['kind']] ?? '공개 상태 변경',
              style: type(10, color: Palette.green),
            ),
            const SizedBox(height: 4),
            Text(
              c['title']?.toString() ?? '제목 확인 필요',
              style: type(12, weight: FontWeight.w600),
            ),
            const SizedBox(height: 4),
            if (c['kind'] == 'changed' && field != null)
              _ChangeValues(
                line(fields.first['before']),
                line(fields.first['after']),
              )
            else
              Text(
                c['kind'] == 'restored'
                    ? '최근 공개본에서 빠졌다가 다시 공개됐어요.'
                    // 바뀐 값을 받지 못하면 전후를 지어내지 않는다.
                    : '공개본이 바뀌었어요. 상세에서 지금 내용을 확인해주세요.',
                style: type(12, color: Palette.sub),
              ),
          ],
        ),
      ),
    );
  }
}
