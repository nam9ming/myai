// 운영 시민 공지 목록으로 신청 마감 추출을 훑는다(README의 '신청 마감 추출' 참고).
// NOTICES_JSON=<받은 목록 파일> flutter test tool/deadline_report_test.dart
// ignore_for_file: avoid_print
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/data/dates.dart';
import 'package:yeogi_it/data/models.dart';

void main() {
  test('신청 마감 추출 보고', () {
    final path = Platform.environment['NOTICES_JSON'];
    if (path == null) fail('NOTICES_JSON에 공지 목록 파일 경로를 주세요.');
    final body = jsonDecode(File(path).readAsStringSync()) as Map;
    final data = (body['data'] ?? body) as Map;
    final read = <(String, String)>[];
    final skipped = <String>[];
    final reasons = <String, int>{};
    var unknown = 0;
    for (final n in (data['notices'] as List).cast<Map>()) {
      final field = n['application_period'];
      if (field is! Map || field['knowledge'] != 'known') {
        unknown++;
        continue;
      }
      final notice = Notice.fromCitizen(
        Map<String, dynamic>.from(n),
        sources: data['sources'] as List,
        snapshot: 'report',
        synthetic: false,
      );
      final value = field['value'];
      final texts = value is List ? [for (final e in value) '$e'] : ['$value'];
      final line = '${n['event_id']} | ${n['title']} | 신청 ${texts.join(' · ')}';
      if (notice.deadline != null) {
        read.add((
          notice.deadline!,
          '마감 ${notice.deadline}${notice.dueTimeUnsure ? '(시각 미확정)' : ''}'
              ' | 시작 ${notice.applyStart ?? '미상'}'
              '${notice.applyState == null ? '' : ' | 상태 ${notice.applyState}'} | $line',
        ));
        continue;
      }
      // 원문(모집·진행 항목)이 접수 마감을 밝힌 공지는 날짜를 읽을 수 있어도 마감을 쓰지 않는다.
      if (notice.shut) {
        const reason = '원문이 접수 마감을 밝힘';
        reasons[reason] = (reasons[reason] ?? 0) + 1;
        skipped.add('제외 $reason(${notice.applyState}) | $line');
        continue;
      }
      // 사유는 앱과 같은 게시일(출처의 가장 늦은 게시일)로 다시 읽어 얻는다.
      final published = [
        for (final s in notice.api!['source_refs'] as List)
          ?DateTime.tryParse('${(s as Map)['published_date'] ?? ''}'),
      ].fold<DateTime?>(null, (a, b) => a == null || b.isAfter(a) ? b : a);
      final reason = citizenDeadlineOrReason(
        application: texts,
        published: published == null
            ? null
            : DateTime.utc(published.year, published.month, published.day),
      ) as String;
      reasons[reason] = (reasons[reason] ?? 0) + 1;
      skipped.add('제외 $reason | $line');
    }
    // 마감이 늦은 것부터 보여 준다(앞으로 올 마감이 위에 온다). 원문과 날짜가 맞는지 대조한다.
    read.sort((a, b) => b.$1.compareTo(a.$1));
    for (final (_, line) in read) {
      print(line);
    }
    skipped.sort();
    skipped.forEach(print);
    for (final e
        in reasons.entries.toList()
          ..sort((a, b) => b.value.compareTo(a.value))) {
      print('사유 ${e.value}건 · ${e.key}');
    }
    print(
      '추출 ${read.length} · 제외 ${skipped.length} · 신청 기간 미확인(known 아님) $unknown',
    );
  });
}
