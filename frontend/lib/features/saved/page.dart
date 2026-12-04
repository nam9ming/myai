import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/keep_focus.dart';
import '../../core/ui.dart';
import '../../data/changes.dart';
import '../../data/models.dart';
import '../notices/detail_page.dart' show evidenceText;

class SavedPage extends StatelessWidget {
  final bool changedOnly;
  const SavedPage({super.key, this.changedOnly = false});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    final known = app.items.where((n) => app.saved.containsKey(n.id)).toList();
    final shown = known
        .where(
          (n) =>
              !changedOnly ||
              n.change != null ||
              (n.api?['history'] is List &&
                  (n.api!['history'] as List).isNotEmpty) ||
              // 시민 공지는 저장할 때의 검토 판(revision)과 지금 판이 다르면 바뀐 것으로 본다.
              (n.citizen &&
                  app.saved[n.id]?['revision_id'] is String &&
                  app.saved[n.id]!['revision_id'] != n.revisionId),
        )
        .toList();
    // 목록을 받는 중이거나 받지 못했으면 저장 공지가 목록에 없다고 단정하지 않는다.
    final ready = !app.loading && app.error == null;
    final unknown = ready
        ? app.saved.keys.where((id) => !known.any((n) => n.id == id)).toList()
        : const <String>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeading(
          '관심정보',
          description: app.storageFailed
              ? '다시 보고 싶은 소식을 모아두세요. 이번 방문 동안만 유지되며 새로고침하면 초기화됩니다.'
              : '다시 보고 싶은 소식을 모아두세요. 저장은 이 브라우저에서 유지됩니다.',
        ),
        Row(
          children: [
            UiButton(
              '전체 ${app.saved.length}',
              selected: !changedOnly,
              onTap: () => env.go('/saved'),
            ),
            const SizedBox(width: 12),
            UiButton(
              '변경 소식',
              selected: changedOnly,
              onTap: () => env.go('/saved', {'changed': '1'}),
            ),
          ],
        ),
        const SizedBox(height: 24),
        if (app.saved.isEmpty)
          EmptyPanel(
            '아직 저장한 소식이 없어요.',
            '소식 카드의 저장 버튼을 눌러 관심정보를 모아보세요.',
            onTap: () => env.go('/list'),
          )
        else if (!ready)
          // 다시 시도를 누르면 받는 동안 버튼이 사라진다. 초점은 이 구역이 지키고 상태는 바로 알린다.
          Focus(
            skipTraversal: true,
            child: Builder(
              builder: (area) => Semantics(
                liveRegion: true,
                child: EmptyPanel(
                  app.loading ? '공개 목록을 불러오는 중이에요.' : '공개 목록을 불러오지 못했어요.',
                  '목록을 받은 뒤 저장한 소식이 지금도 공개 중인지 맞춰 볼게요.',
                  action: '다시 시도',
                  onTap: app.loading
                      ? null
                      : () => unawaited(keepFocus(area, app.reload())),
                ),
              ),
            ),
          )
        else if (shown.isEmpty && unknown.isEmpty)
          EmptyPanel(
            '달라진 소식이 아직 없어요.',
            '저장한 전체 소식도 살펴보세요.',
            action: '전체 관심정보 보기',
            onTap: () => env.go('/saved'),
          )
        else if (changedOnly && app.mode == 'api')
          Column(children: [for (final n in shown) _SavedChange(n)])
        else
          NoticeGrid(shown),
        if (unknown.isNotEmpty) ...[
          const SizedBox(height: 24),
          Text('지금 공개 목록에 없는 저장 소식', style: type(16, weight: FontWeight.w600)),
          const SizedBox(height: 8),
          // 목록에 없다는 것만으로 공개 철회나 행사 취소로 단정하지 않는다.
          Text(
            '지금 불러온 공개본에서 찾지 못했어요. 최신 공개본에서 확인하거나 관심정보에서 해제할 수 있어요.',
            style: type(12, color: Palette.sub),
          ),
          for (final id in unknown)
            Padding(
              padding: const EdgeInsets.only(top: 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    app.saved[id]?['title'] is String
                        ? app.saved[id]!['title'] as String
                        : '제목을 저장하지 않은 소식',
                    style: type(14, weight: FontWeight.w600),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      UiButton(
                        '최신 공개본에서 확인',
                        icon: 'chevron',
                        onTap: () => unawaited(_openLatest(context, id)),
                      ),
                      UiButton(
                        '관심정보에서 해제',
                        onTap: () {
                          app.removeSaved(id);
                          env.toast('관심정보에서 해제했어요.');
                        },
                      ),
                    ],
                  ),
                ],
              ),
            ),
        ],
      ],
    );
  }
}

/// 지금 공개본에 상세를 물으면 404뿐이라 최신 목록부터 다시 받는다. 거기 있으면 그 공개본으로 상세를 열고,
/// 없으면 그렇다고만 알린다(철회·취소로 단정하지 않는다). 목록을 못 받으면 화면의 목록 실패 안내가 대신 알린다.
Future<void> _openLatest(BuildContext context, String id) async {
  final env = AppContext.of(context), app = env.state;
  await app.reload();
  if (!context.mounted || app.error != null) return;
  if (app.items.any((n) => n.id == id))
    env.go('/detail', {
      'id': id,
      if (app.repository.snapshot != null)
        'snapshot_id': app.repository.snapshot!,
    });
  else
    env.toast('최신 공개본에도 없는 소식이에요.');
}

/// 저장한 뒤 판(revision)이 바뀐 시민 공지. 지금 공개본의 상세 이력에서 저장한 판을 찾아
/// 일정·장소·비용의 전후와 근거를 보여 준다. 찾지 못하면 값을 지어내지 않고 바뀌었다는 것만 알린다.
class _SavedChange extends StatefulWidget {
  final Notice notice;
  const _SavedChange(this.notice);
  @override
  State<_SavedChange> createState() => _SavedChangeState();
}

class _SavedChangeState extends State<_SavedChange> {
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state, n = widget.notice;
    final revision = app.saved[n.id]?['revision_id'];
    Widget note(String text) => Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Semantics(
        liveRegion: true,
        child: Text(text, style: type(12, color: Palette.sub)),
      ),
    );
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: Palette.mist,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Pressable(
            label: '${n.title}, 상세 보기',
            onTap: () => env.go('/detail', {
              'id': n.id,
              if (n.snapshotId != null) 'snapshot_id': n.snapshotId!,
            }),
            // 짧은 제목도 누르기 영역이 44px 이상이 되게 한다.
            child: Container(
              constraints: const BoxConstraints(minHeight: 44),
              alignment: Alignment.centerLeft,
              child: Text(n.title, style: type(15, weight: FontWeight.w600)),
            ),
          ),
          // 다시 시도를 누르면 기다리는 동안 버튼이 사라진다. 초점은 이 구역이 지킨다(keepFocus).
          Focus(
            skipTraversal: true,
            child: FutureBuilder<Notice?>(
              future: app.detail(n.id),
              builder: (context, result) {
                if (result.connectionState != ConnectionState.done)
                  return note('저장할 때와 달라진 점을 확인하는 중이에요.');
                final error = result.error;
                if (error != null) {
                  final retired =
                      error is ApiFailure && error.code == 'SNAPSHOT_RETIRED';
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      note(
                        retired
                            ? '새 공개본이 나와 목록을 다시 받아야 비교할 수 있어요.'
                            : '달라진 점을 불러오지 못했어요.',
                      ),
                      const SizedBox(height: 8),
                      retired
                          ? UiButton(
                              '새 공개본으로 다시 보기',
                              onTap: () => unawaited(app.reload()),
                            )
                          : UiButton(
                              '다시 시도',
                              onTap: () {
                                setState(() => app.retryDetail(n.id));
                                unawaited(keepFocus(context, app.detail(n.id)));
                              },
                            ),
                    ],
                  );
                }
                final diff = savedFactChanges(
                  result.data?.api,
                  revision is String ? revision : null,
                );
                if (diff == null)
                  return note(
                    '공개본이 바뀌었어요. 저장할 때 값과 비교할 수 없어 상세에서 지금 내용을 확인해주세요.',
                  );
                if (diff.isEmpty)
                  return note('공개본이 바뀌었어요. 일정·장소·비용은 저장할 때와 같아요.');
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [for (final d in diff) _FactDiff(d)],
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}

class _FactDiff extends StatelessWidget {
  final FactChange change;
  const _FactDiff(this.change);

  Widget _side(String when, String value, List<String> quotes, bool old) =>
      Padding(
        padding: const EdgeInsets.only(top: 6),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text.rich(
              TextSpan(
                children: [
                  TextSpan(
                    text: '$when  ',
                    style: type(12, color: Palette.sub),
                  ),
                  TextSpan(
                    text: value,
                    style: old
                        ? type(
                            13,
                            color: Palette.sub,
                          ).copyWith(decoration: TextDecoration.lineThrough)
                        : type(13, weight: FontWeight.w600),
                  ),
                ],
              ),
            ),
            for (final q in quotes)
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text(
                  '근거 “${evidenceText(q)}”',
                  style: type(11, color: Palette.sub),
                ),
              ),
          ],
        ),
      );

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 14),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          change.label,
          style: type(12, color: Palette.green, weight: FontWeight.w600),
        ),
        _side('저장할 때', change.before, change.beforeQuotes, true),
        _side('지금', change.after, change.afterQuotes, false),
      ],
    ),
  );
}
