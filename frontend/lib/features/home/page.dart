import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/models.dart';
import '../../core/skeleton.dart';

class UnsupportedRegion extends StatelessWidget {
  const UnsupportedRegion({super.key});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    return EmptyPanel(
      '${env.state.settings.city} 소식은 준비 중이에요.',
      '현재 시제품은 안성시 예시 정보를 제공합니다. 다른 지역의 실제 소식으로 표시하지 않아요.',
      action: '안성시 예시 둘러보기',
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
  const FeedGate({super.key, required this.child, this.home = false});
  @override
  Widget build(BuildContext context) {
    final app = AppContext.of(context).state;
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
    return child;
  }
}

class HomePage extends StatelessWidget {
  const HomePage({super.key});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    final local = filterNotices(
      app.items,
      app.isPrototype || app.mode == 'api'
          ? NoticeQuery(district: app.settings.district)
          : const NoticeQuery(),
      app.settings,
      app.day,
    );
    final deadlineQuery = NoticeQuery(
      district: app.settings.district,
      period: 'deadline',
      open: true,
      sort: 'deadline',
    );
    final closing = app.isPrototype
        ? filterNotices(app.items, deadlineQuery, app.settings, app.day)
        : null;
    final features = local
        .where((n) => n.poster != null && !n.cancelled && !n.uncertain)
        .take(4)
        .toList();
    // api 홈 상단 그림 카드: 교육·행사 공지 4건(분류 그림).
    final learn = app.mode == 'api'
        ? local
              .where((n) => n.category == 'education' || n.category == 'event')
              .take(4)
              .toList()
        : const <Notice>[];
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
          SectionHeading(
            '우리 동네 소식',
            prominent: true,
            description: app.settings.interests.isEmpty
                ? null
                : '${app.settings.interests.map((c) => categories[c]).join(' · ')} 소식부터 모았어요.',
            action: '관심 분야 바꾸기',
            onTap: () => env.go('/settings'),
          ),
          if (closing != null || app.mode == 'api') ...[
            _HomeNoticeStrip(
              notices: closing ?? local,
              showDeadlines: closing != null,
              onOpen: () => env.go(
                '/list',
                closing != null
                    ? deadlineQuery.params
                    : NoticeQuery(district: app.settings.district).params,
              ),
            ),
            const SizedBox(height: 32),
          ],
          if (app.isPrototype) ...[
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
                              Text(
                                '달라진 소식',
                                style: type(16, weight: FontWeight.w600),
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
                    ? Column(
                        children: [left, const SizedBox(height: 28), right],
                      )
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
            LayoutBuilder(
              builder: (context, c) => Wrap(
                spacing: 18,
                runSpacing: 12,
                children: [
                  for (final n in traffic)
                    SizedBox(
                      width: mobile(context)
                          ? c.maxWidth
                          : (c.maxWidth - 18) / 2,
                      child: SupportRow(n, traffic: true),
                    ),
                ],
              ),
            ),
          ] else ...[
            if (app.mode == 'api' && app.changes.isNotEmpty) ...[
              _CitizenChanges(app.changes),
              const SizedBox(height: 32),
            ],
            if (app.mode == 'api' && learn.isNotEmpty) ...[
              SectionHeading(
                '가까운 곳에서 배우고, 즐겨요',
                description: '교육과 행사에서 새로운 일상을 발견해보세요.',
                action: '전체 보기',
                onTap: () => env.go('/list'),
              ),
              NoticeGrid(learn, home: true, focus: app.settings.district),
              const SizedBox(height: 42),
            ],
            app.mode == 'api'
                ? SectionHeading(
                    '공개된 소식',
                    description: '공지 원문을 AI로 정리한 내용이에요. 그림은 분류를 나타내는 그림이며 공지 원본 이미지가 아니에요.',
                    action: '전체 보기',
                    onTap: () => env.go('/list'),
                  )
                : const SectionHeading(
                    '공개 조회 결과',
                    description: '고정 예시 조건의 후보 결과입니다. 시민 전체 목록과 구분해주세요.',
                  ),
            // api 홈은 일부만 보이고 나머지는 목록에서 본다(수백 건을 홈에서 한 번에 그리지 않게).
            NoticeGrid(
              focus: app.settings.district,
              app.mode == 'api'
                  ? local.where((n) => !learn.contains(n)).take(12).toList()
                  : local,
            ),
          ],
        ],
      ),
    );
  }

  Widget _change(BuildContext context, Notice n) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 3),
    child: Pressable(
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
      for (final (index, notice) in notices.take(3).indexed)
        _StripEntry(
          notice: notice,
          showDeadline: showDeadlines,
          first: index == 0,
        ),
    ];
    final remaining = notices.length - tiles.length;
    final action = remaining > 0 ? '외 $remaining건 · 전체 보기' : '전체 보기';
    return Container(
      decoration: BoxDecoration(
        color: Palette.paper,
        border: Border.all(color: Palette.line),
        borderRadius: BorderRadius.circular(16),
      ),
      padding: EdgeInsets.symmetric(
        horizontal: mobile(context) ? 14 : 22,
        vertical: 10,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Pressable(
            label: '$title ${notices.length}건 보기',
            onTap: onOpen,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
              child: Row(
                children: [
                  Expanded(
                    child: Wrap(
                      spacing: 8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          title,
                          style: type(
                            18,
                            weight: FontWeight.w700,
                            spacing: -.6,
                          ),
                        ),
                        Text(
                          '${notices.length}건',
                          style: type(13, color: Palette.sub),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(action, style: type(12, color: Palette.sub)),
                  const SizedBox(width: 3),
                  const UiIcon('chevron', size: 13, color: Palette.sub),
                ],
              ),
            ),
          ),
          const Divider(height: 1, color: Palette.line),
          if (tiles.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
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
                final horizontal =
                    box.maxWidth >= 820 &&
                    MediaQuery.textScalerOf(context).scale(16) <= 21;
                if (!horizontal) {
                  return Column(
                    children: [
                      for (final (i, tile) in tiles.indexed) ...[
                        if (i > 0)
                          const Divider(height: 1, color: Palette.line),
                        tile,
                      ],
                    ],
                  );
                }
                return Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final (i, tile) in tiles.indexed) ...[
                        if (i > 0)
                          Container(
                            width: 1,
                            height: 40,
                            margin: const EdgeInsets.symmetric(horizontal: 14),
                            color: Palette.line,
                          ),
                        Expanded(child: tile),
                      ],
                    ],
                  ),
                );
              },
            ),
        ],
      ),
    );
  }
}

class _StripEntry extends StatelessWidget {
  final Notice notice;
  final bool showDeadline, first;
  const _StripEntry({
    required this.notice,
    required this.showDeadline,
    required this.first,
  });

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    final date = showDeadline ? dateOnly(notice.deadline) : null;
    final days = notice.daysLeft(env.state.day);
    final category = categories[notice.category];
    return Pressable(
      label: '${notice.title}, 상세 보기',
      onTap: () => env.go('/detail', {
        'id': notice.id,
        if (notice.snapshotId != null) 'snapshot_id': notice.snapshotId!,
      }),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 4),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (date != null) ...[
              DecoratedBox(
                decoration: BoxDecoration(
                  color: Palette.paper,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: const Color(0xffd8d6cf)),
                ),
                child: IntrinsicWidth(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Container(
                        alignment: Alignment.center,
                        padding: const EdgeInsets.symmetric(
                          horizontal: 9,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: first
                              ? Palette.marigold
                              : const Color(0xffe8e7e2),
                          borderRadius: const BorderRadius.vertical(
                            top: Radius.circular(7),
                          ),
                        ),
                        child: Text(
                          '${date.month}월',
                          style: type(
                            12,
                            weight: FontWeight.w700,
                            height: 1.25,
                          ),
                        ),
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 2,
                        ),
                        child: Text(
                          '${date.day}'.padLeft(2, '0'),
                          textAlign: TextAlign.center,
                          style: type(
                            32,
                            weight: FontWeight.w800,
                            color: Palette.navy,
                            height: 1.12,
                            spacing: -1.3,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 12),
            ],
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    notice.title,
                    style: type(
                      mobile(context) ? 18 : 20,
                      weight: FontWeight.w700,
                      color: Palette.navy,
                      spacing: -.65,
                      height: 1.32,
                    ),
                  ),
                  const SizedBox(height: 7),
                  Wrap(
                    spacing: 8,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      if (showDeadline && days != null)
                        Text(
                          days == 0 ? '오늘 마감' : 'D-$days',
                          style: type(12, weight: FontWeight.w700),
                        ),
                      if (category != null)
                        Text(category, style: type(12, color: Palette.sub)),
                    ],
                  ),
                ],
              ),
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
  const SupportRow(this.notice, {super.key, this.traffic = false});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context);
    return Container(
      decoration: BoxDecoration(
        color: traffic ? Palette.greenBackground : null,
        border: traffic
            ? Border.all(color: Palette.line)
            : const Border(bottom: BorderSide(color: Palette.line)),
        borderRadius: traffic ? BorderRadius.circular(10) : null,
      ),
      child: Pressable(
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
                      '${notice.districtLabel} · ${traffic ? notice.scheduleText ?? dateRange(notice.start, notice.end) : notice.target}',
                      style: type(11, color: Palette.sub),
                    ),
                    if (traffic && notice.hours != null)
                      Text(notice.hours!, style: type(11, color: Palette.sub)),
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

/// 시민 API 변경 피드(홈 '달라진 소식'). 바뀐 첫 필드의 전후를 보여 주고, 철회는 제목만 보인다.
class _CitizenChanges extends StatelessWidget {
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
    final env = AppContext.of(context);
    return Container(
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
              Text('달라진 소식', style: type(16, weight: FontWeight.w600)),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            '최근 공개본끼리 비교한 변경이에요. 신청 전 원문을 확인해주세요.',
            style: type(11, color: Palette.sub),
          ),
          for (final c in changes.take(mobile(context) ? 3 : 6))
            Pressable(
              onTap:
                  c['in_current_snapshot'] == true && c['kind'] != 'withdrawn'
                  ? () => env.go('/detail', {
                      'id': c['event_id'] as String,
                      if (env.state.repository.snapshot != null)
                        'snapshot_id': env.state.repository.snapshot!,
                    })
                  : null,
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
                    if (c['kind'] == 'changed' &&
                        (c['fields'] as List? ?? []).isNotEmpty) ...[
                      Builder(
                        builder: (context) {
                          final f = Map<String, dynamic>.from(
                            (c['fields'] as List).first as Map,
                          );
                          final field = f['field'] as String;
                          final label =
                              citizenFactLabels[field] ??
                              (field == 'title'
                                  ? '제목'
                                  : field == 'categories'
                                  ? '분야'
                                  : field);
                          return Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const SizedBox(height: 4),
                              _ChangeValues(
                                '$label: ${_text(field, f['before'])}',
                                '$label: ${_text(field, f['after'])}',
                              ),
                            ],
                          );
                        },
                      ),
                    ],
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}
