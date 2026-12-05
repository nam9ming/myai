import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/keep_focus.dart';
import '../../core/ui.dart';
import '../../data/changes.dart';
import '../../data/models.dart';
import '../notices/detail_page.dart' show evidenceText;

/// 공유 기기에서 관심정보를 한 번에 비운다. 건수와 지우는 범위를 먼저 보이고, 취소하면 아무것도 바꾸지 않는다.
Future<void> _confirmClear(BuildContext context, AppContext env) async {
  final count = env.state.saved.length, ids = env.state.saved.keys.toSet();
  final confirmed = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(
        '관심정보 $count건을 모두 지울까요?',
        style: type(19, weight: FontWeight.w600),
      ),
      content: Text(
        '이 브라우저에 저장한 관심정보 $count건을 지워요. 지운 뒤에는 되돌릴 수 없어요. 관심 지역·분야 설정은 그대로 남아요.',
        style: type(13, color: Palette.sub),
      ),
      actions: [
        UiButton('취소', onTap: () => Navigator.pop(context, false)),
        UiButton(
          '$count건 모두 지우기',
          primary: true,
          onTap: () => Navigator.pop(context, true),
        ),
      ],
    ),
  );
  if (confirmed != true) return;
  // 대화상자를 연 사이 다른 탭이 관심정보를 바꿨으면 확인받은 것과 다르게 지우지 않는다.
  // 그 탭의 storage 이벤트를 아직 받지 못했을 수 있어 저장소를 다시 읽고, 건수가 같아도 공지가 바뀌었는지 본다.
  env.state.syncSaved();
  final latest = env.state.saved.keys.toSet();
  if (latest.length != ids.length || !latest.containsAll(ids)) {
    env.toast('다른 창에서 관심정보가 바뀌었어요. 건수를 확인하고 다시 눌러주세요.');
    return;
  }
  env.toast(switch (env.state.clearSaved()) {
    true => '관심정보 $count건을 지웠어요.',
    false => '화면에서는 지웠지만 이 브라우저 저장소에 남아 있어요. 브라우저 설정에서 이 사이트 데이터를 지워주세요. 관심 지역·분야 설정도 함께 지워져요.',
    null => '관심정보 $count건을 화면에서 지웠어요. 이 브라우저는 저장소를 막고 있어 새로고침해도 다시 읽지 않아요.',
  });
}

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
        Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            UiButton(
              '전체 ${app.saved.length}',
              selected: !changedOnly,
              onTap: () => env.go('/saved'),
            ),
            UiButton(
              '변경 소식',
              selected: changedOnly,
              onTap: () => env.go('/saved', {'changed': '1'}),
            ),
            if (app.saved.isNotEmpty)
              UiButton(
                '전체 삭제',
                quiet: true,
                icon: 'close',
                onTap: () => _confirmClear(context, env),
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
        else if (!ready && app.error?.code == 'MAINTENANCE')
          // 배포 중에는 홈·목록과 같은 업데이트 안내를 보이고 스스로 다시 확인한다.
          ApiErrorPanel(
            app.error!,
            onRetry: () => unawaited(app.reload()),
            onRefresh: () => unawaited(app.reload()),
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
                        // 상세가 열렸다면 그 공지는 최신 목록에 있어, 돌아온 화면에서는 카드로 보인다.
                        returnTag: 'card:$id',
                        onTap: () => unawaited(_openLatest(context, id)),
                      ),
                      UiButton(
                        '관심정보에서 해제',
                        onTap: () {
                          app.removeSaved(id);
                          // 저장 단추의 해제와 같은 안내: 브라우저에 반영하지 못했으면 성공처럼 알리지 않는다.
                          env.toast(
                            app.savedWriteFailed
                                ? '관심정보에서 뺐지만 이 브라우저에 반영하지 못했어요. 새로고침하면 다시 보일 수 있어요.'
                                : '관심정보에서 해제했어요.',
                          );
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
            // 전체 탭의 카드와 같은 이름이라 어느 탭에서 돌아와도 이 공지로 초점이 온다.
            returnTag: 'card:${n.id}',
            onTap: () => env.go('/detail', {
              'id': n.id,
              if (n.snapshotId != null) 'snapshot_id': n.snapshotId!,
            }),
            // 짧은 제목도 누르기 영역이 44px 이상이 되게 한다. 아래 안내가 상세를 보라고 하므로
            // 홈 일정표 줄처럼 화살표를 붙여 누르면 상세가 열린다는 것을 보인다.
            child: Container(
              constraints: const BoxConstraints(minHeight: 44),
              alignment: Alignment.centerLeft,
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      n.title,
                      style: type(15, weight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 8),
                  const UiIcon('chevron', size: 16, color: Palette.sub),
                ],
              ),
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
