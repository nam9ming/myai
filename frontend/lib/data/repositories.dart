import 'dart:convert';

import 'package:flutter/services.dart';

import '../core/browser.dart';
import 'models.dart';
import 'municipality_boundaries.dart';

class PrototypeData {
  final List<Notice> items;
  final List<String> provinces, districts;
  final Map<String, List<String>> cities;
  final DateTime anchor;
  PrototypeData(Map<String, dynamic> json)
    : items = (json['items'] as List)
          .map((j) => Notice.fromPrototype(Map<String, dynamic>.from(j)))
          .toList(),
      provinces = List<String>.from(json['provinces']),
      districts = List<String>.from(json['districts']),
      cities = (json['cities'] as Map<String, dynamic>).map(
        (k, v) => MapEntry(k, [
          ...<String>{
            ...List<String>.from(v),
            ...?municipalityBoundaries[k]?.keys,
          },
        ]),
      ),
      anchor = dateOnly(json['anchor'])!;
  static Future<PrototypeData> load() async => PrototypeData(
    jsonDecode(await rootBundle.loadString('assets/prototype/notices.json')),
  );
}

/// 공개 API 요청 하나를 보내고 정상 envelope(schema_version·snapshot_id·data)만 돌려준다.
/// 연결 실패·형식 오류·HTTP 오류는 화면이 구분할 수 있는 ApiFailure로 바꾼다.
Future<Map<String, dynamic>> requestEnvelope(
  BrowserServices browser,
  String url,
  String schema, {
  Map<String, dynamic>? body,
}) async {
  HttpResult response;
  try {
    response = await browser.request(
      url,
      method: body == null ? 'GET' : 'POST',
      body: body == null ? null : jsonEncode(body),
    );
  } catch (_) {
    throw const ApiFailure(
      'NETWORK_ERROR',
      '서버에 연결하지 못했어요. 주소와 네트워크를 확인해주세요.',
      retryable: true,
    );
  }
  Map<String, dynamic> json;
  try {
    json = jsonDecode(response.body) as Map<String, dynamic>;
  } catch (_) {
    throw ApiFailure(
      'PROTOCOL_ERROR',
      '서버 응답 형식을 확인할 수 없어요.',
      status: response.status,
    );
  }
  if (response.status < 200 || response.status >= 300)
    throw ApiFailure.fromResponse(response.status, json);
  if (json['schema_version'] != schema ||
      json['snapshot_id'] is! String ||
      json['data'] is! Map) {
    throw const ApiFailure('PROTOCOL_ERROR', '지원하지 않는 API 형식이에요.');
  }
  return json;
}

DateTime kstDay(String? instant) {
  final now = DateTime.tryParse(instant ?? '') ?? DateTime.now().toUtc();
  final kst = now.toUtc().add(const Duration(hours: 9));
  return DateTime.utc(kst.year, kst.month, kst.day);
}

abstract class NoticeRepository {
  Future<List<Notice>> loadFeed();
  Future<Notice?> detail(String id, {String? snapshot});
  DateTime get day;
  String? get snapshot;
}

class PrototypeFixtureRepository implements NoticeRepository {
  final PrototypeData data;
  PrototypeFixtureRepository(this.data);
  @override
  Future<List<Notice>> loadFeed() async => data.items;
  @override
  Future<Notice?> detail(String id, {String? snapshot}) async {
    for (final item in data.items) {
      if (item.id == id) return item;
    }
    return null;
  }

  @override
  DateTime get day => data.anchor;
  @override
  String? get snapshot => null;
}

class SpringNoticeRepository implements NoticeRepository {
  final BrowserServices browser;
  final String baseUrl;
  final bool fixture;
  Map<String, dynamic>? config;
  Map<String, dynamic>? matchEnvelope;
  List<Notice> feed = [];
  int _feedGeneration = 0;
  SpringNoticeRepository(
    this.browser, {
    required String baseUrl,
    this.fixture = false,
  }) : baseUrl = baseUrl.replaceFirst(RegExp(r'/$'), '');
  Future<Map<String, dynamic>> _request(
    String path, {
    Map<String, dynamic>? body,
  }) => requestEnvelope(browser, '$baseUrl$path', 'api-v1', body: body);

  @override
  Future<List<Notice>> loadFeed() async {
    final generation = ++_feedGeneration;
    final configuration = await _request('/config');
    final selectedSnapshot = configuration['snapshot_id'] as String;
    if (generation == _feedGeneration) config = configuration;
    if (!fixture)
      throw const ApiFailure(
        'UNSUPPORTED_CITIZEN_FEED',
        '현재 공개 API는 고정 지점·영업시간 조건을 사용해요. 시민용 지역 목록은 준비 중입니다.',
      );
    final request = jsonDecode(
      await rootBundle.loadString(
        'assets/prototype/backend-fixture-request.json',
      ),
    ) as Map<String, dynamic>;
    // 선택된 개발 모드에서만 계약의 고정 합성 조건을 사용한다.
    request['snapshot_id'] = selectedSnapshot;
    final result = await _request('/matches', body: request);
    if (result['snapshot_id'] != selectedSnapshot)
      throw const ApiFailure(
        'SNAPSHOT_MISMATCH',
        '목록과 설정의 공개본이 달라요. 다시 확인해주세요.',
      );
    final data = result['data'] as Map<String, dynamic>;
    final resultItems = (data['items'] as List)
        .map(
          (j) => Notice.fromApi(
            Map<String, dynamic>.from(j),
            snapshot: selectedSnapshot,
            synthetic: data['data_kind'] == 'synthetic',
          ),
        )
        .toList();
    if (generation == _feedGeneration) {
      feed = resultItems;
      matchEnvelope = result;
    }
    return resultItems;
  }

  @override
  Future<Notice?> detail(String id, {String? snapshot}) async {
    if (!RegExp(r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$')
        .hasMatch(id))
      return null;
    final selected = snapshot ?? this.snapshot;
    if (selected == null)
      throw const ApiFailure(
        'SNAPSHOT_REQUIRED',
        '상세를 확인할 공개본 정보가 필요해요. 목록에서 다시 열어주세요.',
      );
    final result = await _request(
      '/events/${Uri.encodeComponent(id)}?snapshot_id=${Uri.encodeQueryComponent(selected)}',
    );
    if (result['snapshot_id'] != selected)
      throw const ApiFailure('SNAPSHOT_MISMATCH', '선택한 공개본과 상세의 버전이 달라요.');
    final data = result['data'] as Map<String, dynamic>;
    final event = Map<String, dynamic>.from(data['event']);
    // 실제 상세는 사실 전용이다. 같은 공개본의 명시적 조회 결과만 결합한다.
    if (selected == this.snapshot) {
      for (final item in feed) {
        if (item.id == id && item.snapshotId == selected) {
          for (final key in [
            'classification',
            'reason_codes',
            'warnings',
            'distance_m',
            'distance_basis',
            'time_overlap_minutes',
            'matched_occurrence_ids',
          ]) {
            if (item.api!.containsKey(key)) event[key] = item.api![key];
          }
        }
      }
    }
    return Notice.fromApi(
      event,
      snapshot: selected,
      synthetic: data['data_kind'] == 'synthetic',
    );
  }

  @override
  String? get snapshot => config?['snapshot_id'];
  @override
  DateTime get day {
    final now = DateTime.tryParse(
      config?['data']?['server_now'] ?? config?['generated_at'] ?? '',
    );
    if (now == null) {
      final kst = DateTime.now().toUtc().add(const Duration(hours: 9));
      return DateTime.utc(kst.year, kst.month, kst.day);
    }
    final kst = now.toUtc().add(const Duration(hours: 9));
    return DateTime.utc(kst.year, kst.month, kst.day);
  }
}

/// 시민 공개 API(citizen-api-v1)의 목록·상세. 계약: contracts/citizen-api.md,
/// 화면용 요약: backend/docs/frontend-citizen-api.md. 검색·필터는 받은 목록에서 앱이 처리한다.
class CitizenNoticeRepository implements NoticeRepository {
  static const schema = 'citizen-api-v1';
  final BrowserServices browser;
  final String baseUrl;
  Map<String, dynamic>? envelope;
  int _feedGeneration = 0;
  // 화면에 반영된 목록에 붙인 장소 정보(아직 없거나 실패면 null). 상세가 목록과 같은 지역을 보이도록 재사용한다.
  // 목록 세대(_feedGeneration)가 맞을 때만 바꾸므로 늦게 온 옛 응답이 덮어쓰지 못한다.
  String? _placesSnapshot;
  Map<String, Map<String, dynamic>>? _placesData;
  // 채택된 목록 자료. 장소를 늦게 다시 받았을 때 같은 목록에 붙여 다시 만든다.
  Map<String, dynamic>? _feedData;

  /// 채택된 목록이 있는데 그 공개본의 장소를 아직 못 받았는지(시간 초과·실패).
  bool get placesMissing => _feedData != null && _placesData == null;

  /// 못 받은 장소를 다시 받아 같은 목록에 붙인다. 그 사이 목록이 바뀌었거나 또 실패하면 null.
  Future<List<Notice>?> retryPlaces() async {
    final data = _feedData, snapshot = _placesSnapshot;
    if (data == null || snapshot == null || _placesData != null) return null;
    final generation = _feedGeneration;
    // 공개본이 교체됐으면(SNAPSHOT_RETIRED) 알려서 앱이 새 목록과 장소를 함께 다시 받게 한다.
    final fetched = await _places(snapshot, reportRetired: true);
    if (generation != _feedGeneration || fetched == null) return null;
    _placesData = fetched.$2;
    return _build(data, snapshot, fetched.$2);
  }

  CitizenNoticeRepository(this.browser, {required String baseUrl})
    : baseUrl = baseUrl.replaceFirst(RegExp(r'/$'), '');

  @override
  Future<List<Notice>> loadFeed() async {
    final generation = ++_feedGeneration;
    // 장소(부가 정보)는 목록과 동시에 요청하고, 목록이 온 뒤 최대 3초만 기다린다.
    // 동네 필터·지도가 처음부터 맞도록 함께 반영하되, 늦거나 실패하거나 다른 공개본이면
    // 지역만 미확인으로 두고 목록을 그대로 쓴다(운영 응답은 보통 1초 안이다).
    final listNow = requestEnvelope(
      browser,
      '$baseUrl/citizen/notices',
      schema,
    );
    final placesNow = _places(null);
    final result = await listNow;
    final data = result['data'] as Map<String, dynamic>;
    final snapshot = result['snapshot_id'] as String;
    final fetched = await placesNow.timeout(
      const Duration(seconds: 3),
      onTimeout: () => null,
    );
    final places = fetched?.$1 == snapshot ? fetched!.$2 : null;
    if (generation == _feedGeneration) {
      envelope = result;
      _placesSnapshot = snapshot;
      _placesData = places;
      _feedData = data;
    }
    return _build(data, snapshot, places);
  }

  List<Notice> _build(
    Map<String, dynamic> data,
    String snapshot,
    Map<String, Map<String, dynamic>>? places,
  ) => (data['notices'] as List? ?? [])
      .whereType<Map>()
      .map(
        (j) => Notice.fromCitizen(
          Map<String, dynamic>.from(j),
          sources: data['sources'] as List? ?? const [],
          snapshot: snapshot,
          synthetic: data['data_kind'] == 'synthetic',
          place: places?[j['event_id']],
        ),
      )
      .toList();

  @override
  Future<Notice?> detail(String id, {String? snapshot}) async {
    // 계약의 UUID는 소문자 표준 36자다. 다른 모양은 요청하지 않고 없음으로 처리한다.
    if (!RegExp(r'^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$').hasMatch(id))
      return null;
    final selected = snapshot ?? this.snapshot;
    if (selected == null)
      throw const ApiFailure(
        'SNAPSHOT_REQUIRED',
        '상세를 확인할 공개본 정보가 필요해요. 목록에서 다시 열어주세요.',
      );
    final Map<String, dynamic> result;
    try {
      result = await requestEnvelope(
        browser,
        '$baseUrl/citizen/notices/${Uri.encodeComponent(id)}?snapshot_id=${Uri.encodeQueryComponent(selected)}',
        schema,
      );
    } on ApiFailure catch (e) {
      // 그 공개본에서 빠진 공지는 오류가 아니라 '찾을 수 없음'으로 안내한다(frontend-citizen-api.md 4절).
      if (e.code == 'NOTICE_NOT_FOUND') return null;
      rethrow;
    }
    if (result['snapshot_id'] != selected)
      throw const ApiFailure('SNAPSHOT_MISMATCH', '선택한 공개본과 상세의 버전이 달라요.');
    final data = result['data'] as Map<String, dynamic>;
    // 공개하지 않는 첨부의 내용이 섞였을 수 있는 응답은 일부만 가려 보이지 않고 통째로 거부한다.
    // 공개 이력의 이전·이후 판도 같다(저장 후 변경이 그 판의 근거 인용을 보인다).
    final history = data['history'];
    final versions = [
      data['notice'],
      if (history is Map && history['entries'] is List)
        for (final entry in (history['entries'] as List).whereType<Map>())
          for (final side in [entry['before'], entry['after']])
            if (side is Map) side['notice'],
    ];
    if (versions.any(
      (n) => n is Map && restrictedAttachmentLinked(n['attachments']),
    ))
      throw const ApiFailure('PROTOCOL_ERROR', '상세 응답을 읽지 못했어요.');
    // 장소는 부가 정보라 상세 본문을 기다리게 하지 않는다. 목록이 받은 같은 공개본의 장소만 쓰고,
    // 없으면 지역 미확인으로 보인다(목록이 반영되면 AppState가 상세를 다시 불러 지역이 맞춰진다).
    final places = _placesSnapshot == selected ? _placesData : null;
    return Notice.fromCitizen(
      Map<String, dynamic>.from(data['notice'] as Map),
      sources: data['sources'] as List? ?? const [],
      snapshot: selected,
      synthetic: data['data_kind'] == 'synthetic',
      place: places?[id],
      history: data['history'] is Map
          ? Map<String, dynamic>.from(data['history'] as Map)
          : null,
    );
  }

  /// 공지별 장소·지역 범위. 받지 못하면 null을 돌려 동네 필터를 기존 방식(시 전체)으로 둔다.
  /// 공개본 ID와 공지별 장소. [snapshot]이 없으면 현재 공개본이다.
  Future<(String, Map<String, Map<String, dynamic>>)?> _places(
    String? snapshot, {
    bool reportRetired = false,
  }) async {
    try {
      final result = await requestEnvelope(
        browser,
        snapshot == null
            ? '$baseUrl/citizen/notices/places'
            : '$baseUrl/citizen/notices/places?snapshot_id=${Uri.encodeQueryComponent(snapshot)}',
        schema,
      );
      final id = result['snapshot_id'];
      if (id is! String || (snapshot != null && id != snapshot)) return null;
      // 장소는 부가 정보다. 형식이 틀리면 지역만 미확인으로 두고 공지는 그대로 보인다.
      final data = result['data'];
      final notices = data is Map ? data['notices'] : null;
      if (notices is! List) return null;
      return (
        id,
        {
          for (final n in notices.whereType<Map>())
            if (n['event_id'] is String)
              n['event_id'] as String: Map<String, dynamic>.from(n),
        },
      );
    } catch (e) {
      if (reportRetired && e is ApiFailure && e.code == 'SNAPSHOT_RETIRED')
        rethrow;
      // 장소 조회의 어떤 실패(응답 오류·형식 오류)도 공지 목록을 막지 않는다. 지역만 미확인이다.
      return null;
    }
  }

  /// 최근 공개본끼리 비교한 변경(바뀜·제외·다시 공개)과 비교 범위(window). 홈의 '달라진 소식'에 쓴다.
  /// 목록과 같은 공개본으로만 묻는다. 그 사이 교체됐으면 서버가 409를 주고, 다른 공개본 응답은 섞지 않는다.
  Future<Map<String, dynamic>> changes({int limit = 6, String? kinds}) async {
    final selected = snapshot;
    final result = await requestEnvelope(
      browser,
      '$baseUrl/citizen/notices/changes?limit=$limit${kinds == null ? '' : '&kinds=$kinds'}${selected == null ? '' : '&snapshot_id=${Uri.encodeQueryComponent(selected)}'}',
      schema,
    );
    if (selected != null && result['snapshot_id'] != selected)
      throw const ApiFailure('SNAPSHOT_MISMATCH', '목록과 변경 내용의 공개본이 달라요.');
    final data = Map<String, dynamic>.from(result['data'] as Map);
    if (data['changes'] is! List)
      throw const ApiFailure('PROTOCOL_ERROR', '변경 내용 형식을 확인할 수 없어요.');
    return data;
  }

  @override
  String? get snapshot => envelope?['snapshot_id'] as String?;
  @override
  DateTime get day => kstDay(envelope?['generated_at'] as String?);
}
