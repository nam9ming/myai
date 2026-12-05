import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_svg/flutter_svg.dart';

import '../../app/app_context.dart';
import '../../app/app_state.dart';
import '../../core/maintenance.dart';
import '../../core/ui.dart';
import '../../data/changes.dart'
    show otherPeriodLines, otherPeriodsLabel, otherPeriodsText;
import '../../data/citizen_detail.dart';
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
  String opened = '원문을 새 탭에서 열었어요. 열리지 않으면 원문 주소 확인·복사를 이용해주세요.',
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
    env.toast(opened);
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

// 이동 대상(근거 문장·첨부 머리) 하나: 스크롤·강조용 키와, 옮겨 간 뒤 키보드·화면 읽기 초점을 받을 자리.
typedef _Target = ({GlobalKey key, FocusNode focus});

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
  // 사실 행의 '근거 n'을 누르면 해당 원문 문장으로 옮겨 잠깐 강조한다. 첨부 머리도 같은 방식으로 옮겨 간다.
  // 근거 ID와 첨부 순번은 따로 둔다(근거 ID가 'att:0' 같은 글자여도 키가 겹치지 않는다).
  final _evidenceTargets = <String, _Target>{};
  final _attachmentTargets = <int, _Target>{};
  _Target? _highlight;
  Timer? _highlightTimer;
  _Target _target<K>(Map<K, _Target> targets, K id) => targets.putIfAbsent(
    id,
    // Tab 순서에는 끼지 않고 이동 단추가 옮겨 줄 때만 초점을 받는다.
    () => (key: GlobalKey(), focus: FocusNode(skipTraversal: true)),
  );
  // 접어 둔 첨부(가져온 내용이 없는 첨부)를 펼쳤는지, 긴 파일명을 펼친 첨부의 순번.
  bool _unfolded = false;
  final _openNames = <int>{};

  @override
  void dispose() {
    _highlightTimer?.cancel();
    for (final target in [
      ..._evidenceTargets.values,
      ..._attachmentTargets.values,
    ]) {
      target.focus.dispose();
    }
    super.dispose();
  }

  /// [to]로 스크롤하고 강조한다. [name]은 화면 읽기에 알릴 대상 이름('첨부 1 안내문.pdf', '근거 4')이다.
  void _show(_Target to, String name) {
    final target = to.key.currentContext;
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
    // 화면만 옮기면 키보드·화면 읽기 초점은 누른 단추에 남는다. 초점도 대상으로 옮겨
    // 다음 Tab이 대상 바로 뒤(첨부의 열기 단추 등)에서 이어지게 하고, 옮겼다고 알린다.
    to.focus.requestFocus();
    unawaited(
      SemanticsService.sendAnnouncement(
        View.of(context),
        '$name 위치로 이동했어요',
        TextDirection.ltr,
      ),
    );
    setState(() => _highlight = to);
    _highlightTimer?.cancel();
    // 키보드로 옮겨 왔으면 초점이 머무는 동안 강조를 남겨 초점 위치가 보이게 한다(떠나면 _focusTarget이 끈다).
    if (context
            .getInheritedWidgetOfExactType<ButtonFocusScope>()
            ?.notifier
            ?.value ??
        true)
      return;
    _highlightTimer = Timer(const Duration(milliseconds: 1600), () {
      if (mounted) setState(() => _highlight = null);
    });
  }

  // 이동 대상의 초점 자리. 화면 읽기에는 [child]의 이름(첨부 머리·근거 번호)으로 들린다.
  Widget _focusTarget(_Target target, Widget child) => Focus(
    focusNode: target.focus,
    onFocusChange: (focused) {
      if (!focused &&
          _highlight == target &&
          !(_highlightTimer?.isActive ?? false))
        setState(() => _highlight = null);
    },
    child: child,
  );

  // 첨부를 부르는 이름: 순번(첨부가 둘 이상일 때만)과 파일명. 파일명이 없으면 다른 값으로 이름을 만들지 않는다.
  (String, String) _attachmentName(CitizenDetail d, CitizenAttachment a) => (
    d.attachments!.length > 1 ? '첨부 ${d.attachments!.indexOf(a) + 1}' : '첨부',
    a.fileName ?? '공개하지 않는 첨부',
  );

  void _showAttachment(CitizenDetail d, CitizenAttachment a) {
    final (ordinal, name) = _attachmentName(d, a);
    _show(
      _target(_attachmentTargets, d.attachments!.indexOf(a)),
      '$ordinal $name',
    );
  }

  @override
  void didUpdateWidget(NoticeDetailPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.id != oldWidget.id || widget.snapshot != oldWidget.snapshot) {
      pending = null;
      shown = null;
      _unfolded = false;
      _openNames.clear();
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
    // 시민 공지의 용도·장소 줄·첨부·근거 묶음. 새 키가 없는 공개본은 지금과 같은 줄과 번호가 나온다.
    final detail = n.citizen ? CitizenDetail(n.api!) : null;
    final summary = KeyedSubtree(
      key: summaryKey,
      child: _summary(context, n, detail),
    );
    if (mobile(context))
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _header(context, n),
          const SizedBox(height: 20),
          summary,
          KeyedSubtree(key: contentKey, child: _body(context, n, detail)),
        ],
      );
    // 읽는 순서: 제목 → 요약 → 공지 내용·근거. 오른쪽 카드는 한눈에 보기와 원문 보기.
    final body = KeyedSubtree(
      key: contentKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [_header(context, n), _body(context, n, detail)],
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
              // 그림만 옮기면(Transform) 누르기 판정이 옮기기 전 자리에 남아, 스크롤한 만큼 카드 아래쪽이 눌리지 않는다.
              // 자리 자체를 내린다. 내린 높이는 본문 높이를 넘지 않아 전체 높이는 그대로다.
              return Padding(
                padding: EdgeInsets.only(top: offset.toDouble()),
                child: child,
              );
            },
            child: summary,
          ),
        ),
      ],
    );
  }

  Widget _summary(BuildContext context, Notice n, CitizenDetail? detail) {
    final env = AppContext.of(context), saved = env.state.saved[n.id];
    // 요약 값은 첨부를 확인한 공개본만 다시 고른다. 목록·저장 카드가 쓰는 Notice의 글자는 바꾸지 않는다.
    final placeRows = [
      for (final row in detail?.rows ?? const <CitizenFactRow>[])
        if (row.place) row,
    ];
    final attention = detail?.attention ?? const <CitizenAttachment>[];
    // 새 줄 이름(제출처·접수처·대상지)은 세 글자 낱말이라 글자를 200%로 키우면 이름 칸(68px)을 꽉 채워 값과 붙어 읽힌다.
    // 장소 줄을 나눈 카드만 키운 만큼 이름과 값 사이를 띄운다. 칸 폭은 그대로라 이름의 줄바꿈('신청/기간')은 바뀌지 않고,
    // 글자 100%와 기존 공개본은 지금과 같다.
    final gap = placeRows.isEmpty
        ? 0.0
        : 12 * (MediaQuery.textScalerOf(context).scale(1) - 1).clamp(0.0, 1.0);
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
            detail?.summary('application_period') ??
                n.applicationText ??
                (n.applyStart == null && n.deadline == null
                    ? '신청 기간 미기재'
                    : dateRange(n.applyStart, n.deadline)),
            purpose: detail?.purpose('application_period'),
            noted: detail?.checkNoted('application_period') ?? false,
            gap: gap,
          ),
          _fact(
            '진행 기간',
            detail?.summary('occurrences') ??
                n.scheduleText ??
                dateRange(n.start, n.end),
            purpose: detail?.purpose('occurrences'),
            noted: detail?.checkNoted('occurrences') ?? false,
            gap: gap,
          ),
          if (n.hours != null) _fact('진행 시간', n.hours!, gap: gap),
          // 장소 쌍이 있으면 용도별 줄(장소·사업 대상지·방문 접수처·제출처)로 나눈다.
          for (final row in placeRows)
            _fact(
              row.label,
              row.lines.join(' · '),
              purpose: row.purpose,
              noted: row.checkNote != null,
              gap: gap,
            ),
          if (placeRows.isEmpty)
            _fact(
              '장소',
              detail?.summary('locations') ?? n.place ?? '장소 확인 필요',
              purpose: detail?.purpose('locations'),
              noted: detail?.checkNoted('locations') ?? false,
              gap: gap,
            ),
          _fact(
            '대상',
            detail?.summary('target') ?? n.target,
            noted: detail?.checkNoted('target') ?? false,
            gap: gap,
          ),
          _fact(
            '비용',
            detail?.summary('cost') ?? n.costLabel,
            noted: detail?.checkNoted('cost') ?? false,
            // 아래 '첨부' 줄은 누르는 영역(44px)이 글자 위아래로 넓어 그만큼 줄인다.
            bottom: attention.isEmpty ? 12 : 12 - _jumpInset(),
            gap: gap,
          ),
          // 다 확인하지 못한 첨부가 있을 때만 생기는 줄. 누르면 원문 근거의 그 첨부로 간다.
          if (attention.isNotEmpty) _attachmentJump(detail!, attention, gap),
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
                      final kept = env.state.refreshSaved(n);
                      env.toast(
                        !kept
                            ? '다른 창에서 관심정보에서 해제한 소식이라 갱신하지 않았어요.'
                            : env.state.savedWriteFailed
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
  // 요약 한 줄. 용도는 값 칸 첫 줄에 작게 두고, 화면 읽기에는 '이름 · 용도'로 한 번에 들려준다.
  Widget _fact(
    String label,
    String value, {
    String? purpose,
    bool noted = false,
    double bottom = 12,
    double gap = 0,
  }) => Padding(
    padding: EdgeInsets.only(bottom: bottom),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 68,
          child: Text(
            label,
            semanticsLabel: purpose == null ? null : '$label · $purpose',
            style: type(12, color: Palette.sub, height: 1.75),
          ),
        ),
        if (gap > 0) SizedBox(width: gap),
        Expanded(
          child: purpose == null && !noted
              ? Text(value, style: type(14, height: 1.6))
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (purpose != null)
                      ExcludeSemantics(
                        child: Text(
                          purpose,
                          style: type(12, color: Palette.sub, height: 1.75),
                        ),
                      ),
                    Text(value, style: type(14, height: 1.6)),
                    if (noted)
                      Text('확인 필요', style: type(12, color: Palette.accent)),
                  ],
                ),
        ),
      ],
    ),
  );

  // 요약 '첨부' 줄의 알약 한 줄 높이(12px × 1.5 + 위아래 4px, 최소 28px)와, 누르는 영역 44px을 채우려고
  // 알약 위아래에 더하는 높이. 글자를 키워 알약이 44px을 넘으면 0이다.
  double _jumpPill() =>
      math.max(28, MediaQuery.textScalerOf(context).scale(12) * 1.5 + 8);
  double _jumpInset() => ((44 - _jumpPill()) / 2).clamp(0.0, 12.0);

  // 요약 카드의 '첨부' 줄: '4개 중 1개 확인 필요 ↓'. 값만 단추이고 높이 44px을 채운다.
  // 고정 값인 위 줄들과 구분되게 근거 단추와 같은 연노랑 알약으로 그린다(둘 다 원문 근거로 옮겨 간다).
  Widget _attachmentJump(
    CitizenDetail d,
    List<CitizenAttachment> attention,
    double gap,
  ) {
    final total = d.attachments!.length, count = attention.length;
    final text = total == 1
        ? '1개 확인 필요'
        : count == total
        ? '$total개 모두 확인 필요'
        : '$total개 중 $count개 확인 필요';
    final inset = _jumpInset();
    // 이름 글자(한 줄 12px × 1.75)를 알약 첫 줄의 가운데 높이에 맞춘다.
    final lead =
        inset +
        (_jumpPill() - MediaQuery.textScalerOf(context).scale(12) * 1.75) / 2;
    return Padding(
      // 다른 줄과 같은 아래 간격(12px)이 되게 한다.
      padding: EdgeInsets.only(bottom: 12 - inset),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            // 위 줄들과 값의 왼쪽 선을, 값이 여러 줄이어도 첫 줄의 높이를 맞춘다.
            width: 68 + gap,
            child: Padding(
              padding: EdgeInsets.only(top: math.max(0, lead)),
              child: ExcludeSemantics(
                child: Text(
                  '첨부',
                  style: type(12, color: Palette.sub, height: 1.75),
                ),
              ),
            ),
          ),
          Flexible(
            child: Pressable(
              label: '첨부 $text, 확인이 필요한 첨부로 이동',
              onTap: () => _showAttachment(d, attention.first),
              borderRadius: BorderRadius.circular(14),
              child: ExcludeSemantics(
                child: Container(
                  constraints: const BoxConstraints(minHeight: 44),
                  padding: EdgeInsets.symmetric(vertical: inset),
                  child: Container(
                    constraints: const BoxConstraints(minHeight: 28),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      color: Palette.soft,
                      borderRadius: BorderRadius.circular(14),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Flexible(
                          child: Text(
                            text,
                            style: type(
                              12,
                              weight: FontWeight.w600,
                              height: 1.5,
                            ),
                          ),
                        ),
                        const SizedBox(width: 4),
                        const UiIcon('jump', size: 14),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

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
  Widget _body(BuildContext context, Notice n, CitizenDetail? detail) {
    final raw = n.api;
    // 시민 공지의 occurrences·locations는 FieldValue라 기존 목록 화면에 넣지 않는다.
    final occurrences = n.citizen ? [] : (raw?['occurrences'] as List?) ?? [];
    final locations = n.citizen ? [] : (raw?['locations'] as List?) ?? [];
    final history = (raw?['history'] as List?) ?? [];
    final citizenChanges = citizenDetailChanges(raw?['citizen_history']);
    final fields = (raw?['field_values'] as Map?) ?? {};
    // 첨부를 확인한 공개본은 첨부 문서를 원문 근거의 첨부 머리로 옮기고, 출처 카드는 본문 문서만 둔다.
    final refs = detail?.attachments == null ? sourceRefs(n) : detail!.bodies;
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
        if (detail != null) ..._citizenBody(n, detail),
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
  // 첨부를 확인한 공개본은 근거를 문서별로 묶고, 첨부 파일 하나가 묶음의 머리가 된다.
  List<Widget> _citizenBody(Notice n, CitizenDetail d) {
    final history = n.api!['citizen_history'];
    final entries = history is Map ? history['entries'] as List? ?? [] : [];
    final attention = d.attention;
    bool folded(CitizenEvidenceGroup g) => d.folded.contains(g.attachment);
    return [
      DetailSection(
        '공지에서 확인한 내용',
        children: [
          if (d.rows.isEmpty)
            Text(
              '공지에서 확인한 항목이 없어요. 원문을 확인해주세요.',
              style: type(14, color: Palette.sub),
            ),
          for (final row in d.rows)
            _citizenFact(
              row,
              d,
              // 장소 줄이 여럿일 때의 공통 용도는 첫 장소 줄 위에 한 번만 둔다.
              shared: row == d.rows.where((r) => r.place).firstOrNull
                  ? d.placesPurpose
                  : null,
            ),
        ],
      ),
      if (d.missing.isNotEmpty || d.notApplicable.isNotEmpty)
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
              // 미기재 세 갈래: 첨부를 확인하지 않은 기존 공개본 / 첨부가 없거나 모두 확인 / 다 확인하지 못한 첨부가 있음.
              if (d.missing.isNotEmpty) ...[
                Text(
                  attention.isEmpty ? '확인한 자료에 기재되지 않은 항목' : '첨부파일 확인이 필요한 항목',
                  style: type(14, weight: FontWeight.w600),
                ),
                const SizedBox(height: 6),
                Text(d.missing.join(' · '), style: type(14, height: 1.7)),
                if (d.attachments == null) ...[
                  const SizedBox(height: 4),
                  Text(
                    '원문에 첨부파일이 있다면 함께 확인해 주세요.',
                    style: type(12, color: Palette.sub),
                  ),
                ],
                // 이 상자에서 할 수 있는 일은 이것 하나라 기본 단추로 둔다. 화면이 옮겨 가므로 아래 화살표와 '이동'을 쓰고,
                // 제자리에서 펼치는 단추(⌄, '보기')와 구분한다.
                if (attention.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  UiButton(
                    '확인이 필요한 첨부 ${attention.length}개로 이동',
                    icon: 'jump',
                    onTap: () => _showAttachment(d, attention.first),
                  ),
                ],
              ],
              if (d.missing.isNotEmpty && d.notApplicable.isNotEmpty)
                const SizedBox(height: 14),
              if (d.notApplicable.isNotEmpty) ...[
                Text('해당 없음', style: type(14, weight: FontWeight.w600)),
                const SizedBox(height: 6),
                for (final text in d.notApplicable)
                  Text(text, style: type(13, color: Palette.sub, height: 1.7)),
              ],
            ],
          ),
        ),
      if (d.number.isNotEmpty || d.grouped) ...[
        _heading(
          '원문 근거',
          note: d.grouped
              ? _evidenceNote(d)
              : '위 내용을 가져온 공지 원문 문장이에요. 사실 옆 번호를 누르면 해당 문장으로 이동해요.${d.attachments == null ? '' : ' 이 공지에는 첨부파일이 없어요.'}',
        ),
        ..._evidenceGroups(n, d, d.groups.where((g) => !folded(g))),
        if (d.folded.isNotEmpty) ...[
          Semantics(
            expanded: _unfolded,
            child: UiButton(
              _unfolded ? '접기' : '가져온 내용이 없는 첨부 ${d.folded.length}개 보기',
              quiet: true,
              leftAligned: true,
              icon: _unfolded ? 'up' : 'down',
              onTap: () => setState(() => _unfolded = !_unfolded),
            ),
          ),
          if (_unfolded) ..._evidenceGroups(n, d, d.groups.where(folded)),
        ],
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

  // 원문 근거 구역의 안내. 문장이 실린 첨부만 '가져온' 것으로 세고, 머리만 있는 첨부(열지 못함·공개하지 않음·서식)는
  // 확인 상태만 보인다고 따로 말한다.
  String _evidenceNote(CitizenDetail d) {
    final total = d.attachments!.length;
    final used = d.groups
        .where((g) => g.attachment != null && g.ids.isNotEmpty)
        .length;
    final from = [
      if (d.groups.any((g) => g.attachment == null && g.ids.isNotEmpty))
        '공지 본문',
      if (used > 0) used == total ? '첨부 $total개' : '첨부 $total개 중 $used개',
    ];
    return [
      from.isEmpty ? '가져온 문장이 없어요.' : '${from.join('과 ')}에서 가져온 문장이에요.',
      if (used == 0)
        '첨부 $total개는 확인 상태만 보여요.'
      else if (used < total)
        '나머지 첨부는 확인 상태만 보여요.',
      if (from.isNotEmpty) '사실 옆 근거를 누르면 해당 문장으로 이동해요.',
    ].join(' ');
  }

  // 근거 단추 줄. 번호 순으로 한 번씩만 둔다. 단추마다 위아래 8px 누르기 여백이 있어 줄 간격은 따로 두지 않는다.
  Widget _chips(Iterable<String> ids, CitizenDetail d) => Wrap(
    spacing: 6,
    children: [
      for (final id in ids)
        _EvidenceChip(
          d.number[id]!,
          tail: d.tails[id],
          onTap: () =>
              _show(_target(_evidenceTargets, id), '근거 ${d.number[id]}'),
        ),
    ],
  );

  // 사실 한 줄: 라벨(·용도), 원문 값(목록이면 줄마다), 모호하면 사유, 확인 필요 메모, 근거 단추.
  // [shared]는 이 줄부터 이어지는 장소 줄들에 함께 걸리는 용도다(줄 이름들 위에 한 번).
  Widget _citizenFact(CitizenFactRow row, CitizenDetail d, {String? shared}) {
    List<String> numbered(Iterable<String> all) => [
      for (final id in all.toSet())
        if (d.number.containsKey(id)) id,
    ]..sort((a, b) => d.number[a]!.compareTo(d.number[b]!));
    final ids = numbered(row.evidenceIds);
    // 충돌: 첨부를 확인한 공개본에서 모호한 사실의 근거 문장이 두 가지 이상이면, 값 대신 문장을 같은 무게로 나란히 둔다.
    final sides = <String, List<String>>{};
    if (row.ambiguous && d.attachments != null)
      for (final id in ids)
        sides.putIfAbsent(d.evidence[id]!['quote'] as String, () => []).add(id);
    final small = mobile(context);
    final content = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // 넓은 화면은 이름 칸(96px)을 그대로 두고 내용 칸 첫 줄에 용도를 둔다.
        if (!small && row.purpose != null)
          Text(row.purpose!, style: type(13, height: 1.95)),
        for (final (index, line) in row.lines.indexed) ...[
          SelectableText(line, style: type(15, height: 1.7)),
          // 근거가 서로 다른 장소는 장소마다 제 근거 단추를 바로 아래에 둔다.
          if (row.lineEvidence != null)
            Padding(
              padding: EdgeInsets.only(
                bottom: index == row.lines.length - 1 ? 0 : 4,
              ),
              child: _chips(numbered(row.lineEvidence![index]), d),
            ),
        ],
        if (row.other)
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Text(
              '신청·진행 일정과는 다른 기간이에요.',
              style: type(12, color: Palette.sub),
            ),
          ),
        if (row.ambiguous)
          Padding(
            padding: EdgeInsets.only(top: row.lines.isEmpty ? 0 : 4),
            child: Text(
              '원문 확인 필요${row.reason == null ? '' : ' · ${row.reason}'}',
              style: type(
                row.lines.isEmpty ? 14 : 12,
                color: Palette.red,
                height: 1.6,
              ),
            ),
          ),
        // 값이 없는 '원문 확인 필요'(빨강)와 달리, 값은 근거대로 맞고 다른 표기가 있다는 뜻이라 강조색으로 둔다.
        if (row.checkNote != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text(
              '확인 필요 · ${row.checkNote}',
              style: type(12, color: Palette.accent),
            ),
          ),
        if (sides.length > 1)
          _conflict(sides, d)
        else if (ids.isNotEmpty && row.lineEvidence == null)
          _chips(ids, d),
      ],
    );
    final names = [
      for (final r in d.rows)
        if (r.place) r.label,
    ].join('·');
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(vertical: 16),
      decoration: const BoxDecoration(
        border: Border(bottom: BorderSide(color: Palette.line)),
      ),
      child: shared != null
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // 줄 하나일 때의 '이름 · 용도'와 같은 모양으로, 걸리는 줄 이름을 모두 적는다.
                Text.rich(
                  TextSpan(
                    text: names,
                    children: [
                      TextSpan(
                        text: ' · $shared',
                        style: const TextStyle(color: Palette.ink),
                      ),
                    ],
                  ),
                  style: type(small ? 12 : 13, color: Palette.sub),
                ),
                const SizedBox(height: 10),
                _citizenFactLine(row, content, small),
              ],
            )
          : _citizenFactLine(row, content, small),
    );
  }

  // 사실 한 줄의 이름과 내용 배치(좁은 화면은 위아래, 넓은 화면은 이름 칸 96px).
  Widget _citizenFactLine(CitizenFactRow row, Widget content, bool small) =>
      small
      ? Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            row.purpose == null
                ? Text(row.label, style: type(12, color: Palette.sub))
                : Text.rich(
                    TextSpan(
                      text: row.label,
                      children: [
                        TextSpan(
                          text: ' · ${row.purpose}',
                          style: const TextStyle(color: Palette.ink),
                        ),
                      ],
                    ),
                    style: type(12, color: Palette.sub),
                  ),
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
                row.label,
                style: type(13, color: Palette.sub, height: 1.95),
              ),
            ),
            Expanded(child: content),
          ],
        );

  // 서로 다른 원문 문장을 카드로 나란히 둔다. 어느 쪽이 맞는지 정해지지 않았으므로 모양·크기·굵기가 모두 같고 화살표가 없다.
  Widget _conflict(Map<String, List<String>> sides, CitizenDetail d) => Padding(
    padding: const EdgeInsets.only(top: 10),
    child: Semantics(
      container: true,
      label: '서로 다른 원문 문장 ${sides.length}가지',
      child: LayoutBuilder(
        builder: (context, constraints) {
          // '달라진 내용'의 전후 비교와 같은 기준: 좁거나 글자를 키웠으면 위아래로 쌓는다.
          final narrow =
              constraints.maxWidth <
              24 * MediaQuery.textScalerOf(context).scale(16);
          final cards = [
            for (final side in sides.entries)
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 12,
                ),
                decoration: BoxDecoration(
                  color: Palette.background,
                  borderRadius: BorderRadius.circular(9),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SelectableText(
                      evidenceText(side.key),
                      style: type(14, height: 1.7),
                    ),
                    _chips(side.value, d),
                  ],
                ),
              ),
          ];
          return narrow
              ? Column(
                  children: [
                    for (final (index, card) in cards.indexed) ...[
                      if (index > 0) const SizedBox(height: 8),
                      card,
                    ],
                  ],
                )
              : IntrinsicHeight(
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      for (final (index, card) in cards.indexed) ...[
                        if (index > 0) const SizedBox(width: 8),
                        Expanded(child: card),
                      ],
                    ],
                  ),
                );
        },
      ),
    ),
  );

  // 원문 근거의 묶음들: 본문 머리 또는 첨부 머리, 그 아래 그 문서에서 가져온 문장.
  List<Widget> _evidenceGroups(
    Notice n,
    CitizenDetail d,
    Iterable<CitizenEvidenceGroup> groups,
  ) {
    final out = <Widget>[];
    CitizenEvidenceGroup? previous;
    for (final group in groups) {
      // 머리 위 여백. 좁은 화면에서 문장 없이 열기 단추로 끝난 첨부 뒤에는 단추 아래 빈 높이(약 15px)만큼 줄여
      // 머리끼리 벌어지지 않게 한다.
      final after = previous?.attachment;
      final lead = previous == null
          ? 0.0
          : mobile(context) &&
                after != null &&
                previous.ids.isEmpty &&
                !after.restricted
          ? 8.0
          : 22.0;
      if (group.heading != null)
        out.add(
          Padding(
            // 첨부 머리는 글자 위에 강조 바탕용 6px이 더 있다. 본문 머리도 같은 높이에서 시작한다.
            padding: EdgeInsets.only(
              top: previous == null ? 0 : lead + 6,
              bottom: 8,
            ),
            child: Semantics(
              header: true,
              child: Text(
                group.heading!,
                style: type(14, weight: FontWeight.w600),
              ),
            ),
          ),
        );
      if (group.attachment != null)
        out.add(_attachmentHead(n, d, group.attachment!, top: lead));
      for (final id in group.ids) out.add(_evidence(id, d));
      previous = group;
    }
    return out;
  }

  // 첨부 머리: 이름, 아이콘+상태 글자(·역할), 사유, 열기 단추. 상태는 색만으로 구분하지 않는다.
  Widget _attachmentHead(
    Notice n,
    CitizenDetail d,
    CitizenAttachment a, {
    required double top,
  }) {
    final index = d.attachments!.indexOf(a);
    final target = _target(_attachmentTargets, index);
    final active = _highlight == target, small = mobile(context);
    final (ordinal, name) = _attachmentName(d, a);
    final long = name.length > 60, open = _openNames.contains(index);
    final (icon, color, status) = a.restricted
        ? ('lock', Palette.sub, '내용을 공개하지 않아요')
        : switch (a.readStatus) {
            'read' => ('check', Palette.green, '확인했어요'),
            'partial' => ('partial', Palette.accent, '일부만 확인했어요'),
            'failed' => ('close', Palette.red, '열지 못했어요'),
            _ => ('clock', Palette.sub, '아직 확인하지 못했어요'),
          };
    final refs = sourceRefs(n);
    Map<String, dynamic>? source(String? version) => version == null
        ? null
        : refs.where((s) => s['document_version_id'] == version).firstOrNull;
    // 확인한 날짜는 그 첨부 문서 출처의 확인 시각(한국 시각, 날짜만)이다.
    final verified = kstText(source(a.documentVersionId)?['last_verified_at']);
    final when =
        a.restricted ||
            verified == '미기재' ||
            !const {'read', 'partial'}.contains(a.readStatus)
        ? ''
        : '${verified.split(' ').first} ';
    final role = attachmentRoleLabels[a.role];
    final line = MediaQuery.textScalerOf(context).scale(12) * 1.6;
    final info = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _focusTarget(
          target,
          Semantics(
            header: true,
            label: [ordinal, name, ?role, '$when$status'].join(', '),
            child: ExcludeSemantics(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text.rich(
                    TextSpan(
                      text: '$ordinal  ',
                      children: [
                        TextSpan(
                          text: name,
                          style: a.fileName == null
                              ? null
                              : const TextStyle(
                                  color: Palette.ink,
                                  fontWeight: FontWeight.w600,
                                ),
                        ),
                      ],
                    ),
                    style: type(14, color: Palette.sub, height: 1.55),
                    maxLines: long && !open ? 2 : null,
                    overflow: long && !open ? TextOverflow.ellipsis : null,
                  ),
                  const SizedBox(height: 3),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Padding(
                        padding: EdgeInsets.only(top: (line - 15) / 2),
                        child: UiIcon(icon, size: 15, color: color),
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text.rich(
                          TextSpan(
                            text: '$when$status',
                            children: [
                              if (role != null)
                                TextSpan(
                                  text: ' · $role',
                                  style: const TextStyle(
                                    color: Palette.sub,
                                    fontWeight: FontWeight.w400,
                                  ),
                                ),
                            ],
                          ),
                          style: type(12, weight: FontWeight.w500),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
        if (a.statusReason != null)
          Text(a.statusReason!, style: type(12, color: Palette.sub)),
      ],
    );
    // 60자를 넘는 이름만 두 줄로 줄이고, 단추로 모두 볼 수 있게 한다.
    final toggle = !long
        ? null
        : Semantics(
            expanded: open,
            child: UiButton(
              open ? '이름 줄이기' : '이름 전체 보기',
              quiet: true,
              leftAligned: true,
              icon: open ? 'up' : 'down',
              onTap: () => setState(
                () => open ? _openNames.remove(index) : _openNames.add(index),
              ),
            ),
          );
    // 공개하지 않기로 한 자료로 가는 길은 만들지 않는다. 주소가 없으면 부모 공고의 상세로 안내한다.
    final url = a.officialUrl;
    final button = a.restricted
        ? null
        : UiButton(
            url == null ? '원문 공고에서 보기' : '파일 열기',
            semanticLabel: '$name ${url == null ? '원문 공고에서 보기' : '파일 열기'}',
            quiet: true,
            leftAligned: true,
            icon: 'external',
            onTap: () => unawaited(
              showSource(
                context,
                n,
                source: url == null
                    ? source(a.parentVersionId) ?? d.bodies.firstOrNull
                    : {'url': url},
                opened: url == null
                    ? '원문을 새 탭에서 열었어요. 열리지 않으면 원문 주소 확인·복사를 이용해주세요.'
                    : '첨부를 새 탭에서 열었어요. 열리지 않으면 원문 공고에서 확인해주세요.',
              ),
            ),
          );
    return Padding(
      key: target.key,
      padding: EdgeInsets.only(top: top, bottom: 8),
      // 글자는 본문 왼쪽 선에 맞추고, 이동했을 때의 강조 바탕만 양옆으로 8px 넓게 그린다.
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Positioned(
            left: -8,
            right: -8,
            top: 0,
            bottom: 0,
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 250),
              decoration: BoxDecoration(
                color: active ? Palette.soft : Colors.transparent,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: active ? Palette.focus : Colors.transparent,
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            // 좁은 화면은 단추를 상태 아래 한 줄에 나란히, 넓은 화면은 열기 단추를 이름 줄 오른쪽 끝에 둔다.
            child: small || button == null
                ? Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      info,
                      if (button != null || toggle != null)
                        Wrap(spacing: 14, children: [?button, ?toggle]),
                    ],
                  )
                : Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [info, ?toggle],
                        ),
                      ),
                      const SizedBox(width: 16),
                      button,
                    ],
                  ),
          ),
        ],
      ),
    );
  }

  // 원문 근거 한 문장. 맨 앞 목록 기호 하나만 떼고 글자는 원문 그대로 둔다(evidenceText).
  // 문서별로 묶은 화면에서는 인용 위에 위치('4항', '1쪽 표1 2행 2열')를 한 줄 붙인다.
  Widget _evidence(String id, CitizenDetail d) {
    final e = d.evidence[id]!, no = d.number[id]!, usedBy = d.usedBy[id];
    final text = evidenceText(e['quote'] as String);
    final attachment = d.attachmentOf[id];
    final where = d.grouped ? locatorText(e['locator']) : '';
    final target = _target(_evidenceTargets, id);
    final active = _highlight == target;
    return AnimatedContainer(
      key: target.key,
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
                // 위치는 아래 화면 읽기 이름에 파일명과 함께 들어가므로 따로 읽지 않는다.
                if (where.isNotEmpty)
                  ExcludeSemantics(
                    child: Text(
                      where,
                      style: type(12, weight: FontWeight.w600),
                    ),
                  ),
                _focusTarget(
                  target,
                  Semantics(
                    label: [
                      '근거 $no',
                      if (attachment != null)
                        ['첨부', ?attachment.fileName, where].join(' ').trim()
                      else if (where.isNotEmpty)
                        where,
                    ].join(', '),
                    child: SelectableText(text, style: type(14, height: 1.85)),
                  ),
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
  // [stated]가 true면 사실값·상태만 본다(변경 여부 판단). false면 그 시점의 첨부 상태로 미기재 문구를 골라
  // 요약 카드와 같은 글자가 나온다. 판독 상태만 바뀐 발행은 사실이 그대로라 변경 줄이 생기지 않는다.
  String? display(Map notice, String key, {bool stated = false}) {
    final value = notice[key];
    if (key == 'title') return value is String ? value : null;
    if (key == 'categories')
      return value is List
          ? value.map((v) => categories[citizenCategories[v]] ?? v).join(' · ')
          : null;
    return citizenFactText(
      value,
      attachments: stated ? null : notice['attachments'],
    );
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
      final before = display(oldNotice, field.key, stated: true),
          after = display(newNotice, field.key, stated: true);
      if (before == null || after == null || before == after) continue;
      // 장소가 한 가지 용도뿐이면 위 사실 줄과 같은 이름(제출처·방문 접수처 등)으로 부른다.
      final name = field.key == 'locations'
          ? placeLabel(newNotice[field.key]) ?? field.value
          : field.value;
      changes.add((
        before: display(oldNotice, field.key)!,
        after: display(newNotice, field.key)!,
        label: '$name · ${kstText(entry['published_at'])}',
      ));
    }
    // 그 밖의 기간은 변경 피드와 같은 줄('용도: 값')로 견준다. 줄에 용도가 있어 값 앞에 이름표를 또 붙이지 않는다.
    final was = otherPeriodLines(oldNotice['other_periods']),
        now = otherPeriodLines(newNotice['other_periods']);
    if (was.join('\n') != now.join('\n'))
      changes.add((
        before: otherPeriodsText(was),
        after: otherPeriodsText(now),
        label: '$otherPeriodsLabel · ${kstText(entry['published_at'])}',
      ));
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
/// 첨부를 확인한 공개본은 뒤에 출처 꼬리표('근거 4 · 첨부 4항')를 붙여 나온 곳을 스스로 말한다.
class _EvidenceChip extends StatelessWidget {
  final int number;
  final String? tail;
  final VoidCallback onTap;
  const _EvidenceChip(this.number, {required this.onTap, this.tail});
  @override
  Widget build(BuildContext context) {
    final style = type(
      12,
      color: _evidenceInk,
      weight: FontWeight.w600,
      height: 1.5,
    );
    return Pressable(
      label: '근거 $number 보기${tail == null ? '' : ', $tail'}',
      onTap: onTap,
      borderRadius: BorderRadius.circular(14),
      // 보이는 알약은 28px 그대로 두고 위아래 투명 여백으로 누르기 영역을 44px로 넓힌다.
      child: ExcludeSemantics(
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Container(
            constraints: const BoxConstraints(minHeight: 28),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(
              color: Palette.soft,
              borderRadius: BorderRadius.circular(14),
            ),
            child: tail == null
                ? Text('근거 $number', style: style)
                : Text.rich(
                    TextSpan(
                      text: '근거 $number · ',
                      children: [
                        TextSpan(
                          text: tail,
                          style: const TextStyle(
                            color: Palette.ink,
                            fontWeight: FontWeight.w500,
                          ),
                        ),
                      ],
                    ),
                    style: style,
                  ),
          ),
        ),
      ),
    );
  }
}
