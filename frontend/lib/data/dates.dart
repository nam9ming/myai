/// 시민 공지의 신청 기간·진행 일정 원문에서 가장 늦은 날짜를 찾는다.
/// 지난 소식을 홈·목록·지도에서 숨기는 판단에만 쓰고, 화면에는 원문을 그대로 보여 준다.
///
/// - 연도가 있는 날짜(2026-12-03, 2026. 10. 1., 2026년 10월 1일, ’26. 11. 19., 20261203)는 그대로 읽는다.
/// - 연도 없는 월·일(11/24, 10월 2일, 11. 25.)은 같은 글의 앞선 연도, 없으면 원문 게시일로 연도를 정한다.
///   게시일보다 60일 넘게 앞서면 다음 해로 본다(12월에 올린 '1월 5일').
/// - 월만 있으면(12월, 26년 12월) 그 달 말일로 본다.
/// - 날짜를 하나도 못 찾으면 null이다(숨기지 않는다). 잘못 읽은 이른 날짜는 가장 늦은 날짜에 묻혀 숨김을 일으키지 않는다.
DateTime? citizenLastDate(Iterable<String> texts, {DateTime? published}) {
  DateTime? last;
  void add(DateTime date) {
    if (last == null || date.isAfter(last!)) last = date;
  }

  for (final text in texts) {
    int? year; // 이 글에서 마지막으로 본 연도
    for (final m in _token.allMatches(text)) {
      if (m.namedGroup('cy') != null) {
        final y = int.parse(m.namedGroup('cy')!);
        final d = _date(y, m.namedGroup('cm'), m.namedGroup('cd'));
        if (d != null) add(d);
        year = y;
      } else if (m.namedGroup('fy') != null) {
        final y = _year(m.namedGroup('fy')!);
        final d = _date(y, m.namedGroup('fm'), m.namedGroup('fd'));
        if (d != null) add(d);
        year = y;
      } else if (m.namedGroup('yy') != null) {
        final y = _year(m.namedGroup('yy')!);
        final d = _date(y, m.namedGroup('ym2'), m.namedGroup('yd'));
        if (d != null) add(d);
        year = y;
      } else if (m.namedGroup('ny') != null) {
        final y = _year(m.namedGroup('ny')!);
        final d = _monthEnd(y, m.namedGroup('nm'));
        if (d != null) add(d);
        year = y;
      } else if (m.namedGroup('mm') != null) {
        final d = _infer(
          year,
          published,
          int.parse(m.namedGroup('mm')!),
          int.parse(m.namedGroup('md')!),
        );
        if (d != null) add(d);
      } else if (m.namedGroup('mo') != null) {
        final month = int.parse(m.namedGroup('mo')!);
        final y = year ?? _inferYear(published, month, 1);
        if (y != null) {
          final d = _monthEnd(y, '$month');
          if (d != null) add(d);
        }
      }
    }
  }
  return last;
}

// 앞에서부터 차례로 읽어 앞선 연도를 뒤의 월·일에 쓴다. 갈래 순서가 우선순위다.
final _token = RegExp(
  // 20261203, 99991231(끝 없음)
  r'(?<!\d)(?<cy>(?:19|20)\d\d|9999)(?<cm>\d\d)(?<cd>\d\d)(?!\d)'
  // 2026-12-03, 2026. 10. 1., 2026년 10월 1일, 26년 12월 3일
  r'|(?<!\d)(?<fy>20\d\d|\d\d(?=\s*년))\s*(?:[-./]|년)\s*(?<fm>\d{1,2})\s*(?:[-./]|월)\s*(?<fd>\d{1,2})(?!\d)'
  // ’26. 11. 19.
  r"|[’']\s*(?<yy>\d\d)\s*[./]\s*(?<ym2>\d{1,2})\s*[./]\s*(?<yd>\d{1,2})(?!\d)"
  // 2026년 12월, 2026. 12., 26년 12월(일 없음)
  r'|(?<!\d)(?<ny>20\d\d|\d\d(?=\s*년))\s*(?:년|[./])\s*(?<nm>\d{1,2})\s*월?(?!\s*[./]?\s*\d)'
  // 11/24, 11. 25., 10월 2일
  r'|(?<!\d)(?<mm>\d{1,2})\s*(?:월|[./])\s*(?<md>\d{1,2})\s*일?(?!\d)'
  // 12월(일 없음)
  r'|(?<!\d)(?<mo>\d{1,2})\s*월(?!\s*\d)',
);

int _year(String text) {
  final y = int.parse(text);
  return y < 100 ? 2000 + y : y;
}

DateTime? _date(int year, String? month, String? day) {
  final m = int.tryParse(month ?? ''), d = int.tryParse(day ?? '');
  if (m == null || d == null || m < 1 || m > 12 || d < 1 || d > 31) return null;
  final date = DateTime.utc(year, m, d);
  // 2월 30일처럼 없는 날은 버린다(DateTime은 다음 달로 넘긴다).
  return date.month == m && date.day == d ? date : null;
}

DateTime? _monthEnd(int year, String? month) {
  final m = int.tryParse(month ?? '');
  if (m == null || m < 1 || m > 12) return null;
  return DateTime.utc(year, m + 1, 0);
}

int? _inferYear(DateTime? published, int month, int day) {
  if (published == null) return null;
  final candidate = DateTime.utc(published.year, month, day);
  return candidate.isBefore(published.subtract(const Duration(days: 60)))
      ? published.year + 1
      : published.year;
}

DateTime? _infer(int? year, DateTime? published, int month, int day) {
  final y = year ?? _inferYear(published, month, day);
  return y == null ? null : _date(y, '$month', '$day');
}
