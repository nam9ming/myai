import 'dart:convert';

import 'dates.dart';
import 'illustrations.dart';

const categories = <String, String>{
  'all': '전체',
  'education': '교육·배움',
  'support': '지원·혜택',
  'event': '행사·문화',
  'traffic': '공사·교통',
  'life': '생활정보',
};
const ages = ['10대', '20대', '30대', '40대', '50대', '60대 이상', '선택 안 함'];
const genders = ['여성', '남성', '선택 안 함'];
const citywide = '안성시 전체';

DateTime? dateOnly(String? value) {
  if (value == null || value.length < 10) return null;
  final source = value.substring(0, 10);
  final date = DateTime.tryParse('${source}T00:00:00Z');
  return date != null && date.toIso8601String().substring(0, 10) == source
      ? date
      : null;
}

String dateLabel(String? value) {
  final d = dateOnly(value);
  return d == null
      ? '일정 확인 필요'
      : '${d.month}.${d.day.toString().padLeft(2, '0')}';
}

String dateRange(String? start, String? end) => start == null
    ? '일정 확인 필요'
    : end == null || start == end
    ? dateLabel(start)
    : '${dateLabel(start)} — ${dateLabel(end)}';

class Preferences {
  final bool onboarded, locationEnabled;
  final String province, city, district, age, gender;
  final List<String> interests;
  const Preferences({
    this.onboarded = false,
    this.province = '경기도',
    this.city = '안성시',
    this.district = citywide,
    this.age = '',
    this.gender = '',
    this.interests = const [],
    this.locationEnabled = false,
  });
  factory Preferences.fromJson(Map<String, dynamic> j) => Preferences(
    onboarded: j['onboarded'] == true,
    locationEnabled: j['locationEnabled'] == true,
    province: j['province'] is String ? j['province'] : '경기도',
    city: j['city'] is String ? j['city'] : '안성시',
    district: j['district'] is String ? j['district'] : citywide,
    age: ages.contains(j['age']) ? j['age'] : '',
    gender: genders.contains(j['gender']) ? j['gender'] : '',
    interests: (j['interests'] is List ? j['interests'] as List : [])
        .whereType<String>()
        .where((v) => categories.containsKey(v) && v != 'all')
        .toList(),
  );
  Preferences copyWith({
    bool? onboarded,
    bool? locationEnabled,
    String? province,
    String? city,
    String? district,
    String? age,
    String? gender,
    List<String>? interests,
  }) => Preferences(
    onboarded: onboarded ?? this.onboarded,
    locationEnabled: locationEnabled ?? this.locationEnabled,
    province: province ?? this.province,
    city: city ?? this.city,
    district: district ?? this.district,
    age: age ?? this.age,
    gender: gender ?? this.gender,
    interests: interests ?? List.of(this.interests),
  );
  Map<String, dynamic> toJson() => {
    'onboarded': onboarded,
    'province': province,
    'city': city,
    'district': district,
    'age': age,
    'gender': gender,
    'interests': interests,
    'locationEnabled': locationEnabled,
  };
}

class Notice {
  final String id, category, title, agency, district, target, description;
  final num? cost;
  final String? applyStart, deadline, start, end, hours, place, poster;
  // 시민 공지의 분야·세부 분류 그림(장식). 시제품 poster와 달리 공지 원본 이미지가 아니다.
  final Illustration? illustration;
  // 시민 공지의 신청 기간·진행 일정 원문에서 읽은 가장 늦은 날짜(citizenLastDate). 지난 소식을 숨기는 데만 쓰고 화면에는 원문을 보인다.
  final DateTime? lastDate;
  // 시민 API의 신청 기간·진행 일정·비용은 원문 표현이다. 날짜·금액으로 해석하지 않고 글자 그대로 보여 준다.
  final String? applicationText, scheduleText, costText;
  final List<String> tags, age, conditions;
  final bool cancelled, uncertain, synthetic;
  final Map<String, dynamic>? change;
  final String? evidence, snapshotId, revisionId, classification;
  // 원본 DTO는 null/빈 배열·복수 근거·출처·버전 관계를 보존한다.
  final Map<String, dynamic>? api;
  // 시민 API 장소 정보(공지별 지역 범위·읍면동·좌표). 장소 API를 못 받으면 scope는 null이다.
  final String? scope;
  final List<String> districts;
  final List<NoticePlace> places;
  const Notice({
    required this.id,
    required this.category,
    required this.title,
    this.agency = '',
    this.district = citywide,
    this.target = '대상 확인 필요',
    this.description = '',
    this.cost,
    this.applyStart,
    this.deadline,
    this.start,
    this.end,
    this.hours,
    this.place,
    this.poster,
    this.illustration,
    this.lastDate,
    this.applicationText,
    this.scheduleText,
    this.costText,
    this.tags = const [],
    this.age = const [],
    this.conditions = const [],
    this.cancelled = false,
    this.uncertain = false,
    this.synthetic = true,
    this.change,
    this.evidence,
    this.snapshotId,
    this.revisionId,
    this.classification,
    this.api,
    this.scope,
    this.districts = const [],
    this.places = const [],
  });
  factory Notice.fromPrototype(Map<String, dynamic> j) => Notice(
    id: j['id'],
    category: j['cat'],
    title: j['title'],
    agency: j['agency'],
    district: j['district'],
    target: j['target'],
    description: j['description'],
    cost: j['cost'] as num?,
    applyStart: j['applyStart'],
    deadline: j['deadline'],
    start: j['start'],
    end: j['end'],
    hours: j['hours'],
    place: j['place'],
    poster: j['poster'],
    tags: List<String>.from(j['tags'] ?? []),
    age: List<String>.from(j['age'] ?? []),
    conditions: List<String>.from(j['conditions'] ?? []),
    cancelled: j['cancelled'] == true,
    uncertain: j['uncertain'] == true,
    change: j['change'],
    evidence: j['evidence'],
  );
  factory Notice.fromApi(
    Map<String, dynamic> j, {
    required String snapshot,
    required bool synthetic,
  }) {
    final types = (j['types'] as List? ?? []).whereType<String>().toList();
    final locations = j['locations'] as List? ?? [];
    final occurrences = j['occurrences'] as List? ?? [];
    final source = j['source_refs'] as List? ?? [];
    final first = occurrences.isEmpty
        ? <String, dynamic>{}
        : Map<String, dynamic>.from(occurrences.first);
    String? scalar(dynamic value) => value is String ? value : null;
    return Notice(
      id: j['event_id'] as String,
      title: j['title'] as String? ?? '제목 확인 필요',
      category: types.contains('construction') || types.contains('traffic')
          ? 'traffic'
          : types.contains('event')
          ? 'event'
          : 'unknown',
      agency: source.isEmpty
          ? '출처 확인 필요'
          : source.first['publisher'] as String? ?? '공개 자료',
      target: factText(j['applicability']),
      district: '지역 미기재',
      description: factText(j['summary'], fallback: ''),
      place: locations.isEmpty ? null : scalar(locations.first['name']),
      start: scalar(first['date_start']) ?? scalar(first['start_at']),
      end: scalar(first['date_end']) ?? scalar(first['end_at']),
      synthetic: synthetic,
      cancelled:
          j['lifecycle'] == 'cancelled' || j['classification'] == 'cancelled',
      uncertain:
          j['classification'] == 'needs_check' || j['lifecycle'] == 'uncertain',
      snapshotId: snapshot,
      revisionId: j['revision_id'],
      classification: j['classification'],
      api: jsonDecode(jsonEncode(j)) as Map<String, dynamic>,
    );
  }
  factory Notice.fromCitizen(
    Map<String, dynamic> j, {
    required List sources,
    required String snapshot,
    required bool synthetic,
    Map<String, dynamic>? history,
    Map<String, dynamic>? place,
  }) {
    String? known(String key) {
      final field = j[key];
      return field is Map && field['knowledge'] == 'known'
          ? citizenFactText(field)
          : null;
    }

    // title·categories는 사람 검토에서 확정한 값이다(FieldValue가 아님). 사실 12개만 FieldValue다.
    final categoryValues = (j['categories'] as List? ?? []).whereType<String>();
    final ids = (j['source_version_ids'] as List? ?? [])
        .whereType<String>()
        .toSet();
    // 상세의 출처 화면은 url 키를 쓰므로 official_url을 옮겨 담는다.
    final refs = sources
        .whereType<Map>()
        .where((s) => ids.contains(s['document_version_id']))
        .map(
          (s) => <String, dynamic>{
            ...Map<String, dynamic>.from(s),
            'url': s['official_url'],
          },
        )
        .toList();
    // 원문에 나온 날짜 가운데 가장 늦은 날. 연도 없는 월·일은 원문 게시일로 연도를 정한다.
    DateTime? published;
    for (final r in refs) {
      final day = DateTime.tryParse('${r['published_date'] ?? ''}');
      if (day == null) continue;
      final utc = DateTime.utc(day.year, day.month, day.day);
      if (published == null || utc.isAfter(published)) published = utc;
    }
    List<String> texts(String key) =>
        j[key] is Map && (j[key] as Map)['knowledge'] == 'known'
        ? switch ((j[key] as Map)['value']) {
            final List list => list.map((e) => '$e').toList(),
            null => const <String>[],
            final value => ['$value'],
          }
        : const <String>[];
    final lastDate = citizenLastDate(
      schedule: texts('occurrences'),
      application: texts('application_period'),
      published: published,
    );
    // 새 선택 키(attachments·other_periods·locator·purpose·check_note·place_purposes)는 응답째 api에 담기고
    // 상세 화면이 CitizenDetail로 읽는다. 목록·저장 카드가 쓰는 아래 값들은 그 키와 상관없이 그대로다.
    final raw = jsonDecode(jsonEncode(j)) as Map<String, dynamic>
      ..['citizen'] = true
      ..['source_refs'] = refs;
    if (history != null) raw['citizen_history'] = history;
    // 제출처·방문 접수처는 상세에만 보이고 지도 핀에는 쓰지 않는다(계약 결정 4).
    // 서버 /places가 먼저 빼지만, 응답에 남아 있어도 핀이 생기지 않게 같은 기준으로 한 번 더 거른다.
    final pairs =
        (j['locations'] is Map &&
                    (j['locations'] as Map)['place_purposes'] is List
                ? (j['locations'] as Map)['place_purposes'] as List
                : const [])
            .whereType<Map>();
    Set<String> placed(Set<String> codes) => {
      for (final p in pairs)
        if (codes.contains(p['code']) && p['value'] is String)
          p['value'] as String,
    };
    final offices = placed(const {'submission', 'application_office'})
        .difference(placed(const {'event_venue', 'project_area'}));
    return Notice(
      id: j['event_id'] as String,
      category:
          categoryValues
              .map((c) => citizenCategories[c])
              .whereType<String>()
              .firstOrNull ??
          'unknown',
      title: j['title'] is String ? j['title'] as String : '제목 확인 필요',
      lastDate: lastDate,
      illustration: citizenIllustration(
        categoryValues,
        j['title'] is String ? j['title'] as String : '',
        j['event_id'] as String,
        // 제목에서 분류가 안 잡힐 때만 쓰는 보조 정보.
        // 자격 글은 제외 조건이 많아 주제로 쓰지 않는다.
        extra: [
          known('target'),
          known('recruitment'),
        ].whereType<String>().join(' '),
      ),
      agency: refs.isEmpty
          ? '출처 확인 필요'
          : refs.first['publisher'] as String? ?? '공개 자료',
      // 적용 지역은 원문 표현이라 읍면동 필터 값으로 추정하지 않는다. 상세에 원문을 보여 준다.
      district: citywide,
      target: known('target') ?? '대상 확인 필요',
      place: known('locations'),
      applicationText: citizenFactText(j['application_period']),
      scheduleText: citizenFactText(j['occurrences']),
      costText: citizenFactText(j['cost'], notStated: '확인한 자료에 비용 미기재'),
      synthetic: synthetic,
      snapshotId: snapshot,
      revisionId: j['revision_id'] as String?,
      api: raw,
      // 장소 정보는 부가 정보라 형식이 틀리면 없는 것으로 본다(공지 변환을 멈추지 않는다).
      scope: place?['scope'] is String ? place!['scope'] as String : null,
      districts:
          (place?['districts'] is List ? place!['districts'] as List : [])
              .whereType<String>()
              .toList(),
      places: (place?['places'] is List ? place!['places'] as List : [])
          .whereType<Map>()
          .map((p) => NoticePlace.fromJson(Map<String, dynamic>.from(p)))
          .whereType<NoticePlace>()
          .where((p) => !offices.contains(p.label))
          .toList(),
    );
  }

  /// 동네 필터. 시민 공지는 장소 API의 범위로 판단한다: 안성시 전체 적용이면 어느 동네에서나,
  /// 아니면 읍면동이 맞을 때만 보인다. 지역 미확인(unknown)은 '안성시 전체'에서만 보인다.
  bool inDistrict(String selected) {
    if (selected == citywide) return true;
    // 시민 공지는 장소 API 범위로 판단한다. 장소를 못 받은 시민 공지(scope 없음)는 지역을 모르므로
    // 미확인과 같이 '안성시 전체'에서만 보인다(모든 동네에 잘못 보이지 않게).
    if (scope != null || citizen)
      return scope == 'citywide' || districts.contains(selected);
    return district == citywide || district == selected;
  }

  bool isOpen(DateTime day) {
    final a = dateOnly(applyStart), b = dateOnly(deadline);
    return !cancelled &&
        !uncertain &&
        a != null &&
        b != null &&
        !a.isAfter(day) &&
        !b.isBefore(day);
  }

  int? daysLeft(DateTime day) => dateOnly(deadline)?.difference(day).inDays;
  bool get citizen => api?['citizen'] == true;

  /// 화면에 보이는 지역. 시민 공지는 장소 API 범위로 쓴다(district는 필터 호환용 기본값이라 늘 '안성시 전체'다).
  String get districtLabel => districtLabelFor(null);

  /// [focus]는 지금 고른·검색한 읍면동이다. 공지 지역에 들어 있으면 그 읍면동을 먼저 보인다.
  String districtLabelFor(String? focus) {
    if (scope == null && !citizen) return district;
    if (scope == 'citywide') return citywide;
    if (districts.isEmpty) return '지역 확인 필요';
    final first = focus != null && districts.contains(focus)
        ? focus
        : districts.first;
    return districts.length == 1 ? first : '$first 외 ${districts.length - 1}곳';
  }

  String get costLabel => cost == null
      ? costText ?? '비용 확인 필요'
      : cost == 0
      ? '무료'
      : '${cost!.toInt()}원';
  String status(DateTime day) {
    if (cancelled) return '행사 취소';
    if (uncertain) return '확인 필요';
    if (deadline != null) {
      final n = daysLeft(day);
      if (n == null) return '확인 필요';
      if (n < 0) return '접수 종료';
      if (dateOnly(applyStart)?.isAfter(day) ?? false) return '접수 예정';
      if (applyStart == null) return '신청 기간 확인 필요';
      return n == 0
          ? '오늘 마감'
          : n <= 7
          ? '$n일 남음'
          : '접수 중';
    }
    if (dateOnly(start)?.isAfter(day) ?? false) return '진행 예정';
    return '안내';
  }
}

/// 시민 공지 장소 하나(장소 API의 places 항목). 좌표가 없는 장소는 만들지 않는다.
class NoticePlace {
  final String id, label;
  final double lat, lng;
  final String? district;
  const NoticePlace({
    required this.id,
    required this.label,
    required this.lat,
    required this.lng,
    this.district,
  });
  static NoticePlace? fromJson(Map<String, dynamic> j) {
    final lat = j['latitude'], lng = j['longitude'];
    if (j['place_id'] is! String ||
        j['location_text'] is! String ||
        lat is! num ||
        lng is! num)
      return null;
    return NoticePlace(
      id: j['place_id'],
      label: j['location_text'],
      lat: lat.toDouble(),
      lng: lng.toDouble(),
      district: j['region_name'] is String ? j['region_name'] as String : null,
    );
  }
}

// 시민 API 분야를 앱 분야로 옮긴다. 공사와 교통은 화면의 공사·교통 탭 하나로 묶는다.
const citizenCategories = {
  'education': 'education',
  'support': 'support',
  'culture': 'event',
  'construction_traffic': 'traffic',
  'living': 'life',
};

const citizenFactLabels = {
  'application_period': '신청 기간',
  'occurrences': '진행 일정',
  'regions': '적용 지역',
  'locations': '장소',
  'residency_requirement': '거주 요건',
  'target': '대상',
  'eligibility': '신청 자격',
  'application_method': '신청 방법',
  'preparation': '준비사항',
  'cost': '비용',
  'recruitment': '모집',
  'lifecycle': '진행·취소',
};

/// 다 확인하지 못한 첨부가 있는지. 전체를 읽었고(read) 공개된(public) 첨부만 확인한 것으로 센다.
/// 형식이 틀린 항목은 확인하지 못한 것으로 본다(미기재로 잘못 단정하지 않게).
bool attachmentsNeedCheck(List attachments) => attachments.any(
  (a) => a is! Map || a['read_status'] != 'read' || a['disclosure'] != 'public',
);

/// 공개하지 않는 첨부에 판독 문서가 연결돼 있는지. 계약상 공개 제한 첨부의 `document_version_id`는 null이다.
/// 남아 있으면 그 문서의 인용이 화면에 나갈 수 있어 상세를 그리지 않는다(CitizenAttachment.restricted와 같은 기준).
bool restrictedAttachmentLinked(dynamic attachments) =>
    attachments is List &&
    attachments.any(
      (a) =>
          a is Map &&
          a['disclosure'] != 'public' &&
          a['document_version_id'] != null,
    );

/// 시민 FieldValue를 화면 글자로 바꾼다. 값은 원문 그대로이며 knowledge별 문구는 해석하지 않은 상태를 알린다.
///
/// [attachments]는 상세 응답의 `notice.attachments`다(목록 응답에는 없다). 배열이 아니면(키 생략·null)
/// 첨부를 확인하지 않은 기존 공개본이라 [notStated]를 그대로 쓰고, 배열이면 계약의 표대로 고른다:
/// 첨부가 없거나 모두 확인했으면 '확인한 자료에 미기재', 다 확인하지 못한 첨부가 있으면 '첨부파일 확인 필요'.
String? citizenFactText(
  dynamic field, {
  String notStated = '확인한 자료에 미기재',
  Object? attachments,
}) {
  if (field is! Map) return null;
  final value = field['value'];
  return switch (field['knowledge']) {
    'known' =>
      value is List
          ? (value.isEmpty
                ? '없음 (명시됨)'
                : value.map((e) => e.toString()).join(' · '))
          : value?.toString(),
    'not_stated' =>
      attachments is! List
          ? notStated
          : attachmentsNeedCheck(attachments)
          ? '첨부파일 확인 필요'
          : '확인한 자료에 미기재',
    'ambiguous' => '원문 확인 필요',
    'not_applicable' => '해당 없음',
    _ => null,
  };
}

String factText(dynamic value, {String fallback = '미기재 · 확인 필요'}) {
  if (value == null) return fallback;
  if (value is List)
    return value.isEmpty
        ? '없음 (명시됨)'
        : value.map((e) => factText(e)).join(' · ');
  if (value is Map) return jsonEncode(value);
  return value.toString();
}

class NoticeQuery {
  final String category, q, period, district, sort;
  final bool free, open;
  const NoticeQuery({
    this.category = 'all',
    this.q = '',
    this.period = 'all',
    this.district = citywide,
    this.sort = 'relevant',
    this.free = false,
    this.open = false,
  });
  factory NoticeQuery.fromParams(Map<String, String> p) => NoticeQuery(
    category: categories.containsKey(p['cat']) ? p['cat']! : 'all',
    q: (p['q'] ?? '').trim(),
    period: ['all', 'week', 'deadline'].contains(p['period'])
        ? p['period']!
        : 'all',
    district: p['district'] ?? citywide,
    sort: ['relevant', 'deadline', 'start'].contains(p['sort'])
        ? p['sort']!
        : 'relevant',
    free: p['free'] == '1',
    open: p['open'] == '1',
  );
  NoticeQuery copyWith({
    String? category,
    String? q,
    String? period,
    String? district,
    String? sort,
    bool? free,
    bool? open,
  }) => NoticeQuery(
    category: category ?? this.category,
    q: q ?? this.q,
    period: period ?? this.period,
    district: district ?? this.district,
    sort: sort ?? this.sort,
    free: free ?? this.free,
    open: open ?? this.open,
  );
  Map<String, String> get params => {
    if (category != 'all') 'cat': category,
    if (q.isNotEmpty) 'q': q,
    if (period != 'all') 'period': period,
    if (district != citywide) 'district': district,
    if (sort != 'relevant') 'sort': sort,
    if (free) 'free': '1',
    if (open) 'open': '1',
  };
  NoticeQuery resetConditions() => NoticeQuery(category: category, q: q);
}

List<Notice> filterNotices(
  Iterable<Notice> source,
  NoticeQuery f,
  Preferences settings,
  DateTime day,
) {
  final weekStart = day.subtract(Duration(days: day.weekday - 1));
  final weekEnd = weekStart.add(const Duration(days: 7));
  final query = f.q.toLowerCase();
  final result = source.where((n) {
    if (f.category != 'all' && n.category != f.category) return false;
    if (query.isNotEmpty &&
        ![
          n.title,
          n.agency,
          n.target,
          n.districtLabel,
          ...n.districts,
          ...n.tags,
        ].join(' ').toLowerCase().contains(query))
      return false;
    if (f.free && n.cost != 0 || f.open && !n.isOpen(day)) return false;
    if (!n.inDistrict(f.district)) return false;
    if (f.period == 'deadline') {
      final left = n.daysLeft(day);
      if (left == null || left < 0 || left > 7) return false;
    }
    if (f.period == 'week') {
      final start = dateOnly(n.start),
          end = dateOnly(n.end) ?? dateOnly(n.start);
      if (start == null ||
          end == null ||
          !start.isBefore(weekEnd) ||
          end.isBefore(weekStart))
        return false;
    }
    return true;
  }).toList();
  int score(Notice n) =>
      (settings.interests.contains(n.category) ? 10 : 0) +
      (settings.age.isNotEmpty && n.age.contains(settings.age) ? 2 : 0) -
      (n.cancelled
          ? 100
          : n.uncertain
          ? 50
          : 0);
  result.sort((a, b) {
    if (f.sort == 'deadline') {
      final cancelled = (a.cancelled ? 1 : 0).compareTo(b.cancelled ? 1 : 0);
      if (cancelled != 0) return cancelled;
      return (a.deadline ?? '9999').compareTo(b.deadline ?? '9999');
    }
    if (f.sort == 'start')
      return (a.start ?? '9999').compareTo(b.start ?? '9999');
    return score(b).compareTo(score(a));
  });
  return result;
}

class ApiFailure implements Exception {
  final String code, message;
  final int? status;
  final bool retryable;
  final String? requestId, currentSnapshotId;
  final Map<String, dynamic> fieldErrors;
  const ApiFailure(
    this.code,
    this.message, {
    this.status,
    this.retryable = false,
    this.requestId,
    this.currentSnapshotId,
    this.fieldErrors = const {},
  });
  factory ApiFailure.fromResponse(int status, Map<String, dynamic> j) {
    // 오류 본문의 형식이 틀려도 오류 자체는 알린다(타입 예외로 바꾸지 않는다).
    final e = j['error'] is Map ? j['error'] as Map : const {};
    return ApiFailure(
      e['code'] is String ? e['code'] as String : 'HTTP_ERROR',
      e['message'] is String ? e['message'] as String : '요청을 처리하지 못했어요.',
      status: status,
      retryable: e['retryable'] == true,
      requestId: j['request_id'] is String ? j['request_id'] as String : null,
      currentSnapshotId: j['current_snapshot_id'] is String
          ? j['current_snapshot_id'] as String
          : null,
      // 서버는 field_errors를 [{field, message}] 목록으로 준다. 예전 Map 모양도 받는다.
      fieldErrors: e['field_errors'] is Map
          ? Map<String, dynamic>.from(e['field_errors'])
          : e['field_errors'] is List
          ? {
              for (final item in (e['field_errors'] as List).whereType<Map>())
                if (item['field'] is String)
                  item['field'] as String: item['message'],
            }
          : {},
    );
  }
  @override
  String toString() => '$code: $message';
}
