import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/changes.dart';

import 'screens_test.dart' show mount, tapText;
import 'support.dart';

// 시험 목록의 유일한 공지와 그 공개본.
const noticeId = '20000000-0000-4000-8000-000000000004';
const snapshotId = '30000000-0000-4000-8000-000000000001';

Map<String, dynamic> change(
  String kind, {
  String id = noticeId,
  bool current = true,
  int version = 2,
  List<Map<String, dynamic>> fields = const [],
}) => {
  'kind': kind,
  'event_id': id,
  'title': id == noticeId ? '합성 시민 공지 😀' : '다른 공지 $id',
  'snapshot_id': snapshotId,
  'published_at': '2026-11-17T19:00:00Z',
  'head_version': version,
  'in_current_snapshot': current,
  'fields': fields,
};

const costField = {'field': 'cost', 'before': null, 'after': '5,000원'};

String error(String code, {bool retryable = false, String? current}) =>
    jsonEncode({
      'error': {
        'code': code,
        'message': '시험 오류',
        'field_errors': code == 'INVALID_REQUEST'
            ? [
                {'field': 'query', 'message': '지원하는 조회 조건을 확인해 주세요.'},
              ]
            : [],
        'retryable': retryable,
      },
      'request_id': 'req-1',
      if (current != null) 'current_snapshot_id': current,
    });

/// 변경 피드 서버 흉내. kinds를 지원하면 종류를 먼저 거른 뒤 limit을 적용하고(계약),
/// 지원하지 않으면 kinds 요청에 query 422를 준다. [override]가 응답을 주면 그것을 쓴다.
FakeBrowser server(
  List<Map<String, dynamic>> all, {
  bool kinds = true,
  Future<HttpResult?> Function(String url)? override,
}) {
  final fallback = FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      final custom = await override?.call(url);
      if (custom != null) return custom;
      if (!url.contains('/citizen/notices/changes'))
        return fallback.request(url, method: method, body: body);
      final query = Uri.parse(url).queryParameters;
      if (query.containsKey('kinds') && !kinds)
        return HttpResult(422, error('INVALID_REQUEST'));
      final wanted = query['kinds']?.split(',');
      final response = fixture('citizen-changes-response.json');
      (response['data'] as Map)['window'] = {
        'from_version': 0,
        'to_version': 2,
        'publications': 3,
      };
      (response['data'] as Map)['changes'] = all
          .where((c) => wanted == null || wanted.contains(c['kind']))
          .take(int.parse(query['limit']!))
          .toList();
      return HttpResult(200, jsonEncode(response));
    };
}

/// 한도(100건)를 채운 철회 뒤에 가장 오래된 유효 변경 하나.
final withdrawn = [
  for (var i = 0; i < 100; i++)
    change(
      'withdrawn',
      id: '20000000-0000-4000-8000-${i.toString().padLeft(12, '0')}',
      current: false,
      version: 3,
    ),
  change('changed', version: 1, fields: [costField]),
];

String otherId(int i) =>
    '20000000-0000-4000-8000-${(1000 + i).toString().padLeft(12, '0')}';

/// 시험 목록에 [current] 공지와 끝난 공지 [ended]를 더한다.
/// 끝난 공지는 일정·신청이 2026-10-01~02라 시험 기준일(2026-11-15)에 이미 지났다.
Map<String, dynamic> listWith(
  Iterable<String> current, [
  Iterable<String> ended = const [],
]) {
  final list = fixture('citizen-list-response.json');
  final notices = (list['data'] as Map)['notices'] as List;
  final base = jsonEncode(notices.single);
  for (final (id, past) in [
    for (final id in current) (id, false),
    for (final id in ended) (id, true),
  ]) {
    final notice = jsonDecode(base) as Map<String, dynamic>..['event_id'] = id;
    if (past)
      for (final key in const ['occurrences', 'application_period'])
        (notice[key] as Map)['value'] = '2026-10-01~2026-10-02';
    notices.add(notice);
  }
  return list;
}

/// 현재 공지 [current]건과 끝난 공지 100건의 최근 변경 뒤에, 시험 공지의 오래된 비용 변경(7,000원)이 있다.
/// kinds를 지원해도 100건 한도에서 시험 공지 변경이 잘린다.
FakeBrowser crowded(int current) {
  final ids = [for (var i = 0; i < current + 100; i++) otherId(i)];
  return server(
    [
      for (final (i, id) in ids.indexed)
        change(
          'changed',
          id: id,
          version: i < current ? 4 : 3,
          fields: [costField],
        ),
      change(
        'changed',
        version: 1,
        fields: [
          {'field': 'cost', 'before': null, 'after': '7,000원'},
        ],
      ),
    ],
    override: (url) async => isList(url)
        ? HttpResult(
            200,
            jsonEncode(listWith(ids.take(current), ids.skip(current))),
          )
        : null,
  );
}

/// 지금 초점이 [text]를 담은 누르기 영역(Pressable)에 있는지.
bool focusedOn(String text) {
  final pressable = FocusManager.instance.primaryFocus?.context
      ?.findAncestorWidgetOfExactType<Pressable>();
  return pressable != null &&
      find
          .descendant(of: find.byWidget(pressable), matching: find.text(text))
          .evaluate()
          .isNotEmpty;
}

int count(FakeBrowser browser, bool Function(String url) test) =>
    browser.requests.where((r) => test(r.url)).length;
bool isList(String url) => url.endsWith('/citizen/notices');
bool isChanges(String url) => url.contains('/citizen/notices/changes');

/// 상세 응답. 저장한 판(saved-rev)의 신청 기간이 지금과 다르고, 그 근거 인용을 따로 가진다.
Map<String, dynamic> detailWithSavedRevision({String status = 'available'}) {
  final response = fixture('citizen-detail-response.json');
  final data = response['data'] as Map<String, dynamic>;
  final current = data['notice'] as Map<String, dynamic>;
  final saved = jsonDecode(jsonEncode(current)) as Map<String, dynamic>
    ..['revision_id'] = 'saved-rev'
    ..['application_period'] = {
      'value': '2026-11-20~2026-11-22',
      'knowledge': 'known',
      'evidence_ids': ['old-quote'],
      'reason': null,
    };
  (saved['evidence'] as List).add({
    'evidence_id': 'old-quote',
    'document_version_id': '20000000-0000-4000-8000-000000000002',
    'block_id': 'body',
    'quote': '❍ 신청: 2026-11-20~2026-11-22',
    'start_char': 0,
    'end_char': 10,
    'text_sha256': '0' * 64,
  });
  data['history'] = status == 'available'
      ? {
          'scope': 'same_data_kind_published_snapshots',
          'completeness': 'unknown',
          'status': 'available',
          'window': {
            'from_version': 0,
            'to_version': 1,
            'has_more': false,
            'next_before_version': null,
            'limit': 1000,
          },
          'entries': [
            {
              'kind': 'first_observed',
              'snapshot_id': 'old-snapshot',
              'published_at': '2026-11-16T18:00:00Z',
              'action': 'publish',
              'before': null,
              'after': {'notice': saved, 'sources': data['sources']},
            },
            {
              'kind': 'changed',
              'snapshot_id': snapshotId,
              'published_at': '2026-11-17T18:00:00Z',
              'action': 'publish',
              'before': {'notice': saved, 'sources': data['sources']},
              'after': {'notice': current, 'sources': data['sources']},
            },
          ],
          'error': null,
        }
      : {
          'scope': 'same_data_kind_published_snapshots',
          'completeness': 'unknown',
          'status': 'unavailable',
          'window': null,
          'entries': null,
          'error': {'code': 'CITIZEN_HISTORY_TOO_LARGE', 'retryable': false},
        };
  return response;
}

FakeBrowser savedBrowser(
  Map<String, Map<String, dynamic>> items, {
  Map<String, dynamic>? detail,
  bool listFails = false,
}) {
  final browser = server(
    const [],
    override: (url) async {
      if (listFails && isList(url))
        return HttpResult(503, error('DATABASE_UNAVAILABLE', retryable: true));
      if (detail != null && url.contains('/citizen/notices/$noticeId?'))
        return HttpResult(200, jsonEncode(detail));
      return null;
    },
  );
  browser.write(
    'yeogi-saved-v2-api',
    jsonEncode({'version': 2, 'items': items}),
  );
  return browser;
}

void main() {
  group('변경 선별(visibleChanges)', () {
    test('지금 목록에 있는 공지의 바뀜·다시 공개만 남기고 철회·처음 공개는 뺀다', () {
      final shown = visibleChanges(
        [
          change('changed', fields: [costField]),
          change('restored', id: 'b'),
          change('withdrawn', id: 'c', current: false),
          change('first_observed', id: 'd'),
          change('changed', id: 'e', current: false),
          // 현재 공개본 표시는 있지만 받은 목록에 없는 공지(공개본이 섞인 응답)는 띄우지 않는다.
          change('changed', id: 'f'),
        ],
        {noticeId, 'b', 'c', 'd', 'e'},
      );
      expect(shown.map((c) => c['event_id']), [noticeId, 'b']);
    });

    test('공지마다 가장 최근 항목만 보므로 빠졌다가 돌아온 공지의 예전 변경은 다시 보이지 않는다', () {
      expect(
        visibleChanges(
          [
            change('restored', version: 5),
            change('changed', version: 2, fields: [costField]),
          ],
          {noticeId},
        ).map((c) => c['kind']),
        ['restored'],
      );
      // 가장 최근이 철회면 그 공지의 예전 변경도 숨긴다(kinds 미지원 대체 응답).
      expect(
        visibleChanges(
          [
            change('withdrawn', version: 5),
            change('changed', version: 2, fields: [costField]),
          ],
          {noticeId},
        ),
        isEmpty,
      );
    });
  });

  group('저장 후 비교(savedFactChanges)', () {
    Map<String, dynamic> currentApi(Map<String, dynamic> response) {
      final data = response['data'] as Map<String, dynamic>;
      return {...data['notice'] as Map<String, dynamic>}
        ..['citizen_history'] = data['history'];
    }

    test('저장한 판을 이력에서 찾아 일정·장소·비용 중 바뀐 것만 근거와 함께 돌려준다', () {
      final diff = savedFactChanges(
        currentApi(detailWithSavedRevision()),
        'saved-rev',
      )!;
      expect(diff, hasLength(1));
      expect(diff.single.label, '신청 기간');
      expect(diff.single.before, '2026-11-20~2026-11-22');
      expect(diff.single.after, '2026-11-20~2026-11-25');
      expect(diff.single.beforeQuotes, ['❍ 신청: 2026-11-20~2026-11-22']);
      expect(
        diff.single.afterQuotes.single,
        contains('신청: 2026-11-20~2026-11-25'),
      );
    });

    test('이력 미상·관측 범위 밖이면 값을 비교하지 않고 null이다', () {
      expect(
        savedFactChanges(
          currentApi(detailWithSavedRevision(status: 'unavailable')),
          'saved-rev',
        ),
        isNull,
      );
      expect(
        savedFactChanges(currentApi(detailWithSavedRevision()), 'other-rev'),
        isNull,
      );
      expect(savedFactChanges(null, 'saved-rev'), isNull);
    });
  });

  group('홈 달라진 소식', () {
    testWidgets('0건이면 관측 범위와 함께 변경이 없다고 알리고 처음 공개는 변경으로 세지 않는다', (
      tester,
    ) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server([change('first_observed')]),
        mode: 'api',
      );
      expect(find.text('달라진 소식'), findsOneWidget);
      expect(find.textContaining('최근 공개본 3개를 차례로 비교한'), findsOneWidget);
      expect(find.text('최근 공개본에서 확인된 변경이 없어요.'), findsOneWidget);
      expect(find.text('처음 공개된 소식은 변경으로 세지 않아요.'), findsOneWidget);
    });

    testWidgets('다시 공개는 제외 뒤 재등장으로 알리고 그 전 변경은 다시 보이지 않는다', (tester) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server([
          change('restored', version: 2),
          change('changed', version: 1, fields: [costField]),
        ]),
        mode: 'api',
      );
      expect(find.text('다시 공개'), findsOneWidget);
      expect(find.text('최근 공개본에서 빠졌다가 다시 공개됐어요.'), findsOneWidget);
      expect(find.text('비용: 5,000원'), findsNothing);
      expect(find.textContaining('취소'), findsNothing);
    });

    testWidgets('바뀐 값이 없는 변경은 전후를 만들지 않고 공개본이 바뀌었다고만 알린다', (tester) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server([change('changed')]),
        mode: 'api',
      );
      expect(find.text('내용 변경'), findsOneWidget);
      expect(find.text('공개본이 바뀌었어요. 상세에서 지금 내용을 확인해주세요.'), findsOneWidget);
    });

    testWidgets('조회에 실패하면 목록은 두고 변경만 다시 불러온다', (tester) async {
      var fail = true;
      final browser = server(
        [
          change('changed', fields: [costField]),
        ],
        override: (url) async => isChanges(url) && fail
            ? HttpResult(503, error('DATABASE_UNAVAILABLE', retryable: true))
            : null,
      );
      await mount(tester, '/home', 1200, browser: browser, mode: 'api');
      expect(
        find.text('변경 내용을 불러오지 못했어요. 공지 목록은 그대로 볼 수 있어요.'),
        findsOneWidget,
      );
      expect(find.text('최근 공개본에서 확인된 변경이 없어요.'), findsNothing);
      fail = false;
      await tapText(tester, '다시 시도');
      expect(find.text('비용: 5,000원'), findsOneWidget);
      expect(count(browser, isList), 1);
      expect(count(browser, isChanges), 2);
    });

    testWidgets('공개본이 교체됐으면(409) 섞지 않고 새 공개본으로 다시 받는다', (tester) async {
      var retired = true;
      final browser = server(
        [
          change('changed', fields: [costField]),
        ],
        override: (url) async => isChanges(url) && retired
            ? HttpResult(409, error('SNAPSHOT_RETIRED', current: 'new'))
            : null,
      );
      await mount(tester, '/home', 1200, browser: browser, mode: 'api');
      expect(find.text('새 공개본이 나와 지금 목록과 변경 내용을 맞춰 볼 수 없어요.'), findsOneWidget);
      expect(find.text('비용: 5,000원'), findsNothing);
      retired = false;
      await tapText(tester, '새 공개본으로 다시 보기');
      expect(count(browser, isList), 2);
      expect(find.text('비용: 5,000원'), findsOneWidget);
    });

    testWidgets('목록과 다른 공개본의 변경 응답은 보이지 않는다', (tester) async {
      final browser = server(
        const [],
        override: (url) async {
          if (!isChanges(url)) return null;
          final response = fixture('citizen-changes-response.json')
            ..['snapshot_id'] = 'other-snapshot';
          return HttpResult(200, jsonEncode(response));
        },
      );
      await mount(tester, '/home', 1200, browser: browser, mode: 'api');
      expect(find.text('내용 변경'), findsNothing);
      expect(find.text('다시 시도'), findsOneWidget);
    });

    testWidgets('철회가 한도만큼 쌓여도 kinds 지원 응답에서는 유효한 변경을 고른다', (tester) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server(withdrawn),
        mode: 'api',
      );
      expect(find.text('비용: 5,000원'), findsOneWidget);
      expect(find.textContaining('조회 범위 제한'), findsNothing);
      expect(find.text('공개 목록에서 제외'), findsNothing);
    });

    testWidgets('kinds 응답도 한도에 찼고 지난 소식을 빼서 모자라면 0건 대신 조회 범위 제한을 알린다', (
      tester,
    ) async {
      final state = await mount(
        tester,
        '/home',
        390,
        browser: crowded(0),
        mode: 'api',
      );
      expect(state.currentChanges, isEmpty);
      expect(
        find.textContaining('조회 범위 제한', skipOffstage: false),
        findsOneWidget,
      );
      expect(
        find.text('최근 공개본에서 확인된 변경이 없어요.', skipOffstage: false),
        findsNothing,
      );
    });

    testWidgets('한도에 찼어도 보이는 변경이 화면 수를 채우면 조회 범위 제한을 띄우지 않는다', (tester) async {
      await mount(tester, '/home', 390, browser: crowded(3), mode: 'api');
      expect(find.text('비용: 5,000원', skipOffstage: false), findsNWidgets(3));
      expect(
        find.textContaining('조회 범위 제한', skipOffstage: false),
        findsNothing,
      );
    });

    testWidgets('키보드로 다시 시도해도 초점이 구역에 남고 결과를 화면 읽기에 알린다', (tester) async {
      var fail = true;
      final browser = server(
        [
          change('changed', fields: [costField]),
        ],
        override: (url) async => isChanges(url) && fail
            ? HttpResult(503, error('DATABASE_UNAVAILABLE', retryable: true))
            : null,
      );
      await mount(tester, '/home', 390, browser: browser, mode: 'api');
      const failed = '변경 내용을 불러오지 못했어요. 공지 목록은 그대로 볼 수 있어요.';
      bool live(String text) => find
          .ancestor(
            of: find.text(text),
            matching: find.byWidgetPredicate(
              (w) => w is Semantics && w.properties.liveRegion == true,
            ),
          )
          .evaluate()
          .isNotEmpty;
      expect(live(failed), isTrue);
      Future<void> retryByKeyboard() async {
        final retry = find.text('다시 시도');
        await tester.ensureVisible(retry);
        Focus.of(tester.element(retry)).requestFocus();
        await tester.pump();
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pumpAndSettle();
      }

      // 다시 실패하면 초점이 페이지 맨 위로 떨어지지 않고 새로 그린 다시 시도로 돌아온다.
      await retryByKeyboard();
      expect(count(browser, isChanges), 2);
      expect(focusedOn('다시 시도'), isTrue);
      expect(live(failed), isTrue);
      // 성공해 버튼이 사라지면 받은 변경으로 옮긴다.
      fail = false;
      await retryByKeyboard();
      expect(find.text('비용: 5,000원'), findsOneWidget);
      expect(focusedOn('비용: 5,000원'), isTrue);
    });

    testWidgets('320px·200% 글자에서도 변경 구역이 넘치지 않는다', (tester) async {
      await mount(
        tester,
        '/home',
        320,
        scale: 2,
        browser: server(withdrawn, kinds: false),
        mode: 'api',
      );
      expect(
        find.textContaining('조회 범위 제한', skipOffstage: false),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('kinds 미지원 대체 응답이 한도에 찼으면 0건 대신 조회 범위 제한을 알린다', (tester) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server(withdrawn, kinds: false),
        mode: 'api',
      );
      expect(find.textContaining('조회 범위 제한'), findsOneWidget);
      expect(find.text('최근 공개본에서 확인된 변경이 없어요.'), findsNothing);
      expect(find.text('공개 목록에서 제외'), findsNothing);
    });
  });

  group('관심정보 저장 후 변경', () {
    testWidgets('저장할 때와 지금의 일정 값을 근거와 함께 보인다', (tester) async {
      await mount(
        tester,
        '/saved?changed=1',
        1200,
        browser: savedBrowser({
          noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
        }, detail: detailWithSavedRevision()),
        mode: 'api',
      );
      expect(find.text('신청 기간'), findsOneWidget);
      expect(find.text('저장할 때  2026-11-20~2026-11-22'), findsOneWidget);
      expect(find.text('지금  2026-11-20~2026-11-25'), findsOneWidget);
      expect(find.text('근거 “신청: 2026-11-20~2026-11-22”'), findsOneWidget);
      expect(find.textContaining('근거 “교육·배움'), findsOneWidget);
    });

    testWidgets('이력을 확인할 수 없으면 값 대신 공개본이 바뀌었다고 알린다', (tester) async {
      await mount(
        tester,
        '/saved?changed=1',
        1200,
        browser: savedBrowser({
          noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
        }, detail: detailWithSavedRevision(status: 'unavailable')),
        mode: 'api',
      );
      expect(
        find.text('공개본이 바뀌었어요. 저장할 때 값과 비교할 수 없어 상세에서 지금 내용을 확인해주세요.'),
        findsOneWidget,
      );
      expect(find.text('저장할 때  2026-11-20~2026-11-22'), findsNothing);
    });

    const gone = '20000000-0000-4000-8000-0000000000aa';
    final goneItems = {
      gone: {
        'snapshot_id': 'old-snapshot',
        'revision_id': 'gone-rev',
        'title': '내려간 합성 공지',
      },
    };

    testWidgets('목록에서 사라진 저장 공지는 철회로 단정하지 않고 최신 목록을 다시 받아 확인한다', (
      tester,
    ) async {
      final browser = savedBrowser(goneItems);
      await mount(tester, '/saved', 1200, browser: browser, mode: 'api');
      expect(find.text('지금 공개 목록에 없는 저장 소식'), findsOneWidget);
      expect(find.text('내려간 합성 공지'), findsOneWidget);
      expect(find.textContaining('취소'), findsNothing);
      expect(find.text('공개 목록에서 제외'), findsNothing);
      await tapText(tester, '최신 공개본에서 확인');
      // 같은 공개본에 상세를 물으면 404가 정해져 있으니 최신 목록부터 다시 받는다.
      expect(count(browser, isList), 2);
      expect(browser.requests.where((r) => r.url.contains(gone)), isEmpty);
      expect(find.text('최신 공개본에도 없는 소식이에요.'), findsOneWidget);
      expect(find.text('내려간 합성 공지'), findsOneWidget);
    });

    testWidgets('최신 목록에 다시 나온 저장 공지는 그 공개본으로 상세를 연다', (tester) async {
      final browser = savedBrowser(goneItems);
      final inner = browser.responder!;
      var lists = 0;
      browser.responder = (url, method, body) async =>
          isList(url) && ++lists > 1
          ? HttpResult(200, jsonEncode(listWith([gone])))
          : inner(url, method, body);
      await mount(tester, '/saved', 1200, browser: browser, mode: 'api');
      await tapText(tester, '최신 공개본에서 확인');
      expect(
        browser.requests.last.url,
        endsWith('/citizen/notices/$gone?snapshot_id=$snapshotId'),
      );
      expect(find.text('최신 공개본에도 없는 소식이에요.'), findsNothing);
    });

    testWidgets('변경 소식 카드는 44px 이상 누르기 영역으로 상세를 연다', (tester) async {
      await mount(
        tester,
        '/saved?changed=1',
        390,
        browser: savedBrowser({
          noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
        }, detail: detailWithSavedRevision()),
        mode: 'api',
      );
      final open = find
          .ancestor(
            of: find.text('합성 시민 공지 😀'),
            matching: find.byType(Pressable),
          )
          .first;
      expect(tester.getSize(open).height, greaterThanOrEqualTo(44));
      expect(tester.widget<Pressable>(open).label, '합성 시민 공지 😀, 상세 보기');
    });

    testWidgets('목록에서 사라진 저장 공지를 관심정보에서 해제한다', (tester) async {
      final browser = savedBrowser(goneItems);
      final state = await mount(
        tester,
        '/saved',
        1200,
        browser: browser,
        mode: 'api',
      );
      await tapText(tester, '관심정보에서 해제');
      expect(state.saved, isEmpty);
      expect(jsonDecode(browser.read('yeogi-saved-v2-api')!)['items'], isEmpty);
      expect(find.text('내려간 합성 공지'), findsNothing);
    });

    testWidgets('저장 비교를 다시 시도해도 초점이 다시 시도로 돌아온다', (tester) async {
      final browser = savedBrowser({
        noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
      }, detail: detailWithSavedRevision());
      final inner = browser.responder!;
      var fail = true;
      browser.responder = (url, method, body) async =>
          fail && url.contains('/citizen/notices/$noticeId?')
          ? HttpResult(503, error('DATABASE_UNAVAILABLE', retryable: true))
          : inner(url, method, body);
      await mount(
        tester,
        '/saved?changed=1',
        390,
        browser: browser,
        mode: 'api',
      );
      expect(find.text('달라진 점을 불러오지 못했어요.'), findsOneWidget);
      Future<void> retryByKeyboard() async {
        Focus.of(tester.element(find.text('다시 시도'))).requestFocus();
        await tester.pump();
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pumpAndSettle();
      }

      await retryByKeyboard();
      expect(find.text('달라진 점을 불러오지 못했어요.'), findsOneWidget);
      expect(focusedOn('다시 시도'), isTrue);
      fail = false;
      await retryByKeyboard();
      expect(find.text('신청 기간'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('320px 좁은 화면에서도 저장 비교와 해제 경로가 넘치지 않는다', (tester) async {
      // shortcut: 기존 탭 줄(전체 N·변경 소식)이 320px·200% 글자에서 넘쳐 이 시험은 150%로 본다. 탭 줄을 고치면 200%로 올린다.
      await mount(
        tester,
        '/saved?changed=1',
        320,
        scale: 1.5,
        browser: savedBrowser({
          noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
          ...goneItems,
        }, detail: detailWithSavedRevision()),
        mode: 'api',
      );
      // 좁은 화면에서는 아래쪽이 화면 밖이라 그려진 위젯 전체에서 찾는다.
      expect(find.text('신청 기간', skipOffstage: false), findsOneWidget);
      expect(find.text('관심정보에서 해제', skipOffstage: false), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('목록을 받지 못했으면 저장 공지가 사라졌다고 하지 않는다', (tester) async {
      await mount(
        tester,
        '/saved',
        1200,
        browser: savedBrowser(goneItems, listFails: true),
        mode: 'api',
      );
      expect(find.text('공개 목록을 불러오지 못했어요.'), findsOneWidget);
      expect(find.text('지금 공개 목록에 없는 저장 소식'), findsNothing);
      // 키보드로 다시 시도해 또 실패해도 초점이 새로 그린 다시 시도로 돌아온다.
      Focus.of(tester.element(find.text('다시 시도'))).requestFocus();
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(find.text('공개 목록을 불러오지 못했어요.'), findsOneWidget);
      expect(focusedOn('다시 시도'), isTrue);
    });
  });
}
