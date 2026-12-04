// 2.0 기획 05(여러 분야·동네), 06(최신·관심 정렬), 11(공개 사실 검색)의 수용 기준.
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/list_page.dart';

import 'screens_test.dart' show mount, tapText;
import 'support.dart';

const _snapshot = '30000000-0000-4000-8000-000000000001';

Map<String, dynamic> _fact(String? value) => value == null
    ? {
        'value': null,
        'knowledge': 'not_stated',
        'evidence_ids': [],
        'reason': '합성 원문에 해당 정보가 명시되지 않음',
      }
    : {
        'value': value,
        'knowledge': 'known',
        'evidence_ids': ['body-quote'],
        'reason': null,
      };

String _id(String tail) => '20000000-0000-4000-8000-0000000000$tail';

/// 시민 목록 fixture의 공지를 본떠 분야·게시일·사실만 바꾼 합성 공지.
Map<String, dynamic> _notice(
  String tail,
  String title,
  List<String> categories, {
  String? method,
  String? place,
}) {
  final base = (fixture('citizen-list-response.json')['data'] as Map);
  return (jsonDecode(jsonEncode((base['notices'] as List).first)) as Map)
      .cast<String, dynamic>()
    ..['event_id'] = _id(tail)
    ..['title'] = title
    ..['categories'] = categories
    ..['source_version_ids'] = ['v-$tail']
    ..['application_method'] = _fact(method)
    ..['locations'] = _fact(place);
}

Map<String, dynamic> _source(String tail, String? published) {
  final base = (fixture('citizen-list-response.json')['data'] as Map);
  return {
    ...((base['sources'] as List).first as Map).cast<String, dynamic>(),
    'document_version_id': 'v-$tail',
    'published_date': published,
  };
}

// a1: 두 분야·공도읍, b2: 전역·가장 최근, c3: 지역 미상(a1과 같은 게시일), d4: 대덕면·게시일 미상.
final _notices = [
  _notice(
    'a1',
    '두 분야 강좌',
    ['education', 'support'],
    method: '읍사무소 방문 접수',
    place: '공도읍 행정복지센터',
  ),
  _notice('b2', '교육 소식', ['education']),
  _notice('c3', '생활 안내', ['living']),
  _notice('d4', '행사 안내', ['culture']),
];
final _sources = [
  _source('a1', '2026-11-10'),
  _source('b2', '2026-11-12'),
  _source('c3', '2026-11-10'),
  _source('d4', null),
];
final _places = <String, Map<String, dynamic>>{
  _id('a1'): {
    'event_id': _id('a1'),
    'scope': 'places',
    'districts': ['공도읍'],
    'places': [],
  },
  _id('b2'): {
    'event_id': _id('b2'),
    'scope': 'citywide',
    'districts': [],
    'places': [],
  },
  _id('c3'): {
    'event_id': _id('c3'),
    'scope': 'unknown',
    'districts': [],
    'places': [],
  },
  _id('d4'): {
    'event_id': _id('d4'),
    'scope': 'places',
    'districts': ['대덕면'],
    'places': [],
  },
};

List<Notice> _built({bool withPlaces = true}) => [
  for (final j in _notices)
    Notice.fromCitizen(
      j,
      sources: _sources,
      snapshot: _snapshot,
      synthetic: true,
      place: withPlaces ? _places[j['event_id']] : null,
    ),
];

List<String> _tails(Iterable<Notice> items) => [
  for (final n in items) n.id.substring(n.id.length - 2),
];

List<String> _pick(
  NoticeQuery query, {
  Preferences settings = const Preferences(),
  List<Notice>? source,
}) => _tails(
  filterNotices(
    source ?? _built(),
    query,
    settings,
    DateTime.utc(2026, 11, 15),
  ),
);

Map<String, dynamic> _envelope(Map<String, dynamic> data) => {
  'schema_version': 'citizen-api-v1',
  'snapshot_id': _snapshot,
  'generated_at': '2026-11-15T01:00:00Z',
  'data': data,
};

/// 위 합성 공지를 돌려주는 api 모드 브라우저. [placesOk]가 false면 장소 API가 실패한다.
FakeBrowser _browser({
  Map<String, dynamic>? settings,
  bool Function()? placesOk,
}) {
  final browser = FakeBrowser();
  if (settings != null)
    browser.write(
      'yeogi-settings-v2',
      jsonEncode({
        'version': 2,
        'value': {'onboarded': true, ...settings},
      }),
    );
  browser.responder = (url, method, body) async {
    if (url.contains('/citizen/notices/places'))
      return (placesOk?.call() ?? true)
          ? HttpResult(
              200,
              jsonEncode(
                _envelope({
                  'created_at': '2026-11-15T00:00:00Z',
                  'data_kind': 'synthetic',
                  'mode': 'current',
                  'timezone': 'Asia/Seoul',
                  'geocoding': null,
                  'unresolved_count': 0,
                  'notices': _places.values.toList(),
                }),
              ),
            )
          : HttpResult(
              500,
              jsonEncode({
                'error': {
                  'code': 'INTERNAL_ERROR',
                  'message': '장소 조회 실패',
                  'retryable': true,
                },
              }),
            );
    if (url.contains('/citizen/notices/changes')) {
      final changes = fixture('citizen-changes-response.json');
      (changes['data'] as Map)['changes'] = [];
      return HttpResult(200, jsonEncode(changes));
    }
    if (url.endsWith('/citizen/notices'))
      return HttpResult(
        200,
        jsonEncode(
          _envelope({
            'created_at': '2026-11-15T00:00:00Z',
            'data_kind': 'synthetic',
            'mode': 'current',
            'timezone': 'Asia/Seoul',
            'notice_count': _notices.length,
            'notices': _notices,
            'sources': _sources,
          }),
        ),
      );
    return HttpResult(404, '{}');
  };
  return browser;
}

List<String> _cards(WidgetTester tester) => _tails(
  tester.widgetList<NoticeCard>(find.byType(NoticeCard)).map((c) => c.notice),
);
Map<String, String> _params(WidgetTester tester) =>
    tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.params;

void main() {
  group('05 여러 분야·동네', () {
    test('두 분야 공지는 두 분야 탭에서 한 번씩, 전체·검색에서 한 번 나온다', () {
      final a1 = _built().first;
      expect(a1.category, 'education');
      expect(a1.otherCategories, ['support']);
      expect(_pick(const NoticeQuery(category: 'education')), ['b2', 'a1']);
      expect(_pick(const NoticeQuery(category: 'support')), ['a1']);
      final all = _pick(const NoticeQuery());
      expect(all, ['b2', 'a1', 'c3', 'd4']);
      expect(all.toSet().length, all.length, reason: 'event_id 기준 한 번');
      expect(_pick(const NoticeQuery(q: '강좌')), ['a1']);
    });

    test('지역 미상은 안성시 전체에서 찾고 전역 공지는 동네에도 나온다', () {
      expect(_pick(const NoticeQuery(district: citywide)), contains('c3'));
      expect(_pick(const NoticeQuery(district: '공도읍')), ['b2', 'a1']);
      expect(_pick(const NoticeQuery(district: '대덕면')), ['b2', 'd4']);
      // 장소를 못 받으면 동네를 가려낼 수 없어 동네에는 아무것도 넣지 않는다(전체에는 모두 있다).
      final unplaced = _built(withPlaces: false);
      expect(_pick(const NoticeQuery(district: '공도읍'), source: unplaced), []);
      expect(_pick(const NoticeQuery(district: citywide), source: unplaced), [
        'b2',
        'a1',
        'c3',
        'd4',
      ]);
    });

    test('주소에 없는 동네는 비워 두고 안성시 전체 명시는 주소에 남긴다', () {
      expect(NoticeQuery.fromParams(const {}).district, '');
      expect(const NoticeQuery().params, isEmpty);
      final all = const NoticeQuery(district: '공도읍')
          .copyWith(district: citywide);
      expect(all.params, {'district': citywide});
      expect(
        AppRoute.parse(
          Uri(path: '/list', queryParameters: {'district': citywide}),
        ).params,
        {'district': citywide},
      );
    });
  });

  group('06 최신·관심 정렬', () {
    test('최신순은 게시일 최신·미상은 뒤·같으면 event_id 순이며 받는 순서와 무관하다', () {
      expect(const NoticeQuery().sort, 'latest');
      expect(NoticeQuery.fromParams(const {}).params, isEmpty);
      expect(_pick(const NoticeQuery()), ['b2', 'a1', 'c3', 'd4']);
      expect(_pick(const NoticeQuery(), source: _built().reversed.toList()), [
        'b2',
        'a1',
        'c3',
        'd4',
      ]);
      expect(_built()[3].publishedDate, isNull);
      expect(_built()[1].publishedDate, DateTime.utc(2026, 11, 12));
    });

    test('내 관심순은 둘째 분야와 확인된 관심 동네를 쓰고 관심을 바꾸면 이유와 순서가 바뀐다', () {
      const query = NoticeQuery(sort: 'relevant');
      const support = Preferences(interests: ['support'], district: '공도읍');
      expect(_pick(query, settings: support), ['a1', 'b2', 'c3', 'd4']);
      final items = {for (final n in _built()) n.id.substring(34): n};
      expect(interestReasons(items['a1']!, support), [
        '관심: 지원·혜택',
        '관심 동네: 공도읍',
      ]);
      // 전역(안성시 전체 적용) 공지는 관심 동네와 일치한다고 하지 않는다.
      expect(interestReasons(items['b2']!, support), isEmpty);
      const culture = Preferences(interests: ['event']);
      expect(_pick(query, settings: culture), ['d4', 'b2', 'a1', 'c3']);
      expect(interestReasons(items['d4']!, culture), ['관심: 행사·문화']);
      expect(interestReasons(items['a1']!, culture), isEmpty);
      // 관심을 모두 해제하면 최신순과 같다.
      expect(_pick(query), _pick(const NoticeQuery()));
    });

    test('시제품 순서는 관심 동네 가점 없이 같은 점수에서 원래 순서를 지킨다', () {
      final items = prototype().items;
      List<String> ids(
        NoticeQuery query, [
        Preferences settings = const Preferences(),
      ]) => [
        for (final n in filterNotices(
          items,
          query,
          settings,
          DateTime(2026, 11, 16),
        ))
          n.id,
      ];
      const relevant = [
        'edu-pottery',
        'evt-book',
        'evt-market',
        'edu-digital',
        'sup-youth',
        'sup-house',
        'sup-business',
        'traffic-road',
        'traffic-bus',
        'life-library',
        'edu-photo',
        'evt-music',
        'sup-closed',
        'life-recycle',
        'life-unknown',
        'evt-cancel',
      ];
      expect(ids(const NoticeQuery(sort: 'relevant')), relevant);
      expect(
        ids(
          const NoticeQuery(sort: 'relevant'),
          const Preferences(district: '공도읍'),
        ),
        relevant,
      );
      // 홈(관심 동네로 거른 관련순)과 대표 포스터의 앞 4건.
      expect(
        ids(
          const NoticeQuery(district: '공도읍', sort: 'relevant'),
          const Preferences(district: '공도읍'),
        ),
        [
          'edu-digital',
          'sup-youth',
          'sup-house',
          'sup-business',
          'evt-music',
          'sup-closed',
          'life-recycle',
        ],
      );
      expect(ids(const NoticeQuery(sort: 'deadline')).take(10), [
        'sup-closed',
        'sup-house',
        'edu-pottery',
        'edu-photo',
        'edu-digital',
        'sup-business',
        'sup-youth',
        'evt-book',
        'evt-market',
        'traffic-road',
      ]);
      expect(ids(const NoticeQuery(sort: 'start')), [
        'traffic-road',
        'life-recycle',
        'evt-cancel',
        'evt-book',
        'traffic-bus',
        'evt-market',
        'life-library',
        'edu-pottery',
        'edu-photo',
        'evt-music',
        'edu-digital',
        'sup-business',
        'sup-youth',
        'sup-house',
        'sup-closed',
        'life-unknown',
      ]);
    });

    test('예전 저장본의 연령·성별을 읽고 다시 저장할 때 지킨다', () {
      final old = Preferences.fromJson({
        'onboarded': true,
        'age': '20대',
        'gender': '여성',
        'interests': ['education'],
      });
      expect(old.age, '20대');
      expect(old.toJson(), containsPair('gender', '여성'));
      expect(old.copyWith(interests: const []).toJson()['age'], '20대');
    });
  });

  group('11 공개 사실 검색', () {
    test('제목에 없어도 공개된 신청 방법·장소로 찾고 일치 위치를 알려 준다', () {
      final a1 = _built().first;
      expect(a1.matchedFields('방문'), ['신청 방법']);
      expect(a1.matchedFields('행정복지센터'), ['장소']);
      expect(a1.matchedFields('강좌  방문'), ['제목', '신청 방법']);
      expect(a1.matchedFields('강좌 없는말'), isNull, reason: '모든 낱말이 맞아야 한다');
      expect(a1.matchedFields('공도읍'), ['지역', '장소']);
      expect(_pick(const NoticeQuery(q: '방문 접수')), ['a1']);
    });

    test('원문에 없거나 모호한 사실의 사유·안내 글은 찾지 않는다', () {
      final j = _notice('e5', '사실 없는 공지', ['living'])
        ..['eligibility'] = {
          'value': null,
          'knowledge': 'ambiguous',
          'evidence_ids': [],
          'reason': '자격 문구가 서로 다름',
        };
      final n = Notice.fromCitizen(
        j,
        sources: [_source('e5', '2026-11-01')],
        snapshot: _snapshot,
        synthetic: true,
      );
      expect(n.matchedFields('명시되지'), isNull);
      expect(n.matchedFields('자격'), isNull);
      expect(n.matchedFields('확인'), isNull, reason: '지역 확인 필요 같은 대체 문구 제외');
      expect(n.matchedFields('시민'), ['대상']);
    });

    test('검색어의 앞뒤·겹친 공백은 하나로 정리한다', () {
      expect(NoticeQuery.fromParams({'q': '  방문   접수 '}).q, '방문 접수');
      expect(NoticeQuery.fromParams({'q': '   '}).params, isEmpty);
    });
  });

  group('api 화면', () {
    testWidgets('관심 동네가 목록 기본이고 안성시 전체 명시가 덮으며 분야 탭에도 이어진다', (tester) async {
      await mount(
        tester,
        '/list',
        1280,
        browser: _browser(settings: {'district': '공도읍'}),
        mode: 'api',
      );
      expect(find.text('동네: 공도읍'), findsOneWidget);
      expect(_cards(tester), ['b2', 'a1']);
      expect(find.text('관련 분야: 교육·배움, 지원·혜택'), findsOneWidget);

      await tapText(tester, '동네: 공도읍');
      expect(_params(tester), {'district': citywide});
      expect(_cards(tester), ['b2', 'a1', 'c3', 'd4']);
      expect(find.text('동네: 안성시 전체 · 공도읍만 보기'), findsOneWidget);

      await tester.tap(find.text('지원·혜택').first);
      await tester.pumpAndSettle();
      expect(_params(tester), {'cat': 'support', 'district': citywide});
      expect(_cards(tester), ['a1']);

      await tapText(tester, '동네: 안성시 전체 · 공도읍만 보기');
      expect(_params(tester), {'cat': 'support', 'district': '공도읍'});
      expect(_cards(tester), ['a1']);
      expect(find.text('동네: 공도읍'), findsOneWidget);
    });

    testWidgets('관심 동네를 쓰면 주소에 동네를 넣되 뒤로 가기 기록은 늘리지 않는다', (tester) async {
      final reports = <Object?>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.navigation,
        (call) async {
          if (call.method == 'routeInformationUpdated')
            reports.add(call.arguments);
          return null;
        },
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          SystemChannels.navigation,
          null,
        ),
      );
      await mount(
        tester,
        '/list?cat=education',
        1280,
        browser: _browser(settings: {'district': '공도읍'}),
        mode: 'api',
      );
      expect(_params(tester), {'cat': 'education', 'district': '공도읍'});
      expect(reports.last, containsPair('replace', true));
      expect(find.text('동네: 공도읍'), findsOneWidget);
      expect(_cards(tester), ['b2', 'a1']);
    });

    testWidgets('홈에서 분야 탭·검색으로 가도 적용 동네가 주소와 검색 전 화면에 보인다', (tester) async {
      await mount(
        tester,
        '/home',
        1280,
        browser: _browser(settings: {'district': '대덕면'}),
        mode: 'api',
      );
      await tester.tap(find.text('교육·배움').first);
      await tester.pumpAndSettle();
      expect(_params(tester), {'cat': 'education', 'district': '대덕면'});

      await tester.tap(find.byTooltip('검색'));
      await tester.pumpAndSettle();
      expect(_params(tester), {'district': '대덕면'});
      expect(find.text('이런 소식은 어떠세요?'), findsOneWidget);
      expect(find.text('동네: 대덕면'), findsOneWidget);

      // 읍면동 이름을 찾으면 관심 동네가 아니라 안성시 전체에서 찾는다.
      await tapText(tester, '공도읍');
      expect(_params(tester), {'q': '공도읍', 'district': citywide});
      expect(_cards(tester), ['a1']);
    });

    testWidgets('관심 동네 0건은 그 동네 기준임을 밝히고 안성시 전체에서 보게 한다', (tester) async {
      await mount(
        tester,
        '/list?cat=support',
        1280,
        browser: _browser(settings: {'district': '대덕면'}),
        mode: 'api',
      );
      expect(find.text('조건에 맞는 소식이 없어요.'), findsOneWidget);
      expect(find.textContaining('대덕면 소식'), findsOneWidget);
      await tapText(tester, '안성시 전체에서 보기');
      expect(_params(tester), {'cat': 'support', 'district': citywide});
      expect(_cards(tester), ['a1']);
    });

    testWidgets('조건 초기화는 안성시 전체로 넓히고 바뀌는 것이 없으면 숨긴다', (tester) async {
      await mount(
        tester,
        '/list?free=1',
        1280,
        browser: _browser(settings: {'district': '공도읍'}),
        mode: 'api',
      );
      await tapText(tester, '조건 초기화');
      expect(_params(tester), {'district': citywide});
      expect(_cards(tester), ['b2', 'a1', 'c3', 'd4']);

      // 관심 동네 칩 하나뿐이면 초기화는 칩과 같은 일이라 숨긴다.
      await tapText(tester, '동네: 안성시 전체 · 공도읍만 보기');
      expect(find.text('동네: 공도읍'), findsOneWidget);
      expect(find.text('조건 초기화'), findsNothing);

      // 안성시 전체를 직접 고른 뒤에는 초기화가 관심 동네로 좁히지 않는다(바뀔 것이 없어 숨김).
      await tester.tap(find.text('교육·배움').first);
      await tester.pumpAndSettle();
      await tapText(tester, '동네: 공도읍');
      expect(_params(tester), {'cat': 'education', 'district': citywide});
      expect(find.text('조건 초기화'), findsNothing);
    });

    testWidgets('api 온보딩 3단계는 연령대를 묻는다고 하지 않는다', (tester) async {
      await mount(
        tester,
        '/start?step=3',
        390,
        browser: _browser(),
        mode: 'api',
      );
      expect(find.textContaining('연령대'), findsNothing);
      expect(find.text('관심 분야를 알려주시면\n관련 소식을 먼저 보여드릴게요.'), findsOneWidget);
    });

    testWidgets('공유 링크의 동네가 관심 동네보다 앞선다', (tester) async {
      await mount(
        tester,
        '/list?cat=education&district=대덕면',
        1280,
        browser: _browser(settings: {'district': '공도읍'}),
        mode: 'api',
      );
      expect(find.text('동네: 대덕면'), findsOneWidget);
      expect(_cards(tester), ['b2']);
    });

    testWidgets('장소 조회 실패는 동네 0건과 구분하고 다시 불러오면 칩과 결과가 맞는다', (tester) async {
      var placesOk = false;
      final state = await mount(
        tester,
        '/list',
        1280,
        browser: _browser(
          settings: {'district': '공도읍'},
          placesOk: () => placesOk,
        ),
        mode: 'api',
      );
      expect(state.placesMissing, isTrue);
      expect(find.text('동네 정보를 불러오지 못했어요.'), findsOneWidget);
      expect(find.text('조건에 맞는 소식이 없어요.'), findsNothing);
      expect(find.text('동네: 공도읍'), findsOneWidget);

      placesOk = true;
      await tapText(tester, '동네 정보 다시 불러오기');
      expect(state.placesMissing, isFalse);
      expect(find.text('동네 정보를 불러오지 못했어요.'), findsNothing);
      expect(find.text('동네: 공도읍'), findsOneWidget);
      expect(_cards(tester), ['b2', 'a1']);
    });

    testWidgets('안성시 전체에서 장소를 못 받으면 지역 미상과 조회 실패를 함께 알린다', (tester) async {
      await mount(
        tester,
        '/list',
        1280,
        browser: _browser(placesOk: () => false),
        mode: 'api',
      );
      expect(find.text('동네 정보를 불러오지 못해 지역이 ‘지역 확인 필요’로 보여요.'), findsOneWidget);
      expect(_cards(tester), ['b2', 'a1', 'c3', 'd4']);
    });

    testWidgets('기본은 최신순이고 관심을 고르면 내 관심순과 실제 이유를 보이며 요청에 싣지 않는다', (
      tester,
    ) async {
      final browser = _browser();
      final state = await mount(
        tester,
        '/list',
        1280,
        browser: browser,
        mode: 'api',
      );
      expect(find.text('최신순'), findsOneWidget);
      expect(_cards(tester), ['b2', 'a1', 'c3', 'd4']);
      await tester.tap(find.byType(DropdownButtonFormField<String>));
      await tester.pumpAndSettle();
      expect(find.text('내 관심순'), findsNothing, reason: '관심을 고르지 않음');
      await tester.tapAt(Offset.zero);
      await tester.pumpAndSettle();

      state.savePreferences(
        state.settings.copyWith(interests: ['support'], district: '공도읍'),
      );
      await tester.pumpAndSettle();
      // 들어올 때 주소에 적힌 안성시 전체가 남아 있어 새 관심 동네로 좁힌다.
      await tapText(tester, '동네: 안성시 전체 · 공도읍만 보기');
      await tester.tap(find.byType(DropdownButtonFormField<String>));
      await tester.pumpAndSettle();
      await tester.tap(find.text('내 관심순').last);
      await tester.pumpAndSettle();
      expect(_params(tester), {'district': '공도읍', 'sort': 'relevant'});
      expect(_cards(tester), ['a1', 'b2']);
      expect(find.text('관심: 지원·혜택 · 관심 동네: 공도읍'), findsOneWidget);

      state.savePreferences(state.settings.copyWith(interests: ['education']));
      await tester.pumpAndSettle();
      expect(_cards(tester), ['a1', 'b2']);
      expect(find.text('관심: 교육·배움 · 관심 동네: 공도읍'), findsOneWidget);
      expect(find.text('관심: 교육·배움'), findsOneWidget);

      // 관심을 모두 해제하면 내 관심순을 고를 수 없고 최신순으로 돌아간다.
      state.savePreferences(
        state.settings.copyWith(interests: const [], district: citywide),
      );
      await tester.pumpAndSettle();
      expect(find.text('최신순'), findsOneWidget);
      expect(find.textContaining('관심:'), findsNothing);

      for (final r in browser.requests) {
        final url = Uri.decodeFull(r.url);
        expect(url, isNot(contains('공도읍')));
        expect(url, isNot(matches(RegExp(r'[?&](q|sort|district|cat)='))));
        expect(url, isNot(contains('support')));
      }
    });

    testWidgets('검색은 승인된 신청 방법으로 찾고 일치 위치를 보이며 q를 API에 보내지 않는다', (
      tester,
    ) async {
      final browser = _browser(settings: {'district': '공도읍'});
      await mount(
        tester,
        '/search?q=${Uri.encodeQueryComponent('방문  접수')}',
        1280,
        browser: browser,
        mode: 'api',
      );
      expect(_cards(tester), ['a1']);
      expect(find.text('일치: 신청 방법'), findsOneWidget);
      expect(find.text('검색: 방문 접수'), findsOneWidget);
      expect(
        browser.requests.where((r) => r.url.contains('q=')),
        isEmpty,
        reason: '현재 API는 q를 지원하지 않는다',
      );

      // 0건이어도 동네를 바꾸면 검색어가 남는다.
      await tester.enterText(find.byType(TextField), '생활');
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pumpAndSettle();
      expect(find.text('조건에 맞는 소식이 없어요.'), findsOneWidget);
      await tapText(tester, '동네: 공도읍');
      expect(_params(tester), {'q': '생활', 'district': citywide});
      expect(_cards(tester), ['c3']);
    });

    testWidgets('api 모드 설정은 연령·성별을 숨기고 예전 값을 지킨다', (tester) async {
      final browser = _browser(
        settings: {
          'age': '20대',
          'gender': '여성',
          'interests': ['education'],
        },
      );
      final state = await mount(
        tester,
        '/settings',
        390,
        browser: browser,
        mode: 'api',
      );
      expect(find.text('연령대 · 선택'), findsNothing);
      expect(find.text('성별 · 선택'), findsNothing);
      await tapText(tester, '설정 저장하기');
      final saved =
          (jsonDecode(browser.read('yeogi-settings-v2')!) as Map)['value']
              as Map;
      expect(saved['age'], '20대');
      expect(saved['gender'], '여성');
      expect(state.settings.age, '20대');
    });

    for (final (step, button) in [('4', '시작하기'), ('6', '네'), ('5', null)])
      testWidgets('api 온보딩 $step단계는 연령·성별 없이 시작한다', (tester) async {
        final state = await mount(
          tester,
          '/start?step=$step',
          390,
          browser: _browser(),
          mode: 'api',
        );
        expect(find.text('연령대 · 선택'), findsNothing);
        expect(find.text('성별 · 선택'), findsNothing);
        if (button == null) return;
        await tapText(tester, button);
        expect(state.settings.onboarded, isTrue);
        expect(find.text('우리 동네 소식'), findsOneWidget);
      });
  });
}
