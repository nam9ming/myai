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
    // api의 '7일 내 마감'(period=deadline)은 홈 일정표와 같은 마감 조회(due=7d)로 읽어 건수를 맞춘다.
    final week = api && widget.query.period == 'deadline';
    final f = widget.query.copyWith(
      district: app.districts.contains(widget.query.district)
          ? widget.query.district
          : api
          ? app.settings.district
          : '',
      // 지난 소식은 시민 API 자료에만 있으므로 다른 모드는 past를 기본 보기로 본다.
      past: api ? null : '',
      period: week ? 'all' : null,
      due: week && widget.query.due.isEmpty ? '7d' : null,
    );
    final district = f.district.isEmpty ? citywide : f.district;
    // 주소에 동네가 없으면 적용한 관심 동네를 주소에 적는다(기록은 늘리지 않음). 링크를 나눠도 범위가 같다.
    // 정렬·검색어·지난 소식 보기·마감 조회 같은 나머지 값은 그대로 둔다.
    if (api && widget.query.district.isEmpty)
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && widget.query.district.isEmpty)
          env.replace(
            widget.search ? '/search' : '/list',
            widget.query.copyWith(district: app.settings.district).params,
          );
      });
    // api 기본은 최신순. 내 관심순은 관심 분야·동네를 고른 사람만 고를 수 있다. 시제품은 관련순이 기본이다.
    // 시작일순은 시민 공지에 읽어 둔 진행 시작일이 없어 api에서는 두지 않는다.
    final sorts = {
      if (api) 'latest': '최신순',
      if (!api ||
          app.settings.interests.isNotEmpty ||
          app.settings.district != citywide)
        'relevant': api ? '내 관심순' : '관련순',
      'deadline': '마감순',
      if (!api) 'start': '시작일순',
    };
    final sort = sorts.containsKey(f.sort) ? f.sort : sorts.keys.first;
    final sorted = f.copyWith(sort: sort);
    // 지난 소식만(only)은 최근에 끝난 순, 함께 보기(1)는 고른 정렬로 지금 소식 뒤에 붙인다.
    final only = f.past == 'only';
    final ended = only
        ? app.pastOnly(f)
        : f.past == '1'
        ? filterNotices(app.past, sorted, app.settings, app.day)
        : const <Notice>[];
    final items = [
      if (!only) ...filterNotices(app.current, sorted, app.settings, app.day),
      ...ended,
    ];
    // 장소를 못 받으면 카드의 지역이 '지역 확인 필요'로 보인다(동네로 거른 목록은 FeedGate가 따로 알린다).
    final missing = api && app.placesMissing;
    // 그때 읍면동 이름으로 찾으면 지역으로는 찾지 못한다. 비었으면 결과 없음이 아니라 장소 실패로 알린다.
    final lost = missing
        ? f.q.split(RegExp(r'\s+')).where(app.districts.contains).firstOrNull
        : null;
    String? note(Notice n) {
      final parts = [
        if (f.q.isNotEmpty) '일치: ${(n.matchedFields(f.q) ?? []).join(', ')}',
        // 지난 소식만 보기·마감 조회는 순서가 고정이라 관심순 이유를 붙이지 않는다.
        if (api && sort == 'relevant' && !only && f.due.isEmpty)
          ...interestReasons(n, app.settings),
      ];
      return parts.isEmpty ? null : parts.join(' · ');
    }

    // 지난 소식을 보는 중이면 검색어가 없어도 추천 대신 목록을 보인다.
    final beforeSearch =
        widget.search &&
        f.past.isEmpty &&
        f.q.isEmpty &&
        !f.free &&
        !f.open &&
        f.period == 'all' &&
        f.due.isEmpty &&
        f.category == 'all';
    // 시민 API(api 모드)는 5개 분야·글자 검색·지역을 받은 목록 안에서 처리한다.
    // 신청 기간 중·마감순·마감 조회(due)는 근거가 분명한 신청 기간만 읽은 값(citizenDeadline)으로 거르고 놓는다.
    // open=1은 api에서 '신청 기간 중'이다. 기간 안이어도 접수 요일·시간·방법이 따로 있을 수 있어 '모집 중'이라 하지 않는다.
    final openLabel = api ? '신청 기간 중' : '모집 중';
    // 무료·이번 주 진행은 비용·진행 일정 원문을 읽는 기준이 없어 아직 제공하지 않는다.
    // 지난 소식만 보기는 정렬을 쓰지 않으므로 주소에 남은 정렬로 막지 않는다(돌아갈 때를 위해 값은 둔다).
    final interpretive =
        f.free ||
        f.open ||
        f.period != 'all' ||
        (!only && f.sort == 'deadline');
    final unsupported = api
        ? f.free || f.period != 'all'
        : !app.isPrototype &&
              (['education', 'support', 'life'].contains(f.category) ||
                  interpretive ||
                  f.due.isNotEmpty ||
                  f.q.isNotEmpty ||
                  district != citywide);
    final chips = <(String, NoticeQuery)>[
      if (f.category != 'all')
        (categories[f.category]!, f.copyWith(category: 'all')),
      if (f.q.isNotEmpty) ('검색: ${f.q}', f.copyWith(q: '')),
      if (f.free) ('무료', f.copyWith(free: false)),
      if (f.open) (openLabel, f.copyWith(open: false)),
      if (f.period != 'all')
        (f.period == 'week' ? '이번 주 진행' : '7일 내 마감', f.copyWith(period: 'all')),
      if (f.due.isNotEmpty)
        (
          f.due == '7d'
              ? '7일간 신청 마감'
              : '${dateOnly(f.due)!.month}월 ${dateOnly(f.due)!.day}일 신청 마감',
          f.copyWith(due: ''),
        ),
      if (district != citywide)
        ('동네: $district', f.copyWith(district: citywide)),
    ];
    // api의 빈 동네는 관심 동네로 다시 채워지므로 초기화는 안성시 전체를 명시한다.
    // 지난 소식 보기(past)는 보기 방식이라 초기화해도 남고, 마감 조회(due)·정렬은 풀린다(resetConditions).
    final reset = api
        ? f.resetConditions().copyWith(district: citywide)
        : f.resetConditions();
    // api는 지금 조건이나 칩 하나를 누른 것과 같은 초기화를 숨긴다(바뀌지 않거나 겹친다).
    final showReset =
        chips.isNotEmpty &&
        !(api &&
            [
              sorted,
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
                openLabel,
                selected: f.open,
                onTap: () => _apply(f.copyWith(open: !f.open)),
              ),
              UiButton(
                '무료',
                selected: f.free,
                onTap: () => _apply(f.copyWith(free: !f.free)),
              ),
              // 지난 소식만 보기는 최근에 끝난 순, 마감 조회는 마감이 가까운 순으로 고정이라 정렬을 고르지 않는다.
              if (!only && f.due.isEmpty)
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
              // 화면 읽기에서 켜짐·꺼짐 상태로 읽히게 한다.
              // 오늘부터의 마감 조회(7일간·오늘 이후 날짜)에는 지난 소식이 들 수 없어 토글을 두지 않는다.
              // 지난 날짜의 마감 조회는 그날 마감한 공지가 지난 소식이 되므로 토글을 보인다.
              if (api &&
                  !only &&
                  (f.due.isEmpty ||
                      f.due != '7d' && dateOnly(f.due)!.isBefore(app.today)))
                Semantics(
                  toggled: f.past == '1',
                  child: UiButton(
                    '지난 소식 포함',
                    selected: f.past == '1',
                    icon: f.past == '1' ? 'check' : null,
                    onTap: () =>
                        _apply(f.copyWith(past: f.past == '1' ? '' : '1')),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 16),
          if (chips.isNotEmpty || api) ...[chipRow, const SizedBox(height: 16)],
          if (unsupported)
            ApiErrorPanel(
              ApiFailure(
                'UNSUPPORTED_FILTER',
                // 시민 API에서는 분야·검색·동네는 되고, 원문 해석이 필요한 조건만 막혀 있다.
                api
                    ? '무료·이번 주 진행은 공지 원문을 읽는 기준을 정하는 중이라 아직 고를 수 없어요. 위 조건을 지우면 분야·검색·동네·신청 마감 조건으로 볼 수 있어요.'
                    : '현재 공개 API는 이 분야·검색·신청 조건을 지원하지 않아요. 조건을 해제하거나 지원되는 공개 정보 범위를 확인해주세요.',
              ),
            )
          else
            FeedGate(
              district: lost != null && items.isEmpty ? lost : district,
              // 동네 이름으로 찾다 막혔으면 조건을 넓힐 곳이 없으므로 안성시 전체 목록을 연다(FeedGate 기본).
              onCitywide: lost != null && items.isEmpty
                  ? null
                  : () => _apply(f.copyWith(district: citywide)),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (only) ...[
                    // 목록 첫머리의 건수와 보기 전환. 건수 줄과 같은 자리라 바뀌면 화면 읽기가 알린다.
                    // 넓으면 건수는 왼쪽·단추는 오른쪽 끝에 두고, 좁거나 글자가 크면 단추가 다음 줄로 내려간다.
                    SizedBox(
                      width: double.infinity,
                      child: Wrap(
                        alignment: WrapAlignment.spaceBetween,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Semantics(
                            liveRegion: true,
                            child: Text(
                              '지난 소식 ${ended.length}건',
                              style: type(18, weight: FontWeight.w700),
                            ),
                          ),
                          Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Flexible(
                                child: UiButton(
                                  '지금 소식도 보기',
                                  quiet: true,
                                  onTap: () => _apply(f.copyWith(past: '1')),
                                ),
                              ),
                              IconAction(
                                'close',
                                '지난 소식만 보기 해제',
                                onTap: () => _apply(f.copyWith(past: '')),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                    Text(
                      '진행 일정·신청 기간이 끝난 공지를 최근에 끝난 순서로 보여요.',
                      style: type(12, color: Palette.sub),
                    ),
                  ] else
                    // 좁은 화면에서는 단추가 다음 줄로 내려가 건수 글자가 끊기지 않는다.
                    Wrap(
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Semantics(
                          liveRegion: true,
                          child: Text(
                            app.isPrototype
                                ? '총 ${items.length}개의 소식'
                                : '현재 불러온 ${items.length}건 내 결과'
                                      '${ended.isEmpty ? '' : ' (지난 소식 ${ended.length}건 포함)'}',
                            style: type(12, color: Palette.sub),
                          ),
                        ),
                        // 지난 소식은 지금 소식 뒤에 붙어 멀리 있으므로 바로 가는 길을 둔다.
                        if (ended.isNotEmpty)
                          UiButton(
                            '지난 소식만 보기',
                            quiet: true,
                            icon: 'chevron',
                            onTap: () => _apply(f.copyWith(past: 'only')),
                          ),
                      ],
                    ),
                  // 신청 기간은 근거가 분명한 것만 읽는다. 신청 기간 중·마감 조회는 확인하지 못한 공지가 빠지고,
                  // 마감순만 고르면 뒤로 간다는 것을 밝힌다. 신청 기간 중이어도 접수 시간·방법은 원문에 있다.
                  if (api && !only)
                    if (f.open
                            ? '신청 기간이 확인되고 지금 그 기간 안인 공지만 보여요(접수 예정·대기자 접수는 빠져요). '
                                  '확인하지 못한 공지도 빠져 있어요. 접수 시간과 방법은 원문에서 확인해 주세요.'
                            : f.due.isNotEmpty
                            ? '신청 기간을 확인한 공지만 보여요. 확인하지 못한 공지는 빠져 있어요.'
                            : sort == 'deadline'
                            ? '마감이 지나지 않은 공지부터 마감이 가까운 순으로 보여요. '
                                  '접수 예정, 대기자 접수·접수 종료, 마감을 확인하지 못한 공지는 그 뒤에 있어요.'
                            : null
                        case final text?)
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text(text, style: type(12, color: Palette.sub)),
                      ),
                  const SizedBox(height: 16),
                  if (missing && district == citywide) ...[
                    Text(
                      '동네 정보를 불러오지 못해 지역이 ‘지역 확인 필요’로 보여요.'
                      '${lost == null ? '' : ' $lost 소식은 제목·내용에 $lost이(가) 적힌 공지만 찾았어요.'}',
                      style: type(12, color: Palette.sub),
                    ),
                    UiButton(
                      '동네 정보 다시 받기',
                      quiet: true,
                      onTap: () => unawaited(retryPlaces(env)),
                    ),
                    const SizedBox(height: 12),
                  ],
                  if (items.isEmpty)
                    // 동네로 좁힌 0건은 그 동네 기준임을 밝히고 범위를 넓히게 한다(지난 소식만 보기도 같다).
                    api && district != citywide
                        ? EmptyPanel(
                            only ? '지난 소식이 없어요.' : '조건에 맞는 소식이 없어요.',
                            '$district 소식 중에서 찾았어요. 안성시 전체에서 다시 살펴보세요.',
                            action: '안성시 전체에서 보기',
                            onTap: () => _apply(f.copyWith(district: citywide)),
                          )
                        : only
                        ? EmptyPanel(
                            '지난 소식이 없어요.',
                            '지금 조건에서 끝난 공지를 찾지 못했어요.',
                            action: '지금 소식 보기',
                            onTap: () => _apply(f.copyWith(past: '')),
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
