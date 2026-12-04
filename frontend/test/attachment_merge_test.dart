// 첨부 근거 표시를 통합본(홈 일정표·쇼츠·지난 소식·변경 소식·뒤로 가기)에 합친 자리의 시험.
// 자료는 계약 예시(test/fixtures/citizen-attachment-*.json)와 그것을 이 파일 안에서 고친 합성 자료다.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/router.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/changes.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/features/shorts/page.dart';

import 'attachment_evidence_test.dart' show example, legacy, noticeOf, toNotice;
import 'changes_test.dart' show change, server;
import 'citizen_api_test.dart' show listNotice;
import 'screens_test.dart' show mount;
import 'support.dart';

const office = '안성시청 제1별관 2층 건설관리과';
const period2031 = '시설 사용 기간: 사용개시일로부터 2031년 12월 31일까지';

/// 계약대로 목록 응답의 공지에는 attachments가 없다.
Notice listed(Map<String, dynamic> detail) {
  final response = listFromDetail(detail);
  return Notice.fromCitizen(
    Map<String, dynamic>.from(
      ((response['data'] as Map)['notices'] as List).single as Map,
    ),
    sources: (response['data'] as Map)['sources'] as List,
    snapshot: response['snapshot_id'] as String,
    synthetic: false,
  );
}

/// 목록은 [detail]로 만든 한 건, 그 공지의 상세는 [detail], 나머지는 기본 응답.
FakeBrowser browserOf(Map<String, dynamic> detail, {FakeBrowser? rest}) {
  final fallback = rest ?? FakeBrowser();
  return FakeBrowser()
    ..responder = (url, method, body) async {
      if (url.endsWith('/citizen/notices'))
        return HttpResult(200, jsonEncode(listFromDetail(detail)));
      if (url.contains('/citizen/notices/') &&
          !url.contains('/places') &&
          !url.contains('/changes'))
        return HttpResult(200, jsonEncode(detail));
      return fallback.request(url, method: method, body: body);
    };
}

/// 정정 예시의 출처 순서를 뒤집는다(정정 공고의 첨부가 맨 앞). 백엔드는 출처를 문서 버전 ID 순으로 준다.
Map<String, dynamic> reversedSources() {
  final response = example('conflict');
  final data = response['data'] as Map;
  data['sources'] = (data['sources'] as List).reversed.toList();
  return response;
}

/// 남풍 예시의 '그 밖의 기간'이 [saved]였던 판(saved-rev)을 이력에 더한다.
Map<String, dynamic> namphungWithSaved(String saved) {
  final response = example('namphung');
  final data = response['data'] as Map;
  final before = jsonDecode(jsonEncode(data['notice'])) as Map<String, dynamic>
    ..['revision_id'] = 'saved-rev';
  ((before['other_periods'] as List).single as Map)['value'] = saved;
  ((data['history'] as Map)['entries'] as List).add({
    'kind': 'changed',
    'snapshot_id': response['snapshot_id'],
    'published_at': '2026-12-06T00:00:00Z',
    'action': 'publish',
    'before': {'notice': before, 'sources': data['sources']},
    'after': {'notice': data['notice'], 'sources': data['sources']},
  });
  return response;
}

AppRouter routerOf(WidgetTester tester) =>
    tester
            .widgetList<Router<dynamic>>(
              find.byWidgetPredicate((w) => w is Router<dynamic>),
            )
            .first
            .routerDelegate
        as AppRouter;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('장소 줄 이름(목록 카드·쇼츠)', () {
    test('제출처만 있는 공지는 쇼츠에 장소가 아니라 제출처로 나온다', () {
      final facts = shortsFacts(listed(example('namphung')));
      expect(facts, contains(('제출처', office)));
      expect(facts.map((f) => f.$1), isNot(contains('장소')));
    });

    test('행사장과 방문 접수처는 상세와 같은 이름으로 줄을 나눈다', () {
      expect(
        shortsFacts(listed(example('forms')))
            .where((f) => f.$1 != '신청 기간' && f.$1 != '진행 일정'),
        [('장소', '합성문화센터'), ('방문 접수처', '합성문화센터 1층 안내실')],
      );
      expect(
        shortsFacts(listed(example('partial'))),
        contains(('장소', '합성청소년센터 2층 강당')),
      );
    });

    test('place_purposes가 없는 기존 공개본은 지금처럼 장소 한 줄이다', () {
      Notice withPlaces(dynamic value) => Notice.fromCitizen(
        listNotice()
          ..['locations'] = {
            'value': value,
            'knowledge': 'known',
            'evidence_ids': [],
            'reason': null,
          },
        sources: const [],
        snapshot: 's',
        synthetic: true,
      );
      expect(shortsFacts(listed(legacy())), contains(('장소', '가상시민센터')));
      expect(
        shortsFacts(withPlaces(['시민회관', '안성맞춤랜드'])),
        contains(('장소', '시민회관 · 안성맞춤랜드')),
      );
      // 빈 값은 지금처럼 줄을 만들지 않는다.
      for (final empty in [<String>[], '  ', null])
        expect(
          shortsFacts(withPlaces(empty)).map((f) => f.$1),
          isNot(contains('장소')),
        );
    });

    test('검색 일치 이름도 용도를 따른다', () {
      expect(listed(example('namphung')).matchedFields('건설관리과'), ['제출처']);
      // 신청 방법 원문에도 안내실이 나온다.
      expect(listed(example('forms')).matchedFields('안내실'), [
        '방문 접수처',
        '신청 방법',
      ]);
      expect(listed(example('forms')).matchedFields('합성문화센터'), [
        '장소',
        '방문 접수처',
        '신청 방법',
      ]);
      expect(listed(legacy()).matchedFields('가상시민센터'), ['장소']);
    });

    testWidgets('쇼츠 화면과 검색 카드에 접수 창구가 장소로 보이지 않는다', (tester) async {
      final detail = example('namphung');
      final id = noticeOf(detail)['event_id'];
      await mount(
        tester,
        '/shorts?ids=$id',
        390,
        browser: browserOf(detail),
        mode: 'api',
      );
      tester.view.physicalSize = const Size(390, 1600);
      await tester.pumpAndSettle();
      expect(find.byType(NoticeShortsPage), findsOneWidget);
      expect(find.text('제출처'), findsOneWidget);
      expect(find.text(office), findsOneWidget);
      expect(find.text('장소'), findsNothing);
      // 그 밖의 기간(2031년)은 쇼츠에 싣지 않는다.
      expect(find.textContaining('2031'), findsNothing);

      await tester.pumpWidget(const SizedBox());
      await mount(
        tester,
        '/list?q=건설관리과&district=$citywide',
        390,
        browser: browserOf(detail),
        mode: 'api',
      );
      expect(find.byType(NoticeCard), findsOneWidget);
      expect(find.text('일치: 제출처'), findsOneWidget);
      expect(find.textContaining('일치: 장소'), findsNothing);
    });
  });

  group('장소 줄 이름(변경 소식)', () {
    test('저장한 뒤 바뀐 제출처는 장소가 아니라 제출처로 부른다', () {
      final response = example('namphung');
      final data = response['data'] as Map;
      final before =
          jsonDecode(jsonEncode(data['notice'])) as Map<String, dynamic>
            ..['revision_id'] = 'saved-rev';
      (before['locations'] as Map)['value'] = '안성시청 본관 1층';
      ((data['history'] as Map)['entries'] as List).add({
        'kind': 'changed',
        'snapshot_id': response['snapshot_id'],
        'published_at': '2026-12-06T00:00:00Z',
        'action': 'publish',
        'before': {'notice': before, 'sources': data['sources']},
        'after': {'notice': data['notice'], 'sources': data['sources']},
      });
      final api = Notice.fromCitizen(
        Map<String, dynamic>.from(noticeOf(response)),
        sources: data['sources'] as List,
        snapshot: response['snapshot_id'] as String,
        synthetic: false,
        history: Map<String, dynamic>.from(data['history'] as Map),
      ).api;
      expect(
        savedFactChanges(
          api,
          'saved-rev',
        )!.map((c) => (c.label, c.before, c.after)),
        [('제출처', '안성시청 본관 1층', office)],
      );
    });

    testWidgets('홈 달라진 소식도 지금 공지의 용도로 장소 변경을 부른다', (tester) async {
      final list = fixture('citizen-list-response.json');
      (((list['data'] as Map)['notices'] as List).single
          as Map)['locations'] = {
        'value': office,
        'knowledge': 'known',
        'evidence_ids': <String>[],
        'reason': null,
        'place_purposes': [
          {'value': office, 'code': 'submission', 'evidence_ids': <String>[]},
        ],
      };
      await mount(
        tester,
        '/home',
        1200,
        browser: server(
          [
            change(
              'changed',
              fields: [
                {'field': 'locations', 'before': '안성시청 본관 1층', 'after': office},
              ],
            ),
          ],
          override: (url) async => url.endsWith('/citizen/notices')
              ? HttpResult(200, jsonEncode(list))
              : null,
        ),
        mode: 'api',
      );
      expect(find.text('제출처: 안성시청 본관 1층'), findsOneWidget);
      expect(find.text('제출처: $office'), findsOneWidget);
      expect(find.textContaining('장소: '), findsNothing);
    });
  });

  group('그 밖의 기간의 변경', () {
    test('변경 줄은 백엔드 변경 피드와 같은 꼴이다', () {
      expect(otherPeriodLines(noticeOf(example('namphung'))['other_periods']), [
        period2031,
      ]);
      expect(
        otherPeriodLines([
          {
            'value': ['2027. 1. 4.', '2027. 2. 1.'],
            'knowledge': 'known',
            'purpose': '교육 기간',
          },
          // 확정한 값이 없는 기간은 줄을 만들지 않는다.
          {'value': null, 'knowledge': 'ambiguous', 'purpose': '공사 기간'},
          {'value': '  ', 'knowledge': 'known', 'purpose': '빈 기간'},
        ]),
        ['교육 기간: 2027. 1. 4., 2027. 2. 1.'],
      );
      for (final none in [null, <dynamic>[], 'x'])
        expect(otherPeriodLines(none), isEmpty);
    });

    testWidgets('홈 달라진 소식은 키 이름 대신 그 밖의 기간으로 부르고 이름을 겹쳐 쓰지 않는다', (
      tester,
    ) async {
      const after = '시설 사용 기간: 사용개시일로부터 2032년 12월 31일까지';
      await mount(
        tester,
        '/home',
        1200,
        browser: server([
          change(
            'changed',
            fields: [
              {
                'field': 'other_periods',
                'before': [period2031],
                'after': [after, '공사 기간: 2027. 3. 2. ~ 2027. 6. 30.'],
              },
            ],
          ),
        ]),
        mode: 'api',
      );
      expect(find.text('그 밖의 기간 · $period2031'), findsOneWidget);
      expect(
        find.text('그 밖의 기간 · $after · 공사 기간: 2027. 3. 2. ~ 2027. 6. 30.'),
        findsOneWidget,
      );
      expect(find.textContaining('other_periods'), findsNothing);
      expect(find.textContaining('그 밖의 기간: 시설 사용 기간'), findsNothing);
      // 화면 읽기에도 같은 글자로 들린다.
      expect(
        find.byWidgetPredicate(
          (w) =>
              w is Semantics &&
              (w.properties.label ?? '').startsWith(
                '변경 전 그 밖의 기간 · $period2031, 변경 후 그 밖의 기간 · 시설 사용 기간: ',
              ),
        ),
        findsOneWidget,
      );
    });

    testWidgets('홈 달라진 소식: 없던 기간이 생기면 앞은 안내 없음이다', (tester) async {
      await mount(
        tester,
        '/home',
        1200,
        browser: server([
          change(
            'changed',
            fields: [
              {
                'field': 'other_periods',
                'before': null,
                'after': [period2031],
              },
            ],
          ),
        ]),
        mode: 'api',
      );
      expect(find.text('그 밖의 기간: 안내 없음'), findsOneWidget);
      expect(find.text('그 밖의 기간 · $period2031'), findsOneWidget);
    });

    test('상세 달라진 내용에 그 밖의 기간의 전후가 나온다', () {
      final response = namphungWithSaved('사용개시일로부터 2030년 12월 31일까지');
      final changes = citizenDetailChanges((response['data'] as Map)['history'])
          .where((c) => c.label.startsWith('그 밖의 기간'))
          .toList();
      // 기존 공개본(키 없음) → 첨부를 확인한 공개본, 그리고 값이 바뀐 판.
      expect(changes.map((c) => (c.before, c.after)), [
        ('안내 없음', period2031),
        ('시설 사용 기간: 사용개시일로부터 2030년 12월 31일까지', period2031),
      ]);
      expect(changes.last.label, startsWith('그 밖의 기간 · 2026.12.06'));
      // 이름이 값 앞에 겹치지 않는다.
      for (final c in changes) {
        expect(c.before, isNot(contains('그 밖의 기간')));
        expect(c.after, isNot(contains('그 밖의 기간')));
      }
    });

    test('그 밖의 기간이 그대로면 변경 줄을 만들지 않는다', () {
      final response = namphungWithSaved('사용개시일로부터 2031년 12월 31일까지');
      expect(
        citizenDetailChanges((response['data'] as Map)['history'])
            .where((c) => c.label.startsWith('그 밖의 기간')),
        hasLength(1),
      );
      // 새 키가 없는 기존 공개본의 이력에는 줄이 생기지 않는다.
      expect(
        citizenDetailChanges((legacy()['data'] as Map)['history'])
            .where((c) => c.label.startsWith('그 밖의 기간')),
        isEmpty,
      );
    });

    testWidgets('관심정보 변경 소식도 같은 이름표로 저장할 때와 지금을 보인다', (tester) async {
      final detail = namphungWithSaved('사용개시일로부터 2030년 12월 31일까지');
      final id = noticeOf(detail)['event_id'] as String;
      final browser = browserOf(detail);
      browser.write(
        'yeogi-saved-v2-api',
        jsonEncode({
          'version': 2,
          'items': {
            id: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
          },
        }),
      );
      await mount(
        tester,
        '/saved?changed=1',
        1200,
        browser: browser,
        mode: 'api',
      );
      expect(find.text('그 밖의 기간'), findsOneWidget);
      expect(
        find.text('저장할 때  시설 사용 기간: 사용개시일로부터 2030년 12월 31일까지'),
        findsOneWidget,
      );
      expect(find.text('지금  $period2031'), findsOneWidget);
      expect(find.text('근거 “사용개시일로부터 2031년 12월 31일까지”'), findsNWidgets(2));
      expect(find.textContaining('other_periods'), findsNothing);
    });
  });

  group('기관명과 원문 보기 주소', () {
    test('첨부 문서가 출처 맨 앞에 와도 본문 문서에서 고른다', () {
      // 남풍 예시는 첨부 문서가 출처의 첫 항목이다.
      final response = example('namphung');
      final sources = (response['data'] as Map)['sources'] as List;
      (sources.first as Map)
        ..['publisher'] = '첨부 문서 기관'
        ..['official_url'] = 'https://www.anseong.go.kr/attachment';
      for (final n in [toNotice(response), listed(response)]) {
        expect(n.agency, '안성시');
        expect(
          sourceRefs(n).first['url'],
          'https://www.anseong.go.kr/portal/saeol/gosiView.do?notAncmtMgtNo=75381&mId=0501040000',
        );
        // 출처는 빠지지 않는다.
        expect(sourceRefs(n), hasLength(2));
      }
    });

    test('본문 문서가 여럿이면 원 공고가 먼저다', () {
      final response = reversedSources();
      // 뒤집은 응답의 첫 출처는 정정 공고의 첨부다.
      expect(
        (((response['data'] as Map)['sources'] as List).first
            as Map)['official_url'],
        'https://example.org/synthetic-attachment-correction',
      );
      for (final n in [toNotice(response), listed(response)])
        expect(
          sourceRefs(n).first['url'],
          'https://example.org/synthetic-attachment',
        );
    });

    test('첨부 문서가 없는 기존 공개본은 출처 순서가 그대로다', () {
      final response = legacy();
      final data = response['data'] as Map;
      final first = (data['sources'] as List).single as Map;
      // 정정 공고가 먼저 실린 기존 공개본(첨부·근거 위치 없음).
      const added = '20000000-0000-4000-8000-0000000000f2';
      data['sources'] = [
        {
          ...first,
          'document_id': '20000000-0000-4000-8000-0000000000f1',
          'document_version_id': added,
          'publisher': '정정 기관',
          'official_url': 'https://www.anseong.go.kr/correction',
        },
        first,
      ];
      final notice = noticeOf(response);
      (notice['source_version_ids'] as List).add(added);
      (notice['document_links'] as List)..add({
        'document_id': '20000000-0000-4000-8000-0000000000f1',
        'role': 'correction',
        'evidence_ids': <String>[],
      });
      for (final n in [toNotice(response), listed(response)]) {
        expect(n.agency, '정정 기관');
        expect(sourceRefs(n).map((s) => s['publisher']), [
          '정정 기관',
          first['publisher'],
        ]);
      }
      // 손대지 않은 예시도 그대로다.
      expect(toNotice(legacy()).agency, first['publisher']);
    });

    testWidgets('상세의 원문 보기가 본문 공고 주소를 연다', (tester) async {
      final response = example('namphung');
      final sources = (response['data'] as Map)['sources'] as List;
      (sources.first as Map)['official_url'] =
          'https://www.anseong.go.kr/attachment';
      final browser = browserOf(response);
      await mount(
        tester,
        '/detail?id=${noticeOf(response)['event_id']}&snapshot_id=${response['snapshot_id']}',
        390,
        browser: browser,
        mode: 'api',
      );
      await tester.tap(
        find.descendant(
          of: find.byType(DetailActions),
          matching: find.text('원문 보기'),
        ),
      );
      await tester.pump();
      expect(browser.openedUrls, [
        'https://www.anseong.go.kr/portal/saeol/gosiView.do?notAncmtMgtNo=75381&mId=0501040000',
      ]);
      await tester.pump(const Duration(seconds: 4));
    });
  });
}
