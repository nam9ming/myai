import 'dart:convert';

import 'citizen_detail.dart' show placeLines;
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
  // 시민 공지의 모집·진행 항목이 한 낱말로 밝힌 접수 상태 원문('접수마감', '대기자접수중').
  // 신청 기간의 날짜로 읽은 상태보다 앞선다(정원이 차 마감된 공지를 '접수 중'으로 보이지 않게).
  final String? applyState;
  // 원문에 접수 시각이 적혀 있지만 마감 시각으로 확정하지 못했다. 마감일 당일에 지금 받는다고 단정하지 않는다.
  final bool dueTimeUnsure;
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
  // 첫 분야(category) 밖의 관련 분야. 여러 분야 공지가 각 분야 탭에 한 번씩 나오게 한다.
  final List<String> otherCategories;
  // 공지가 인용한 공개 출처의 게시일 중 가장 늦은 날(최신순 기준). 재확인·수집 시각은 쓰지 않는다.
  final DateTime? publishedDate;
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
    this.applyState,
    this.dueTimeUnsure = false,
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
    this.otherCategories = const [],
    this.publishedDate,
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
    final appCategories = categoryValues
        .map((c) => citizenCategories[c])
        .whereType<String>()
        .toSet()
        .toList();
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
    // 기관명과 '원문 보기' 주소는 첫 출처가 아니라 본문 문서(원 공고 우선)에서 고른다. 백엔드는 출처를 문서 버전 ID
    // 순으로 주므로 첨부 문서가 맨 앞에 올 수 있다. 첨부 문서는 상세의 attachments로 가리고, 그 키가 없는 목록에서는
    // 근거가 모두 위치(locator)를 가진 문서로 가린다(계약: 첨부 근거에는 위치가 필수).
    // 첨부 문서가 없는 기존 공개본은 순서 그대로다.
    final located = <dynamic, bool>{};
    for (final e
        in (j['evidence'] is List ? j['evidence'] as List : const [])
            .whereType<Map>()) {
      located[e['document_version_id']] =
          (located[e['document_version_id']] ?? true) && e['locator'] is Map;
    }
    final attached = j['attachments'] is List
        ? {
            for (final a in (j['attachments'] as List).whereType<Map>())
              a['document_version_id'],
          }
        : {
            for (final e in located.entries)
              if (e.value) e.key,
          };
    final bodies = refs
        .where((r) => !attached.contains(r['document_version_id']))
        .toList();
    if (bodies.isNotEmpty && bodies.length < refs.length) {
      final originals = {
        for (final l
            in (j['document_links'] is List
                    ? j['document_links'] as List
                    : const [])
                .whereType<Map>())
          if (l['role'] == 'original') l['document_id'],
      };
      final main =
          bodies
              .where((r) => originals.contains(r['document_id']))
              .firstOrNull ??
          bodies.first;
      refs
        ..remove(main)
        ..insert(0, main);
    }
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
    // 신청 마감은 근거가 분명한 종료일만 읽는다(lastDate와 별개). 못 읽으면 비워 두고 원문만 보인다.
    final due = citizenDeadline(
      application: texts('application_period'),
      published: published,
    );
    // 원문이 접수 마감을 밝혔으면 날짜로 읽은 마감을 쓰지 않는다(배지는 원문 낱말, 마감 집계에서 빠진다).
    final stated = [
      ...texts('recruitment'),
      ...texts('lifecycle'),
    ].map((t) => t.trim());
    final state =
        stated.where(_shutWord.hasMatch).firstOrNull ??
        stated.where(_waitWord.hasMatch).firstOrNull;
    final shut = state != null && _shutWord.hasMatch(state);
    // 날짜만이면 'YYYY-MM-DD', 시각이 명시됐으면 'YYYY-MM-DDTHH:MM'.
    String? stamp(DateTime? at) => shut
        ? null
        : at?.toIso8601String().substring(0, at.hour + at.minute > 0 ? 16 : 10);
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
      category: appCategories.firstOrNull ?? 'unknown',
      otherCategories: appCategories.skip(1).toList(),
      publishedDate: published,
      title: j['title'] is String ? j['title'] as String : '제목 확인 필요',
      lastDate: lastDate,
      // 시작일을 못 읽으면 비워 둔다('접수 중'으로 보이지 않는다).
      applyStart: stamp(due?.start),
      deadline: stamp(due?.end),
      applyState: state,
      dueTimeUnsure: !shut && (due?.timeUnsure ?? false),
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

  // 아래 판정의 day는 날짜(0시)이거나 한국 시각의 지금(연·월·일·시·분을 UTC 필드에 담은 값)이다.
  // 날짜만 주면 마감일 하루 종일 신청할 수 있는 것으로 본다.
  bool isOpen(DateTime day) {
    final a = from;
    return !cancelled &&
        !uncertain &&
        // 신청이 아닌 기간(의견서 제출·열람)은 '신청 기간 중'이 아니다.
        applying &&
        // 원문이 밝힌 접수 마감·대기자 접수는 일반 접수 중이 아니다.
        applyState == null &&
        a != null &&
        dateOnly(deadline) != null &&
        !a.isAfter(day) &&
        !closed(day) &&
        // 마감일 당일인데 마감 시각을 확정하지 못했으면 지금 받는다고 단정하지 않는다.
        !(dueTimeUnsure && daysLeft(day) == 0);
  }

  /// 원문이 접수 마감을 밝혔는지([applyState]).
  bool get shut => applyState != null && _shutWord.hasMatch(applyState!);

  /// 신청 기간 항목의 용도 원문('열람 및 의견서 제출 기간', '모집 기간'). 없으면 null(용도를 싣지 않은 공개본).
  String? get applyPurpose => switch (api?['application_period']) {
    {'purpose': final String p} when p.trim().isNotEmpty => p.trim(),
    _ => null,
  };

  /// 이 기간이 신청(신청·접수·모집·응모·공모·등록)인지. 용도에서 마지막에 나오는 행위 낱말을 중심 행위로 본다
  /// (우리말은 핵심어가 뒤에 온다: '지원금 지급 신청 기간'은 신청, '신청 결과 발표 기간'은 발표, '신청자 면접 기간'은 면접).
  /// 중심 행위가 신청이 아니거나, 신청이 아닌 행위와 나란히 놓였거나('심사 및 접수'), 행위를 모르면 신청 기간이 아니다
  /// ('신청 기간 중'에 넣지 않고 배지에 '접수'라고 쓰지 않는다). 용도가 없는 공개본은 지금처럼 신청 기간이다.
  bool get applying {
    final p = applyPurpose;
    if (p == null) return true;
    final found = _action.allMatches(p).toList();
    if (found.isEmpty || found.last.namedGroup('apply') == null) return false;
    for (var i = found.length - 1; i > 0; i--) {
      if (!_parallel.hasMatch(p.substring(found[i - 1].end, found[i].start)))
        break;
      if (found[i - 1].namedGroup('apply') == null) return false;
    }
    return true;
  }

  /// 마감을 부르는 이름. 용도가 있으면 그 이름('열람 및 의견서 제출 마감', '모집 마감'), 없으면 '신청 마감'이다.
  String get dueLabel => applyPurpose == null
      ? '신청 마감'
      : '${applyPurpose!.replaceFirst(RegExp(r'\s*(?:기간|기한|일정)$'), '')} 마감';

  /// 막대로 그릴 진행 기간(시작일, 끝일). 진행 일정이 'YYYY-MM-DD ~ YYYY-MM-DD' 하나일 때만 읽는다
  /// (작업 시간 'HH:MM ~ HH:MM'은 함께 적혀 있어도 된다). 다른 일정 글이 하나라도 섞이면
  /// 한 기간만 있는 것처럼 보이지 않게 읽지 않고, 글로만 보인다.
  (DateTime, DateTime)? get period {
    final parts = [
      for (final part in (scheduleText ?? '').split(' · '))
        if (!_clockRange.hasMatch(part.trim())) part.trim(),
    ];
    final range = parts.length == 1 ? _isoRange.firstMatch(parts.single) : null;
    final start = dateOnly(range?[1]), end = dateOnly(range?[2]);
    return start == null || end == null || end.isBefore(start)
        ? null
        : (start, end);
  }

  /// 신청이 시작되는 때. 시작 시각이 명시됐으면 그 시각, 아니면 시작일 0시다.
  DateTime? get from => _timed(applyStart) ?? dateOnly(applyStart);

  /// 신청이 끝나는 때. 마감 시각이 명시됐으면 그 시각, 아니면 마감일 다음 날 0시다.
  DateTime? get until {
    final last = dateOnly(deadline);
    if (last == null) return null;
    return _timed(deadline) ?? last.add(const Duration(days: 1));
  }

  /// 신청이 끝났는지([until]부터 끝난 것이다).
  bool closed(DateTime day) {
    final end = until;
    return end != null && !day.isBefore(end);
  }

  int? daysLeft(DateTime day) =>
      dateOnly(deadline)
          ?.difference(DateTime.utc(day.year, day.month, day.day))
          .inDays;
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

  /// 첫 분야와 관련 분야 전체.
  List<String> get allCategories => [category, ...otherCategories];

  /// 공지 지역에 [selected] 읍면동이 확인됐는지. 안성시 전체 적용(전역)·지역 미상은 동네 일치가 아니다.
  bool confirmedIn(String selected) =>
      selected != citywide &&
      (scope != null || citizen
          ? scope == 'places' && districts.contains(selected)
          : district == selected);

  /// 검색 대상(이름, 글). 시민 공지는 공개된 사실 가운데 원문에 있는(known) 값만 쓴다.
  List<(String, String)> get searchFields {
    if (!citizen)
      return [
        ('제목', title),
        ('기관', agency),
        ('대상', target),
        ('지역', [districtLabel, ...districts].join(' ')),
        for (final tag in tags) ('태그', tag),
      ];
    final publishers = (api!['source_refs'] as List? ?? [])
        .whereType<Map>()
        .map((s) => s['publisher'])
        .whereType<String>();
    return [
      ('제목', title),
      ('기관', publishers.join(' ')),
      ('지역', [if (scope == 'citywide') citywide, ...districts].join(' ')),
      for (final e in citizenFactLabels.entries)
        // 장소는 상세와 같은 이름으로 나눈다('일치: 장소'가 제출처·방문 접수처를 가리키지 않게).
        if (e.key == 'locations')
          for (final (label, values) in placeLines(api![e.key]))
            (label, values.join(' '))
        else if (api![e.key] case {'knowledge': 'known', 'value': final value})
          (e.value, value is List ? value.join(' ') : '${value ?? ''}'),
    ];
  }

  /// 검색어를 공백으로 나눠 모든 낱말이 어느 필드엔가 들어 있으면 일치한 필드 이름을, 아니면 null을 준다.
  List<String>? matchedFields(String q) {
    final terms = q.toLowerCase().split(RegExp(r'\s+')).where((t) => t != '');
    final fields = [
      for (final (label, text) in searchFields) (label, text.toLowerCase()),
    ];
    final hits = <String>{};
    for (final term in terms) {
      final found = fields.where((f) => f.$2.contains(term)).map((f) => f.$1);
      if (found.isEmpty) return null;
      hits.addAll(found);
    }
    return [
      for (final (label, _) in fields)
        if (hits.remove(label)) label,
    ];
  }

  String get costLabel => cost == null
      ? costText ?? '비용 확인 필요'
      : cost == 0
      ? '무료'
      : '${cost!.toInt()}원';
  String status(DateTime day) {
    if (cancelled) return '행사 취소';
    if (uncertain) return '확인 필요';
    // 원문이 밝힌 접수 상태는 날짜로 읽은 상태보다 앞선다. 원문 낱말을 그대로 쓰되 앱이 정한 말이 아님을 밝힌다
    // ('원문 상태: 대기자접수중'). 마감일을 읽지 못했어도 보인다.
    if (shut) return '원문 상태: $applyState';
    if (deadline != null) {
      final n = daysLeft(day);
      if (n == null) return '확인 필요';
      // 신청이 아닌 기간(의견서 제출·열람 등)은 '접수'라고 쓰지 않는다.
      if (closed(day)) return applying ? '접수 종료' : '기간 종료';
      if (from?.isAfter(day) ?? false) return applying ? '접수 예정' : '기간 시작 전';
      if (applyState != null) return '원문 상태: $applyState';
      if (applyStart == null) return applying ? '신청 기간 확인 필요' : '기간 확인 필요';
      return n == 0
          ? (dueTimeUnsure ? '오늘 마감(시각 확인 필요)' : '오늘 마감')
          : n <= 7
          ? '$n일 남음'
          : applying
          ? '접수 중'
          : '기간 중';
    }
    if (applyState != null) return '원문 상태: $applyState';
    if (dateOnly(start)?.isAfter(day) ?? false) return '진행 예정';
    return '안내';
  }
}

// 'YYYY-MM-DDTHH:MM'(시각이 명시된 신청 시작·마감)을 읽는다. 날짜만이면 null.
DateTime? _timed(String? value) =>
    value?.length == 16 ? DateTime.tryParse('$value:00Z') : null;

// 신청 기간 용도의 행위 낱말. apply는 신청 행위, other는 그 밖의 행위('이의신청' 포함)다.
// 사람·장소·수를 가리키는 말(신청자·신청인·접수자·접수처·모집인원·응모자·공모자·등록금)은 행위로 세지 않는다.
final _action = RegExp(
  r'(?<other>이의\s?신청|발표|결과|열람|공람|의견|심사|선정|추첨|통보|교부|지급|납부|면접|평가|확인)'
  r'|(?<apply>신청(?![자인])|접수(?![자처])|모집(?!\s*인원)|응모(?!자)|공모(?!자)|등록(?![자금]))',
);
// 행위를 나란히 잇는 말('심사 및 접수', '심사·접수', '심사와 접수').
final _parallel = RegExp(r'^\s*(?:및|또는|혹은|와|과|[·,，/])\s*$');

// 원문이 접수 상태를 한 낱말로 밝힌 값. '선착순 마감'·'마감될 수 있음' 같은 방식·조건 글은 상태가 아니다.
final _isoRange = RegExp(r'^(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})$');
final _clockRange = RegExp(r'^\d{1,2}:\d{2}\s*~\s*\d{1,2}:\d{2}$');
final _shutWord = RegExp(r'^(?:접수|모집|신청)\s*마감$');
final _waitWord = RegExp(r'^대기자?\s*접수\s*중$');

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
  // district가 ''이면 주소에 동네가 없는 것이다. 목록은 이 브라우저의 관심 동네를 쓰고,
  // 주소에 '안성시 전체'가 있으면 그것이 관심 동네보다 앞선다.
  // sort: latest(최신순, 기본) · relevant(내 관심순) · deadline · start.
  // past: 지난 소식 보기. ''(숨김), '1'(지금 소식 뒤에 함께), 'only'(지난 소식만). 주소 값과 같다.
  // due: 신청 마감 조회. ''(없음), '7d'(오늘부터 7일), 'YYYY-MM-DD'(그날 마감). 홈 일정표가 여는 목록이다.
  final String category, q, period, district, sort, past, due;
  final bool free, open;
  const NoticeQuery({
    this.category = 'all',
    this.q = '',
    this.period = 'all',
    this.district = '',
    this.sort = 'latest',
    this.free = false,
    this.open = false,
    this.past = '',
    this.due = '',
  });
  factory NoticeQuery.fromParams(Map<String, String> p) => NoticeQuery(
    category: categories.containsKey(p['cat']) ? p['cat']! : 'all',
    q: (p['q'] ?? '').trim().replaceAll(RegExp(r'\s+'), ' '),
    period: ['all', 'week', 'deadline'].contains(p['period'])
        ? p['period']!
        : 'all',
    district: p['district'] ?? '',
    sort: ['relevant', 'deadline', 'start'].contains(p['sort'])
        ? p['sort']!
        : 'latest',
    free: p['free'] == '1',
    open: p['open'] == '1',
    past: const ['1', 'only'].contains(p['past']) ? p['past']! : '',
    due:
        p['due'] == '7d' || p['due']?.length == 10 && dateOnly(p['due']) != null
        ? p['due']!
        : '',
  );
  NoticeQuery copyWith({
    String? category,
    String? q,
    String? period,
    String? district,
    String? sort,
    bool? free,
    bool? open,
    String? past,
    String? due,
  }) => NoticeQuery(
    category: category ?? this.category,
    q: q ?? this.q,
    period: period ?? this.period,
    district: district ?? this.district,
    sort: sort ?? this.sort,
    free: free ?? this.free,
    open: open ?? this.open,
    past: past ?? this.past,
    due: due ?? this.due,
  );
  Map<String, String> get params => {
    if (category != 'all') 'cat': category,
    if (q.isNotEmpty) 'q': q,
    if (period != 'all') 'period': period,
    if (district.isNotEmpty) 'district': district,
    if (sort != 'latest') 'sort': sort,
    if (free) 'free': '1',
    if (open) 'open': '1',
    if (past.isNotEmpty) 'past': past,
    if (due.isNotEmpty) 'due': due,
  };
  // 지난 소식 포함은 거르는 조건이 아니라 보기 방식이라 초기화해도 그대로 둔다.
  NoticeQuery resetConditions() =>
      NoticeQuery(category: category, q: q, past: past);

  /// 목록과 필터 창의 '조건 초기화'. api의 빈 동네는 관심 동네로 다시 채워지므로 안성시 전체를 적는다.
  NoticeQuery reset({required bool api}) =>
      api ? resetConditions().copyWith(district: citywide) : resetConditions();
}

List<Notice> filterNotices(
  Iterable<Notice> source,
  NoticeQuery f,
  Preferences settings,
  DateTime day,
) {
  // day에 시각이 실려 와도 주 경계는 날짜로 잡는다.
  final weekStart = DateTime.utc(
    day.year,
    day.month,
    day.day,
  ).subtract(Duration(days: day.weekday - 1));
  final weekEnd = weekStart.add(const Duration(days: 7));
  final result = source.where((n) {
    if (f.category != 'all' && !n.allCategories.contains(f.category))
      return false;
    if (f.q.trim().isNotEmpty && n.matchedFields(f.q) == null) return false;
    if (f.free && n.cost != 0 || f.open && !n.isOpen(day)) return false;
    if (f.district.isNotEmpty && !n.inDistrict(f.district)) return false;
    if (f.period == 'deadline') {
      final left = n.daysLeft(day);
      if (left == null || left > 7 || n.closed(day)) return false;
    }
    if (f.due.isNotEmpty) {
      // 마감일이 확인된 공지만 날짜로 센다. 오늘 마감 시각이 지난 공지도 그날 칸에 남는다(배지가 '접수 종료').
      // '7일 내 마감'(period)과 달리 오늘부터 D+6까지이고 모집 중 여부를 따지지 않는다.
      final left = n.daysLeft(day);
      if (left == null || n.cancelled || n.uncertain) return false;
      if (f.due == '7d' ? left < 0 || left > 6 : !n.deadline!.startsWith(f.due))
        return false;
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
      (n.allCategories.any(settings.interests.contains) ? 10 : 0) +
      // 관심 동네 가점·게시일 순은 시민 공지만. 시제품은 예전 관련순을 그대로 둔다.
      (n.citizen && n.confirmedIn(settings.district) ? 5 : 0) +
      (settings.age.isNotEmpty && n.age.contains(settings.age) ? 2 : 0) -
      (n.cancelled
          ? 100
          : n.uncertain
          ? 50
          : 0);
  final order = {for (final (i, n) in result.indexed) n.id: i};
  // 게시일 최신 → 게시일 미상 → event_id. 같은 자료를 다시 받아도 순서가 같다. 시제품은 원래 순서.
  int latest(Notice a, Notice b) {
    if (!a.citizen) return order[a.id]!.compareTo(order[b.id]!);
    final x = a.publishedDate, y = b.publishedDate;
    if (x != y) return x == null ? 1 : (y == null ? -1 : y.compareTo(x));
    return a.id.compareTo(b.id);
  }

  // 시민 공지의 마감순: 신청 기간 중(마감이 가까운 순) → 접수 예정(마감이 가까운 순)
  // → 대기자 접수·접수 종료(원문이 밝힌 접수마감 포함) → 마감을 확인하지 못한 공지.
  // 마감일은 근거가 분명한 것만 읽은 값이라, 날짜순으로만 놓으면 이미 끝난 접수가 맨 앞에 온다.
  // 시작을 확인하지 못한 공지('신청 기간 확인 필요')는 마감이 지나지 않았으므로 신청 기간 중과 함께 둔다.
  // 원문이 밝힌 접수 상태(대기자 접수·접수마감)는 마감일을 읽지 못했어도 그 상태로 놓는다(마감 미확인보다 앞).
  int dueRank(Notice n) {
    if (n.applyState != null || n.closed(day)) return 2;
    if (n.until == null) return 3;
    return n.from?.isAfter(day) ?? false ? 1 : 0;
  }

  int nearest(Notice a, Notice b) {
    final x = dueRank(a), y = dueRank(b);
    return x != y
        ? x.compareTo(y)
        : x <= 1
        ? a.until!.compareTo(b.until!)
        : 0;
  }

  result.sort((a, b) {
    if (f.due.isNotEmpty) {
      // 아직 신청할 수 있는 공지를 앞에 두고 마감이 가까운 순(같으면 ID순)으로 고정한다.
      final closed = (a.closed(day) ? 1 : 0).compareTo(b.closed(day) ? 1 : 0);
      if (closed != 0) return closed;
      final until = a.until!.compareTo(b.until!);
      return until != 0 ? until : a.id.compareTo(b.id);
    }
    final first = switch (f.sort) {
      'deadline' =>
        a.cancelled != b.cancelled
            ? (a.cancelled ? 1 : -1)
            : a.citizen
            ? nearest(a, b)
            : (a.deadline ?? '9999').compareTo(b.deadline ?? '9999'),
      'start' => (a.start ?? '9999').compareTo(b.start ?? '9999'),
      'relevant' => score(b).compareTo(score(a)),
      _ => 0,
    };
    return first != 0 ? first : latest(a, b);
  });
  return result;
}

/// 내 관심순에서 실제로 쓴 이유. 동네는 공지 지역에 그 읍면동이 확인된 경우에만 붙인다.
List<String> interestReasons(Notice n, Preferences settings) {
  final hit = n.allCategories.where(settings.interests.contains);
  return [
    if (hit.isNotEmpty) '관심: ${hit.map((c) => categories[c]).join(', ')}',
    if (n.confirmedIn(settings.district)) '관심 동네: ${settings.district}',
  ];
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
