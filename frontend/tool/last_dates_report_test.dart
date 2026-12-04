// 운영 시민 공지 목록으로 지난 소식 판정을 훑는다(README의 '지난 소식 숨김' 참고).
// NOTICES_JSON=<받은 목록 파일> flutter test tool/last_dates_report_test.dart
// ignore_for_file: avoid_print
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/data/repositories.dart';

void main() {
  test('지난 소식 판정 보고', () {
    final path = Platform.environment['NOTICES_JSON'];
    if (path == null) fail('NOTICES_JSON에 공지 목록 파일 경로를 주세요.');
    final body = jsonDecode(File(path).readAsStringSync()) as Map;
    final data = (body['data'] ?? body) as Map;
    final today = kstDay(DateTime.now().toUtc().toIso8601String());
    String text(Map n, String key) =>
        n[key] is Map ? '${(n[key] as Map)['value']}' : '';
    final hidden = <(DateTime, String)>[];
    var shown = 0, unknown = 0;
    for (final n in (data['notices'] as List).cast<Map>()) {
      final notice = Notice.fromCitizen(
        Map<String, dynamic>.from(n),
        sources: data['sources'] as List,
        snapshot: 'report',
        synthetic: false,
      );
      final last = notice.lastDate;
      if (last == null) {
        unknown++;
      } else if (last.isBefore(today)) {
        hidden.add((
          last,
          '${n['title']} | 일정 ${text(n, 'occurrences')} | 신청 ${text(n, 'application_period')}',
        ));
      } else {
        shown++;
      }
    }
    // 최근에 숨긴 것부터 보여 준다(일찍 숨긴 공지는 대개 여기 있다).
    hidden.sort((a, b) => b.$1.compareTo(a.$1));
    for (final (day, line) in hidden) {
      print('${day.toIso8601String().substring(0, 10)} | $line');
    }
    print('숨김 ${hidden.length} · 보임 $shown · 판단 불가(보임) $unknown');
  });
}
