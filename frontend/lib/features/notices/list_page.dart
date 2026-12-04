import 'dart:async';

import 'package:flutter/foundation.dart' show mapEquals;
import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/ui.dart';
import '../../data/models.dart';
import '../dialogs.dart';
import '../home/page.dart';

class NoticeListPage extends StatefulWidget {
  final NoticeQuery query;
  final bool search;
  const NoticeListPage({super.key, required this.query, this.search = false});
  @override
  State<NoticeListPage> createState() => _NoticeListPageState();
}

class _NoticeListPageState extends State<NoticeListPage> {
  late final TextEditingController input = TextEditingController(
    text: widget.query.q,
  );
  @override
  void didUpdateWidget(NoticeListPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.query.q != widget.query.q) input.text = widget.query.q;
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  void _apply(NoticeQuery query) =>
      AppContext.of(context)
          .go(widget.search ? '/search' : '/list', query.params);
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    final api = app.mode == 'api';
    // 주소의 동네가 먼저다. 없거나 모르는 값이면 api는 이 브라우저의 관심 동네를 쓴다(시제품은 전체).
    final f = widget.query.copyWith(
      district: app.districts.contains(widget.query.district)
          ? widget.query.district
          : api
          ? app.settings.district
          : '',
    );
    final district = f.district.isEmpty ? citywide : f.district;
    // 주소에 동네가 없으면 적용한 관심 동네를 주소에 적는다(기록은 늘리지 않음). 링크를 나눠도 범위가 같다.
    if (api && widget.query.district.isEmpty)
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && widget.query.district.isEmpty)
          env.replace(
            widget.search ? '/search' : '/list',
            widget.query.copyWith(district: app.settings.district).params,
          );
      });
    // api 기본은 최신순. 내 관심순은 관심 분야·동네를 고른 사람만 고를 수 있다. 시제품은 관련순이 기본이다.
    final sorts = {
      if (api) 'latest': '최신순',
      if (!api ||
          app.settings.interests.isNotEmpty ||
          app.settings.district != citywide)
        'relevant': api ? '내 관심순' : '관련순',
      'deadline': '마감순',
      'start': '시작일순',
    };
    final sort = sorts.containsKey(f.sort) ? f.sort : sorts.keys.first;
    final items = filterNotices(
      app.current,
      f.copyWith(sort: sort),
      app.settings,
      app.day,
    );
    // 장소를 못 받으면 동네를 가려낼 수 없다. 이때 동네 0건은 실제 0건이 아니라 조회 실패다.
    final missing = api && app.placesMissing;
    void retryPlaces() => unawaited(app.retryPlaces().catchError((_) {}));
    String? note(Notice n) {
      final parts = [
        if (f.q.isNotEmpty) '일치: ${(n.matchedFields(f.q) ?? []).join(', ')}',
        if (api && sort == 'relevant') ...interestReasons(n, app.settings),
      ];
      return parts.isEmpty ? null : parts.join(' · ');
    }

    final beforeSearch =
        widget.search &&
        f.q.isEmpty &&
        !f.free &&
        !f.open &&
        f.period == 'all' &&
        f.category == 'all';
    // 시민 API(api 모드)는 5개 분야·글자 검색·지역을 받은 목록 안에서 처리한다.
    // 무료·모집 중·기간·마감순은 원문 해석이 필요해 판정 기준 합의 전까지 제공하지 않는다.
    final interpretive =
        f.free || f.open || f.period != 'all' || f.sort == 'deadline';
    final unsupported = app.mode == 'api'
        ? interpretive
        : !app.isPrototype &&
              (['education', 'support', 'life'].contains(f.category) ||
                  interpretive ||
                  f.q.isNotEmpty ||
                  district != citywide);
    final chips = <(String, NoticeQuery)>[
      if (f.category != 'all')
        (categories[f.category]!, f.copyWith(category: 'all')),
      if (f.q.isNotEmpty) ('검색: ${f.q}', f.copyWith(q: '')),
      if (f.free) ('무료', f.copyWith(free: false)),
      if (f.open) ('모집 중', f.copyWith(open: false)),
      if (f.period != 'all')
        (f.period == 'week' ? '이번 주 진행' : '7일 내 마감', f.copyWith(period: 'all')),
      if (district != citywide)
        ('동네: $district', f.copyWith(district: citywide)),
    ];
    // api의 빈 동네는 관심 동네로 다시 채워지므로 초기화는 안성시 전체를 명시한다.
    final reset = api
        ? f.resetConditions().copyWith(district: citywide)
        : f.resetConditions();
    // api는 지금 조건이나 칩 하나를 누른 것과 같은 초기화를 숨긴다(바뀌지 않거나 겹친다).
    final showReset =
        chips.isNotEmpty &&
        !(api &&
            [
              f.copyWith(sort: sort),
              for (final c in chips) c.$2,
            ].any((q) => mapEquals(q.params, reset.params)));
    // 읍면동 이름을 찾으면 그 동네 소식을 찾는 것이라 지금 동네 대신 안성시 전체에서 찾는다.
    NoticeQuery searchFor(String q) => f.copyWith(
      q: q,
      district:
          api &&
              q
                  .split(RegExp(r'\s+'))
                  .any((t) => t != district && app.districts.contains(t))
          ? citywide
          : null,
    );
    final chipRow = Wrap(
      spacing: 8,
      runSpacing: 5,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        // 지금 적용한 동네. 안성시 전체일 때 관심 동네가 있으면 그 동네로 돌아갈 수 있다.
        if (api && district == citywide)
          app.settings.district == citywide
              ? Text('동네: $citywide', style: type(12))
              : UiButton(
                  '동네: $citywide · ${app.settings.district}만 보기',
                  quiet: true,
                  icon: 'pin',
                  onTap: () =>
                      _apply(f.copyWith(district: app.settings.district)),
                ),
        for (final chip in chips)
          UiButton(
            chip.$1,
            quiet: true,
            icon: 'close',
            onTap: () => _apply(chip.$2),
          ),
        if (showReset)
          UiButton('조건 초기화', quiet: true, onTap: () => _apply(reset)),
      ],
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeading(
          widget.search
              ? '어떤 소식이 궁금하세요?'
              : categories[f.category] == '전체'
              ? '우리 동네 모든 소식'
              : categories[f.category]!,
          description: widget.search
              ? '지역과 관심사에 맞는 소식을 검색해보세요.'
              : app.mode == 'api'
              ? '그림은 분류를 나타내는 그림이며 공지 원본 이미지가 아니에요. 신청 전 원문을 확인해요.'
              : '관심 있는 소식을 찾아 신청 조건과 일정을 확인해요.',
        ),
        if (widget.search || f.q.isNotEmpty) ...[
          TextField(
            controller: input,
            textInputAction: TextInputAction.search,
            decoration: InputDecoration(
              labelText: '소식 검색',
              hintText: api
                  ? '제목, 기관, 대상, 동네, 신청 방법, 장소로 검색'
                  : '소식, 기관, 대상, 동네로 검색',
              prefixIcon: const Padding(
                padding: EdgeInsets.all(14),
                child: UiIcon('search'),
              ),
              suffixIcon: IconAction(
                'arrow',
                '검색 실행',
                onTap: () => _apply(searchFor(input.text.trim())),
              ),
            ),
            onSubmitted: (v) => _apply(searchFor(v.trim())),
          ),
          const SizedBox(height: 20),
        ],
        if (beforeSearch) ...[
          // 검색 전에도 어느 동네에서 찾는지 보인다.
          if (api) ...[chipRow, const SizedBox(height: 16)],
          Text('이런 소식은 어떠세요?', style: type(14, weight: FontWeight.w600)),
          const SizedBox(height: 14),
          Wrap(
            spacing: 9,
            runSpacing: 9,
            children: [
              for (final word in ['청년', '무료', '도예', '공도읍', '공사'])
                UiButton(
                  word,
                  onTap: () => _apply(
                    word == '무료' ? f.copyWith(free: true) : searchFor(word),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 36),
        ] else ...[
          Wrap(
            spacing: 10,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              UiButton(
                '필터',
                icon: 'filter',
                onTap: () async {
                  final result = await showFilters(context, app, f);
                  if (result != null && context.mounted) _apply(result);
                },
              ),
              UiButton(
                '모집 중',
                selected: f.open,
                onTap: () => _apply(f.copyWith(open: !f.open)),
              ),
              UiButton(
                '무료',
                selected: f.free,
                onTap: () => _apply(f.copyWith(free: !f.free)),
              ),
              SizedBox(
                width: 145,
                child: DropdownButtonFormField<String>(
                  initialValue: sort,
                  key: ValueKey(sort),
                  isExpanded: true,
                  decoration: const InputDecoration(
                    labelText: '정렬',
                    contentPadding: EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 10,
                    ),
                  ),
                  items: [
                    for (final e in sorts.entries)
                      DropdownMenuItem(
                        value: e.key,
                        child: Text(e.value, style: type(12)),
                      ),
                  ],
                  onChanged: (v) => _apply(f.copyWith(sort: v)),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          if (chips.isNotEmpty || api) ...[chipRow, const SizedBox(height: 16)],
          if (unsupported)
            const ApiErrorPanel(
              ApiFailure(
                'UNSUPPORTED_FILTER',
                '현재 공개 API는 이 분야·검색·신청 조건을 지원하지 않아요. 조건을 해제하거나 지원되는 공개 정보 범위를 확인해주세요.',
              ),
            )
          else
            FeedGate(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Semantics(
                    liveRegion: true,
                    child: Text(
                      app.isPrototype
                          ? '총 ${items.length}개의 소식'
                          : '현재 불러온 ${items.length}건 내 결과',
                      style: type(12, color: Palette.sub),
                    ),
                  ),
                  const SizedBox(height: 16),
                  if (missing && district == citywide) ...[
                    Text(
                      '동네 정보를 불러오지 못해 지역이 ‘지역 확인 필요’로 보여요.',
                      style: type(12, color: Palette.sub),
                    ),
                    UiButton('동네 정보 다시 불러오기', quiet: true, onTap: retryPlaces),
                    const SizedBox(height: 12),
                  ],
                  if (missing && district != citywide)
                    EmptyPanel(
                      '동네 정보를 불러오지 못했어요.',
                      '$district 소식인지 확인할 수 없어요. 다시 불러오거나 안성시 전체에서 찾아보세요.',
                      action: '동네 정보 다시 불러오기',
                      onTap: retryPlaces,
                    )
                  else if (items.isEmpty)
                    // 동네로 좁힌 0건은 그 동네 기준임을 밝히고 범위를 넓히게 한다.
                    api && district != citywide
                        ? EmptyPanel(
                            '조건에 맞는 소식이 없어요.',
                            '$district 소식 중에서 찾았어요. 안성시 전체에서 다시 살펴보세요.',
                            action: '안성시 전체에서 보기',
                            onTap: () => _apply(f.copyWith(district: citywide)),
                          )
                        : EmptyPanel(
                            '조건에 맞는 소식이 없어요.',
                            '검색어나 필터를 바꿔 다시 살펴보세요.',
                            action: '조건 초기화',
                            onTap: () => _apply(reset.copyWith(q: '')),
                          )
                  else
                    // 조건이 바뀌면 처음 24건부터 다시 보인다.
                    NoticeGrid(
                      items,
                      key: ValueKey(f.params.toString()),
                      step: 24,
                      // 상세에서 돌아와도 펼쳐 둔 건수를 그대로 둔다(같은 조건일 때).
                      memory: '${widget.search}|${f.params}',
                      // 고른 동네, 아니면 검색어가 읍면동 이름일 때 그 읍면동을 카드에 먼저 보인다.
                      focus: district != citywide
                          ? district
                          : f.q
                                .split(' ')
                                .where(app.districts.contains)
                                .firstOrNull,
                      note: note,
                    ),
                ],
              ),
            ),
        ],
      ],
    );
  }
}
