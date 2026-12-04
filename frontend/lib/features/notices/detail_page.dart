import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../app/app_context.dart';
import '../../app/app_state.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/models.dart';
import '../../core/skeleton.dart';

String kstText(dynamic value) {
  if (value is! String) return '미기재';
  final d = DateTime.tryParse(value);
  if (d == null) return '미기재';
  if (value.length == 10) return value.replaceAll('-', '.');
  final kst = d.toUtc().add(const Duration(hours: 9));
  return '${kst.year}.${kst.month.toString().padLeft(2, '0')}.${kst.day.toString().padLeft(2, '0')} ${kst.hour.toString().padLeft(2, '0')}:${kst.minute.toString().padLeft(2, '0')} KST';
}

/// 근거 인용의 맨 앞 목록 기호 하나(❍·○·● 등, 또는 뒤에 공백이 오는 '-'·'–')만 뗀다.
/// '-3℃'처럼 숫자 앞 부호나 그 밖의 글자는 원문 그대로 둔다.
String evidenceText(String quote) {
  final text = quote.replaceFirst(
    RegExp(r'^\s*(?:[❍○●◦•·∙※□■▶▷◆◇]\s*|[-–]\s+)'),
    '',
  );
  return text.isEmpty ? quote : text;
}

const _citizenHistoryKinds = {
  'first_observed': '처음 공개 확인',
  'observed': '공개 상태 확인',
  'changed': '공개 내용 변경',
  'withdrawn': '공개 목록에서 제외',
  'restored': '다시 공개',
};

const _fieldLabels = {
  'title': '제목',
  'lifecycle': '공개 상태',
  'applicability': '적용 대상',
  'exceptions': '예외',
  'route_names': '노선',
  'stop_names': '정류장',
  'directions': '방향',
  'occurrences': '진행 일정',
  'locations': '장소',
  'date_start': '시작일',
  'date_end': '종료일',
  'time_start': '시작 시각',
  'time_end': '종료 시각',
  'name': '이름',
  'address': '주소',
};
String humanFact(dynamic value) {
  if (value == null) return '미기재 · 확인 필요';
  if (value is List)
    return value.isEmpty ? '없음 (명시됨)' : value.map(humanFact).join('\n');
  if (value is Map) {
    if (value.containsKey('value')) return humanFact(value['value']);
    final known = value.entries.where((e) => _fieldLabels.containsKey(e.key));
    return known.isEmpty
        ? '세부 변경 내용은 근거와 원문을 확인해주세요.'
        : known
              .map((e) => '${_fieldLabels[e.key]}: ${humanFact(e.value)}')
              .join('\n');
  }
  return switch (value.toString()) {
    'active' => '유효',
    'cancelled' => '취소',
    'uncertain' => '확인 필요',
    _ => value.toString(),
  };
}

List<Map<String, dynamic>> sourceRefs(Notice n) =>
    ((n.api?['source_refs'] as List?) ?? [])
        .map((j) => Map<String, dynamic>.from(j))
        .toList();
bool fixtureSource(Notice n, Map<String, dynamic> source) {
  final host = Uri.tryParse(source['url'] as String? ?? '')?.host ?? '';
  return n.synthetic ||
      source['is_fixture'] == true ||
      host == 'example.org' ||
      host.endsWith('.example.org');
}

Future<void> showSource(
  BuildContext context,
  Notice n, {
  Map<String, dynamic>? source,
  bool addressOnly = false,
}) async {
  final env = AppContext.of(context), refs = sourceRefs(n);
  final chosen = source ?? (refs.isEmpty ? <String, dynamic>{} : refs.first);
  final fixture = fixtureSource(n, chosen),
      raw = chosen['url'] as String?,
      uri = Uri.tryParse(raw ?? '');
  final valid =
      uri != null &&
      ['http', 'https'].contains(uri.scheme) &&
      uri.host.isNotEmpty;
  if (!fixture && valid && !addressOnly) {
    env.state.browser.open(raw!);
    env.toast('원문을 새 탭에서 열었어요. 열리지 않으면 원문 주소 확인·복사를 이용해주세요.');
    return;
  }
  await showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(
        fixture
            ? '예시 소식 안내'
            : valid
            ? '원문 주소 확인'
            : '원문 미제공',
        style: type(19, weight: FontWeight.w600),
      ),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              fixture
                  ? '이 소식은 화면 체험을 위한 예시입니다. 실제 신청 원문을 제공하지 않아요.'
                  : valid
                  ? '원문은 외부 사이트에서 열립니다. 열리지 않으면 주소를 복사해 확인해주세요.'
                  : '공개된 원문 주소가 없습니다. 제공 기관과 확인 상태를 살펴주세요.',
              style: type(13, color: Palette.sub),
            ),
            if (!fixture && valid) ...[
              const SizedBox(height: 16),
              SelectableText(raw!, style: type(12)),
            ],
          ],
        ),
      ),
      actions: [
        if (!fixture && valid) ...[
          TextButton(
            onPressed: () async {
              try {
                await Clipboard.setData(ClipboardData(text: raw!));
                if (context.mounted) env.toast('원문 주소를 복사했어요.');
              } catch (_) {
                if (context.mounted)
                  env.toast('복사하지 못했어요. 표시된 주소를 선택해 복사해주세요.');
              }
            },
            child: const Text('주소 복사'),
          ),
          TextButton(
            onPressed: () => env.state.browser.open(raw!),
            child: const Text('새 탭에서 열기'),
          ),
        ],
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('닫기'),
        ),
      ],
    ),
  );
}

class NoticeDetailPage extends StatefulWidget {
  final String id;
  final String? snapshot;
  const NoticeDetailPage({super.key, required this.id, this.snapshot});
  @override
  State<NoticeDetailPage> createState() => _NoticeDetailPageState();
}

class _NoticeDetailPageState extends State<NoticeDetailPage> {
  // 목록을 기다리다 상세를 기다리는 단계로 넘어가도 같은 스켈레톤을 이어 써서 다시 숨거나 알림이 겹치지 않게 한다.
  final _skeleton = GlobalKey();
  Future<Notice?>? pending;
  final contentKey = GlobalKey(), summaryKey = GlobalKey();
  RenderBox? contentBox, summaryBox;
  int? pendingFeed;
  // 마지막으로 보인 본문. 목록 갱신으로 다시 부르는 동안·실패해도 같은 공지면 그대로 보인다.
  Notice? shown;
  // 업데이트 안내의 자동 확인 횟수는 공지·공개본(주소에 없으면 실제로 요청한 현재 공개본)마다 따로 센다.
  String _flow(AppState app) =>
      'detail:${widget.id}:${widget.snapshot ?? app.repository.snapshot ?? ''}';
  // 사실 행의 '근거 n'을 누르면 해당 원문 문장으로 옮겨 잠깐 강조한다.
  final _evidenceKeys = <String, GlobalKey>{};
  String? _highlight;
  Timer? _highlightTimer;

  @override
  void dispose() {
    _highlightTimer?.cancel();
    super.dispose();
  }

  void _showEvidence(String id) {
    final target = _evidenceKeys[id]?.currentContext;
    if (target == null) return;
    unawaited(
      Scrollable.ensureVisible(
        target,
        alignment: .15,
        duration: reducedMotion(context)
            ? Duration.zero
            : const Duration(milliseconds: 350),
        curve: Curves.easeOutCubic,
      ),
    );
    setState(() => _highlight = id);
    _highlightTimer?.cancel();
    _highlightTimer = Timer(const Duration(milliseconds: 1600), () {
      if (mounted) setState(() => _highlight = null);
    });
  }

  @override
  void didUpdateWidget(NoticeDetailPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.id != oldWidget.id || widget.snapshot != oldWidget.snapshot) {
      pending = null;
      shown = null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    if (!app.isPrototype && app.loading && widget.snapshot == null)
      return Skeleton(
        key: _skeleton,
        label: '상세를 불러오는 중',
        child: const DetailSkeleton(),
      );
    // 목록이 새로 반영되면(장소 정보 포함) 상세를 다시 불러 지역 표시를 목록과 맞춘다.
    if (pendingFeed != app.feedVersion) {
      pending = null;
      pendingFeed = app.feedVersion;
    }
    pending ??= app.detail(widget.id, snapshot: widget.snapshot);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // 화살표를 글자 앞에 둔 테두리 단추로, 상자 왼쪽 선을 본문 왼쪽 선에 맞춘다.
        // 모바일은 아래 고정 줄(DetailActions)에 둔다.
        if (!mobile(context)) ...[
          UiButton(
            _backLabel(env),
            icon: 'back',
            iconFirst: true,
            onTap: env.back,
          ),
          const SizedBox(height: 18),
        ],
        FutureBuilder<Notice?>(
          future: pending,
          builder: (context, result) {
            // 같은 공개본을 다시 부르는 동안이나 일시 실패(재시도 가능)일 때만 보던 본문을 유지한다.
            // 공개본이 바뀌었거나 공지가 없거나 공개본이 폐기된 경우는 옛 본문을 보이지 않는다.
            final waiting = result.connectionState != ConnectionState.done;
            final transient =
                result.hasError &&
                result.error is ApiFailure &&
                (result.error as ApiFailure).retryable;
            final keep =
                shown != null &&
                shown!.snapshotId ==
                    (widget.snapshot ?? app.repository.snapshot) &&
                (waiting || transient);
            if (keep) return _content(context, shown!);
            if (!waiting) shown = null;
            if (result.connectionState != ConnectionState.done)
              return Skeleton(
                key: _skeleton,
                label: '상세를 불러오는 중',
                child: const DetailSkeleton(),
              );
            if (result.hasError) {
              final error = result.error is ApiFailure
                  ? result.error as ApiFailure
                  : const ApiFailure('PROTOCOL_ERROR', '상세 응답을 읽지 못했어요.');
              return ApiErrorPanel(
                error,
                flow: _flow(app),
                onRetry: () {
                  app.retryDetail(widget.id, snapshot: widget.snapshot);
                  setState(() => pending = null);
                },
                onRefresh: () async {
                  await app.reload();
                  if (context.mounted)
                    env.go('/detail', {
                      'id': widget.id,
                      if (error.currentSnapshotId != null)
                        'snapshot_id': error.currentSnapshotId!,
                    });
                },
              );
            }
            final n = result.data;
            // 돌아가기는 위(데스크톱)·아래 고정 줄(모바일)의 뒤로 가기 하나로 둔다.
            if (n == null)
              return const EmptyPanel(
                '소식을 찾을 수 없어요.',
                '주소가 잘못되었거나 공개되지 않은 소식이에요.',
              );
            shown = n;
            // 상세를 받았으면 상세 흐름의 업데이트 안내 자동 확인 횟수를 새로 센다.
            MaintenancePanel.reset(_flow(app));
            return _content(context, n);
          },
        ),
      ],
    );
  }

  /// 상세 본문(요약·본문). 목록 갱신으로 다시 부르는 동안에도 같은 모양으로 그린다.
  Widget _content(BuildContext context, Notice n) {
    final summary = KeyedSubtree(key: summaryKey, child: _summary(context, n));
    if (mobile(context))
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _header(context, n),
          const SizedBox(height: 20),
          summary,
          KeyedSubtree(key: contentKey, child: _body(context, n)),
        ],
      );
    // 읽는 순서: 제목 → 요약 → 공지 내용·근거. 오른쪽 카드는 한눈에 보기와 원문 보기.
    final body = KeyedSubtree(
      key: contentKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [_header(context, n), _body(context, n)],
      ),
    );
    // 재배치 중 비활성화된 요소를 읽지 않도록 레이아웃 이후 참조한다.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final left = contentKey.currentContext?.findRenderObject();
      final right = summaryKey.currentContext?.findRenderObject();
      contentBox = left is RenderBox ? left : null;
      summaryBox = right is RenderBox ? right : null;
    });
    final position = Scrollable.of(context).position;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(child: body),
        SizedBox(width: MediaQuery.sizeOf(context).width <= 1020 ? 28 : 48),
        SizedBox(
          width: MediaQuery.sizeOf(context).width <= 1020 ? 300 : 360,
          child: ListenableBuilder(
            listenable: position,
            builder: (_, child) {
              final leftBox = contentBox, rightBox = summaryBox;
              final left =
                      leftBox != null && leftBox.attached && leftBox.hasSize
                      ? leftBox.size.height
                      : 0.0,
                  right =
                      rightBox != null && rightBox.attached && rightBox.hasSize
                      ? rightBox.size.height
                      : 0.0;
              final offset = (position.pixels - 60).clamp(
                0.0,
                math.max(0, left - right),
              );
              return Transform.translate(
                offset: Offset(0, offset.toDouble()),
                child: child,
              );
            },
            child: summary,
          ),
        ),
      ],
    );
  }

  Widget _summary(BuildContext context, Notice n) {
    final env = AppContext.of(context), saved = env.state.saved[n.id];
    final outdated =
        saved != null &&
        n.snapshotId != null &&
        saved['snapshot_id'] != n.snapshotId;
    final small = mobile(context);
    return Container(
      width: double.infinity,
      padding: EdgeInsets.all(boxInset(context) - (small ? 0 : 1)),
      decoration: BoxDecoration(
        color: small ? Palette.background : Palette.paper,
        border: small ? null : Border.all(color: Palette.line),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('한눈에 보기', style: type(14, weight: FontWeight.w600)),
          const SizedBox(height: 14),
          _fact(
            '신청 기간',
            n.applicationText ??
                (n.applyStart == null && n.deadline == null
                    ? '신청 기간 미기재'
                    : dateRange(n.applyStart, n.deadline)),
          ),
          _fact('진행 기간', n.scheduleText ?? dateRange(n.start, n.end)),
          if (n.hours != null) _fact('진행 시간', n.hours!),
          _fact('장소', n.place ?? '장소 확인 필요'),
          _fact('대상', n.target),
          _fact('비용', n.costLabel),
          if (n.classification != null)
            _fact('조건 조회', switch (n.classification) {
              'candidate' => '시간·거리 조건이 맞는 후보',
              'needs_check' => '추가 확인 필요',
              'cancelled' => '취소',
              _ => '계산 결과 확인 필요',
            }),
          if (n.api != null && !n.citizen) ...[
            _fact(
              '거리',
              n.api!['distance_m'] == null
                  ? '계산 결과 미제공'
                  : '${n.api!['distance_m']}m · 기준: ${_distanceBasis(n.api!['distance_basis'])}',
            ),
            _fact(
              '시간 중첩',
              n.api!['time_overlap_minutes'] == null
                  ? '계산 결과 미제공'
                  : '${n.api!['time_overlap_minutes']}분',
            ),
          ],
          if (outdated)
            Container(
              padding: const EdgeInsets.all(12),
              color: Palette.soft,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '저장한 뒤 공개본이 바뀌었어요. 현재 내용을 확인한 뒤 저장 정보를 갱신할 수 있어요.',
                    style: type(12),
                  ),
                  UiButton(
                    '저장 정보 갱신',
                    quiet: true,
                    leftAligned: true,
                    onTap: () {
                      env.state.refreshSaved(n);
                      env.toast(
                        env.state.savedWriteFailed
                            ? '현재 공개본으로 바꿨지만 이 브라우저에 저장하지 못했어요. 새로고침하면 달라질 수 있어요.'
                            : '현재 공개본으로 저장 정보를 갱신했어요.',
                      );
                    },
                  ),
                ],
              ),
            ),
          const SizedBox(height: 15),
          // 모바일은 아래 고정 줄을 뒤로 가기에 쓰므로 저장만 요약 안(엄지가 닿는 화면 아래쪽)에 둔다.
          // 높이 약 720px 이상이면 첫 화면에 보이고, 그보다 낮으면 조금 내려야 보인다.
          small ? SaveButton(n, labeled: true) : _actions(context, n),
          const SizedBox(height: 13),
          Text(
            n.synthetic
                ? '실제 신청 원문이 없는 예시 정보입니다.'
                : '신청 자격과 최신 일정은 원문에서 확인해주세요.',
            style: type(11, color: Palette.sub),
          ),
          if (sourceRefs(n).any((s) => !fixtureSource(n, s)))
            UiButton(
              '원문 주소 확인·복사',
              quiet: true,
              leftAligned: true,
              icon: 'external',
              onTap: () => unawaited(showSource(context, n, addressOnly: true)),
            ),
        ],
      ),
    );
  }

  // 분야·상태, 제목, 기관·지역. 본문 열 맨 위(좁은 화면은 요약 카드 위)에 둔다.
  Widget _header(BuildContext context, Notice n) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(
            categories[n.category] == null
                ? '공개 소식'
                : n.allCategories.map((c) => categories[c] ?? c).join(' · '),
            style: type(12, color: Palette.green, weight: FontWeight.w500),
          ),
          // 목록 카드와 같은 기준으로 지난 소식을 표시한다(행사 취소는 배지가 먼저 본다).
          NoticeBadge(n, past: AppContext.of(context).state.ended(n)),
          if (n.synthetic) Text('예시 자료', style: type(11, color: Palette.sub)),
        ],
      ),
      const SizedBox(height: 12),
      Semantics(
        header: true,
        child: SelectableText(
          n.title,
          style: type(
            mobile(context) ? 24 : 30,
            weight: FontWeight.w600,
            height: 1.45,
            spacing: -1.1,
          ),
        ),
      ),
      const SizedBox(height: 10),
      Text(
        '${n.agency} · ${n.districtLabel}',
        style: type(13, color: Palette.sub),
      ),
    ],
  );

  String _distanceBasis(dynamic v) => switch (v) {
    'point' => '기준 지점',
    'straight_line' => '직선 거리',
    null => '서버 제공 기준',
    _ => '서버 제공 기준',
  };
  Widget _fact(String label, String value) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 68,
          child: Text(label, style: type(12, color: Palette.sub, height: 1.75)),
        ),
        Expanded(child: Text(value, style: type(14, height: 1.6))),
      ],
    ),
  );
  Widget _heading(String text, {String? note}) => Padding(
    padding: const EdgeInsets.only(top: 40, bottom: 14),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(
            text,
            style: type(19, weight: FontWeight.w600, spacing: -.5),
          ),
        ),
        if (note != null) ...[
          const SizedBox(height: 4),
          Text(note, style: type(12, color: Palette.sub)),
        ],
      ],
    ),
  );
  Widget _body(BuildContext context, Notice n) {
    final raw = n.api;
    // 시민 공지의 occurrences·locations는 FieldValue라 기존 목록 화면에 넣지 않는다.
    final occurrences = n.citizen ? [] : (raw?['occurrences'] as List?) ?? [];
    final locations = n.citizen ? [] : (raw?['locations'] as List?) ?? [];
    final history = (raw?['history'] as List?) ?? [];
    final citizenChanges = citizenDetailChanges(raw?['citizen_history']);
    final fields = (raw?['field_values'] as Map?) ?? {};
    final refs = sourceRefs(n);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (n.poster != null)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(13),
              child: AspectRatio(
                aspectRatio: 4 / 3,
                child: SvgPicture.asset(
                  'assets/posters/${n.poster}',
                  fit: BoxFit.contain,
                  errorBuilder: (_, __, ___) =>
                      const Center(child: Text('포스터를 불러오지 못했어요.')),
                ),
              ),
            ),
          ),
        // 시민 공지는 AI 요약이 있을 때만 요약 칸을 둔다(없으면 빈 안내 문구 대신 바로 공지 내용으로).
        if (!n.citizen || n.description.isNotEmpty || n.synthetic)
          DetailSection(
            n.citizen && n.description.isEmpty
                ? '예시 자료 안내'
                : n.citizen
                ? '요약'
                : '소식 안내',
            children: [
              if (n.citizen && n.description.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Text(
                    '공지 원문을 AI로 정리한 내용이에요. 아래 근거와 원문으로 확인할 수 있어요.',
                    style: type(12, color: Palette.sub),
                  ),
                ),
              if (!n.citizen || n.description.isNotEmpty)
                SelectableText(
                  n.description.isEmpty
                      ? '공개된 일정과 대상·예외, 근거를 함께 확인해주세요.'
                      : n.description,
                  style: type(15, height: 1.8),
                ),
              if (n.synthetic) ...[
                if (!n.citizen || n.description.isNotEmpty)
                  const Divider(height: 24, color: Palette.line),
                Text(
                  '이 화면은 예시 자료입니다. 실제 사업·일정·신청 가능 여부를 보장하지 않습니다.',
                  style: type(12, color: Palette.sub),
                ),
              ],
            ],
          ),
        if (n.citizen) ..._citizenBody(raw!),
        if (raw == null && n.conditions.isNotEmpty)
          DetailSection(
            '신청 전에 확인해주세요',
            children: [
              for (final (index, text) in n.conditions.indexed) ...[
                if (index > 0) const Divider(height: 20, color: Palette.line),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Padding(
                      padding: EdgeInsets.only(top: 4),
                      child: UiIcon('check', size: 16, color: Palette.accent),
                    ),
                    const SizedBox(width: 10),
                    Expanded(child: Text(text, style: type(14))),
                  ],
                ),
              ],
            ],
          ),
        if (raw != null && !n.citizen) ...[
          DetailSection(
            '적용 대상과 예외',
            children: [
              for (final key in [
                'applicability',
                'exceptions',
                'route_names',
                'stop_names',
                'directions',
              ])
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _fact(_fieldLabels[key]!, humanFact(raw[key])),
                    if (fields[key] is Map &&
                        (fields[key] as Map)['reason'] != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Text(
                          (fields[key] as Map)['reason'].toString(),
                          style: type(11, color: Palette.sub),
                        ),
                      ),
                  ],
                ),
            ],
          ),
          _heading('공개된 진행 일정'),
          if (occurrences.isEmpty)
            Text('진행 일정 미기재', style: type(13, color: Palette.sub)),
          for (final o in occurrences)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(
                '${dateRange(o['date_start'], o['date_end'])}\n${o['time_start'] ?? '시각 미기재'} — ${o['time_end'] ?? '시각 미기재'}${o['end_day_offset'] == 1 ? ' (다음 날 종료)' : ''}',
                style: type(13),
              ),
            ),
          _heading('장소'),
          if (locations.isEmpty)
            Text('장소 정보 미기재', style: type(13, color: Palette.sub)),
          for (final l in locations)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(
                '${l['name'] ?? '장소명 미기재'}\n${l['address'] ?? '주소 미기재'}',
                style: type(13),
              ),
            ),
          if (raw['warnings'] != null &&
              raw['warnings'] is List &&
              (raw['warnings'] as List).isNotEmpty) ...[
            _heading('추가로 확인할 사항'),
            Text(
              humanFact(raw['warnings']),
              style: type(13, color: Palette.red),
            ),
          ],
        ],
        if (refs.isNotEmpty) ...[
          _heading('출처와 확인 시각', note: '이 소식을 가져온 원문과 확인한 시각이에요.'),
          for (final s in refs)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 14),
              padding: EdgeInsets.all(boxInset(context) - 1),
              decoration: BoxDecoration(
                border: Border.all(color: Palette.line),
                borderRadius: BorderRadius.circular(9),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    s['title'] as String? ?? '공개 원문',
                    style: type(14, weight: FontWeight.w500),
                  ),
                  Text(
                    s['publisher'] as String? ?? '기관 미기재',
                    style: type(12, color: Palette.sub),
                  ),
                  const SizedBox(height: 12),
                  _sourceFact('게시일', kstText(s['published_date'])),
                  _sourceFact('원문 확인', kstText(s['last_verified_at'])),
                  _sourceFact(
                    '최근 확인 시도',
                    kstText(s['latest_check_attempt_at']),
                  ),
                  _sourceFact(
                    '확인 상태',
                    s['check_result'] == 'verified'
                        ? '공개본에 기록된 원문 확인 상태: 확인됨'
                        : '공개본에 기록된 원문 확인 상태: 추가 확인 필요',
                  ),
                  if (s['current_last_verified_at'] != null)
                    _sourceFact(
                      '공개본 생성 시',
                      '확보한 확인 시각 ${kstText(s['current_last_verified_at'])}',
                    ),
                  UiButton(
                    fixtureSource(n, s) ? '예시 출처 안내' : '원문 보기',
                    quiet: true,
                    leftAligned: true,
                    icon: 'external',
                    onTap: () => unawaited(showSource(context, n, source: s)),
                  ),
                ],
              ),
            ),
        ],
        if (n.change != null || history.isNotEmpty || citizenChanges.isNotEmpty)
          DetailSection(
            '달라진 내용',
            highlight: true,
            children: [
              for (final c in citizenChanges)
                _history(c.before, c.after, c.label),
              if (n.change != null)
                _history(
                  n.change!['before'],
                  n.change!['after'],
                  [
                    if (n.change!['kind'] is String) n.change!['kind'],
                    if (n.change!['date'] != null)
                      '${dateLabel(n.change!['date'])} 변경',
                  ].join(' · '),
                ),
              for (final h in history) ...[
                Text(
                  '${kstText(h['published_at'])} · ${h['action'] == 'rollback' ? '공개본 복구' : '공개 내용 변경'}',
                  style: type(12, color: Palette.sub),
                ),
                for (final c in (h['changes'] as List? ?? []))
                  _history(
                    humanFact(c['before']),
                    humanFact(c['after']),
                    _fieldLabels[c['field']] ?? '공개 정보',
                  ),
                for (final old in (h['before_source_refs'] as List? ?? []))
                  UiButton(
                    '이전 근거 출처',
                    quiet: true,
                    leftAligned: true,
                    icon: 'external',
                    onTap: () => unawaited(
                      showSource(
                        context,
                        n,
                        source: Map<String, dynamic>.from(old),
                      ),
                    ),
                  ),
                for (final e in (h['before_evidence'] as List? ?? []))
                  SelectableText(
                    '이전 근거: ${e['quote'] ?? '미기재'}',
                    style: type(12, color: Palette.sub),
                  ),
                for (final e in (h['evidence'] as List? ?? []))
                  SelectableText(
                    '변경 근거: ${e['quote'] ?? '미기재'}',
                    style: type(12, color: Palette.sub),
                  ),
                for (final s in (h['source_refs'] as List? ?? []))
                  UiButton(
                    '변경 근거 출처',
                    quiet: true,
                    leftAligned: true,
                    icon: 'external',
                    onTap: () => unawaited(
                      showSource(
                        context,
                        n,
                        source: Map<String, dynamic>.from(s),
                      ),
                    ),
                  ),
              ],
            ],
          ),
      ],
    );
  }

  Widget _sourceFact(String label, String value) => Padding(
    padding: const EdgeInsets.only(bottom: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 96,
          child: Text(label, style: type(12, color: Palette.sub)),
        ),
        Expanded(child: Text(value, style: type(12))),
      ],
    ),
  );

  // 시민 공지: 공지에 나온 사실은 원문 그대로 한 줄씩, 근거는 번호를 붙여 한 번만 보여 준다.
  // 공지에 나오지 않은 항목은 하나로 묶어 반복을 줄이고, 모호한 항목은 사유와 함께 원문 확인을 권한다.
  List<Widget> _citizenBody(Map<String, dynamic> raw) {
    final quotes = <String, String>{
      for (final e in (raw['evidence'] as List? ?? []).whereType<Map>())
        if (e['evidence_id'] is String && e['quote'] is String)
          e['evidence_id'] as String: e['quote'] as String,
    };
    // 근거 번호는 사실에서 처음 쓰인 순서, 그다음 쓰이지 않은 근거 순서다.
    final order = <String>[], usedBy = <String, List<String>>{};
    final shownFacts = <MapEntry<String, Map>>[];
    final missing = <String>[];
    final notApplicable = <String>[];
    for (final entry in citizenFactLabels.entries) {
      final field = raw[entry.key];
      final knowledge = field is Map ? field['knowledge'] : null;
      if (field is Map && (knowledge == 'known' || knowledge == 'ambiguous')) {
        shownFacts.add(MapEntry(entry.value, field));
        for (final id
            in (field['evidence_ids'] as List? ?? []).whereType<String>())
          if (quotes.containsKey(id)) {
            if (!order.contains(id)) order.add(id);
            final labels = usedBy.putIfAbsent(id, () => []);
            if (!labels.contains(entry.value)) labels.add(entry.value);
          }
      } else if (knowledge == 'not_applicable') {
        final reason = (field as Map)['reason'];
        notApplicable.add(
          reason is String ? '${entry.value}: $reason' : entry.value,
        );
      } else {
        missing.add(entry.value);
      }
    }
    for (final id in quotes.keys) if (!order.contains(id)) order.add(id);
    final number = {for (var i = 0; i < order.length; i++) order[i]: i + 1};
    final history = raw['citizen_history'];
    final entries = history is Map ? history['entries'] as List? ?? [] : [];
    return [
      DetailSection(
        '공지에서 확인한 내용',
        children: [
          if (shownFacts.isEmpty)
            Text(
              '공지에서 확인한 항목이 없어요. 원문을 확인해주세요.',
              style: type(14, color: Palette.sub),
            ),
          for (final fact in shownFacts)
            _citizenFact(fact.key, fact.value, number),
        ],
      ),
      if (missing.isNotEmpty || notApplicable.isNotEmpty)
        Container(
          width: double.infinity,
          margin: const EdgeInsets.only(top: 20),
          padding: EdgeInsets.all(boxInset(context)),
          decoration: BoxDecoration(
            color: Palette.background,
            borderRadius: BorderRadius.circular(12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (missing.isNotEmpty) ...[
                Text(
                  '확인한 자료에 기재되지 않은 항목',
                  style: type(14, weight: FontWeight.w600),
                ),
                const SizedBox(height: 6),
                Text(missing.join(' · '), style: type(14, height: 1.7)),
                const SizedBox(height: 4),
                Text(
                  '원문에 첨부파일이 있다면 함께 확인해 주세요.',
                  style: type(12, color: Palette.sub),
                ),
              ],
              if (missing.isNotEmpty && notApplicable.isNotEmpty)
                const SizedBox(height: 14),
              if (notApplicable.isNotEmpty) ...[
                Text('해당 없음', style: type(14, weight: FontWeight.w600)),
                const SizedBox(height: 6),
                for (final text in notApplicable)
                  Text(text, style: type(13, color: Palette.sub, height: 1.7)),
              ],
            ],
          ),
        ),
      if (order.isNotEmpty) ...[
        _heading(
          '원문 근거',
          note: '위 내용을 가져온 공지 원문 문장이에요. 사실 옆 번호를 누르면 해당 문장으로 이동해요.',
        ),
        for (final id in order)
          _evidence(id, number[id]!, quotes[id]!, usedBy[id]),
      ],
      if (history is Map) ...[
        _heading('공개 이력'),
        if (history['status'] != 'available')
          Text(
            '이력을 불러올 수 없어요. 공지 내용은 그대로 확인할 수 있어요.',
            style: type(13, color: Palette.sub),
          )
        else if (entries.isEmpty)
          Text('표시할 공개 이력이 없어요.', style: type(13, color: Palette.sub))
        else
          for (final e in entries.whereType<Map>())
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '${kstText(e['published_at'])} · ${_citizenHistoryKinds[e['kind']] ?? '공개 상태 확인'}',
                style: type(13, color: Palette.sub),
              ),
            ),
      ],
    ];
  }

  // 사실 한 줄: 라벨, 원문 값(목록이면 줄마다), 모호하면 사유, 근거 번호.
  Widget _citizenFact(String label, Map field, Map<String, int> number) {
    final value = field['value'];
    final ambiguous = field['knowledge'] == 'ambiguous';
    // 모호한 항목에 값이 없으면 아래 '원문 확인 필요' 안내만 둔다(같은 말을 두 번 쓰지 않게).
    final lines = value is List
        ? (value.isEmpty
              ? ['없음 (명시됨)']
              : value.map((e) => e.toString()).toList())
        : value == null
        ? (ambiguous ? <String>[] : ['원문 확인 필요'])
        : [value.toString()];
    final ids = [
      for (final id
          in (field['evidence_ids'] as List? ?? []).whereType<String>().toSet())
        if (number.containsKey(id)) id,
    ]..sort((a, b) => number[a]!.compareTo(number[b]!));
    final small = mobile(context);
    final content = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final line in lines)
          SelectableText(line, style: type(15, height: 1.7)),
        if (ambiguous)
          Padding(
            padding: EdgeInsets.only(top: lines.isEmpty ? 0 : 4),
            child: Text(
              '원문 확인 필요${field['reason'] is String ? ' · ${field['reason']}' : ''}',
              style: type(
                lines.isEmpty ? 14 : 12,
                color: Palette.red,
                height: 1.6,
              ),
            ),
          ),
        if (ids.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final id in ids)
                  _EvidenceChip(number[id]!, onTap: () => _showEvidence(id)),
              ],
            ),
          ),
      ],
    );
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(vertical: 16),
      decoration: const BoxDecoration(
        border: Border(bottom: BorderSide(color: Palette.line)),
      ),
      child: small
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(label, style: type(12, color: Palette.sub)),
                const SizedBox(height: 4),
                content,
              ],
            )
          : Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(
                  width: 96,
                  child: Text(
                    label,
                    style: type(13, color: Palette.sub, height: 1.95),
                  ),
                ),
                Expanded(child: content),
              ],
            ),
    );
  }

  // 원문 근거 한 문장. 맨 앞 목록 기호 하나만 떼고 글자는 원문 그대로 둔다(evidenceText).
  Widget _evidence(String id, int no, String quote, List<String>? usedBy) {
    final text = evidenceText(quote);
    final active = _highlight == id;
    return AnimatedContainer(
      key: _evidenceKeys.putIfAbsent(id, GlobalKey.new),
      duration: const Duration(milliseconds: 250),
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 10),
      // 강조용 테두리(평소 투명) 1px만큼 뺀다.
      padding: EdgeInsets.fromLTRB(boxInset(context) - 1, 16, 18, 16),
      decoration: BoxDecoration(
        color: active ? Palette.soft : Palette.background,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: active ? Palette.focus : Colors.transparent),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 24,
            height: 24,
            alignment: Alignment.center,
            decoration: const BoxDecoration(
              color: Palette.soft,
              shape: BoxShape.circle,
            ),
            child: Text(
              '$no',
              style: type(
                12,
                color: _evidenceInk,
                weight: FontWeight.w600,
                height: 1,
              ),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Semantics(
                  label: '근거 $no',
                  child: SelectableText(text, style: type(14, height: 1.85)),
                ),
                const SizedBox(height: 6),
                Text(
                  usedBy == null || usedBy.isEmpty
                      ? '함께 기록된 원문 문장'
                      : '${usedBy.join(' · ')}의 근거',
                  style: type(12, color: Palette.sub),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _history(String before, String after, String label) {
    Widget value(String text, {required bool updated}) => Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
      decoration: BoxDecoration(
        color: updated ? Palette.soft : Palette.background,
        borderRadius: BorderRadius.circular(9),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            updated ? '변경 후' : '변경 전',
            style: type(
              12,
              color: updated ? Palette.accent : Palette.sub,
              weight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 3),
          SelectableText(
            text,
            style: updated
                ? type(17, weight: FontWeight.w700, height: 1.45)
                : type(
                    14,
                    color: Palette.sub,
                  ).copyWith(decoration: TextDecoration.lineThrough),
          ),
        ],
      ),
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (label.isNotEmpty) ...[
            Text(
              label,
              style: type(13, color: Palette.accent, weight: FontWeight.w600),
            ),
            const SizedBox(height: 8),
          ],
          LayoutBuilder(
            builder: (context, constraints) {
              final narrow =
                  constraints.maxWidth <
                  24 * MediaQuery.textScalerOf(context).scale(16);
              final oldValue = value(before, updated: false),
                  newValue = value(after, updated: true);
              const arrow = Padding(
                padding: EdgeInsets.all(4),
                child: UiIcon('arrow', size: 18, color: Palette.accent),
              );
              return narrow
                  ? Column(
                      children: [
                        oldValue,
                        const RotatedBox(quarterTurns: 1, child: arrow),
                        newValue,
                      ],
                    )
                  : Row(
                      children: [
                        Expanded(child: oldValue),
                        arrow,
                        Expanded(child: newValue),
                      ],
                    );
            },
          ),
        ],
      ),
    );
  }
}

List<({String before, String after, String label})> citizenDetailChanges(
  dynamic history,
) {
  if (history is! Map ||
      history['status'] != 'available' ||
      history['entries'] is! List)
    return [];
  final changes = <({String before, String after, String label})>[];
  String? display(Map notice, String key) {
    final value = notice[key];
    if (key == 'title') return value is String ? value : null;
    if (key == 'categories')
      return value is List
          ? value.map((v) => categories[citizenCategories[v]] ?? v).join(' · ')
          : null;
    return citizenFactText(value);
  }

  for (final entry in (history['entries'] as List).whereType<Map>()) {
    if (entry['kind'] != 'changed') continue;
    final oldVersion = entry['before'], newVersion = entry['after'];
    if (oldVersion is! Map || newVersion is! Map) continue;
    final oldNotice = oldVersion['notice'], newNotice = newVersion['notice'];
    if (oldNotice is! Map || newNotice is! Map) continue;
    for (final field in const {
      'title': '제목',
      'categories': '분야',
      ...citizenFactLabels,
    }.entries) {
      final before = display(oldNotice, field.key),
          after = display(newNotice, field.key);
      if (before == null || after == null || before == after) continue;
      changes.add((
        before: before,
        after: after,
        label: '${field.value} · ${kstText(entry['published_at'])}',
      ));
    }
  }
  return changes;
}

// 앱 안 이전 화면이 있으면 그곳으로, 링크로 바로 들어왔거나 새로고침했으면 목록으로 간다(AppRouter.back).
String _backLabel(AppContext env) => env.canGoBack ? '뒤로' : '목록으로';

Widget _openSource(BuildContext context, Notice n) => UiButton(
  n.api != null && sourceRefs(n).isEmpty ? '원문 미제공' : '원문 보기',
  primary: true,
  icon: 'external',
  onTap: () => unawaited(showSource(context, n)),
);

Widget _actions(BuildContext context, Notice n) => Row(
  children: [
    SaveButton(n),
    const SizedBox(width: 9),
    Expanded(child: _openSource(context, n)),
  ],
);

class DetailActions extends StatelessWidget {
  final String id;
  final String? snapshot;
  const DetailActions({super.key, required this.id, this.snapshot});
  @override
  Widget build(BuildContext context) {
    final env = AppContext.of(context), app = env.state;
    // 뒤로 가기(앱 안 기록이 없으면 목록)는 불러오는 중·오류에도 둔다. 원문 보기는 상세가 있을 때만.
    Widget bar(Notice? n) => Container(
      decoration: const BoxDecoration(
        color: Colors.white,
        border: Border(top: BorderSide(color: Palette.line)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: EdgeInsets.symmetric(
            horizontal: pageGutter(context),
            vertical: 12,
          ),
          child: Row(
            children: [
              UiButton(
                _backLabel(env),
                icon: 'back',
                iconFirst: true,
                onTap: env.back,
              ),
              if (n != null) ...[
                const SizedBox(width: 9),
                Expanded(child: _openSource(context, n)),
              ],
            ],
          ),
        ),
      ),
    );
    if (!app.isPrototype && app.loading && snapshot == null) return bar(null);
    return FutureBuilder<Notice?>(
      future: app.detail(id, snapshot: snapshot),
      builder: (context, result) => bar(result.data),
    );
  }
}

// 연주황 바탕에서 글자 대비 4.5:1 이상인 진한 주황.
const _evidenceInk = Color(0xffa8461f);

/// 사실 옆 '근거 n' 단추. 누르면 원문 근거의 해당 문장으로 이동한다(포커스·누름 표시는 Pressable).
class _EvidenceChip extends StatelessWidget {
  final int number;
  final VoidCallback onTap;
  const _EvidenceChip(this.number, {required this.onTap});
  @override
  Widget build(BuildContext context) => Pressable(
    label: '근거 $number 보기',
    onTap: onTap,
    borderRadius: BorderRadius.circular(14),
    child: ExcludeSemantics(
      child: Container(
        constraints: const BoxConstraints(minHeight: 28),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(
          color: Palette.soft,
          borderRadius: BorderRadius.circular(14),
        ),
        child: Text(
          '근거 $number',
          style: type(
            12,
            color: _evidenceInk,
            weight: FontWeight.w600,
            height: 1.5,
          ),
        ),
      ),
    ),
  );
}
