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

/// 시민 공지의 신청 마감. end는 마감일(timed면 원문에 명시된 마감 시각까지 담는다),
/// start는 원문에 명시된 신청 시작(시작 날짜 바로 뒤에 시각이 적혀 있으면 그 시각까지 담는다)이다.
/// timeUnsure면 원문에 접수 시각이 적혀 있지만 마감 시각으로 확정하지 못했다
/// (마감일 당일에 언제까지 받는지 모르므로 '지금 접수 중'이라고 단정하지 않는다).
typedef CitizenDeadline = ({
  DateTime end,
  bool timed,
  DateTime? start,
  bool timeUnsure,
});

/// 신청 기간 원문에서 **근거가 분명한 종료일만** 읽는다. 상태 배지·'7일 내 마감'·마감 집계에 쓰므로
/// [citizenLastDate](늦게 읽어도 되는 숨김 판정)와 반대로, 조금이라도 불확실하면 null을 돌려준다
/// (집계에서 빠지고 화면에는 원문이 그대로 보인다).
///
/// 받아들이는 모양
/// - 바로 앞 '~'로 이어진 범위의 끝('11. 20.(금) ~ 12. 6.(일)'), 뒤에 '까지'가 붙은 날짜('9. 4.(금)까지').
/// - 시작일은 그 끝과 '~'로 이어지거나 바로 뒤에 '부터'가 붙은 날짜만. '부터 … 까지' 사이에는 요일·시각만 올 수 있다.
/// - 마감 시각은 끝 날짜 바로 뒤에 적힌 것만('18:00까지', '09:00 ~ 18:00'·'09:00부터 18:00까지'는 18:00).
///   '24:00'은 그날 끝(시각 없음). 시작 시각도 시작 날짜 바로 뒤에 적힌 것만 읽는다.
/// - 오전·오후 없이 1~8시로 적힌 시각('6시', '5:30')과 따로 적힌 접수 시간('평일 09:00~18:00')은
///   마감 시각으로 쓰지 않고 timeUnsure로 알린다. '2시간'은 시각이 아니다.
/// - 연도 없는 월·일은 접수 기간 자체에 붙은 연도('접수 기간(2027년)'), 다음으로 원문이 따로 밝힌 연도('2027년 상반기')와
///   게시일의 연도 가운데 날짜가 게시일 가까이(60일 전~300일 뒤) 드는 해로 읽는다. 둘 다 아니면 읽지 않는다([_dueYear]).
///   따로 밝힌 연도가 읽은 해보다 늦으면 사업명의 연도인지 기간의 연도인지 몰라 읽지 않는다([_read]).
/// - 같은 기간을 다른 표기로 다시 적은 항목은 하나로 본다.
///
/// null인 경우는 [citizenDeadlineOrReason]의 사유 글과 같다.
CitizenDeadline? citizenDeadline({
  Iterable<String> application = const [],
  DateTime? published,
}) {
  final r = citizenDeadlineOrReason(
    application: application,
    published: published,
  );
  return r is CitizenDeadline ? r : null;
}

/// 마감([CitizenDeadline]) 또는 읽지 않은 사유(String).
/// 운영 자료 점검(tool/deadline_report_test.dart)이 제외 사유를 세는 데 쓴다.
Object citizenDeadlineOrReason({
  Iterable<String> application = const [],
  DateTime? published,
}) {
  if (application.any((t) => t.contains('주차') || _yearWord.hasMatch(t))) {
    return '주차·연도 수식어';
  }
  if (application.any(_openEnd.hasMatch)) return '열린 끝(마감 시·소진·선착순·상시·충원)';
  // 게시일이 없으면 연도 없는 월·일의 연도를 다른 글에서 빌려 오지 않는다.
  final r = _read(application, published, published != null, strict: true);
  if (r.unsure) return '연도를 정할 수 없거나 앞 날짜 없는 일';
  if (r.marks.isEmpty) return '날짜 없음';
  if (r.open) return '시작만 있음';
  if (r.marks.length != r.dates.length) return '기간으로 계산한 끝(N일간)';
  if (r.marks.any((m) => m.month)) return '일 없이 월만 있음';
  // 원문의 날짜와 요일이 어긋나면 어느 쪽이 맞는지(또는 연도를 맞게 정했는지) 알 수 없다.
  if (!r.marks.every(_weekdayMatches)) return '날짜와 요일 불일치';
  // 날짜 바로 앞에 다른 일이 적혀 있으면('결과 발표는 12월 11일까지') 신청 기간의 날짜가 아니다.
  if (r.marks.any((m) => _otherEvent.hasMatch(m.lead))) {
    return '신청이 아닌 날짜(발표·통보)';
  }
  CitizenDeadline? found;
  // 시작·마감 시각으로 읽은 시각의 수(나머지 시각이 있으면 마감 시각을 확정하지 못한 것이다).
  var used = 0;
  for (var i = 0; i < r.marks.length; i++) {
    final m = r.marks[i];
    if (!m.end) {
      // 끝이 아닌 날짜는 바로 다음 끝 날짜의 시작일 때만 받아들인다(공고일·발표일이 섞이면 읽지 않는다).
      final next = i + 1 < r.marks.length ? r.marks[i + 1] : null;
      if (next == null ||
          !next.end ||
          !(next.ranged ||
              _start.hasMatch(m.rest) ||
              // '(화) 9시부터 …까지'처럼 시작 시각 뒤에 '부터'가 붙은 것도 시작이다.
              _startClock.hasMatch(m.rest))) {
        return '끝으로 표시된 날짜 없음';
      }
      // '부터 … 까지'로 이은 두 날짜 사이에 다른 글이 있으면('부터 접수, 개강은') 뒤 날짜는 다른 일의 날짜일 수 있다.
      if (!next.ranged &&
          !_between.hasMatch(
            next.first ? '${m.rest} ${next.lead}' : next.lead,
          )) {
        return '시작과 끝 사이에 다른 글';
      }
      continue;
    }
    final from = i > 0 && !r.marks[i - 1].end ? r.marks[i - 1] : null;
    var start = from?.date;
    if (start != null && start.isAfter(m.date)) return '시작이 끝보다 늦음';
    // 연도 없는 끝을 다음 해로 넘겨 읽었는데 거의 한 해면 원문 오타일 수 있다('11. 2.~10. 25.').
    if (start != null &&
        !m.yeared &&
        m.date.year > start.year &&
        m.date.difference(start).inDays >= 300) {
      return '해를 넘겨 읽은 끝이 너무 멂';
    }
    var end = m.date, timed = false;
    final clock = _endClock.firstMatch(m.rest);
    // 시각 뒤에 읽지 못한 시각 표현이 이어지면('5시 반경', '17시 30') 마감 시각을 확정하지 않는다(timeUnsure).
    final closes =
        clock == null || _clockTail.hasMatch(m.rest.substring(clock.end))
        ? null
        : _clockOf(clock);
    if (closes != null) {
      final (hour, minute) = closes;
      // 0시 마감은 그날 시작인지 그날 끝인지 원문만으로 알 수 없다.
      if (hour == 0 && minute == 0) return '마감 시각 0시';
      // 24:00은 그날 끝이라 날짜만 쓴다.
      if (hour < 24 && minute < 60) {
        end = end.add(Duration(hours: hour, minutes: minute));
        timed = true;
      }
      if (timed || (hour == 24 && minute == 0)) {
        used += _anyClock.allMatches(clock!.group(0)!).length;
      }
    }
    // 시작 날짜 바로 뒤에 적힌 시작 시각까지 읽는다('(화) 09:00 ~', '오전 9시부터').
    final opens = from == null ? null : _startClock.firstMatch(from.rest);
    final at = opens == null ? null : _clockOf(opens);
    if (at != null && at.$1 < 24 && at.$2 < 60) {
      start = start!.add(Duration(hours: at.$1, minutes: at.$2));
      used++;
    }
    final one = (end: end, timed: timed, start: start, timeUnsure: false);
    final before = found;
    if (before == null) {
      found = one;
      continue;
    }
    // 같은 기간을 다시 적은 것만 합친다. 날짜나 시각이 다르면 서로 다른 회차다.
    if (!_sameDay(before.end, m.date) ||
        (start != null &&
            before.start != null &&
            !_sameDay(start, before.start!)) ||
        (timed && before.timed && end != before.end)) {
      return '서로 다른 회차';
    }
    found = (
      end: before.timed ? before.end : end,
      timed: before.timed || timed,
      // 같은 날이면 시각까지 적힌(더 늦은) 시작을 남긴다.
      start:
          before.start == null ||
              (start != null && start.isAfter(before.start!))
          ? start
          : before.start,
      timeUnsure: false,
    );
  }
  final clocks = application.fold(
    0,
    (n, t) => n + _anyClock.allMatches(t).length,
  );
  return (
    end: found!.end,
    timed: found.timed,
    start: found.start,
    timeUnsure: !found.timed && clocks > used,
  );
}

bool _sameDay(DateTime a, DateTime b) =>
    a.year == b.year && a.month == b.month && a.day == b.day;

/// 읽은 시각(시, 분). 오전·오후 없이 1~8시로 적힌 시각('6시', '5:30')은 새벽인지 오후인지 알 수 없어 null이다
/// ('06:00'처럼 0을 채워 적은 시각은 24시간 표기로 본다).
(int, int)? _clockOf(RegExpMatch m) {
  final text = m.namedGroup('h')!, half = m.namedGroup('ap');
  var hour = int.parse(text);
  if (half == null && hour >= 1 && hour <= 8 && !text.startsWith('0')) {
    return null;
  }
  if (half == '오후' && hour < 12) hour += 12;
  if (half == '오전' && hour == 12) hour = 0;
  final minute = m.namedGroup('half') != null
      ? 30
      : int.parse(m.namedGroup('m') ?? m.namedGroup('n') ?? '0');
  return (hour, minute);
}

/// 원문에 적힌 날짜 하나. end면 끝 날짜(ranged면 바로 앞 '~'로 이어진 끝), month면 일 없이 월만,
/// yeared면 연도가 함께 적혀 있었다. rest는 날짜 바로 뒤 글(요일·마감 시각을 읽는다),
/// lead는 날짜 바로 앞 글(같은 조각의 앞 날짜 뒤부터), first면 그 조각의 첫 날짜다.
typedef _Mark = ({
  DateTime date,
  bool end,
  bool ranged,
  bool month,
  bool yeared,
  String rest,
  String lead,
  bool first,
});

// 날짜 뒤 요일: '(금)', '(금요일)', '금요일'.
final _weekday = RegExp(
  r'^\.?\s*(?:\(\s*([월화수목금토일])(?:요일)?\s*\)|([월화수목금토일])요일)',
);
bool _weekdayMatches(_Mark m) {
  final w = _weekday.firstMatch(m.rest);
  return w == null || '월화수목금토일'.indexOf(w[1] ?? w[2]!) + 1 == m.date.weekday;
}

// '시' 뒤의 '반'(30분). 바로 뒤에 '까지'·'부터'·범위 표시·구두점(문장 끝 마침표 포함)·공백이 와야 한다('반드시', '반경'은 아니다).
const _half = r'\s*반(?=\s|$|까지|부터|[~∼〜\-,)/·.])';
// 시각 하나: '18:00', '오후 6시 30분', '오후 5시 반'. '2시간'의 '2시'는 시각이 아니다.
const _clock =
    '(?:오전|오후)?\\s*\\d{1,2}\\s*(?::\\s*\\d{2}|시(?!간)(?:\\s*\\d{1,2}\\s*분|$_half)?)';
// 같은 시각을 오전·오후, 시, 분으로 나눠 읽는다([_clockOf]).
const _clockParts =
    '(?<ap>오전|오후)?\\s*(?<h>\\d{1,2})\\s*(?::\\s*(?<m>\\d{2})|시(?!간)(?:\\s*(?<n>\\d{1,2})\\s*분|(?<half>$_half))?)';
final _anyClock = RegExp(_clock);
// 시각 바로 뒤에 이어진, 읽지 못한 시각 표현('반경', '경', '쯤', '무렵', '전후', 분 없이 적힌 숫자).
final _clockTail = RegExp(r'^\s*(?:\d|반|경|쯤|무렵|전후)');
// 끝 날짜 바로 뒤의 마감 시각: '(금) 18:00까지', '. 18시', '(화) 09:00 ~ 18:00'·'09:00부터 18:00까지'(접수 시간대의 끝).
// 바로 '까지'가 붙지 않았는데 뒤에 다른 시각이 더 있거나('09:00~12:00, 13:00~18:00')
// 시작 표시가 붙으면 어느 것이 마감 시각인지 모르므로 읽지 않는다(timeUnsure).
final _endClock = RegExp(
  r'^\.?\s*(?:\([^)]*\))?\.?\s*'
  '(?:$_clock\\s*(?:부터|[~∼〜-])\\s*)?'
  '$_clockParts'
  r'(?!\s*(?:부터|[~∼〜-]))(?=\s*까지|(?![\s\S]*\d\s*(?::\s*\d{2}|시(?!간))))',
);
// 시작 날짜 바로 뒤의 시작 시각. 뒤에 '부터'나 범위 표시가 이어져야 한다.
final _startClock = RegExp(
  r'^\.?\s*(?:\([^)]*\))?\.?\s*'
  '$_clockParts'
  r'\s*(?:부터|[~∼〜])',
);
// '부터 … 까지'로 이은 두 날짜 사이에 올 수 있는 글: 요일·시각·'부터'·구두점.
final _between = RegExp(
  r'^(?:[\s.,()~∼〜]|[월화수목금토일](?:요일)?|오전|오후'
  r'|\d{1,2}\s*:\s*\d{2}|\d{1,2}\s*시(?:\s*\d{1,2}\s*분|\s*반)?|부터)*$',
);
// 날짜 바로 앞에 적혀 그 날짜가 신청 기간이 아님을 알리는 말.
final _otherEvent = RegExp(r'발표|통보|선정|추첨|합격|심사|면접');
// 날짜에 붙지 않고 따로 적힌 연도('2027년 사업', '2026년 상반기'). '2027년 12월'처럼 월이 이어지면 날짜다.
// '2026학년도'는 다음 해 초까지 걸쳐 쓰므로 세지 않는다.
final _bareYear = RegExp(r'(?<!\d)(20\d\d)\s*년(?!\s*\d{1,2}\s*(?:월|[./-]))');
// 신청·접수 기간 자체에 붙은 연도: '접수 기간(2027년)', '모집 기간: 2027년,'.
// 쌍점 뒤 연도는 바로 뒤에 구분자(쉼표·쌍점·빗금·가운뎃점·닫는 괄호, 조각의 끝)가 있을 때만이다.
// '신청 기간: 2025년 소득 기준 …'의 연도는 기간이 아니라 뒤 낱말(소득 기준)에 걸린다.
final _periodYear = RegExp(
  r'(?:접수|신청|모집)\s*(?:기간|일정)?\s*'
  r'(?:\(\s*(20\d\d)\s*년\s*\)|[:：]\s*(20\d\d)\s*년(?=\s*(?:[,，:：/·)]|$)))',
);

final _yearWord = RegExp(r'익년|내년|명년|이듬해|다음\s*해|차년도');
final _recurring = RegExp(r'매주|매월|매일|매년|상시|상설|연중|수시');
final _openEnd = RegExp(r'마감\s*시|소진|선착순|상시|수시|연중|충원');
// 끝 날짜 표시: 바로 앞의 '~', 뒤의 '.(요일) (오후 6:00)까지'. '10:00~12:00 (11/30 휴강)'처럼 사이에 다른 글이 있는 '~'는 아니다.
// 조각이 '~'로 끝나면 다음 조각 첫 날짜가 끝이다.
final _rangeTail = RegExp(r'[~∼〜]\s*$');
final _until = RegExp(
  r'^\.?\s*(?:\([^)]*\))?\s*'
  r'(?:(?:오전|오후)?\s*\d{1,2}\s*(?::\s*\d{2}|시(?:\s*\d{1,2}\s*분?|\s*반)?)\s*(?:경|쯤|무렵|전후)?\s*)?까지',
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
/// marks는 원문에 적힌 날짜마다의 표식이다('N일간'으로 계산한 끝은 dates에만 있다).
/// [strict]는 신청 마감용이다. 연도 없는 월·일을 [_dueYear]로 읽는다.
///
/// 항목 안에 날짜와 따로 적힌 연도가 있으면 연도 없는 월·일을 이렇게 읽는다.
/// - 접수 기간 자체에 붙은 연도('접수 기간(2027년)')는 그대로 쓴다(게시 연도로 바꾸지 않는다).
/// - 그 밖의 연도('2027년 사업 신청')가 읽은 해보다 늦으면 사업명의 연도인지 기간의 연도인지 몰라 읽지 않는다(unsure).
///   앞당겨 읽으면 아직 안 끝난 기간을 지난 것으로 본다. 읽은 해보다 이른 연도('2025년 소득 기준')는 기간을 앞당기지 않는다.
({List<DateTime> dates, List<_Mark> marks, bool unsure, bool ended, bool open})
_read(
  Iterable<String> texts,
  DateTime? published,
  bool dated, {
  bool strict = false,
}) {
  final attached = {
    for (final t in texts)
      for (final m in _periodYear.allMatches(t)) int.parse(m[1] ?? m[2]!),
  };
  final bare = {
    for (final t in texts)
      for (final m in _bareYear.allMatches(t)) int.parse(m[1]!),
  };
  int? yearOf(int month, int day) {
    if (attached.isNotEmpty)
      return attached.length == 1 ? attached.single : null;
    final y = strict
        ? _dueYear(published, bare.length == 1 ? bare.single : null, month, day)
        : _inferYear(published, month, day);
    return y == null || bare.any((b) => b > y) ? null : y;
  }

  final dates = <DateTime>[];
  final marks = <_Mark>[];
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
      final ranged = (leading && carryRange) || _rangeTail.hasMatch(gap);
      final end = ranged || _until.hasMatch(rest);
      final first = leading;
      leading = false;
      from = m.end;
      String? g(String name) => m.namedGroup(name);

      void add(DateTime d, {bool month = false, bool yeared = false}) {
        marks.add((
          date: d,
          end: end,
          ranged: ranged,
          month: month,
          yeared: yeared,
          rest: rest,
          lead: gap,
          first: first,
        ));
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
        if (date != null) add(date, yeared: true);
      } else if (g('ny') != null) {
        final date = _monthEnd(_year(g('ny')!), g('nm'));
        if (date != null) add(date, month: true, yeared: true);
      } else if (g('mm') != null || g('mo') != null) {
        final mo = int.parse(g('mm') ?? g('mo')!);
        final day = g('md') == null ? 1 : int.parse(g('md')!);
        final y = year ?? yearOf(mo, day);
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
  return (dates: dates, marks: marks, unsure: unsure, ended: ended, open: open);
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

/// 신청 마감용 연도. 원문이 따로 밝힌 연도([stated]), 다음으로 게시일의 연도 가운데 날짜가 게시일 가까이 드는 해다.
/// 게시일보다 60일 넘게 앞서거나(지난 기간인지 다음 해인지) 300일 넘게 뒤면(1월 초 공지의 '12월 28일')
/// 어느 해인지 알 수 없어 null이다. 지난 소식 판정([_inferYear])처럼 다음 해로 넘겨 읽지 않는다.
int? _dueYear(DateTime? published, int? stated, int month, int day) {
  if (published == null) return stated;
  for (final year in [?stated, published.year]) {
    final gap = DateTime.utc(year, month, day).difference(published).inDays;
    if (gap >= -60 && gap <= 300) return year;
  }
  return null;
}
