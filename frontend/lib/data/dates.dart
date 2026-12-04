/// 시민 공지가 끝나는 날(진행 일정·신청 기간 원문에서 읽은 가장 늦은 날)을 찾는다.
/// 지난 소식을 홈·목록·지도에서 숨기는 판단에만 쓰고, 화면에는 원문을 그대로 보여 준다.
///
/// 아직 안 끝난 공지를 숨기면 시민이 놓치므로, 끝을 확신할 수 없으면 null(숨기지 않음)을 돌려준다.
/// - '3주차'처럼 주 단위 표현이 있거나, 앞에 날짜가 없는 '15일'·'2일간', 연도를 정할 수 없는 월·일이 있으면 null.
/// - 진행 일정이 반복(매주·상시 등)인데 끝 날짜(앞에 '~' 또는 뒤에 '까지')를 읽지 못했으면 null.
/// - 진행 일정 날짜가 없고 신청이 '마감 시까지'·'소진 시' 같은 열린 끝이면 null.
///
/// 읽는 규칙
/// - 연도가 있는 날짜(2026-12-03, 2026. 10. 1., 2026년 10월 1일, ’26. 11. 19., 26. 11. 26., 20261203)는 그대로.
/// - 연도 없는 월·일(11/24, 10월 2일, 11. 25.)은 앞선 연도, 없으면 원문 게시일의 연도
///   (게시일보다 60일 넘게 앞서면 다음 해). 월만 있으면(12월) 그 달 말일. '15일'은 앞 날짜와 같은 달.
/// - 끝 날짜인데 앞 날짜보다 이르면 해를(일만 있으면 달을) 넘긴 것으로 보고, 뒤 날짜도 그 연도로 읽는다(12. 28.~1. 5., 1. 12.).
/// - 'N일간'·'N주간'은 앞 날짜부터 그 기간의 마지막 날을 끝 날짜로 본다.
/// - 한 항목의 여러 조각은 이어서 읽는다(조각 끝의 '~'는 다음 조각 첫 날짜에 이어진다).
DateTime? citizenLastDate({
  Iterable<String> schedule = const [],
  Iterable<String> application = const [],
  DateTime? published,
}) {
  final all = [...schedule, ...application];
  if (all.any((t) => t.contains('주차'))) return null;
  // 게시일이 없으면 이 공지의 다른 글에 나온 첫 연도로 연도 없는 월·일을 정한다.
  if (published == null) {
    search:
    for (final t in all) {
      for (final m in _token.allMatches(t)) {
        final y =
            m.namedGroup('cy') ??
            m.namedGroup('fy') ??
            m.namedGroup('yy') ??
            m.namedGroup('zy') ??
            m.namedGroup('ny');
        if (y != null) {
          published = DateTime.utc(_year(y), 1, 1);
          break search;
        }
      }
    }
  }
  final s = _read(schedule, published), a = _read(application, published);
  if (s.unsure || a.unsure) return null;
  if (schedule.any(_recurring.hasMatch) && !s.ended) return null;
  if (s.dates.isEmpty && application.any(_openEnd.hasMatch)) return null;
  final dates = [...s.dates, ...a.dates];
  if (dates.isEmpty) return null;
  return dates.reduce((x, y) => y.isAfter(x) ? y : x);
}

final _recurring = RegExp(r'매주|매월|매일|매년|상시|상설|연중|수시');
final _openEnd = RegExp(r'마감\s*시|소진|선착순|상시|수시|연중|충원');
// 끝 날짜 표시: 앞의 '~', 뒤의 '(요일)까지'.
final _rangeMark = RegExp(r'[~∼〜]');
final _until = RegExp(r'^\s*(?:\([^)]*\))?\s*까지');
final _trailingRange = RegExp(r'[~∼〜]\s*$');

// 앞에서부터 차례로 읽어 앞 날짜의 연·월을 뒤에 쓴다. 갈래 순서가 우선순위다.
final _token = RegExp(
  // 20261203, 99991231(끝 없음)
  r'(?<!\d)(?<cy>(?:19|20)\d\d|9999)(?<cm>\d\d)(?<cd>\d\d)(?!\d)'
  // 2026-12-03, 2026. 10. 1., 2026년 10월 1일, 26년 12월 3일
  r'|(?<!\d)(?<fy>20\d\d|\d\d(?=\s*년))\s*(?:[-./]|년)\s*(?<fm>\d{1,2})\s*(?:[-./]|월)\s*(?<fd>\d{1,2})(?!\d)'
  // ’26. 11. 19., 26. 11. 26.(두 자리 연도는 따옴표가 있거나 끝에 점이 있을 때만)
  r"|(?:[’']\s*(?<yy>\d\d)\s*[./]\s*(?<ym2>\d{1,2})\s*[./]\s*(?<yd>\d{1,2})(?!\d)"
  r'|(?<!\d)(?<zy>[23]\d)\s*\.\s*(?<zm>\d{1,2})\s*\.\s*(?<zd>\d{1,2})\s*\.)'
  // 2026년 12월, 2026. 12., 26년 12월(일 없음)
  r'|(?<!\d)(?<ny>20\d\d|\d\d(?=\s*년))\s*(?:년|[./])\s*(?<nm>\d{1,2})\s*월?(?!\s*[./]?\s*\d)'
  // 11/24, 11. 25., 10월 2일
  r'|(?<!\d)(?<mm>\d{1,2})\s*(?:월|[./])\s*(?<md>\d{1,2})\s*일?(?!\d)'
  // 12월(일 없음)
  r'|(?<!\d)(?<mo>\d{1,2})\s*월(?!\s*\d)'
  // 2일간, 3주간(기간)
  r'|(?<!\d)(?<dn>\d{1,3})\s*일\s*간'
  r'|(?<!\d)(?<wn>\d{1,2})\s*주\s*간'
  // 15일(달 없음). '1일 3회차'처럼 횟수인 '일'은 날짜가 아니다.
  r'|(?<!\d)(?<bd>\d{1,2})\s*일(?!\s*\d+\s*회)',
);

/// 한 항목(진행 일정 또는 신청 기간)의 날짜들. unsure면 끝을 정할 수 없는 표현이 있었고,
/// ended면 끝 날짜(앞에 '~' 또는 뒤에 '까지', 또는 'N일간')를 하나라도 읽었다.
({List<DateTime> dates, bool unsure, bool ended}) _read(
  Iterable<String> texts,
  DateTime? published,
) {
  final dates = <DateTime>[];
  var unsure = false, ended = false;
  DateTime? prev; // 바로 앞에 읽은 날짜
  int? year; // 마지막으로 정한 연도
  var carryRange = false; // 앞 조각이 '~'로 끝났다
  var prevIsEnd = false; // 바로 앞 날짜가 끝 날짜였다
  for (final text in texts) {
    var from = 0;
    var first = true;
    for (final m in _token.allMatches(text)) {
      final gap = text.substring(from, m.start);
      final end =
          (first && carryRange) ||
          _rangeMark.hasMatch(gap) ||
          _until.hasMatch(text.substring(m.end));
      first = false;
      from = m.end;
      String? g(String name) => m.namedGroup(name);

      void add(DateTime d) {
        dates.add(d);
        prev = d;
        year = d.year;
        prevIsEnd = end;
        if (end) ended = true;
      }

      // 끝 날짜인데 앞 날짜보다 이르면 해를 넘긴다.
      DateTime roll(DateTime d) => end && prev != null && d.isBefore(prev!)
          ? DateTime.utc(d.year + 1, d.month, d.day)
          : d;

      if (g('cy') != null ||
          g('fy') != null ||
          g('yy') != null ||
          g('zy') != null) {
        final (y, mo, d) = g('cy') != null
            ? (g('cy')!, g('cm'), g('cd'))
            : g('fy') != null
            ? (g('fy')!, g('fm'), g('fd'))
            : g('yy') != null
            ? (g('yy')!, g('ym2'), g('yd'))
            : (g('zy')!, g('zm'), g('zd'));
        final date = _date(_year(y), mo, d);
        if (date != null) add(date);
      } else if (g('ny') != null) {
        final date = _monthEnd(_year(g('ny')!), g('nm'));
        if (date != null) add(date);
      } else if (g('mm') != null || g('mo') != null) {
        final mo = int.parse(g('mm') ?? g('mo')!);
        final day = g('md') == null ? 1 : int.parse(g('md')!);
        final y = year ?? _inferYear(published, mo, day);
        if (y == null) {
          unsure = true;
          continue;
        }
        final date = g('md') != null
            ? _date(y, '$mo', '$day')
            : _monthEnd(y, '$mo');
        if (date != null) add(roll(date));
      } else if (g('dn') != null || g('wn') != null) {
        final base = prev;
        if (base == null) {
          unsure = true;
          continue;
        }
        final days = g('dn') != null
            ? int.parse(g('dn')!)
            : int.parse(g('wn')!) * 7;
        // 이미 끝 날짜가 있는 범위 뒤의 기간(10월 2일부터 10월 5일까지 4일간)은 그 범위를 말한다.
        if (days < 1 || prevIsEnd) continue;
        dates.add(base.add(Duration(days: days - 1)));
        ended = true;
      } else if (g('bd') != null) {
        final base = prev;
        if (base == null) {
          unsure = true;
          continue;
        }
        final d = int.parse(g('bd')!);
        var date = _date(base.year, '${base.month}', '$d');
        // 끝 날짜인데 앞 날짜보다 이른 일은 다음 달로 본다(12. 28.~5일).
        if (date == null || (end && date.isBefore(base))) {
          final next = DateTime.utc(base.year, base.month + 1, 1);
          date = _date(next.year, '${next.month}', '$d');
        }
        if (date != null) add(date);
      }
    }
    // 조각이 '~'로 끝날 때만 다음 조각에 잇는다('9시 ~ 신청인원 마감시'처럼 뒤에 글이 있으면 잇지 않는다).
    carryRange = _trailingRange.hasMatch(text.substring(from));
  }
  return (dates: dates, unsure: unsure, ended: ended);
}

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
