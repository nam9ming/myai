import 'models.dart';

// 시민 상세의 '첨부 근거 표시'를 그리기 위한 읽기 모델(계약: contracts/citizen-attachment-evidence.md).
// 새 선택 키는 키마다 그 키가 있을 때만 표시를 켠다. 키가 없거나 null인 기존 공개본은 줄·문구·근거 번호가 지금과 같다.

const placePurposeLabels = {
  'event_venue': '장소',
  'project_area': '사업 대상지',
  'application_office': '방문 접수처',
  'submission': '제출처',
};
const attachmentRoleLabels = {'notice': '공고문', 'form': '서식', 'other': '기타 자료'};
const _bodyHeadings = {
  'original': '공지 본문',
  'correction': '정정 공고 본문',
  'cancellation': '취소 공고 본문',
  'repost': '재공고 본문',
};
// 본문 문서를 놓는 순서. 백엔드는 출처를 문서 버전 ID 순으로 내보내므로 응답 순서에 기대지 않는다.
const _bodyOrder = ['original', 'correction', 'repost', 'cancellation'];
const _bodyTails = {
  'original': '본문',
  'correction': '정정 공고',
  'cancellation': '취소 공고',
  'repost': '재공고',
};

String? _text(dynamic value) => value is String ? value : null;

/// 근거 위치 글자: '4항', '1쪽 표1 2행 2열', '그림 1'(계약 문서의 예와 같은 꼴). 위치가 없으면 빈 글자.
String locatorText(dynamic locator) {
  if (locator is! Map) return '';
  final table = locator['table'], row = locator['row'], col = locator['column'];
  return [
    if (locator['page'] is int) '${locator['page']}쪽',
    if (locator['kind'] == 'table_cell' &&
        table is int &&
        row is int &&
        col is int)
      '표$table $row행 $col열'
    else if (locator['kind'] == 'image' && locator['image'] is int)
      '그림 ${locator['image']}'
    else if (locator['item'] is String)
      '${locator['item']}항',
  ].join(' ');
}

/// 장소 쌍 `{value, code, evidence_ids}`. 하나라도 형식이 틀리면 나누지 않는다(용도를 추정하지 않는다).
List<Map>? _placePairs(dynamic value) {
  if (value is! List || value.isEmpty) return null;
  for (final p in value) {
    if (p is! Map || p['value'] is! String || p['code'] is! String) return null;
  }
  return value.cast<Map>();
}

/// 장소(`locations`)의 쌍이 모두 한 가지 용도일 때 그 줄 이름. 쌍이 없거나 용도가 섞였으면 null.
String? placeLabel(dynamic locations) {
  final pairs = locations is Map && locations['knowledge'] == 'known'
      ? _placePairs(locations['place_purposes'])
      : null;
  final codes = {for (final p in pairs ?? const <Map>[]) p['code']};
  return codes.length == 1 ? placePurposeLabels[codes.single] : null;
}

/// 장소(`locations`)의 확인된 값을 상세와 같은 이름의 줄(이름, 값들)로 나눈다: 장소·사업 대상지·방문 접수처·제출처.
/// 목록 카드의 검색 일치와 쇼츠가 접수 창구를 '장소'로 부르지 않게 한다. 줄 순서는 용도가 처음 나온 순서이고,
/// 쌍이 없으면(기존 공개본) 지금처럼 '장소' 한 줄이다.
List<(String, List<String>)> placeLines(dynamic locations) {
  if (locations is! Map || locations['knowledge'] != 'known') return const [];
  final pairs = _placePairs(locations['place_purposes']);
  final lines = <String, List<String>>{};
  if (pairs == null) {
    final value = locations['value'];
    lines['장소'] = [
      for (final v in value is List ? value : [?value]) '$v',
    ];
  }
  for (final p in pairs ?? const <Map>[]) {
    lines
        .putIfAbsent(placePurposeLabels[p['code']] ?? '장소', () => [])
        .add(p['value'] as String);
  }
  return [for (final e in lines.entries) (e.key, e.value)];
}

/// 첨부 하나(`notice.attachments[]`). 형식이 틀린 값은 모르는 것(null·확인 전·비공개)으로 읽는다.
class CitizenAttachment {
  final String? parentVersionId,
      fileName,
      officialUrl,
      fileSha256,
      documentVersionId,
      statusReason;
  final int position;
  final String role, readStatus;
  final bool restricted;
  const CitizenAttachment({
    this.parentVersionId,
    this.position = 0,
    this.fileName,
    this.officialUrl,
    this.fileSha256,
    this.documentVersionId,
    this.role = 'unknown',
    this.readStatus = 'unread',
    this.restricted = true,
    this.statusReason,
  });
  factory CitizenAttachment.fromJson(dynamic json) {
    // 항목 자체가 틀렸으면 빈 항목으로 읽는다. 항목마다 따로 만들어 서로 다른 첨부로 센다.
    final j = json is Map ? json : const {};
    return CitizenAttachment(
      parentVersionId: _text(j['parent_document_version_id']),
      position: j['position'] is int ? j['position'] as int : 0,
      fileName: _text(j['file_name']),
      officialUrl: _text(j['official_url']),
      fileSha256: _text(j['file_sha256']),
      documentVersionId: _text(j['document_version_id']),
      role: _text(j['role']) ?? 'unknown',
      readStatus: _text(j['read_status']) ?? 'unread',
      // 공개(public)라고 밝힌 첨부만 공개로 다룬다.
      restricted: j['disclosure'] != 'public',
      statusReason: _text(j['status_reason']),
    );
  }

  /// 전체를 확인했고 공개된 첨부([attachmentsNeedCheck]와 같은 기준).
  bool get complete => readStatus == 'read' && !restricted;
}

/// '공지에서 확인한 내용'의 한 줄.
class CitizenFactRow {
  final String label;
  final String? purpose;
  final Map field;
  final List<String> lines, evidenceIds;

  /// '그 밖의 기간'(other_periods) 줄. 신청·진행 일정이 아니다.
  final bool other;

  /// place_purposes로 나눈 장소 줄.
  final bool place;

  /// 한 줄에 장소가 여럿이고 근거가 서로 다를 때, [lines]와 같은 순서의 장소별 근거. 같으면 null(줄 아래에 한 번).
  final List<List<String>>? lineEvidence;
  const CitizenFactRow({
    required this.label,
    required this.field,
    required this.lines,
    required this.evidenceIds,
    this.purpose,
    this.other = false,
    this.place = false,
    this.lineEvidence,
  });
  bool get ambiguous => field['knowledge'] == 'ambiguous';
  String? get reason => _text(field['reason']);

  /// 값은 근거대로 맞지만 다른 표기가 있어 확인이 필요한 이유(known 값에만 쓴다).
  String? get checkNote =>
      field['knowledge'] == 'known' ? _text(field['check_note']) : null;
}

/// 원문 근거의 묶음 하나. 첨부를 확인하지 않은 기존 공개본은 머리 없는 묶음 하나다.
class CitizenEvidenceGroup {
  /// 본문 문서의 머리('공지 본문' 등).
  final String? heading;

  /// 첨부 묶음이면 그 첨부. 근거가 없으면 머리만 보인다.
  final CitizenAttachment? attachment;
  final List<String> ids;
  const CitizenEvidenceGroup(this.ids, {this.heading, this.attachment});
}

class CitizenDetail {
  final Map<String, dynamic> raw;

  /// 화면 순서(본문 문서 순서 → 원문 첨부 순서)의 첨부. null이면 첨부를 확인하지 않은 기존 공개본이다.
  final List<CitizenAttachment>? attachments;
  final List<CitizenFactRow> rows;
  final List<String> missing, notApplicable;
  final Map<String, Map> evidence;
  final Map<String, List<String>> usedBy;
  final List<CitizenEvidenceGroup> groups;
  final Map<String, int> number;

  /// 근거 단추의 출처 꼬리표('첨부 4항', '본문', '첨부 1의 1쪽 4항'). 첨부가 없으면 비어 있다.
  final Map<String, String> tails;
  final Map<String, CitizenAttachment> attachmentOf;

  /// 본문 문서의 출처(첨부 문서 제외).
  final List<Map<String, dynamic>> bodies;

  /// 접어 두는 첨부: 5개 이상일 때 모두 확인했고 가져온 문장이 없는 머리(서식 등)만. 문장은 접지 않는다.
  final Set<CitizenAttachment> folded;
  const CitizenDetail._({
    required this.raw,
    required this.attachments,
    required this.rows,
    required this.missing,
    required this.notApplicable,
    required this.evidence,
    required this.usedBy,
    required this.groups,
    required this.number,
    required this.tails,
    required this.attachmentOf,
    required this.bodies,
    required this.folded,
  });

  /// 문서별 묶음·꼬리표·첨부 머리는 첨부가 하나라도 있을 때만 쓴다.
  bool get grouped => attachments?.isNotEmpty ?? false;

  /// 다 확인하지 못한 첨부(미기재 항목이 '첨부파일 확인 필요'가 되는 이유).
  List<CitizenAttachment> get attention => [
    for (final a in attachments ?? const <CitizenAttachment>[])
      if (!a.complete) a,
  ];

  /// 요약 카드의 값. 첨부를 확인한 공개본만 고른다(null이면 기존 문구를 그대로 쓴다).
  String? summary(String key) => attachments == null
      ? null
      : citizenFactText(raw[key], attachments: raw['attachments']);
  String? purpose(String key) =>
      raw[key] is Map ? _text((raw[key] as Map)['purpose']) : null;

  /// 장소 줄이 둘 이상일 때 그 줄들에 함께 걸리는 용도. 어느 줄의 것인지 계약에 없어 줄 이름 위에 한 번만 보인다.
  String? get placesPurpose =>
      rows.where((r) => r.place).length > 1 ? purpose('locations') : null;
  bool checkNoted(String key) =>
      raw[key] is Map &&
      (raw[key] as Map)['knowledge'] == 'known' &&
      (raw[key] as Map)['check_note'] is String;

  /// [api]는 `Notice.api`(상세 notice에 source_refs를 더한 것)다.
  factory CitizenDetail(Map<String, dynamic> api) {
    final rawAttachments = api['attachments'];
    final listed = rawAttachments is List
        ? rawAttachments.map(CitizenAttachment.fromJson).toList()
        : null;
    // 공개하지 않는 첨부에 문서가 연결된 응답은 저장소가 먼저 거부한다(restrictedAttachmentLinked).
    // 그래도 여기까지 오면 그 문서의 인용은 싣지 않는다.
    final hidden = {
      for (final a in listed ?? const <CitizenAttachment>[])
        if (a.restricted) ?a.documentVersionId,
    };
    final evidence = <String, Map>{
      for (final e in (api['evidence'] as List? ?? []).whereType<Map>())
        if (e['evidence_id'] is String &&
            e['quote'] is String &&
            !hidden.contains(e['document_version_id']))
          e['evidence_id'] as String: e,
    };
    List<String> ids(dynamic value) =>
        (value is List ? value : const []).whereType<String>().toList();
    List<String> lines(Map field) => switch (field['value']) {
      final List list =>
        list.isEmpty ? ['없음 (명시됨)'] : list.map((e) => '$e').toList(),
      // 모호한 항목에 값이 없으면 '원문 확인 필요' 안내만 둔다(같은 말을 두 번 쓰지 않게).
      null => field['knowledge'] == 'ambiguous' ? [] : ['원문 확인 필요'],
      final value => ['$value'],
    };

    final rows = <CitizenFactRow>[];
    final missing = <String>[], notApplicable = <String>[];
    for (final entry in citizenFactLabels.entries) {
      final field = api[entry.key];
      final knowledge = field is Map ? field['knowledge'] : null;
      if (field is Map && (knowledge == 'known' || knowledge == 'ambiguous')) {
        final pairs = entry.key == 'locations' && knowledge == 'known'
            ? _placePairs(field['place_purposes'])
            : null;
        if (pairs == null) {
          rows.add(
            CitizenFactRow(
              label: entry.value,
              purpose: _text(field['purpose']),
              field: field,
              lines: lines(field),
              evidenceIds: ids(field['evidence_ids']),
            ),
          );
          continue;
        }
        // 장소는 용도 코드별로 줄을 나눈다. 줄 순서는 코드가 처음 나온 순서다.
        final byCode = <String, List<Map>>{};
        for (final p in pairs) {
          byCode.putIfAbsent(p['code'] as String, () => []).add(p);
        }
        for (final group in byCode.entries) {
          final each = [for (final p in group.value) ids(p['evidence_ids'])];
          rows.add(
            CitizenFactRow(
              label: placePurposeLabels[group.key] ?? entry.value,
              // 줄이 둘 이상이면 용도가 어느 줄의 것인지 계약에 없다. 줄에는 붙이지 않고 위에 한 번 보인다(placesPurpose).
              purpose: byCode.length == 1 ? _text(field['purpose']) : null,
              field: field,
              lines: [for (final p in group.value) p['value'] as String],
              evidenceIds: {for (final e in each) ...e}.toList(),
              place: true,
              // 근거가 서로 다르면 어느 근거가 어느 장소의 것인지 알 수 있게 장소마다 따로 둔다.
              lineEvidence:
                  {for (final e in each) (e.toList()..sort()).join('\n')}
                          .length >
                      1
                  ? each
                  : null,
            ),
          );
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
    for (final field
        in (api['other_periods'] is List ? api['other_periods'] as List : [])
            .whereType<Map>()) {
      if (field['knowledge'] != 'known' && field['knowledge'] != 'ambiguous') {
        continue;
      }
      rows.add(
        CitizenFactRow(
          label: '그 밖의 기간',
          purpose: _text(field['purpose']),
          field: field,
          lines: field['value'] == null ? [] : lines(field),
          evidenceIds: ids(field['evidence_ids']),
          other: true,
        ),
      );
    }

    final usedBy = <String, List<String>>{};
    for (final row in rows) {
      final name = row.other ? row.purpose ?? row.label : row.label;
      for (final id in row.evidenceIds) {
        if (!evidence.containsKey(id)) continue;
        final names = usedBy.putIfAbsent(id, () => []);
        if (!names.contains(name)) names.add(name);
      }
    }

    final refs = [
      for (final s in (api['source_refs'] as List? ?? []).whereType<Map>())
        Map<String, dynamic>.from(s),
    ];
    final attachmentDocs = {
      for (final a in listed ?? const <CitizenAttachment>[])
        if (a.documentVersionId != null) a.documentVersionId!,
    };
    String roleOf(Map source) =>
        (api['document_links'] is List ? api['document_links'] as List : [])
            .whereType<Map>()
            .where((l) => l['document_id'] == source['document_id'])
            .map((l) => _text(l['role']))
            .firstOrNull ??
        'original';
    // 본문 문서: 원 공고 → 정정 → 재공고 → 취소, 같은 역할은 게시일·수집 시각이 이른 것부터(끝까지 같으면 응답 순서).
    final found = [
      for (final s in refs)
        if (!attachmentDocs.contains(s['document_version_id'])) s,
    ];
    int rank(Map s) {
      final at = _bodyOrder.indexOf(roleOf(s));
      return at < 0 ? _bodyOrder.length : at;
    }

    String time(Map s) =>
        '${s['published_date'] ?? ''} ${s['collected_at'] ?? ''}';
    final bodies = [...found]
      ..sort((a, b) {
        final byRole = rank(a).compareTo(rank(b));
        if (byRole != 0) return byRole;
        final byTime = time(a).compareTo(time(b));
        return byTime != 0
            ? byTime
            : found.indexOf(a).compareTo(found.indexOf(b));
      });
    List<CitizenAttachment> under(Map body) =>
        (listed ?? const <CitizenAttachment>[])
            .where((a) => a.parentVersionId == body['document_version_id'])
            .toList()
          ..sort((x, y) => x.position.compareTo(y.position));
    // 본문을 찾지 못한 첨부도 빠뜨리지 않고 끝에 둔다.
    final ordered = <CitizenAttachment>[for (final b in bodies) ...under(b)];
    for (final a in listed ?? const <CitizenAttachment>[]) {
      if (!ordered.contains(a)) ordered.add(a);
    }
    final attachmentOf = <String, CitizenAttachment>{
      for (final e in evidence.entries)
        for (final a in ordered)
          if (a.documentVersionId != null &&
              a.documentVersionId == e.value['document_version_id'])
            e.key: a,
    };

    // 근거 번호. 기존 공개본은 사실에서 처음 쓰인 순서, 첨부가 있으면 화면에 놓인 문서 순서(본문 → 그 첨부)다.
    final groups = <CitizenEvidenceGroup>[];
    if (ordered.isEmpty) {
      groups.add(
        CitizenEvidenceGroup([
          ...usedBy.keys,
          for (final id in evidence.keys)
            if (!usedBy.containsKey(id)) id,
        ]),
      );
    } else {
      List<String> from(String? version) => [
        for (final e in evidence.entries)
          if (version != null && e.value['document_version_id'] == version)
            e.key,
      ];
      CitizenEvidenceGroup head(CitizenAttachment a) => CitizenEvidenceGroup(
        // 서식의 근거는 문서 연결용(제목)이라 사실 근거가 아니다. 문장 상자를 만들지 않는다.
        a.role == 'form' ? const [] : from(a.documentVersionId),
        attachment: a,
      );
      final placed = <CitizenAttachment>{};
      for (final body in bodies) {
        final found = from(_text(body['document_version_id']));
        if (found.isNotEmpty) {
          groups.add(
            CitizenEvidenceGroup(
              found,
              heading: bodies.length > 1
                  ? _bodyHeadings[roleOf(body)] ?? '공지 본문'
                  : '공지 본문',
            ),
          );
        }
        for (final a in under(body)) {
          groups.add(head(a));
          placed.add(a);
        }
      }
      for (final a in ordered) {
        if (!placed.contains(a)) groups.add(head(a));
      }
      // 출처에 없는 문서의 근거도 버리지 않고 끝에 둔다(서식 첨부의 근거는 위 규칙대로 뺀다).
      final shown = {for (final g in groups) ...g.ids};
      final rest = [
        for (final id in evidence.keys)
          if (!shown.contains(id) && !attachmentOf.containsKey(id)) id,
      ];
      if (rest.isNotEmpty) groups.add(CitizenEvidenceGroup(rest));
    }
    final number = <String, int>{};
    for (final group in groups) {
      for (final id in group.ids) {
        number[id] = number.length + 1;
      }
    }

    // 꼬리표의 첨부 순번은 첨부 머리와 같은 기준이다: 첨부가 둘 이상이면 늘 붙이고('첨부 2의 1쪽 1항'), 하나뿐이면 뺀다.
    // 근거가 한 첨부에만 실려도 순번을 빼면 '첨부 1쪽 1항'이 '첨부 1'로 읽힌다.
    final several = ordered.length > 1;
    final tails = <String, String>{};
    if (ordered.isNotEmpty) {
      for (final id in number.keys) {
        final e = evidence[id]!, where = locatorText(e['locator']);
        final a = attachmentOf[id];
        if (a != null) {
          tails[id] = several
              ? '첨부 ${ordered.indexOf(a) + 1}${where.isEmpty ? '' : '의 $where'}'
              : ['첨부', if (where.isNotEmpty) where].join(' ');
          continue;
        }
        final body = bodies
            .where((s) => s['document_version_id'] == e['document_version_id'])
            .firstOrNull;
        tails[id] = [
          bodies.length > 1 && body != null
              ? _bodyTails[roleOf(body)] ?? '본문'
              : '본문',
          if (where.isNotEmpty) where,
        ].join(' ');
      }
    }
    return CitizenDetail._(
      raw: api,
      attachments: listed == null ? null : ordered,
      rows: rows,
      missing: missing,
      notApplicable: notApplicable,
      evidence: evidence,
      usedBy: usedBy,
      groups: groups,
      number: number,
      tails: tails,
      attachmentOf: attachmentOf,
      bodies: bodies,
      folded: ordered.length < 5
          ? const {}
          : {
              for (final g in groups)
                if (g.attachment != null &&
                    g.attachment!.complete &&
                    g.ids.isEmpty)
                  g.attachment!,
            },
    );
  }
}
