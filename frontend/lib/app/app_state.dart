import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../core/browser.dart';
import '../data/models.dart';
import '../data/repositories.dart';

class AppState extends ChangeNotifier {
  final BrowserServices browser;
  final PrototypeData prototype;
  final String mode;
  late final NoticeRepository repository;
  Preferences settings = const Preferences(), onboarding = const Preferences();
  String? onboardingProvinceSelection, onboardingCitySelection;
  Map<String, Map<String, dynamic>> saved = {};
  // 시민 API의 최근 변경(홈 '달라진 소식'). 받지 못하면 빈 목록이라 패널을 숨긴다.
  List<Map<String, dynamic>> changes = const [];
  List<Notice> items = [];
  bool storageFailed = false, loading = true, locationBusy = false;
  ApiFailure? error;
  int _generation = 0;
  final Map<String, Future<Notice?>> _details = {};
  // 목록이 새로 반영될 때마다 늘어난다. 열려 있는 상세가 이 값을 보고 다시 불러온다.
  int feedVersion = 0;
  AppState(
    this.prototype,
    this.browser, {
    this.mode = 'prototype',
    String apiBaseUrl = '/api/v1',
  }) {
    repository = switch (mode) {
      'prototype' => PrototypeFixtureRepository(prototype),
      // api 모드는 시민 공개 API를 쓴다. 기존 소상공인 fixture 확인은 backend-fixture로 남긴다.
      'api' => CitizenNoticeRepository(browser, baseUrl: apiBaseUrl),
      _ => SpringNoticeRepository(
        browser,
        baseUrl: apiBaseUrl,
        fixture: mode == 'backend-fixture',
      ),
    };
    _restore();
  }
  DateTime get day => repository.day;
  bool get isPrototype => mode == 'prototype';
  // api 모드의 동네 선택지는 장소 API가 주는 안성시 15개 읍면동이다.
  // 시제품 설정의 '기타 읍·면' 묶음은 공지 districts와 맞지 않아 그 동네 소식이 보이지 않는다.
  static const citizenDistricts = [
    citywide,
    '안성1동',
    '안성2동',
    '안성3동',
    '공도읍',
    '대덕면',
    '보개면',
    '고삼면',
    '금광면',
    '미양면',
    '삼죽면',
    '서운면',
    '양성면',
    '원곡면',
    '일죽면',
    '죽산면',
  ];
  List<String> get districts =>
      mode == 'api' ? citizenDistricts : prototype.districts;
  String get savedKey => 'yeogi-saved-v2-$mode';
  dynamic _read(String key) {
    try {
      final raw = browser.read(key);
      return raw == null ? null : jsonDecode(raw);
    } catch (_) {
      storageFailed = true;
      return null;
    }
  }

  void _restore() {
    final raw = _read('yeogi-settings-v2') ?? _read('yeogi-settings-v1');
    if (raw != null && raw is! Map<String, dynamic>) storageFailed = true;
    if (raw is Map<String, dynamic>)
      settings = Preferences.fromJson(
        raw['value'] is Map<String, dynamic> ? raw['value'] : raw,
      );
    if (!prototype.provinces.contains(settings.province))
      settings = settings.copyWith(province: '경기도', city: '안성시');
    if (!(prototype.cities[settings.province] ?? []).contains(settings.city))
      settings = settings.copyWith(
        city: prototype.cities[settings.province]?.first ?? '안성시',
      );
    if (!districts.contains(settings.district))
      settings = settings.copyWith(district: citywide);
    onboarding = settings.copyWith();
    final existing = _read(savedKey);
    if (existing != null &&
        (existing is! Map ||
            existing['version'] != 2 ||
            existing['items'] is! Map))
      storageFailed = true;
    if (existing is Map &&
        existing['version'] == 2 &&
        existing['items'] is Map) {
      for (final e in (existing['items'] as Map).entries) {
        if (e.key is String && e.value is Map)
          saved[e.key] = Map<String, dynamic>.from(e.value);
      }
    } else if (isPrototype) {
      final legacy = _read('yeogi-saved-v1');
      if (legacy is List)
        for (final id in legacy.whereType<String>()) {
          if (prototype.items.any((n) => n.id == id)) saved[id] = {};
        }
    }
  }

  void _write(String key, Object value) {
    try {
      browser.write(key, jsonEncode(value));
    } catch (_) {
      storageFailed = true;
    }
  }

  Future<void> reload() async {
    final generation = ++_generation;
    loading = true;
    error = null;
    if (!isPrototype) items = [];
    _details.clear();
    notifyListeners();
    try {
      if (!['prototype', 'backend-fixture', 'api'].contains(mode))
        throw const ApiFailure(
          'INVALID_MODE',
          '알 수 없는 데이터 모드입니다. 실행 설정을 확인해주세요.',
        );
      final result = await repository.loadFeed();
      if (generation != _generation) return;
      items = result;
      // 목록이 바뀌었으니 그 전에 연 상세는 다시 불러 맞춘다.
      _details.clear();
      feedVersion++;
    } on ApiFailure catch (e) {
      if (generation == _generation) error = e;
    } catch (_) {
      if (generation == _generation)
        error = const ApiFailure(
          'PROTOCOL_ERROR',
          '자료를 읽지 못했어요. 데이터 형식을 확인해주세요.',
        );
    }
    if (generation == _generation) {
      loading = false;
      notifyListeners();
    }
    final repo = repository;
    if (generation == _generation &&
        error == null &&
        repo is CitizenNoticeRepository) {
      // 장소(지역·좌표)는 목록을 먼저 보인 뒤 붙인다. 붙으면 상세도 다시 불러 지역을 맞춘다.
      final placed = repo.attachPlaces().then((withPlaces) {
        if (generation != _generation || withPlaces == null) return;
        items = withPlaces;
        _details.clear();
        feedVersion++;
        notifyListeners();
      });
      try {
        // 홈 '달라진 소식'은 내용이 바뀌었거나 다시 공개된 공지만 보인다. 공개 목록에서 빠진 공지는
        // 열 수 없고(잘못 넣어 지운 자료 등) 시민이 할 일이 없어 홈에 띄우지 않는다(API에는 그대로 있다).
        final found = await repo.changes(limit: 100);
        if (generation == _generation) {
          changes = found
              .where((c) => c['kind'] != 'withdrawn')
              .take(6)
              .toList();
          notifyListeners();
        }
      } on ApiFailure {
        changes = const [];
      }
      await placed;
    }
  }

  /// 지도용 시민 공지. 아직 없거나 불러오는 중이면 다시 불러온 뒤 돌려준다.
  Future<List<Notice>> citizenNotices() async {
    if (items.isEmpty || loading) await reload();
    if (error != null) throw error!;
    return items;
  }

  void savePreferences(Preferences value) {
    settings = value.copyWith();
    _write('yeogi-settings-v2', {'version': 2, 'value': settings.toJson()});
    notifyListeners();
  }

  void finishOnboarding({bool skipProfile = false}) {
    savePreferences(
      onboarding.copyWith(
        onboarded: true,
        age: skipProfile ? '' : null,
        gender: skipProfile ? '' : null,
        district: citywide,
      ),
    );
  }

  bool toggleSaved(Notice notice) {
    final adding = !saved.containsKey(notice.id);
    if (adding) {
      saved[notice.id] = {
        'snapshot_id': notice.snapshotId,
        'revision_id': notice.revisionId,
      };
    } else {
      saved.remove(notice.id);
    }
    _write(savedKey, {'version': 2, 'items': saved});
    notifyListeners();
    return adding;
  }

  Future<Notice?> detail(String id, {String? snapshot}) {
    final selected = snapshot ?? repository.snapshot;
    return _details.putIfAbsent(
      '$id:$selected',
      () => repository.detail(id, snapshot: selected),
    );
  }

  void retryDetail(String id, {String? snapshot}) {
    _details.remove('$id:${snapshot ?? repository.snapshot}');
  }

  void refreshSaved(Notice notice) {
    saved[notice.id] = {
      'snapshot_id': notice.snapshotId,
      'revision_id': notice.revisionId,
    };
    _write(savedKey, {'version': 2, 'items': saved});
    notifyListeners();
  }

  Future<bool> requestLocation() async {
    if (locationBusy) return false;
    locationBusy = true;
    notifyListeners();
    bool allowed;
    try {
      allowed = await browser.requestLocation();
    } catch (_) {
      allowed = false;
    }
    locationBusy = false;
    notifyListeners();
    return allowed;
  }
}
