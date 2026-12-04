// 상세 화면의 첨부 근거 표시(계약: contracts/citizen-attachment-evidence.md).
// 시험 자료 citizen-attachment-*.json은 계약 예시를 그대로 복사한 것이다(test/fixtures/README.md).
// 계약 예시에 없는 상태(첨부 7개, 긴 파일명, 공개 제한만, 첨부 0개)는 예시를 이 파일 안에서 고친 합성 자료다.
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/citizen_detail.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/nearby/data.dart';

import 'screens_test.dart' show mount;
import 'support.dart';

Map<String, dynamic> example(String name) =>
    fixture('citizen-attachment-$name.json');
Map<String, dynamic> legacy() => fixture('citizen-detail-response.json');
Map<String, dynamic> noticeOf(Map<String, dynamic> response) =>
    (response['data'] as Map)['notice'] as Map<String, dynamic>;

Notice toNotice(Map<String, dynamic> response, {Map<String, dynamic>? place}) =>
    Notice.fromCitizen(
      Map<String, dynamic>.from(noticeOf(response)),
      sources: (response['data'] as Map)['sources'] as List,
      snapshot: response['snapshot_id'] as String,
      synthetic: (response['data'] as Map)['data_kind'] == 'synthetic',
      place: place,
    );
CitizenDetail model(Map<String, dynamic> response) =>
    CitizenDetail(toNotice(response).api!);

/// 계약 예시에 없는 첨부를 더한 합성 항목(스케치의 합성 변형과 같다).
Map<String, dynamic> extra(
  Map<String, dynamic> response,
  int position,
  String name,
  String role,
  String read, [
  String? reason,
]) => {
  'parent_document_version_id': (noticeOf(response)['attachments'] as List)
      .first['parent_document_version_id'],
  'position': position,
  'file_name': name,
  'official_url': null,
  'file_sha256': null,
  'document_version_id': read == 'read' ? 'synthetic-$position' : null,
  'role': role,
  'read_status': read,
  'disclosure': 'public',
  'status_reason': reason,
};

/// 서식 예시에 첨부 4개를 더해 7개로 만든다(모두 확인한 서식 3개·참고 자료 1개, 받지 못한 파일 1개).
Map<String, dynamic> sevenAttachments() {
  final response = example('forms');
  (noticeOf(response)['attachments'] as List).addAll([
    extra(response, 4, '위임장.hwp', 'form', 'read'),
    extra(response, 5, '작품설명서 서식.hwpx', 'form', 'read'),
    extra(response, 6, '행사장 약도.jpg', 'other', 'read'),
    extra(
      response,
      7,
      '지난해 수상작 목록.pdf',
      'unknown',
      'unread',
      '공식 서버가 자동 요청을 거부해 파일을 받지 못했습니다.',
    ),
  ]);
  return response;
}

final longName =
    '${('2026년 합성 사진 공모 참가 안내 및 유의 사항 ' * 12).substring(0, 251)}.pdf';

Future<({AppState state, FakeBrowser browser})> openDetail(
  WidgetTester tester,
  Map<String, dynamic> response,
  double width, {
  double scale = 1,
}) async {
  // 같은 시험에서 다시 열 때 앞 화면의 상태(받아 둔 상세)가 남지 않게 비운다.
  await tester.pumpWidget(const SizedBox());
  final fallback = FakeBrowser();
  final browser = FakeBrowser()
    ..responder = (url, method, body) async =>
        url.contains('/citizen/notices/') &&
            !url.contains('/places') &&
            !url.contains('/changes')
        ? HttpResult(200, jsonEncode(response))
        : fallback.request(url, method: method, body: body);
  final state = await mount(
    tester,
    '/detail?id=${noticeOf(response)['event_id']}&snapshot_id=${response['snapshot_id']}',
    width,
    scale: scale,
    browser: browser,
    mode: 'api',
  );
  // 화면 전체가 한 번에 보이게 높여서, 누르기와 화면 읽기 순서 확인에 스크롤이 끼어들지 않게 한다.
  tester.view.physicalSize = Size(width, 12000);
  await tester.pumpAndSettle();
  return (state: state, browser: browser);
}

/// 이동한 대상(근거 문장·첨부 머리)의 강조 바탕.
Finder highlighted() => find.byWidgetPredicate(
  (w) =>
      w is AnimatedContainer &&
      w.decoration is BoxDecoration &&
      (w.decoration as BoxDecoration).color == Palette.soft,
);
Finder icon(String name) =>
    find.byWidgetPredicate((w) => w is UiIcon && w.name == name);
Finder semantic(String label) => find.byWidgetPredicate(
  (w) => w is Semantics && w.properties.label == label,
);
double top(WidgetTester tester, Finder finder) => tester.getTopLeft(finder).dy;

/// '한눈에 보기' 요약 카드 안에서만 찾는다(같은 글자가 '달라진 내용'에도 나올 수 있다).
Finder inSummary(Finder finder) => find.descendant(
  of: find
      .ancestor(of: find.text('한눈에 보기'), matching: find.byType(Column))
      .first,
  matching: finder,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('새 선택 키를 읽는 모델', () {
    test('키가 없거나 null이면 기존 공개본과 줄·번호·문구가 같다', () {
      final base = model(legacy());
      Map<String, dynamic> withKeys(Map<String, dynamic> keys) {
        final response = legacy();
        noticeOf(response).addAll(keys);
        return response;
      }

      final cases = {
        '키 생략': legacy(),
        'attachments=null': withKeys({'attachments': null}),
        '둘 다 null': withKeys({'attachments': null, 'other_periods': null}),
        '둘 다 빈 배열': withKeys({
          'attachments': <dynamic>[],
          'other_periods': <dynamic>[],
        }),
      };
      for (final entry in cases.entries) {
        final d = model(entry.value), n = toNotice(entry.value);
        final reason = entry.key;
        expect(d.rows.map((r) => r.label), [
          '신청 기간',
          '진행 일정',
          '장소',
          '대상',
        ], reason: reason);
        expect(d.rows.map((r) => r.lines), base.rows.map((r) => r.lines));
        expect(
          d.rows.any((r) => r.purpose != null || r.checkNote != null),
          isFalse,
        );
        expect(d.missing, base.missing, reason: reason);
        expect(d.number, base.number, reason: reason);
        // 꼬리표·문서별 묶음·첨부 머리는 첨부가 하나라도 있어야 켜진다.
        expect(d.grouped, isFalse, reason: reason);
        expect(d.tails, isEmpty, reason: reason);
        expect(d.groups.single.heading, isNull, reason: reason);
        expect(d.folded, isEmpty, reason: reason);
        // 목록·저장 카드·쇼츠가 쓰는 값은 새 키와 상관없이 그대로다.
        expect(n.applicationText, '2026-11-20~2026-11-25', reason: reason);
        expect(n.scheduleText, '2026-12-01~2026-12-02', reason: reason);
        expect(n.costLabel, '확인한 자료에 비용 미기재', reason: reason);
        expect(n.place, '가상시민센터', reason: reason);
        expect(n.lastDate, DateTime.utc(2026, 12, 2), reason: reason);
      }
      // 생략·null은 '첨부를 확인하지 않음', 빈 배열은 '첨부가 없음을 확인함'이다.
      for (final key in ['키 생략', 'attachments=null', '둘 다 null']) {
        expect(model(cases[key]!).attachments, isNull, reason: key);
        expect(model(cases[key]!).summary('cost'), isNull, reason: key);
      }
      final none = model(cases['둘 다 빈 배열']!);
      expect(none.attachments, isEmpty);
      expect(none.summary('cost'), '확인한 자료에 미기재');
    });

    test('미기재 문구는 첨부 상태로 세 갈래를 고르고 비용을 무료로 채우지 않는다', () {
      const field = {'value': null, 'knowledge': 'not_stated'};
      const read = {'read_status': 'read', 'disclosure': 'public'};
      // 첨부를 확인하지 않은 기존 공개본: 지금 문구 그대로.
      expect(citizenFactText(field), '확인한 자료에 미기재');
      expect(
        citizenFactText(field, notStated: '확인한 자료에 비용 미기재', attachments: null),
        '확인한 자료에 비용 미기재',
      );
      // 첨부가 없거나 모두 확인함.
      expect(citizenFactText(field, attachments: const []), '확인한 자료에 미기재');
      expect(citizenFactText(field, attachments: const [read]), '확인한 자료에 미기재');
      // 다 확인하지 못했거나 공개하지 않는 첨부가 있음.
      for (final other in const [
        {'read_status': 'partial', 'disclosure': 'public'},
        {'read_status': 'failed', 'disclosure': 'public'},
        {'read_status': 'unread', 'disclosure': 'public'},
        {'read_status': 'read', 'disclosure': 'restricted'},
        // 형식이 틀린 항목은 확인하지 못한 것으로 본다.
        {'read_status': 'read'},
        '첨부',
      ]) {
        expect(
          citizenFactText(field, attachments: [read, other]),
          '첨부파일 확인 필요',
          reason: '$other',
        );
      }
      // 계약 예시의 비용(검증기 missing_text와 같은 기대값).
      for (final (name, text) in const [
        ('namphung', '확인한 자료에 미기재'),
        ('forms', '확인한 자료에 미기재'),
        ('conflict', '확인한 자료에 미기재'),
        ('partial', '첨부파일 확인 필요'),
      ]) {
        expect(model(example(name)).summary('cost'), text, reason: name);
      }
      // 값이 있는 사실은 첨부 상태와 상관없다.
      expect(
        citizenFactText(const {
          'value': '20명',
          'knowledge': 'known',
        }, attachments: const []),
        '20명',
      );
    });

    test('근거 위치는 계약의 표기대로 만든다', () {
      Map<String, dynamic> locator(String kind, [Map<String, dynamic>? more]) =>
          {
            'kind': kind,
            'item': null,
            'page': null,
            'table': null,
            'row': null,
            'column': null,
            'image': null,
            ...?more,
          };
      expect(locatorText(locator('text', {'item': '4'})), '4항');
      expect(locatorText(locator('text', {'item': '1', 'page': 1})), '1쪽 1항');
      expect(
        locatorText(
          locator('table_cell', {'page': 1, 'table': 1, 'row': 2, 'column': 2}),
        ),
        '1쪽 표1 2행 2열',
      );
      expect(locatorText(locator('image', {'image': 1})), '그림 1');
      expect(locatorText(locator('text', {'item': '가'})), '가항');
      // 위치가 없거나 형식이 틀리면 지어내지 않는다.
      expect(locatorText(null), '');
      expect(locatorText(locator('table_cell', {'table': 1})), '');
      expect(locatorText(locator('text', {'page': 2})), '2쪽');
    });

    test('남풍저수지: 용도·제출처·그 밖의 기간·꼬리표·문서별 묶음', () {
      final d = model(example('namphung'));
      expect(d.rows.map((r) => (r.label, r.purpose)), [
        ('신청 기간', '열람 및 의견서 제출 기간'),
        ('적용 지역', '사용허가 대상 시설 위치'),
        ('제출처', '열람 및 의견서 제출 장소'),
        ('대상', null),
        ('신청 방법', null),
        ('준비사항', null),
        ('그 밖의 기간', '시설 사용 기간'),
      ]);
      expect(d.rows.last.other, isTrue);
      expect(d.rows[1].checkNote, startsWith('첨부 삽입 도면 제목은'));
      expect(d.attention, isEmpty);
      // 예시의 sources는 첨부 문서가 먼저지만, 묶음은 본문 → 첨부 순서이고 번호도 그 순서다.
      expect(d.groups.map((g) => (g.heading, g.attachment?.fileName)), [
        ('공지 본문', null),
        (null, '주민공고문(남풍저수지).hwpx'),
      ]);
      expect(d.groups.map((g) => g.ids.length), [1, 6]);
      expect(d.number.values, [1, 2, 3, 4, 5, 6, 7]);
      expect(
        [for (final id in d.number.keys) d.tails[id]],
        ['본문', '첨부 2항', '첨부 3항', '첨부 4항', '첨부 5항', '첨부 6항', '첨부 그림 1'],
      );
      expect(d.usedBy['att1-item5'], ['제출처']);
      expect(d.usedBy['att1-item3'], ['시설 사용 기간']);
      expect(d.bodies.single['title'], noticeOf(example('namphung'))['title']);
    });

    test('일부 확인: 확인이 필요한 첨부 네 개와 표 칸 위치', () {
      final d = model(example('partial'));
      expect(d.attachments, hasLength(4));
      expect(d.attention, hasLength(4));
      expect(d.attachments!.last.fileName, isNull);
      expect(d.attachments!.last.restricted, isTrue);
      // 근거가 실린 첨부가 하나뿐이면 꼬리표에 첨부 순번을 붙이지 않는다.
      expect(d.tails['att1-table1'], '첨부 1쪽 표1 2행 2열');
      expect(d.tails['body'], '본문');
    });

    test('서식: 장소와 방문 접수처를 나누고 서식의 근거는 문장으로 만들지 않는다', () {
      final d = model(example('forms'));
      final places = d.rows.where((r) => r.place).toList();
      expect(places.map((r) => r.label), ['장소', '방문 접수처']);
      expect(places.map((r) => r.lines), [
        ['합성문화센터'],
        ['합성문화센터 1층 안내실'],
      ]);
      // 줄마다 근거 단추는 그 쌍의 근거만 쓴다.
      expect(places.map((r) => r.evidenceIds), [
        ['att1-item3'],
        ['att1-item2'],
      ]);
      // 줄이 둘 이상이면 어느 줄의 용도인지 계약에 없어 붙이지 않는다.
      expect(places.every((r) => r.purpose == null), isTrue);
      expect(d.groups.map((g) => (g.attachment?.role, g.ids.length)), [
        (null, 1),
        ('notice', 3),
        ('form', 0),
        ('form', 0),
      ]);
      expect(d.number.keys, isNot(contains('att2-title')));
      expect(d.usedBy['att1-item2'], ['방문 접수처', '신청 방법']);
      expect(placeLabel(noticeOf(example('forms'))['locations']), isNull);
      expect(placeLabel(noticeOf(example('namphung'))['locations']), '제출처');
      expect(placeLabel(noticeOf(legacy())['locations']), isNull);
    });

    test('충돌: 정정 공고 본문과 두 첨부의 근거를 문서 순서대로 묶는다', () {
      final d = model(example('conflict'));
      expect(d.groups.map((g) => g.heading ?? g.attachment!.fileName), [
        '공지 본문',
        '공고문.hwpx',
        '정정 공고 본문',
        '정정공고문.hwpx',
      ]);
      expect(d.rows.first.ambiguous, isTrue);
      expect(d.rows.first.lines, isEmpty);
      expect(d.tails, {
        'orig-body': '본문',
        'orig-att1-item4': '첨부 1의 1쪽 4항',
        'corr-body': '정정 공고',
        'corr-att1-item4': '첨부 2의 1쪽 4항',
      });
      expect(d.bodies, hasLength(2));
    });

    test('첨부 5개 이상이면 모두 확인했고 근거로 쓰이지 않은 첨부만 접는다', () {
      final d = model(sevenAttachments());
      expect(d.attachments, hasLength(7));
      expect(d.folded.map((a) => a.fileName), [
        '참가신청서.hwpx',
        '개인정보동의서.hwp',
        '위임장.hwp',
        '작품설명서 서식.hwpx',
        '행사장 약도.jpg',
      ]);
      // 근거가 실린 첨부와 확인이 필요한 첨부는 접지 않는다(이동 단추의 목적지가 접힌 안쪽에 없다).
      expect(d.attention.single.fileName, '지난해 수상작 목록.pdf');
      expect(d.folded, isNot(contains(d.attention.single)));
      // 4개 이하는 접지 않는다.
      expect(model(example('forms')).folded, isEmpty);
      expect(model(example('partial')).folded, isEmpty);
    });

    test('형식이 틀린 새 키는 추정하지 않고 기존 줄로 둔다', () {
      final response = example('forms');
      (noticeOf(response)['locations'] as Map)['place_purposes'] = [
        {'value': '합성문화센터'},
      ];
      noticeOf(response)['other_periods'] = '2031년';
      noticeOf(response)['attachments'] = ['첨부', null];
      final d = model(response);
      expect(d.rows.where((r) => r.place), isEmpty);
      expect(d.rows.where((r) => r.label == '장소').single.lines, [
        '합성문화센터',
        '합성문화센터 1층 안내실',
      ]);
      expect(d.rows.any((r) => r.other), isFalse);
      // 읽지 못한 첨부 항목은 확인하지 못한 비공개 첨부로 다뤄 이름·링크를 만들지 않는다.
      expect(d.attention, hasLength(2));
      expect(d.attachments!.every((a) => a.fileName == null), isTrue);
      expect(d.summary('cost'), '첨부파일 확인 필요');
      // 출처에 없는 문서의 근거도 버리지 않는다.
      expect(d.number, hasLength(noticeOf(response)['evidence'].length));
    });

    test('제출처·방문 접수처는 지도 핀으로 만들지 않는다', () {
      Map<String, dynamic> places(List<String> labels) => {
        'scope': 'places',
        'districts': ['보개면'],
        'places': [
          for (final (index, label) in labels.indexed)
            {
              'place_id': 'p$index',
              'location_text': label,
              'latitude': 37.0,
              'longitude': 127.2,
              'region_name': '보개면',
            },
        ],
      };
      // 서버가 미처 빼지 못해 응답에 남아 있어도 제출처는 핀이 되지 않는다.
      final namphung = toNotice(
        example('namphung'),
        place: places(['안성시청 제1별관 2층 건설관리과']),
      );
      expect(namphung.places, isEmpty);
      expect(NearbyFeed.fromNotices([namphung]).items, isEmpty);
      // 적용 지역(보개면)은 그대로 동네 필터에 쓴다.
      expect(namphung.inDistrict('보개면'), isTrue);
      final forms = toNotice(
        example('forms'),
        place: places(['합성문화센터', '합성문화센터 1층 안내실']),
      );
      expect(forms.places.map((p) => p.label), ['합성문화센터']);
      // 장소 쌍이 없는 기존 공개본은 지금처럼 모든 장소를 쓴다.
      expect(
        toNotice(legacy(), place: places(['가상시민센터'])).places,
        hasLength(1),
      );
    });
  });

  group('상세 화면', () {
    testWidgets('남풍저수지: 용도·제출처·꼬리표·첨부 머리를 보이고 근거 단추가 그 문장으로 간다', (
      tester,
    ) async {
      final opened = await openDetail(tester, example('namphung'), 390);
      // 요약: 용도는 값 위 작은 줄, 장소 대신 제출처, 첨부 줄과 2031년 날짜는 없다.
      expect(find.text('열람 및 의견서 제출 기간'), findsOneWidget);
      expect(find.text('제출처'), findsOneWidget);
      expect(find.text('장소'), findsNothing);
      expect(find.text('첨부'), findsNothing);
      expect(inSummary(find.text('확인한 자료에 미기재')), findsNWidgets(2));
      expect(inSummary(find.textContaining('2031')), findsNothing);
      // 사실 줄: 이름 뒤 용도, 확인 필요 메모, 출처 꼬리표, 맨 아래 그 밖의 기간.
      expect(find.text('신청 기간 · 열람 및 의견서 제출 기간'), findsOneWidget);
      expect(find.text('제출처 · 열람 및 의견서 제출 장소'), findsOneWidget);
      expect(
        find.text("확인 필요 · 첨부 삽입 도면 제목은 '남풍리 산15-4 일원'으로 지번 표기가 달라 확인이 필요합니다."),
        findsOneWidget,
      );
      expect(find.text('근거 1 · 본문'), findsNWidgets(5));
      expect(find.text('근거 4 · 첨부 4항'), findsOneWidget);
      expect(find.text('근거 7 · 첨부 그림 1'), findsOneWidget);
      expect(find.text('그 밖의 기간 · 시설 사용 기간'), findsOneWidget);
      expect(find.text('신청·진행 일정과는 다른 기간이에요.'), findsOneWidget);
      // 2031년은 사실 줄과 근거 문장에만 있다(요약에는 없다).
      expect(find.text('사용개시일로부터 2031년 12월 31일까지'), findsNWidgets(2));
      final facts = [
        '신청 기간 · 열람 및 의견서 제출 기간',
        '준비사항',
        '그 밖의 기간 · 시설 사용 기간',
      ].map((t) => top(tester, find.text(t))).toList();
      expect(facts, orderedEquals([...facts]..sort()));
      // 미기재 둘째 갈래: 모두 확인했으므로 첨부 안내 줄이 없다.
      expect(find.text('확인한 자료에 기재되지 않은 항목'), findsOneWidget);
      expect(find.text('원문에 첨부파일이 있다면 함께 확인해 주세요.'), findsNothing);
      expect(find.textContaining('무료'), findsNothing);
      // 원문 근거: 본문 1문장, 첨부 머리 아래 6문장. 첨부가 하나면 순번을 붙이지 않는다.
      expect(
        find.text('공지 본문과 첨부 1개에서 가져온 문장이에요. 사실 옆 근거를 누르면 해당 문장으로 이동해요.'),
        findsOneWidget,
      );
      expect(find.text('공지 본문'), findsOneWidget);
      expect(find.text('첨부  주민공고문(남풍저수지).hwpx'), findsOneWidget);
      expect(find.text('2026.12.05 확인했어요 · 공고문'), findsOneWidget);
      expect(icon('check'), findsOneWidget);
      for (final where in ['2항', '3항', '4항', '5항', '6항', '그림 1']) {
        expect(find.text(where), findsOneWidget, reason: where);
      }
      expect(find.text('제출처의 근거'), findsOneWidget);
      expect(find.text('시설 사용 기간의 근거'), findsOneWidget);
      // 첨부 문서는 첨부 머리로 옮겼으므로 출처 카드는 본문 문서 한 장이다.
      expect(find.text('게시일'), findsOneWidget);
      // 달라진 내용도 같은 이름(제출처)으로 부른다.
      expect(find.textContaining('제출처 · 2026.12.05'), findsOneWidget);
      // 근거 단추를 누르면 그 첨부 문장이 강조된다.
      expect(highlighted(), findsNothing);
      await tester.tap(find.text('근거 4 · 첨부 4항'));
      await tester.pump(const Duration(milliseconds: 400));
      expect(
        find.descendant(of: highlighted(), matching: find.text('4항')),
        findsOneWidget,
      );
      await tester.pump(const Duration(seconds: 2));
      expect(highlighted(), findsNothing);
      // 내려받기 주소가 없는 첨부는 부모 공고의 상세를 새 탭으로 연다.
      await tester.tap(find.text('원문 공고에서 보기'));
      await tester.pump();
      expect(opened.browser.openedUrls, [
        'https://www.anseong.go.kr/portal/saeol/gosiView.do?notAncmtMgtNo=75381&mId=0501040000',
      ]);
      await tester.pump(const Duration(seconds: 5));
      expect(tester.takeException(), isNull);
    });

    testWidgets('화면 읽기 이름과 순서: 요약 → 사실·근거 단추 → 첨부 머리 → 근거 문장', (tester) async {
      final handle = tester.ensureSemantics();
      await openDetail(tester, example('namphung'), 390);
      // 근거 단추는 나온 곳을, 근거 문장은 파일명과 위치를, 열기 단추는 파일명을 함께 들려준다.
      expect(find.bySemanticsLabel('근거 4 보기, 첨부 4항'), findsOneWidget);
      expect(find.bySemanticsLabel('근거 1 보기, 본문'), findsNWidgets(5));
      expect(semantic('근거 4, 첨부 주민공고문(남풍저수지).hwpx 4항'), findsOneWidget);
      expect(semantic('근거 7, 첨부 주민공고문(남풍저수지).hwpx 그림 1'), findsOneWidget);
      expect(semantic('근거 1'), findsOneWidget);
      expect(
        find.bySemanticsLabel('주민공고문(남풍저수지).hwpx 원문 공고에서 보기'),
        findsOneWidget,
      );
      final labels = tester.semantics
          .simulatedAccessibilityTraversal()
          .map((node) => '${node.label} ${node.value}')
          .toList();
      int at(String text) {
        final index = labels.indexWhere((l) => l.contains(text));
        expect(index, isNonNegative, reason: text);
        return index;
      }

      final order = [
        // 요약의 용도는 이름과 함께 한 번에 읽는다.
        at('신청 기간 · 열람 및 의견서 제출 기간'),
        at('제출처 · 열람 및 의견서 제출 장소'),
        at('공지에서 확인한 내용'),
        at('근거 1 보기, 본문'),
        at('근거 4 보기, 첨부 4항'),
        at('그 밖의 기간 · 시설 사용 기간'),
        at('확인한 자료에 기재되지 않은 항목'),
        at('원문 근거'),
        at('공지 본문'),
        at('첨부, 주민공고문(남풍저수지).hwpx, 공고문, 2026.12.05 확인했어요'),
        at('주민공고문(남풍저수지).hwpx 원문 공고에서 보기'),
        at('근거 4, 첨부 주민공고문(남풍저수지).hwpx 4항'),
        at('공개 이력'),
      ];
      expect(order, orderedEquals([...order]..sort()));
      // 요약의 용도 줄을 따로 한 번 더 읽지 않는다.
      expect(labels.where((l) => l.trim() == '열람 및 의견서 제출 기간'), isEmpty);
      handle.dispose();
    });

    testWidgets('일부 확인: 첨부 상태를 아이콘과 글자로 나누고 확인이 필요한 첨부로 옮겨 간다', (tester) async {
      final handle = tester.ensureSemantics();
      await openDetail(tester, example('partial'), 390);
      // 요약: 미기재 셋째 갈래와 그때만 생기는 첨부 줄.
      expect(find.text('첨부파일 확인 필요'), findsNWidgets(2));
      expect(find.text('확인한 자료에 미기재'), findsNothing);
      expect(find.text('첨부'), findsOneWidget);
      final jump = find.ancestor(
        of: find.text('4개 모두 확인 필요'),
        matching: find.byType(Pressable),
      );
      expect(tester.getSize(jump).height, greaterThanOrEqualTo(44));
      expect(
        find.bySemanticsLabel('첨부 4개 모두 확인 필요, 확인이 필요한 첨부로 이동'),
        findsOneWidget,
      );
      // 키보드 순서: 요약의 첨부 줄 다음이 저장이다.
      Focus.of(tester.element(find.text('4개 모두 확인 필요'))).requestFocus();
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.pump();
      final focused = FocusManager.instance.primaryFocus!.context!;
      expect(
        focused.findAncestorWidgetOfExactType<SaveButton>(),
        isNotNull,
        reason: '첨부 줄 다음 초점',
      );
      // 미기재 상자.
      expect(find.text('첨부파일 확인이 필요한 항목'), findsOneWidget);
      expect(find.text('확인한 자료에 기재되지 않은 항목'), findsNothing);
      expect(find.text('원문에 첨부파일이 있다면 함께 확인해 주세요.'), findsNothing);
      expect(find.textContaining('무료'), findsNothing);
      // 첨부 넷이 서로 다른 아이콘과 글자로 보인다(색만으로 구분하지 않는다).
      for (final (name, text) in const [
        ('partial', '2026.12.04 일부만 확인했어요 · 공고문'),
        ('close', '열지 못했어요'),
        ('clock', '아직 확인하지 못했어요'),
        ('lock', '내용을 공개하지 않아요 · 기타 자료'),
      ]) {
        expect(icon(name), findsOneWidget, reason: name);
        expect(find.text(text), findsOneWidget, reason: text);
      }
      expect(find.text('첨부 1  안내문(스캔).pdf'), findsOneWidget);
      expect(find.text('2쪽 스캔이 흐려 제4항 이후를 읽을 수 없습니다.'), findsOneWidget);
      // 파일명이 없으면 이름을 만들지 않고, 공개하지 않는 첨부에는 여는 단추가 없다.
      expect(find.text('첨부 4  공개하지 않는 첨부'), findsOneWidget);
      expect(find.text('파일 열기'), findsNWidgets(3));
      expect(find.text('원문 공고에서 보기'), findsNothing);
      expect(
        semantic('첨부 2, 참가신청서.hwp, 열지 못했어요'),
        findsOneWidget,
        reason: '첨부 머리의 화면 읽기 이름',
      );
      expect(semantic('첨부 4, 공개하지 않는 첨부, 기타 자료, 내용을 공개하지 않아요'), findsOneWidget);
      expect(find.bySemanticsLabel('참가신청서.hwp 파일 열기'), findsOneWidget);
      // 표 칸 근거.
      expect(find.text('근거 5 · 첨부 1쪽 표1 2행 2열'), findsOneWidget);
      expect(find.text('1쪽 표1 2행 2열'), findsOneWidget);
      // 요약의 첨부 줄과 미기재 상자의 단추는 같은 곳(첫 해당 첨부 머리)으로 가서 강조한다.
      for (final text in ['4개 모두 확인 필요', '확인이 필요한 첨부 4개 보기']) {
        expect(highlighted(), findsNothing);
        await tester.tap(find.text(text));
        await tester.pump(const Duration(milliseconds: 400));
        final target = find.ancestor(
          of: find.text('첨부 1  안내문(스캔).pdf'),
          matching: find.byType(Stack),
        );
        expect(
          find.descendant(of: target.first, matching: highlighted()),
          findsOneWidget,
          reason: text,
        );
        await tester.pump(const Duration(seconds: 2));
      }
      // 예시 주소는 새 탭 대신 기존 예시 안내로 간다.
      await tester.tap(find.text('파일 열기').first);
      await tester.pumpAndSettle();
      expect(find.text('예시 소식 안내'), findsOneWidget);
      expect(tester.takeException(), isNull);
      handle.dispose();
    });

    testWidgets('서식: 장소와 방문 접수처를 따로 두고 서식은 머리만 보인다', (tester) async {
      await openDetail(tester, example('forms'), 390);
      // 요약과 사실 줄에 한 번씩.
      expect(find.text('장소'), findsNWidgets(2));
      expect(find.text('방문 접수처'), findsNWidgets(2));
      expect(find.text('합성문화센터 1층 안내실'), findsNWidgets(2));
      expect(find.text('근거 3 · 첨부 1쪽 2항'), findsNWidgets(2));
      expect(find.text('방문 접수처 · 신청 방법의 근거'), findsOneWidget);
      // 서식의 제목은 근거 문장으로 나오지 않는다.
      expect(find.text('참가 신청서'), findsNothing);
      expect(find.text('개인정보 수집·이용 동의서'), findsNothing);
      expect(find.text('첨부 2  참가신청서.hwpx'), findsOneWidget);
      expect(find.text('2026.12.04 확인했어요 · 서식'), findsNWidgets(2));
      expect(find.text('파일 열기'), findsNWidgets(2));
      expect(find.text('원문 공고에서 보기'), findsOneWidget);
      expect(find.text('확인한 자료에 기재되지 않은 항목'), findsOneWidget);
      expect(find.text('원문에 첨부파일이 있다면 함께 확인해 주세요.'), findsNothing);
      expect(find.textContaining('무료'), findsNothing);
      expect(find.text('게시일'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('충돌: 값은 비우고 서로 다른 원문 문장을 같은 모양으로 나란히 둔다', (tester) async {
      Finder card(String quote) => find.ancestor(
        of: find.text(quote),
        matching: find.byWidgetPredicate(
          (w) =>
              w is Container &&
              w.decoration is BoxDecoration &&
              (w.decoration as BoxDecoration).color == Palette.background &&
              (w.decoration as BoxDecoration).borderRadius ==
                  BorderRadius.circular(9),
        ),
      );
      const kept = '의견서 제출 기간: 2026. 12. 1. ~ 2026. 12. 12.';
      const corrected = '의견서 제출 기간을 2026. 12. 1. ~ 2026. 12. 19.로 정정합니다.';
      for (final width in [390.0, 1280.0]) {
        await openDetail(tester, example('conflict'), width);
        expect(
          find.text(
            '원문 확인 필요 · 정정 공고 본문은 12. 19.까지, 원 공고 첨부와 정정 공고 첨부 제4항은 12. 12.까지로 서로 달라 확인이 필요합니다.',
          ),
          findsOneWidget,
        );
        expect(semantic('서로 다른 원문 문장 2가지'), findsOneWidget);
        // 같은 문장은 한 카드로 묶고 근거 단추 셋을 2개·1개로 나눈다.
        final same = card(kept), other = card(corrected);
        expect(same, findsOneWidget);
        expect(other, findsOneWidget);
        for (final (chip, home) in [
          ('근거 2 · 첨부 1의 1쪽 4항', same),
          ('근거 4 · 첨부 2의 1쪽 4항', same),
          ('근거 3 · 정정 공고', other),
        ]) {
          expect(find.text(chip), findsOneWidget, reason: chip);
          expect(
            find.descendant(of: home, matching: find.text(chip)),
            findsOneWidget,
            reason: chip,
          );
        }
        final a = tester.getRect(same), b = tester.getRect(other);
        if (width < 760) {
          // 좁은 화면은 위아래.
          expect(a.left, b.left);
          expect(a.width, b.width);
          expect(b.top, greaterThan(a.bottom));
        } else {
          // 넓은 화면은 좌우, 높이도 같다.
          expect(a.top, b.top);
          expect(a.size, b.size);
          expect(b.left, greaterThan(a.right));
        }
        // 문서 순서: 공지 본문 → 첨부 1 → 정정 공고 본문 → 첨부 2.
        final heads = [
          '공지 본문',
          '첨부 1  공고문.hwpx',
          '정정 공고 본문',
          '첨부 2  정정공고문.hwpx',
        ].map((t) => top(tester, find.text(t))).toList();
        expect(heads, orderedEquals([...heads]..sort()), reason: '$width');
        // 본문 문서가 둘이라 출처 카드도 둘이다(첨부 문서 카드는 없다).
        expect(find.text('게시일'), findsNWidgets(2));
        expect(tester.takeException(), isNull);
      }
    });

    testWidgets('기존 공개본은 꼬리표·첨부 머리 없이 지금 화면 그대로다', (tester) async {
      for (final keys in <Map<String, dynamic>>[
        {},
        {'attachments': null},
        {'attachments': null, 'other_periods': null},
      ]) {
        final response = legacy();
        noticeOf(response).addAll(keys);
        await openDetail(tester, response, 390);
        final reason = '$keys';
        expect(find.text('근거 1'), findsNWidgets(4), reason: reason);
        expect(find.textContaining('근거 1 ·'), findsNothing, reason: reason);
        expect(find.text('확인한 자료에 비용 미기재'), findsOneWidget, reason: reason);
        expect(find.text('확인한 자료에 기재되지 않은 항목'), findsOneWidget);
        expect(find.text('원문에 첨부파일이 있다면 함께 확인해 주세요.'), findsOneWidget);
        expect(
          find.text('위 내용을 가져온 공지 원문 문장이에요. 사실 옆 번호를 누르면 해당 문장으로 이동해요.'),
          findsOneWidget,
          reason: reason,
        );
        expect(find.text('공지 본문'), findsNothing, reason: reason);
        expect(find.textContaining('첨부  '), findsNothing, reason: reason);
        expect(find.text('첨부'), findsNothing, reason: reason);
        expect(find.textContaining('그 밖의 기간'), findsNothing);
      }
    });

    testWidgets('첨부 0개: 미기재 안내 줄만 빠지고 첨부가 없다고 알린다', (tester) async {
      final response = legacy();
      noticeOf(response)['attachments'] = <dynamic>[];
      await openDetail(tester, response, 390);
      expect(find.text('근거 1'), findsNWidgets(4));
      expect(find.text('확인한 자료에 기재되지 않은 항목'), findsOneWidget);
      expect(find.text('원문에 첨부파일이 있다면 함께 확인해 주세요.'), findsNothing);
      // 요약의 비용도 둘째 갈래 문구다.
      expect(find.text('확인한 자료에 미기재'), findsOneWidget);
      expect(find.text('확인한 자료에 비용 미기재'), findsNothing);
      expect(
        find.text(
          '위 내용을 가져온 공지 원문 문장이에요. 사실 옆 번호를 누르면 해당 문장으로 이동해요. 이 공지에는 첨부파일이 없어요.',
        ),
        findsOneWidget,
      );
      expect(find.text('첨부'), findsNothing);
    });

    testWidgets('공개하지 않는 첨부만 있으면 이름·열기 단추 없이 머리만 보인다', (tester) async {
      final response = legacy();
      noticeOf(response)['attachments'] = [
        {
          'parent_document_version_id':
              (noticeOf(response)['source_version_ids'] as List).first,
          'position': 1,
          'file_name': null,
          'official_url': null,
          'file_sha256': null,
          'document_version_id': null,
          'role': 'other',
          'read_status': 'read',
          'disclosure': 'restricted',
          'status_reason': '개인정보가 있어 파일명과 내용을 공개하지 않습니다.',
        },
      ];
      await openDetail(tester, response, 390);
      expect(find.text('1개 확인 필요'), findsOneWidget);
      expect(find.text('첨부파일 확인 필요'), findsOneWidget);
      expect(find.text('첨부파일 확인이 필요한 항목'), findsOneWidget);
      expect(find.text('확인이 필요한 첨부 1개 보기'), findsOneWidget);
      expect(find.text('첨부  공개하지 않는 첨부'), findsOneWidget);
      expect(find.text('내용을 공개하지 않아요 · 기타 자료'), findsOneWidget);
      expect(find.text('파일 열기'), findsNothing);
      expect(find.text('원문 공고에서 보기'), findsNothing);
      // 첨부가 있으면 근거 번호는 문서 안 순서다(제목 문장이 1, 사실에 쓰인 본문 문장이 2).
      expect(find.text('근거 2 · 본문'), findsNWidgets(4));
      expect(tester.takeException(), isNull);
    });

    testWidgets('첨부 7개: 가져온 내용이 없는 첨부만 접고 펼칠 수 있다', (tester) async {
      await openDetail(tester, sevenAttachments(), 390);
      expect(find.text('7개 중 1개 확인 필요'), findsOneWidget);
      expect(find.text('첨부 1  공모안내문.pdf'), findsOneWidget);
      expect(find.text('첨부 7  지난해 수상작 목록.pdf'), findsOneWidget);
      expect(find.text('첨부 2  참가신청서.hwpx'), findsNothing);
      expect(find.text('첨부 6  행사장 약도.jpg'), findsNothing);
      Semantics state(String text) => tester.widget<Semantics>(
        find
            .ancestor(
              of: find.text(text),
              matching: find.byWidgetPredicate(
                (w) => w is Semantics && w.properties.expanded != null,
              ),
            )
            .first,
      );
      expect(state('가져온 내용이 없는 첨부 5개 보기').properties.expanded, isFalse);
      await tester.tap(find.text('가져온 내용이 없는 첨부 5개 보기'));
      await tester.pumpAndSettle();
      expect(state('접기').properties.expanded, isTrue);
      // 순번은 접기와 상관없이 원래 번호다.
      for (final name in [
        '첨부 2  참가신청서.hwpx',
        '첨부 3  개인정보동의서.hwp',
        '첨부 4  위임장.hwp',
        '첨부 5  작품설명서 서식.hwpx',
        '첨부 6  행사장 약도.jpg',
      ]) {
        expect(find.text(name), findsOneWidget, reason: name);
      }
      await tester.tap(find.text('접기'));
      await tester.pumpAndSettle();
      expect(find.text('첨부 2  참가신청서.hwpx'), findsNothing);
      // 확인이 필요한 첨부는 접히지 않아 이동 단추가 늘 닿는다.
      await tester.tap(find.text('7개 중 1개 확인 필요'));
      await tester.pump(const Duration(milliseconds: 400));
      expect(highlighted(), findsOneWidget);
      await tester.pump(const Duration(seconds: 2));
      expect(tester.takeException(), isNull);
    });

    testWidgets('255자 파일명은 두 줄로 줄이고 단추로 모두 볼 수 있다', (tester) async {
      expect(longName, hasLength(255));
      final response = example('forms');
      (noticeOf(response)['attachments'] as List).first['file_name'] = longName;
      for (final scale in [1.0, 2.0]) {
        await openDetail(tester, response, 390, scale: scale);
        final name = find.text('첨부 1  $longName');
        expect(tester.widget<Text>(name).maxLines, 2);
        final clamped = tester.getSize(name).height;
        await tester.tap(find.text('이름 전체 보기'));
        await tester.pumpAndSettle();
        expect(tester.widget<Text>(name).maxLines, isNull);
        expect(tester.getSize(name).height, greaterThan(clamped));
        // 글자가 보통 크기면 열기 단추와 한 줄에 나란히 둔다.
        if (scale == 1) {
          expect(
            top(tester, find.text('이름 줄이기')),
            top(tester, find.text('파일 열기').first),
          );
        }
        // 가로로 넘치지 않는다.
        expect(tester.getRect(name).right, lessThanOrEqualTo(390));
        await tester.tap(find.text('이름 줄이기'));
        await tester.pumpAndSettle();
        expect(tester.widget<Text>(name).maxLines, 2);
        expect(tester.takeException(), isNull, reason: '글자 $scale배');
      }
      // 60자 이하 이름은 줄이지 않는다.
      await openDetail(tester, example('forms'), 390);
      expect(find.text('이름 전체 보기'), findsNothing);
    });

    testWidgets('글자 200%에서도 넘치거나 잘리지 않는다', (tester) async {
      for (final (name, width) in const [
        ('namphung', 390.0),
        ('partial', 390.0),
        ('forms', 390.0),
        ('conflict', 390.0),
        ('conflict', 1280.0),
        ('namphung', 320.0),
      ]) {
        await openDetail(tester, example(name), width, scale: 2);
        expect(tester.takeException(), isNull, reason: '$name $width');
        // 꼬리표 단추와 첨부 줄은 안에서 줄바꿈하고 화면 밖으로 나가지 않는다.
        final pressables = find.byWidgetPredicate(
          (w) =>
              w is Pressable &&
              (w.label?.startsWith(RegExp('근거 |첨부 ')) ?? false),
        );
        expect(pressables, findsWidgets);
        for (final chip in pressables.evaluate()) {
          final box = chip.renderObject! as RenderBox;
          final right = box.localToGlobal(Offset.zero).dx + box.size.width;
          expect(right, lessThanOrEqualTo(width), reason: '$name $width');
        }
      }
      // 세 글자 이름 '제출처'가 이름 칸을 꽉 채워도 값과 붙어 읽히지 않게 사이를 띄운다.
      await openDetail(tester, example('namphung'), 390, scale: 2);
      expect(
        tester.getTopLeft(inSummary(find.text('안성시청 제1별관 2층 건설관리과'))).dx -
            tester.getTopRight(find.text('제출처')).dx,
        greaterThanOrEqualTo(12),
      );
      // 장소 줄을 나누지 않은 카드(기존 공개본)는 띄우지 않는다.
      await openDetail(tester, legacy(), 390, scale: 2);
      expect(
        tester.getTopLeft(inSummary(find.text('가상시민센터'))).dx,
        tester.getTopRight(inSummary(find.text('장소'))).dx,
      );
      // 글자를 키우면 넓은 화면에서도 충돌 문장을 위아래로 쌓는다(24em 기준).
      await openDetail(tester, example('conflict'), 760, scale: 2);
      expect(tester.takeException(), isNull);
    });
  });
}
