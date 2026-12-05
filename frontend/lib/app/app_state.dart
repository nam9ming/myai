import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../core/browser.dart';
import '../data/changes.dart';
import '../data/models.dart';
import '../data/repositories.dart';

/// 지난 소식을 가르는 '오늘'의 시계. 시험 설정(test/flutter_test_config.dart)이 고정 날짜로 바꾼다.
@visibleForTesting
DateTime Function() appClock = DateTime.now;

class AppState extends ChangeNotifier {
  final BrowserServices browser;
  final PrototypeData prototype;
  final String mode;
  late final NoticeRepository repository;
  Preferences settings = const Preferences(), onboarding = const Preferences();
  String? onboardingProvinceSelection, onboardingCitySelection;
  Map<String, Map<String, dynamic>> saved = {};
  // 시민 API의 최근 변경(홈 '달라진 소식'). 지금 목록에 있는 공지의 바뀜·다시 공개만 담는다(visibleChanges).
  List<Map<String, dynamic>> changes = const [];
  // 변경 피드 조회 상태. window는 비교한 공개본 범위, limited는 받은 응답이 한도(100건)에 차서
  // 그 앞의 변경이 잘렸을 수 있다는 뜻이다(kinds로 걸러 받아도 지난 소식을 빼면 모자랄 수 있다).
  Map<String, dynamic>? changesWindow;
  bool changesLimited = false, changesLoading = false;
  ApiFailure? changesError;
  List<Notice> items = [];
  bool storageFailed = false, loading = true, locationBusy = false;
  // 마지막 관심정보 변경(저장·해제·갱신·전체 삭제)을 브라우저에 반영하지 못했는지. 알림 문구를 가른다.
  bool savedWriteFailed = false;
  StreamSubscription<String?>? _storageChanges;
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
    // 다른 탭에서 관심정보를 바꾸거나 지우면 이 탭도 다시 읽어 건수·표시를 맞춘다.
    _storageChanges = browser.storageChanges.listen((key) {
      if (key != null && key != savedKey && key != _legacySavedKey) return;
      _restoreSaved();
      notifyListeners();
    });
  }

  static const _legacySavedKey = 'yeogi-saved-v1';

  @override
  void dispose() {
    _storageChanges?.cancel();
    super.dispose();
  }

  /// 신청 상태(배지·모집 중·7일 내 마감)의 기준. 시민 공지는 한국 시각의 지금이다(연·월·일·시·분을 UTC 필드에 담음).
  /// 공개본 생성일로 세면 하루 묵은 공개본에서 어제 마감이 '오늘 마감'으로 보인다. 그 밖의 모드는 자료의 기준일이다.
  DateTime get day => mode == 'api'
      ? appClock().toUtc().add(const Duration(hours: 9))
      : repository.day;
  DateTime get today => kstDay(appClock().toUtc().toIso8601String());

  /// 화면이 다음에 달라지는 때([day]와 같은 한국 시각): 다음 자정, 또는 그 전에 오는 시각이 명시된 신청 시작·마감.
  /// 이때를 넘기기 전에는 상태·집계가 같으므로 화면은 이 값을 넘길 때 [refresh]로 다시 그린다.
  /// 시민 공지(api 모드)에만 있다. 공지는 경계를 넘기거나 목록이 바뀔 때만 훑는다.
  DateTime? changeAfter(DateTime now) {
    if (mode != 'api') return null;
    final cached = _change;
    if (cached != null &&
        identical(cached.$1, items) &&
        now.isBefore(cached.$2) &&
        cached.$2.difference(now) <= const Duration(days: 1)) {
      return cached.$2;
    }
    var next = DateTime.utc(now.year, now.month, now.day + 1);
    for (final n in items) {
      for (final at in [n.from, n.until]) {
        if (at != null && at.isAfter(now) && at.isBefore(next)) next = at;
      }
    }
    _change = (items, next);
    return next;
  }

  (List<Notice>, DateTime)? _change;

  /// 시각이 흘러 상태가 달라졌을 때(자정·마감 시각·앱 복귀) 화면을 다시 그린다.
  void refresh() => notifyListeners();

  /// 홈·목록·검색·지도에 보이는 공지. 시민 공지는 원문 날짜가 모두 오늘 전인 것(지난 소식)을 뺀다.
  /// 날짜를 읽지 못한 공지는 그대로 두고, 저장한 소식·상세 주소는 [items]로 그대로 연다.
  List<Notice> get current => currentAt(today);

  /// [day](한국 날짜) 기준의 [current]. 한 번의 집계가 기준 시각을 한 번만 읽도록 날짜를 받는다
  /// ([pastOnly]·[changesAt]도 같다).
  List<Notice> currentAt(DateTime day) => mode != 'api'
      ? items
      : [
          for (final n in items)
            if (!ended(n, day)) n,
        ];

  /// 판정된 지난 소식인지. 끝 날짜를 읽지 못한 공지는 지난 소식이 아니다(그대로 보인다).
  bool ended(Notice n, [DateTime? day]) =>
      mode == 'api' && (n.lastDate?.isBefore(day ?? today) ?? false);

  /// 목록·검색의 '지난 소식 포함'에 덧붙이는 공지. 같은 공개본([items])에서 고르므로
  /// 철회 공지(공개 목록에서 빠진 공지)는 들어오지 않는다. 행사 취소 공지는 날짜가 읽히면 들어온다.
  List<Notice> get past => _pastAt(today);
  List<Notice> _pastAt(DateTime day) => mode != 'api'
      ? const []
      : [
          for (final n in items)
            if (ended(n, day)) n,
        ];

  /// 지난 소식만 보기(past=only)의 목록: 최근에 끝난 순, 같은 날이면 ID순.
  /// 홈 '지난 소식 N건 보기'도 이 결과로 세어 목록 첫 화면의 건수와 맞춘다.
  /// [now]는 한국 시각의 지금([day])이다.
  List<Notice> pastOnly(NoticeQuery f, [DateTime? now]) {
    final at = now ?? day;
    return filterNotices(
      _pastAt(DateTime.utc(at.year, at.month, at.day)),
      f,
      settings,
      at,
    )..sort((a, b) {
      final last = b.lastDate!.compareTo(a.lastDate!);
      return last != 0 ? last : a.id.compareTo(b.id);
    });
  }

  /// '달라진 소식'도 지난 소식은 뺀다.
  List<Map<String, dynamic>> get currentChanges => changesAt(today);
  List<Map<String, dynamic>> changesAt(DateTime day) {
    final ended = {
      for (final n in items)
        if (n.lastDate != null && n.lastDate!.isBefore(day)) n.id,
    };
    return [
      for (final c in changes)
        if (!ended.contains(c['event_id'])) c,
    ];
  }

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
    _restoreSaved();
  }

  /// 저장소의 관심정보를 다시 읽는다. 읽기가 막혀 확인할 수 없으면 지금 화면의 값을 그대로 둔다.
  // 저장소에 쓰지 못한 이 탭의 관심정보 변경: 공지 ID → (연산, 저장 항목). 연산은 저장·해제·갱신이다.
  // 다시 읽을 때와 다음 쓰기 때 저장소의 최신 값에 연산별 조건으로 얹는다(_restoreSaved).
  final Map<String, (_SavedChange, Map<String, dynamic>?)> _unsaved = {};

  /// 저장소의 관심정보를 다시 읽고 아직 쓰지 못한 이 탭의 변경을 얹는다.
  /// 읽기가 막혀 확인할 수 없으면 지금 화면의 값을 그대로 두고 false다.
  bool _restoreSaved() {
    try {
      browser.read(savedKey);
    } catch (_) {
      storageFailed = true;
      return false;
    }
    saved = {};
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
      final legacy = _read(_legacySavedKey);
      if (legacy is List)
        for (final id in legacy.whereType<String>()) {
          if (prototype.items.any((n) => n.id == id)) saved[id] = {};
        }
    }
    // 저장은 그대로 얹는다(이 탭에서 명시적으로 저장한 것). 해제·갱신은 저장소에 그 공지가 있을 때만 적용하고,
    // 없으면 대기를 끝낸다: 해제는 이미 이뤄졌고(그 뒤 다른 탭이 다시 저장한 것을 지우지 않는다),
    // 갱신은 다른 탭이 해제한 것이다(되살리지 않는다).
    _unsaved.removeWhere((id, change) {
      final (kind, entry) = change;
      if (kind == _SavedChange.save) {
        saved[id] = entry!;
        return false;
      }
      if (!saved.containsKey(id)) return true;
      kind == _SavedChange.remove ? saved.remove(id) : saved[id] = entry!;
      return false;
    });
    return true;
  }

  bool _write(String key, Object value) {
    try {
      browser.write(key, jsonEncode(value));
      return true;
    } catch (_) {
      storageFailed = true;
      return false;
    }
  }

  /// 목록을 새로 받는다. 진행 중인 가장 최근 로드는 [_reloading]으로 함께 기다릴 수 있다.
  Future<void> reload() => _reloading = _reload();
  Future<void>? _reloading;

  Future<void> _reload() async {
    final generation = ++_generation;
    loading = true;
    error = null;
    if (!isPrototype) items = [];
    // 공개본이 바뀔 수 있으니 이전 공개본의 변경 항목은 새 응답이 올 때까지 보이지 않는다.
    changes = const [];
    changesWindow = changesError = null;
    changesLimited = changesLoading = false;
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
    if (generation == _generation && error == null) await loadChanges();
  }

  /// 홈 '달라진 소식'을 목록과 같은 공개본으로 받는다. 실패하면 [changesError]로 알리고 이것만 다시 부를 수 있다.
  Future<void> loadChanges() async {
    final repo = repository;
    if (repo is! CitizenNoticeRepository) return;
    final generation = _generation;
    changesLoading = true;
    changesError = null;
    notifyListeners();
    try {
      // 공개 목록에서 빠진 공지(withdrawn)는 열 수 없고 시민이 할 일이 없어 홈에 띄우지 않는다.
      // 서버가 종류를 먼저 거른 뒤 개수를 자른다(kinds). kinds를 모르는 서버(422)면 100건을 받아 거른다.
      Map<String, dynamic> data;
      try {
        data = await repo.changes(limit: 100, kinds: 'changed,restored');
      } on ApiFailure catch (e) {
        // kinds를 모르는 예전 서버는 조회 조건(query) 오류 422를 낸다. 그때만 종류 없이 받아 거른다.
        if (e.status != 422 || !e.fieldErrors.containsKey('query')) rethrow;
        data = await repo.changes(limit: 100);
      }
      if (generation != _generation) return;
      // 지난 소식을 뺀 뒤 화면이 앞에서부터 자른다(currentChanges). 여기서 먼저 자르지 않는다.
      changes = visibleChanges(data['changes'], {for (final n in items) n.id});
      changesWindow = data['window'] is Map
          ? Map<String, dynamic>.from(data['window'] as Map)
          : null;
      // 100건이 꽉 찼으면 그보다 앞선 변경이 잘렸을 수 있다. 철회(대체 응답)·지난 소식이 한도를 채운 경우다.
      changesLimited = (data['changes'] as List).length >= 100;
    } catch (e) {
      if (generation != _generation) return;
      changes = const [];
      changesWindow = null;
      changesError = e is ApiFailure
          ? e
          : const ApiFailure('PROTOCOL_ERROR', '변경 내용 형식을 확인할 수 없어요.');
    }
    changesLoading = false;
    notifyListeners();
  }

  /// 지도용 시민 공지. 아직 없거나 불러오는 중이면 다시 불러온 뒤 돌려준다.
  Future<List<Notice>> citizenNotices() async {
    // 진행 중인 장소 복구나 목록 로드가 있으면 새로 시작하지 않고 그 결과(성공·실패)를 그대로 쓴다.
    if (!await _awaitInFlight()) {
      if (items.isEmpty || error != null) {
        await reload();
      } else {
        // 목록은 있는데 장소(좌표)를 못 받았으면 지도를 열거나 새로고침할 때 장소만 다시 받는다.
        await retryPlaces();
      }
      // 그 사이 다른 곳에서 시작된 더 새로운 로드도 끝날 때까지 기다린다.
      await _awaitInFlight();
    }
    if (error != null) throw error!;
    return current;
  }

  /// 진행 중인 장소 복구·목록 로드를 가장 최근 것까지 기다린다. 하나라도 기다렸으면 true.
  Future<bool> _awaitInFlight() async {
    var waited = false;
    while (true) {
      final pending = _placesRetry ?? (loading ? _reloading : null);
      if (pending == null) return waited;
      waited = true;
      await pending;
    }
  }

  /// 목록은 받았지만 그 공개본의 장소(동네·좌표)를 받지 못했는지. 동네 조건·지도가 빈 까닭을 결과 없음과 구분해 알린다.
  bool get placesMissing {
    final repo = repository;
    return repo is CitizenNoticeRepository && repo.placesMissing;
  }

  /// 못 받은 장소를 다시 받아 붙인다. 붙으면 목록·지도·동네 필터가 맞춰지고 상세도 다시 부른다.
  /// 그 사이 공개본이 교체됐으면(409) 목록과 장소를 함께 새로 받는다. 동시에 여러 번 불러도
  /// 요청·반영·교체 복구를 한 번만 하고, 모두 같은 결과를 기다린다.
  Future<void> retryPlaces() =>
      _placesRetry ??= _retryOrReload().whenComplete(() => _placesRetry = null);
  Future<void>? _placesRetry;

  Future<void> _retryOrReload() async {
    try {
      await _retryPlaces();
    } on ApiFailure catch (e) {
      if (e.code != 'SNAPSHOT_RETIRED') rethrow;
      await reload();
    }
  }

  Future<void> _retryPlaces() async {
    final repo = repository;
    if (repo is! CitizenNoticeRepository || !repo.placesMissing) return;
    final generation = _generation;
    final placed = await repo.retryPlaces();
    if (generation != _generation || placed == null) return;
    items = placed;
    _details.clear();
    feedVersion++;
    notifyListeners();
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

  /// 관심정보 하나를 바꾼다. 다른 탭이 그 사이 저장·해제·전체 삭제한 것을 덮어쓰지 않도록,
  /// 쓰기 직전에 저장소의 최신 값을 다시 읽어 이번 변경과 아직 쓰지 못한 변경만 얹는다(이 탭이 들고 있던 목록
  /// 전체를 쓰지 않는다). 쓰기에 실패하면 그 변경들을 보관해 다음 쓰기 때 다시 얹는다. 화면도 그 값으로 맞춰진다.
  void _changeSaved(
    String id,
    _SavedChange kind, [
    Map<String, dynamic>? entry,
  ]) {
    // 아직 저장소에 없는(저장 대기) 공지의 갱신은 저장 대기로 남긴다. 갱신으로 바꾸면 저장소에 없다는 이유로
    // 대기가 끝나 화면에서 사라진다.
    if (kind == _SavedChange.refresh && _unsaved[id]?.$1 == _SavedChange.save) {
      kind = _SavedChange.save;
    }
    _unsaved[id] = (kind, entry);
    // 읽기가 막혔으면 화면 값에 바로 적용한다.
    if (!_restoreSaved()) {
      kind == _SavedChange.remove ? saved.remove(id) : saved[id] = entry!;
    }
    savedWriteFailed = !_write(savedKey, {'version': 2, 'items': saved});
    if (!savedWriteFailed) _unsaved.clear();
    notifyListeners();
  }

  Map<String, dynamic> _savedEntry(Notice notice) => {
    'snapshot_id': notice.snapshotId,
    'revision_id': notice.revisionId,
    // 공개 목록에서 사라졌을 때 어떤 소식인지 알아보도록 제목만 함께 둔다(본문은 저장하지 않는다).
    'title': notice.title,
  };

  /// 저장 단추. 저장할지 해제할지는 이 화면에 보인 상태로 정한다(누른 사람이 본 것).
  bool toggleSaved(Notice notice) {
    final adding = !saved.containsKey(notice.id);
    adding
        ? _changeSaved(notice.id, _SavedChange.save, _savedEntry(notice))
        : _changeSaved(notice.id, _SavedChange.remove);
    return adding;
  }

  /// 저장소를 다시 읽어 화면의 관심정보를 맞춘다(다른 탭의 storage 이벤트를 아직 받지 못했을 때를 대비한다).
  /// 쓰기에 실패했던 이 탭의 변경은 잃지 않고 그 위에 얹는다.
  void syncSaved() {
    _restoreSaved();
    notifyListeners();
  }

  /// 관심정보를 모두 지운다. 지역·관심 설정(yeogi-settings-*)은 그대로 둔다. 예전 키도 지워 다시 옮겨 오지 않게 하고,
  /// 다시 읽어 실제로 남았는지 확인한다(화면에서는 늘 지운다).
  /// true: 브라우저에 남은 것이 없다(지웠거나, 쓰기가 막혀 처음부터 저장되지 않았다).
  /// false: 브라우저에 실제로 남아 있다. null: 읽기까지 막혀 확인할 수 없다(새로고침해도 다시 읽지 못한다).
  bool? clearSaved() {
    final shown = saved.keys.toList();
    saved = {};
    bool? cleared = true;
    // 예전 키(yeogi-saved-v1)는 시제품 모드만 읽어 옮긴다. 다른 모드에서 지우면 시제품의 관심정보가 사라진다.
    for (final key in [savedKey, if (isPrototype) _legacySavedKey]) {
      try {
        browser.remove(key);
      } catch (_) {
        // 지우기가 막혀도 남은 값이 없으면 지운 것과 같다. 아래에서 다시 읽어 가린다.
      }
      try {
        if (browser.read(key) != null) cleared = false;
      } catch (_) {
        if (cleared == true) cleared = null;
      }
    }
    if (cleared == true) {
      _unsaved.clear();
    } else {
      storageFailed = true;
      // 지우지 못했으면 앞선 대기(해제 대기 포함)는 그대로 두고, 이번에 지우려던 공지는 저장·갱신 대기였어도
      // 해제 대기로 바꾼다. 다시 읽어도 화면에 되살아나지 않고, 다음에 쓸 수 있을 때 지운다.
      for (final id in shown) {
        _unsaved[id] = (_SavedChange.remove, null);
      }
    }
    savedWriteFailed = cleared != true;
    notifyListeners();
    return cleared;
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
    // 본문과 아래 고정 줄이 같은 새 조회를 보게 다시 그린다.
    notifyListeners();
  }

  /// 저장한 공지를 지금 공개본으로 갱신한다. 그 사이 다른 탭이 해제했으면 되살리지 않고 false다.
  bool refreshSaved(Notice notice) {
    _restoreSaved();
    final kept = saved.containsKey(notice.id);
    if (kept) {
      _changeSaved(notice.id, _SavedChange.refresh, _savedEntry(notice));
    } else {
      notifyListeners();
    }
    return kept;
  }

  /// 지금 목록에 없어 Notice로 열 수 없는 저장 공지를 ID로 해제한다.
  void removeSaved(String id) => _changeSaved(id, _SavedChange.remove);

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

/// 저장소에 쓰지 못한 관심정보 변경의 연산. 다시 읽은 저장소에 얹는 조건이 다르다([AppState] _restoreSaved).
enum _SavedChange { save, remove, refresh }
