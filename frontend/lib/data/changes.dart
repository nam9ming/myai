import 'dart:convert';

import 'citizen_detail.dart' show placeLabel;
import 'models.dart';

/// 홈 '달라진 소식'에 보일 변경. 변경 피드는 최신 공개본부터 오므로 공지마다 가장 최근 항목만 본다.
/// 그 항목이 바뀜·다시 공개이고 지금 받은 목록([current], 같은 공개본)에 있을 때만 남긴다.
/// 그래서 빠졌다가 다시 공개된 공지는 빠지기 전 변경이 다시 보이지 않고, 가장 최근이 철회(withdrawn)인
/// 공지는 예전 변경도 숨는다. 철회는 공개 목록에서 빠졌다는 뜻일 뿐 행사 취소가 아니다.
List<Map<String, dynamic>> visibleChanges(Object? raw, Set<String> current) {
  final seen = <String>{};
  return [
    for (final c in raw is List ? raw.whereType<Map>() : const <Map>[])
      if (c['event_id'] is String &&
          seen.add(c['event_id'] as String) &&
          (c['kind'] == 'changed' || c['kind'] == 'restored') &&
          c['in_current_snapshot'] == true &&
          current.contains(c['event_id']))
        Map<String, dynamic>.from(c),
  ];
}

const otherPeriodsLabel = '그 밖의 기간';

/// 그 밖의 기간(`notice.other_periods`)을 백엔드 변경 피드와 같은 줄로 바꾼다: 확정한 값이 있는 기간마다 '용도: 값, 값'.
/// 값이 없으면(키 생략·null·빈 목록·값 없는 기간) 빈 목록이다.
List<String> otherPeriodLines(dynamic periods) => [
  for (final p in periods is List ? periods.whereType<Map>() : const <Map>[])
    if (p['knowledge'] == 'known')
      if ([
            for (final v
                in p['value'] is List ? p['value'] as List : [p['value']])
              if (v is String && v.trim().isNotEmpty) v,
          ]
          case final texts when texts.isNotEmpty)
        '${p['purpose'] is String ? '${p['purpose']}: ' : ''}${texts.join(', ')}',
];

/// 변경 전후에 보일 그 밖의 기간. [lines]는 변경 피드의 값이거나 [otherPeriodLines]의 결과다.
/// 줄마다 이미 '용도: 값'이라 이름표('그 밖의 기간')를 값 앞에 또 붙이지 않는다.
String otherPeriodsText(dynamic lines) =>
    lines is List && lines.isNotEmpty ? lines.join(' · ') : '안내 없음';

typedef FactChange = ({
  String label,
  String before,
  String after,
  List<String> beforeQuotes,
  List<String> afterQuotes,
});

/// 저장할 때의 판([savedRevision])과 지금 공지([current], 상세 응답의 Notice.api)의 일정·장소·비용 전후.
/// 저장한 판을 공개 이력에서 찾지 못하면(이력 조회 불가·관측 범위 밖) 값을 비교할 수 없으므로 null이다.
List<FactChange>? savedFactChanges(
  Map<String, dynamic>? current,
  String? savedRevision,
) {
  final history = current?['citizen_history'];
  if (current == null ||
      savedRevision == null ||
      history is! Map ||
      history['status'] != 'available' ||
      history['entries'] is! List)
    return null;
  Map? saved;
  for (final entry in (history['entries'] as List).whereType<Map>()) {
    for (final side in [entry['before'], entry['after']]) {
      final notice = side is Map ? side['notice'] : null;
      if (notice is Map && notice['revision_id'] == savedRevision)
        saved = notice;
    }
  }
  if (saved == null) return null;
  // 공개하지 않는 첨부의 문서 연결이 남은 판은 그 문서의 인용이 섞일 수 있어 비교하지 않는다(저장소도 거부한다).
  if (restrictedAttachmentLinked(saved['attachments']) ||
      restrictedAttachmentLinked(current['attachments']))
    return null;
  List<String> quotes(Map notice, String key) {
    // 그 밖의 기간은 기간 목록이라 기간마다의 근거를 모은다.
    final ids = [
      for (final field
          in (notice[key] is List ? notice[key] as List : [notice[key]])
              .whereType<Map>())
        if (field['evidence_ids'] is List) ...field['evidence_ids'] as List,
    ];
    return [
      for (final e in (notice['evidence'] as List? ?? []).whereType<Map>())
        if (ids.contains(e['evidence_id']) && e['quote'] is String)
          e['quote'] as String,
    ];
  }

  String same(dynamic field) => field is Map
      ? jsonEncode([field['value'], field['knowledge']])
      : jsonEncode(field);
  return [
    for (final key in const [
      'application_period',
      'occurrences',
      'locations',
      'cost',
    ])
      if (same(saved[key]) != same(current[key]))
        (
          // 장소가 한 가지 용도뿐이면 상세와 같은 이름(제출처·방문 접수처 등)으로 부른다.
          label:
              (key == 'locations' ? placeLabel(current[key]) : null) ??
              citizenFactLabels[key]!,
          before: citizenFactText(saved[key]) ?? '안내 없음',
          after: citizenFactText(current[key]) ?? '안내 없음',
          beforeQuotes: quotes(saved, key),
          afterQuotes: quotes(current, key),
        ),
    if ((
          otherPeriodLines(saved['other_periods']),
          otherPeriodLines(current['other_periods']),
        )
        case (final was, final now) when was.join('\n') != now.join('\n'))
      (
        label: otherPeriodsLabel,
        before: otherPeriodsText(was),
        after: otherPeriodsText(now),
        beforeQuotes: quotes(saved, 'other_periods'),
        afterQuotes: quotes(current, 'other_periods'),
      ),
  ];
}
