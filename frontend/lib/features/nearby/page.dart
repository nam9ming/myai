import 'package:material_ui/material_ui.dart';
import 'package:flutter/gestures.dart';

import '../../app/app_context.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/models.dart';
import '../../platform/nearby_map.dart';
import 'data.dart';
import '../../core/skeleton.dart';

class NearbyPage extends StatefulWidget {
  final String? selectedId;
  const NearbyPage({super.key, this.selectedId});
  @override
  State<NearbyPage> createState() => _NearbyPageState();
}

class _NearbyPageState extends State<NearbyPage> {
  final sheet = DraggableScrollableController();
  @override
  void dispose() {
    sheet.dispose();
    super.dispose();
  }

  void resizeSheet(double size) {
    if (sheet.isAttached)
      sheet.animateTo(
        size,
        duration: Duration(milliseconds: reducedMotion(context) ? 1 : 220),
        curve: Curves.easeOutCubic,
      );
  }

  @override
  void didUpdateWidget(covariant NearbyPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.selectedId != widget.selectedId) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) resizeSheet(widget.selectedId == null ? .16 : .4);
      });
    }
  }

  NearbyFeed? feed;
  bool busy = false, started = false;
  String? error;
  // 시민 API 오류(점검·연결 실패·공개 준비 중 등). 홈·목록과 같은 안내와 재시도 규칙을 쓴다.
  ApiFailure? failure;
  String category = 'all';
  Map<String, double>? bounds;
  int generation = 0;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!started) {
      started = true;
      load();
    }
  }

  Future<void> load() async {
    final current = ++generation;
    final state = AppContext.of(context).state;
    setState(() {
      busy = true;
      error = null;
      failure = null;
      feed = null;
    });
    // 오류·장소 실패 안내가 접힌 시트 아래에 숨지 않게 보이는 높이로 올린다.
    void reveal() => WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) resizeSheet(.86);
    });
    try {
      final result = await nearbyRepository(state).load();
      if (mounted && generation == current) {
        setState(() => feed = result);
        // 목록 흐름(feed)의 업데이트 안내 자동 확인 횟수를 새로 센다(홈·목록과 같은 흐름).
        MaintenancePanel.reset('feed');
        if (!result.demo && state.placesMissing) reveal();
      }
    } catch (e) {
      if (mounted && generation == current) {
        setState(
          () => e is ApiFailure
              ? failure = e
              : error = '주변 소식을 불러오지 못했어요. 연결과 자료 형식을 확인한 뒤 다시 시도해주세요.',
        );
        reveal();
      }
    } finally {
      if (mounted && generation == current) setState(() => busy = false);
    }
  }

  void select(String? id) =>
      AppContext.of(context).go('/nearby', id == null ? {} : {'id': id});
  bool visible(NearbyNotice item) =>
      bounds == null ||
      (item.lat >= bounds!['south']! &&
          item.lat <= bounds!['north']! &&
          item.lng >= bounds!['west']! &&
          item.lng <= bounds!['east']!);
  @override
  Widget build(BuildContext context) {
    final items = (feed?.items ?? <NearbyNotice>[])
        .where((item) => category == 'all' || item.category == category)
        .toList();
    final selected = items
        .where((item) => item.id == widget.selectedId)
        .firstOrNull;
    final shown = items
        .where((item) => visible(item) || item.id == selected?.id)
        .toList();
    final placesMissing =
        feed?.demo == false && AppContext.of(context).state.placesMissing;
    return LayoutBuilder(
      builder: (context, constraints) => Stack(
        children: [
          Positioned.fill(
            child: ListenableBuilder(
              listenable: sheet,
              builder: (context, _) => nearbyMapView(
                bottomInset:
                    constraints.maxHeight *
                    (sheet.isAttached
                        ? sheet.size
                        : (widget.selectedId == null ? .16 : .4)),
                notices: items.map((item) => item.marker).toList(),
                selectedId: selected?.id,
                onSelect: select,
                onBounds: (value) {
                  if (mounted) setState(() => bounds = value);
                },
              ),
            ),
          ),
          Positioned(
            top: 0,
            left: 0,
            right: 0,
            child: SafeArea(
              bottom: false,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: mapTouchPanel(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 8),
                        decoration: BoxDecoration(
                          color: Palette.mist,
                          borderRadius: BorderRadius.circular(16),
                          boxShadow: const [
                            BoxShadow(color: Color(0x15000000), blurRadius: 16),
                          ],
                        ),
                        child: Row(
                          children: [
                            IconAction(
                              'left',
                              '홈으로 돌아가기',
                              onTap: () => AppContext.of(context).go('/home'),
                            ),
                            Expanded(
                              child: Text(
                                '내 주변',
                                style: type(19, weight: FontWeight.w700),
                              ),
                            ),
                            if (feed?.demo == true)
                              Text(
                                '예시',
                                style: type(11, color: Palette.accent),
                              ),
                            IconAction(
                              'clock',
                              busy ? '조회 중' : '새로고침',
                              onTap: busy ? null : load,
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 8),
                      SingleChildScrollView(
                        scrollDirection: Axis.horizontal,
                        child: Row(
                          children: [
                            for (final entry in categories.entries)
                              Padding(
                                padding: const EdgeInsets.only(right: 6),
                                child: ChoiceChip(
                                  label: Text(
                                    entry.value,
                                    style: type(
                                      12,
                                      color: category == entry.key
                                          ? Palette.accent
                                          : Palette.ink,
                                    ),
                                  ),
                                  backgroundColor: Colors.white,
                                  selectedColor: Palette.soft,
                                  selected: category == entry.key,
                                  onSelected: (_) {
                                    setState(() => category = entry.key);
                                    if (widget.selectedId != null) select(null);
                                  },
                                ),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          DraggableScrollableSheet(
            controller: sheet,
            initialChildSize: widget.selectedId == null ? .16 : .4,
            minChildSize: .16,
            maxChildSize: .86,
            snap: true,
            snapSizes: const [.16, .4, .86],
            builder: (context, controller) => mapTouchPanel(
              child: Container(
                decoration: const BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
                  boxShadow: [
                    BoxShadow(
                      color: Color(0x22000000),
                      blurRadius: 24,
                      offset: Offset(0, -4),
                    ),
                  ],
                ),
                child: ScrollConfiguration(
                  behavior: ScrollConfiguration.of(context).copyWith(
                    dragDevices: {
                      ...ScrollConfiguration.of(context).dragDevices,
                      PointerDeviceKind.mouse,
                    },
                  ),
                  child: ListView(
                    controller: controller,
                    padding: EdgeInsets.fromLTRB(
                      20,
                      0,
                      20,
                      24 + MediaQuery.paddingOf(context).bottom,
                    ),
                    children: [
                      Center(
                        child: Container(
                          key: const ValueKey('nearby-sheet-handle'),
                          width: 44,
                          height: 5,
                          margin: const EdgeInsets.symmetric(vertical: 14),
                          decoration: BoxDecoration(
                            color: const Color(0xffd8dbd5),
                            borderRadius: BorderRadius.circular(6),
                          ),
                        ),
                      ),
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              selected != null
                                  ? selected.title
                                  // 받기 전·실패·장소 실패 때는 0건으로 보이지 않게 한다.
                                  : feed == null || placesMissing
                                  ? '내 주변 소식'
                                  : '이 지역 소식 ${shown.length}건',
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: type(16, weight: FontWeight.w600),
                            ),
                          ),
                          if (selected != null)
                            IconAction(
                              'close',
                              '선택 해제',
                              onTap: () => select(null),
                            ),
                          UiButton(
                            '올려서 보기',
                            quiet: true,
                            onTap: () => resizeSheet(.86),
                          ),
                          UiButton(
                            '접기',
                            quiet: true,
                            onTap: () => resizeSheet(.16),
                          ),
                        ],
                      ),
                      if (busy)
                        const Skeleton(
                          label: '주변 소식을 불러오는 중',
                          child: ListRowsSkeleton(),
                        ),
                      if (failure != null)
                        ApiErrorPanel(failure!, onRetry: load, onRefresh: load),
                      if (error != null)
                        EmptyPanel(
                          '소식을 불러오지 못했어요',
                          error!,
                          action: '다시 조회',
                          onTap: load,
                        ),
                      if (selected != null) _card(selected, highlighted: true),
                      if (selected == null && feed != null && !placesMissing)
                        Text(
                          '소식을 누르면 자세한 내용을 볼 수 있어요.',
                          style: type(12, color: Palette.sub),
                        ),
                      const SizedBox(height: 12),
                      // 공지는 받았지만 장소(좌표)를 못 받았으면 핀이 하나도 없다. 소식이 없는 것과 구분한다.
                      if (feed != null && placesMissing)
                        EmptyPanel(
                          '장소 정보를 받지 못했어요',
                          '공지 목록은 받았지만 장소(좌표)를 받지 못해 지도에 표시할 수 없어요. 목록에서 안성시 전체로 볼 수 있어요.',
                          action: '다시 조회',
                          onTap: load,
                        )
                      else if (feed != null && shown.isEmpty)
                        Text(
                          '이 지역에는 소식이 없어요. 지도를 이동해보세요.',
                          style: type(13, color: Palette.sub),
                        ),
                      for (final item in shown.where(
                        (item) => item.id != selected?.id,
                      ))
                        _card(item),
                      if (feed != null)
                        Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: Text(
                            '${feed!.demo ? "예시 소식" : "공개 소식"} · 갱신 ${feed!.updatedAt.toUtc().toIso8601String().replaceFirst("T", " ").substring(0, 16)} UTC',
                            style: type(11, color: Palette.sub),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _card(NearbyNotice item, {bool highlighted = false}) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Pressable(
      label: '${item.title}, 상세 보기',
      onTap: () => AppContext.of(context).go('/nearby/detail', {'id': item.id}),
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: highlighted ? Palette.soft : Colors.white,
          border: highlighted ? null : Border.all(color: Palette.line),
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    categories[item.category]!,
                    style: type(11, color: Palette.accent),
                  ),
                ),
                if (item.status == 'cancelled')
                  Text('취소', style: type(11, color: Palette.red)),
                const UiIcon('chevron', size: 16, color: Palette.sub),
              ],
            ),
            const SizedBox(height: 6),
            Text(item.title, style: type(16, weight: FontWeight.w600)),
            const SizedBox(height: 7),
            Text(
              item.summary,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: type(13, color: Palette.sub),
            ),
            const SizedBox(height: 9),
            Text(
              '${item.address} · ${dateRange(item.start, item.end)}',
              style: type(11, color: Palette.sub),
            ),
          ],
        ),
      ),
    ),
  );
}
