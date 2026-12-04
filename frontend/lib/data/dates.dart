/// 시민 공지가 끝나는 날(진행 일정·신청 기간 원문에서 읽은 가장 늦은 날)을 찾는다.
/// 지난 소식을 홈·목록·지도에서 숨기는 판단에만 쓰고, 화면에는 원문을 그대로 보여 준다.
///
/// 아직 안 끝난 공지를 숨기면 시민이 놓치므로, 끝을 확신할 수 없으면 null(숨기지 않음)을 돌려준다.
/// - '3주차'처럼 주 단위 표현이나 '익년'·'내년' 같은 연도 수식어가 있거나, 앞에 날짜가 없는 '15일'·'2일간',
///   연도를 정할 수 없는 월·일이 있으면 null.
/// - 진행 일정에 '이후'가 있으면('8일 시범 운영, 이후 매주 정규 운영') 끝을 알 수 없으므로 null.
/// - 진행 일정이 반복(매주·상시 등)인데 끝 날짜(바로 앞에 '~' 또는 뒤에 '까지')를 읽지 못했으면 null.
/// - 진행 일정에 시작만 적힌 날짜('12/10부터', '12. 1. 이후', '12. 1. ~')가 있고 바로 다음 날짜가 끝이 아니면 null.
/// - 진행 일정 날짜가 없고 신청이 '마감 시까지'·'소진 시'나 시작만 적힌 열린 끝이면 null.
///
/// 읽는 규칙
/// - 연도가 있는 날짜(2026-12-03, 2026. 10. 1., 2026년 10월 1일, ’26. 11. 19., 26. 11. 26., 20261203)는 그대로.
/// - 연도 없는 월·일(11/24, 10월 2일, 11. 25.)은 앞선 연도, 없으면 원문 게시일의 연도
///   (게시일보다 60일 넘게 앞서면 다음 해). 월만 있으면(12월) 그 달 말일. '15일'은 앞 날짜와 같은 달.
/// - 끝 날짜인데 앞 날짜보다 이르면 해를(일만 있으면 달을) 넘긴 것으로 보고, 뒤 날짜도 그 연도로 읽는다(12. 28.~1. 5., 1. 12.).
///   끝이 아닌 날짜도 앞선 어느 날짜보다, 또는 바로 앞 날짜보다 반년 넘게 이르면 해를 넘긴 회차로 본다.
///   원문 게시일이 있으면 게시일로 연도를 다시 정한다
///   (11월 공지의 '11월 28일, 12월 5일, 1월 9일'은 다음 해 1월 9일, '12월 10일, 12월 1일 사전 설명회'는 그해 12월 1일).
/// - 'N일간'·'N주간'은 앞 날짜부터 그 기간의 마지막 날을 끝 날짜로 본다.
/// - 한 항목의 여러 조각은 이어서 읽는다(조각 끝의 '~'는 다음 조각 첫 날짜에 이어진다).
DateTime? citizenLastDate({
  Iterable<String> schedule = const [],
  Iterable<String> application = const [],
  DateTime? published,
}) {
  final all = [...schedule, ...application];
  if (all.any((t) => t.contains('주차') || _yearWord.hasMatch(t))) return null;
  if (schedule.any((t) => t.contains('이후'))) return null;
  final dated = published != null;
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
  final s = _read(schedule, published, dated),
      a = _read(application, published, dated);
  if (s.unsure || a.unsure || s.open) return null;
  if (schedule.any(_recurring.hasMatch) && !s.ended) return null;
  if (s.dates.isEmpty && (a.open || application.any(_openEnd.hasMatch))) {
    return null;
  }
  final dates = [...s.dates, ...a.dates];
  if (dates.isEmpty) return null;
  return dates.reduce((x, y) => y.isAfter(x) ? y : x);
}

final _yearWord = RegExp(r'익년|내년|명년|이듬해|다음\s*해|차년도');
final _recurring = RegExp(r'매주|매월|매일|매년|상시|상설|연중|수시');
final _openEnd = RegExp(r'마감\s*시|소진|선착순|상시|수시|연중|충원');
// 끝 날짜 표시: 바로 앞의 '~', 뒤의 '.(요일) (오후 6:00)까지'. '10:00~12:00 (11/30 휴강)'처럼 사이에 다른 글이 있는 '~'는 아니다.
// 조각이 '~'로 끝나면 다음 조각 첫 날짜가 끝이다.
final _rangeTail = RegExp(r'[~∼〜]\s*$');
final _until = RegExp(
  r'^\.?\s*(?:\([^)]*\))?\s*'
  r'(?:(?:오전|오후)?\s*\d{1,2}\s*(?::\s*\d{2}|시(?:\s*\d{1,2}\s*분)?)\s*)?까지',
);
// 시작 표시: 날짜 바로 뒤의 '.(요일)부터'·'이후'·'~'('16:00부터'처럼 시각 뒤는 아니다).
final _start = RegExp(r'^\.?\s*(?:\([^)]*\))?\s*(?:부터|이후|[~∼〜])');

// 앞에서부터 차례로 읽어 앞 날짜의 연·월을 뒤에 쓴다. 갈래 순서가 우선순위다.
final _token = RegExp(
  // 시각(14:00, 20:30:00)은 먼저 읽어 건너뛴다('20:30 / 4. 4.'의 30을 날짜로 묶지 않게).
  r'(?<!\d)(?<tm>\d{1,2}\s*:\s*\d{2}(?:\s*:\s*\d{2})?)(?!\d)'
  // 20261203, 99991231(끝 없음)
  r'|(?<!\d)(?<cy>(?:19|20)\d\d|9999)(?<cm>\d\d)(?<cd>\d\d)(?!\d)'
  // 2026-12-03, 2026. 10. 1., 2026년 10월 1일, 26년 12월 3일
  r'|(?<!\d)(?<fy>20\d\d|\d\d(?=\s*년))\s*(?:[-./]|년)\s*(?<fm>\d{1,2})\s*(?:[-./]|월)\s*(?<fd>\d{1,2})(?!\d)(?!\s*:\s*[0-5]\d(?![\d가-힣]))(?:\s*일)?'
  // ’26. 11. 19., 26. 11. 26.(두 자리 연도는 따옴표가 있거나 끝에 점이 있을 때만)
  r"|(?:[’']\s*(?<yy>\d\d)\s*[./]\s*(?<ym2>\d{1,2})\s*[./]\s*(?<yd>\d{1,2})(?!\d)"
  r'|(?<!\d)(?<zy>[23]\d)\s*\.\s*(?<zm>\d{1,2})\s*\.\s*(?<zd>\d{1,2})\s*\.)'
  // 2026년 12월, 2026. 12., 26년 12월(일 없음)
  r'|(?<!\d)(?<ny>20\d\d|\d\d(?=\s*년))\s*(?:년|[./])\s*(?<nm>\d{1,2})\s*월?(?!\s*[./]?\s*\d)'
  // 11/24, 11. 25., 10월 2일('12. 10:00'의 10은 시각이다. 콜론 뒤 두 자리 분만 시각이고 '2026-12-15: 2차 본 행사'의 콜론은 구분 기호다)
  r'|(?<!\d)(?<mm>\d{1,2})\s*(?:월|[./])\s*(?<md>\d{1,2})(?!\d)(?!\s*:\s*[0-5]\d(?![\d가-힣]))\s*일?(?!\d)'
  // 12월(일 없음)
  r'|(?<!\d)(?<mo>\d{1,2})\s*월(?!\s*\d)'
  // 2일간, 3주간(기간)
  r'|(?<!\d)(?<dn>\d{1,3})\s*일\s*간'
  r'|(?<!\d)(?<wn>\d{1,2})\s*주\s*간'
  // 15일(달 없음). '1일 3회차'처럼 횟수인 '일'은 날짜가 아니다.
  r'|(?<!\d)(?<bd>\d{1,2})\s*일(?!\s*\d+\s*회)'
  // '~ 12.', '~ 18.(토)': 앞 날짜가 월이면 달, 아니면 일(2026. 1. ~ 12., 2026. 7. 17.(금) ~ 18.(토)).
  r'|(?<=[~∼〜]\s*)(?<rn>\d{1,2})\s*\.(?!\s*\d{1,2}\s*(?:[./]|일))',
);

/// 한 항목(진행 일정 또는 신청 기간)의 날짜들. unsure면 끝을 정할 수 없는 표현이 있었고,
/// ended면 끝 날짜(바로 앞에 '~' 또는 뒤에 '까지', 또는 'N일간')를 하나라도 읽었고,
/// open이면 시작만 적힌 날짜 다음 날짜가 끝이 아니었다(언제 끝나는지 모른다).
/// [dated]면 [published]가 원문 게시일이다(아니면 다른 글의 연도로 정한 대체값).
({List<DateTime> dates, bool unsure, bool ended, bool open}) _read(
  Iterable<String> texts,
  DateTime? published,
  bool dated,
) {
  final dates = <DateTime>[];
  var unsure = false, ended = false, open = false;
  DateTime? prev; // 바로 앞에 읽은 날짜
  DateTime? earliest; // 지금까지 읽은 가장 이른 날짜
  int? year; // 마지막으로 정한 연도
  var carryRange = false; // 앞 조각이 '~'로 끝났다
  var prevIsEnd = false; // 바로 앞 날짜가 끝 날짜였다
  var starting = false; // 바로 앞 날짜 뒤에 '부터'·'이후'·'~'가 왔다
  var monthly = false; // 바로 앞 날짜가 일 없이 월만 있었다
  for (final text in texts) {
    var from = 0;
    var leading = true;
    for (final m in _token.allMatches(text)) {
      if (m.namedGroup('tm') != null) continue;
      final gap = text.substring(from, m.start);
      final rest = text.substring(m.end);
      final end =
          (leading && carryRange) ||
          _rangeTail.hasMatch(gap) ||
          _until.hasMatch(rest);
      leading = false;
      from = m.end;
      String? g(String name) => m.namedGroup(name);

      void add(DateTime d, {bool month = false}) {
        monthly = month;
        // 시작만 적힌 날짜 다음 날짜가 끝이 아니면('12/10부터 운영, 12/12 선정 발표') 끝을 모른다.
        if (starting && !end) open = true;
        starting = _start.hasMatch(rest);
        dates.add(d);
        prev = d;
        if (earliest == null || d.isBefore(earliest!)) earliest = d;
        year = d.year;
        prevIsEnd = end;
        if (end) ended = true;
      }

      // 끝 날짜가 앞 날짜보다, 끝이 아닌 날짜가 앞선 어느 날짜보다 또는 앞 날짜보다 반년 넘게 이르면
      // 해(일만 있으면 달)를 넘긴 것이다. 같은 일정을 다시 적은 날('10. 2.~10. 5., 10월 2일부터')은 넘기지 않는다.
      bool early(DateTime d) => end
          ? prev != null && d.isBefore(prev!)
          : earliest != null &&
                (d.isBefore(earliest!) ||
                    prev!.difference(d) > const Duration(days: 180));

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
        if (date != null) add(date, month: true);
      } else if (g('mm') != null || g('mo') != null) {
        final mo = int.parse(g('mm') ?? g('mo')!);
        final day = g('md') == null ? 1 : int.parse(g('md')!);
        final y = year ?? _inferYear(published, mo, day);
        if (y == null) {
          unsure = true;
          continue;
        }
        DateTime? at(int y) =>
            g('md') != null ? _date(y, '$mo', '$day') : _monthEnd(y, '$mo');
        var date = at(y);
        if (date == null) continue;
        if (early(date)) {
          // 범위의 끝은 다음 해다. 끝이 아닌 회차는 게시일이 있으면 게시일로 연도를 다시 정한다.
          final inferred = !end && dated
              ? _inferYear(published, mo, day)!
              : y + 1;
          if (inferred > y) date = at(inferred) ?? date;
        }
        add(date, month: g('md') == null);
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
        starting = false;
      } else if (g('bd') != null || g('rn') != null) {
        final base = prev;
        if (base == null) {
          unsure = true;
          continue;
        }
        final d = int.parse(g('bd') ?? g('rn')!);
        if (g('rn') != null && monthly) {
          // 월 범위의 끝 달은 말일이고, 앞 달보다 이르면 다음 해다.
          var date = _monthEnd(base.year, '$d');
          if (date != null && early(date))
            date = _monthEnd(base.year + 1, '$d');
          if (date != null) add(date, month: true);
          continue;
        }
        var date = _date(base.year, '${base.month}', '$d');
        // 앞 날짜(끝이 아니면 앞선 모든 날짜)보다 이른 일은 다음 달로 본다(12. 28.~5일).
        if (date == null || early(date)) {
          final next = DateTime.utc(base.year, base.month + 1, 1);
          date = _date(next.year, '${next.month}', '$d');
        }
        if (date != null) add(date);
      }
    }
    // 조각이 '~'로 끝날 때만 다음 조각에 잇는다('9시 ~ 신청인원 마감시'처럼 뒤에 글이 있으면 잇지 않는다).
    carryRange = _rangeTail.hasMatch(text.substring(from));
  }
  // 시작만 적힌 날짜로 항목이 끝났다('2026. 11. 30.(월)부터').
  if (starting) open = true;
  return (dates: dates, unsure: unsure, ended: ended, open: open);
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
