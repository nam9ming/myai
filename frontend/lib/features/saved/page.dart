import 'package:material_ui/material_ui.dart';

import '../../app/app_context.dart';
import '../../core/ui.dart';

/// 공유 기기에서 관심정보를 한 번에 비운다. 건수와 지우는 범위를 먼저 보이고, 취소하면 아무것도 바꾸지 않는다.
Future<void> _confirmClear(BuildContext context, AppContext env) async {
  final count = env.state.saved.length;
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
  // 대화상자를 연 사이 다른 탭이 관심정보를 바꿨으면 확인받은 건수와 다르게 지우지 않는다.
  if (env.state.saved.length != count) {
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
    final unknown = app.saved.keys
        .where((id) => !known.any((n) => n.id == id))
        .toList();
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
        else if (shown.isEmpty && unknown.isEmpty)
          EmptyPanel(
            '달라진 소식이 아직 없어요.',
            '저장한 전체 소식도 살펴보세요.',
            action: '전체 관심정보 보기',
            onTap: () => env.go('/saved'),
          )
        else
          NoticeGrid(shown),
        if (unknown.isNotEmpty) ...[
          const SizedBox(height: 24),
          Text('저장한 공개본을 다시 확인해주세요.', style: type(16, weight: FontWeight.w600)),
          const SizedBox(height: 8),
          Text(
            '현재 불러온 자료에 없는 저장 항목입니다. 공개본 교체 또는 제공 범위 변경으로 조회되지 않을 수 있어요.',
            style: type(12, color: Palette.sub),
          ),
          for (final id in unknown)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: UiButton(
                '저장한 소식 확인',
                icon: 'chevron',
                returnTag: 'saved:$id',
                onTap: () => env.go('/detail', {
                  'id': id,
                  if (app.saved[id]?['snapshot_id'] is String)
                    'snapshot_id': app.saved[id]!['snapshot_id'],
                }),
              ),
            ),
        ],
      ],
    );
  }
}
