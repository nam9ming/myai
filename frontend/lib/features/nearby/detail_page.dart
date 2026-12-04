import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/models.dart';
import 'data.dart';
import '../../core/skeleton.dart';

class NearbyDetailPage extends StatefulWidget {
  final String id;
  const NearbyDetailPage({super.key, required this.id});
  @override
  State<NearbyDetailPage> createState() => _NearbyDetailPageState();
}

class _NearbyDetailPageState extends State<NearbyDetailPage> {
  Future<NearbyFeed>? pending;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final repo = nearbyRepository(AppContext.of(context).state);
    pending ??= repo.cached == null ? repo.load() : Future.value(repo.cached!);
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<NearbyFeed>(
    future: pending,
    builder: (context, snapshot) {
      final env = AppContext.of(context);
      void reload() => setState(() {
        pending = nearbyRepository(env.state).load();
      });
      // 지도 목록을 받았으면 목록 흐름(feed)의 업데이트 안내 자동 확인 횟수를 새로 센다(지도 시트와 같은 흐름).
      if (snapshot.hasData) MaintenancePanel.reset('feed');
      final item = snapshot.data?.items
          .where((item) => item.id == widget.id)
          .firstOrNull;
      final summary = item?.summary.trim() ?? '';
      final description = item?.description.trim() ?? '';
      final paragraphs = description.split(RegExp(r'\r?\n\s*\r?\n'));
      final detail = paragraphs.first.trim() == summary
          ? paragraphs.skip(1).join('\n\n')
          : description;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          UiButton(
            '지도로 돌아가기',
            quiet: true,
            icon: 'left',
            onTap: () => env.go('/nearby', {'id': widget.id}),
          ),
          const SizedBox(height: 24),
          if (snapshot.connectionState != ConnectionState.done)
            const Skeleton(label: '소식을 불러오는 중', child: DetailSkeleton())
          // 시민 API 오류(점검·연결 실패 등)는 지도 시트·홈·목록과 같은 안내와 재시도 규칙을 쓴다.
          else if (snapshot.error is ApiFailure)
            ApiErrorPanel(
              snapshot.error as ApiFailure,
              onRetry: reload,
              onRefresh: reload,
            )
          else if (snapshot.hasError)
            EmptyPanel(
              '소식을 불러오지 못했어요',
              '연결과 자료 형식을 확인해주세요.',
              action: '다시 조회',
              onTap: reload,
            )
          // 장소(좌표)만 못 받았으면 이 장소를 찾을 수 없을 뿐이다. 없는 소식으로 보이지 않게 한다.
          else if (item == null &&
              !snapshot.data!.demo &&
              env.state.placesMissing)
            EmptyPanel(
              '장소 정보를 받지 못했어요',
              '공지 목록은 받았지만 장소(좌표)를 받지 못해 이 장소 소식을 열 수 없어요.',
              action: '다시 조회',
              onTap: reload,
            )
          else if (item == null)
            EmptyPanel(
              '소식을 찾을 수 없어요',
              '자료가 갱신되었거나 더 이상 제공되지 않는 소식이에요.',
              action: '주변 소식 보기',
              onTap: () => env.go('/nearby'),
            )
          else ...[
            Text(
              '${categories[item.category]}${snapshot.data!.demo ? " · 예시" : ""}',
              style: type(12, color: Palette.accent),
            ),
            const SizedBox(height: 10),
            Text(item.title, style: type(28, weight: FontWeight.w700)),
            DetailSection(
              '소식 안내',
              children: [
                if (summary.isNotEmpty)
                  Text(summary, style: type(16, weight: FontWeight.w500)),
                if (detail.isNotEmpty) ...[
                  if (summary.isNotEmpty) const SizedBox(height: 8),
                  SelectableText(detail, style: type(14, height: 1.8)),
                ],
              ],
            ),
            DetailSection(
              '장소와 일정',
              children: [
                _detailRow('장소', item.address),
                const Divider(height: 20, color: Palette.line),
                _detailRow('일정', dateRange(item.start, item.end)),
                const Divider(height: 20, color: Palette.line),
                _detailRow(
                  '진행 상태',
                  const {
                    'scheduled': '진행 예정',
                    'ongoing': '진행 중',
                    'cancelled': '취소',
                    'unknown': '확인 필요',
                  }[item.status]!,
                  color: item.status == 'cancelled' ? Palette.red : Palette.ink,
                ),
              ],
            ),
            const SizedBox(height: 24),
            if (item.noticeId != null) ...[
              UiButton(
                '소식 자세히 보기',
                primary: true,
                icon: 'chevron',
                returnTag: 'nearby:${item.noticeId}',
                onTap: () => env.go('/detail', {
                  'id': item.noticeId!,
                  if (item.snapshotId != null) 'snapshot_id': item.snapshotId!,
                }),
              ),
              const SizedBox(height: 12),
            ],
            if (item.sourceUrl != null)
              UiButton(
                '원문 보기',
                primary: true,
                icon: 'external',
                onTap: () {
                  if (!env.state.browser.open(item.sourceUrl!))
                    env.toast('원문을 열지 못했어요.');
                },
              ),
            const SizedBox(height: 20),
            Text(
              '자료 갱신 ${snapshot.data!.updatedAt.toUtc().toIso8601String()} UTC',
              style: type(11, color: Palette.sub),
            ),
          ],
        ],
      );
    },
  );

  Widget _detailRow(String label, String value, {Color color = Palette.ink}) =>
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Flexible(
            flex: 1,
            fit: FlexFit.tight,
            child: Text(label, style: type(13, color: Palette.sub)),
          ),
          const SizedBox(width: 12),
          Expanded(
            flex: 4,
            child: Text(value, style: type(14, color: color)),
          ),
        ],
      );
}
