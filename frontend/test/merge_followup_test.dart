// 통합 확인에서 나온 지적(낮음)을 고친 자리의 시험. 브랜치 둘이 만나는 곳이라 한 파일에 모았다.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/maintenance.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/home/page.dart';
import 'package:yeogi_it/features/notices/detail_page.dart';
import 'package:yeogi_it/features/onboarding/page.dart';

import 'changes_test.dart'
    show detailWithSavedRevision, listWith, noticeId, savedBrowser;
import 'citizen_api_test.dart' show listNotice;
import 'navigation_test.dart' show barButton, focusedTag;
import 'past_toggle_test.dart' show button, cardTitles, pastBadges, pastBrowser;
import 'screens_test.dart' show mount, tapText;
import 'shorts_test.dart' show open, shortsBrowser;
import 'support.dart';

bool listUrl(String url) => url.endsWith('/citizen/notices');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('관심정보에서 연 상세에서 돌아온 초점', () {
    Future<void> back(WidgetTester tester) async {
      await tester.tap(barButton('뒤로'));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pumpAndSettle();
    }

    testWidgets('변경 소식 탭의 제목으로 연 상세에서 돌아오면 그 제목으로 초점이 온다', (tester) async {
      final browser = savedBrowser({
            noticeId: {
              'snapshot_id': 'old-snapshot',
              'revision_id': 'saved-rev',
            },
          }, detail: detailWithSavedRevision()),
          history = FakeHistory(tester);
      await mount(
        tester,
        '/saved?changed=1',
        390,
        browser: browser,
        mode: 'api',
        history: history,
      );
      history.attach(tester, browser);
      await tester.tap(find.text('합성 시민 공지 😀'));
      await tester.pumpAndSettle();
      expect(find.byType(NoticeDetailPage), findsOneWidget);
      await back(tester);
      expect(history.uri, '/saved?changed=1');
      expect(focusedTag(), 'card:$noticeId');
      // 초점을 받은 것은 변경 소식의 제목이다.
      expect(
        FocusManager.instance.primaryFocus!.context!
            .findAncestorWidgetOfExactType<Pressable>()!
            .label,
        '합성 시민 공지 😀, 상세 보기',
      );
    });

    testWidgets('최신 공개본에서 확인으로 연 상세에서 돌아오면 그 공지의 카드로 초점이 온다', (tester) async {
      const gone = '20000000-0000-4000-8000-0000000000aa';
      final browser = savedBrowser({
            gone: {
              'snapshot_id': 'old-snapshot',
              'revision_id': 'gone-rev',
              'title': '내려간 합성 공지',
            },
          }),
          history = FakeHistory(tester);
      final inner = browser.responder!;
      var lists = 0;
      browser.responder = (url, method, body) async {
        // 두 번째 목록부터 그 공지가 다시 공개된다.
        if (listUrl(url) && ++lists > 1)
          return HttpResult(200, jsonEncode(listWith([gone])));
        if (url.contains('/citizen/notices/$gone?'))
          return HttpResult(
            200,
            jsonEncode(fixture('citizen-detail-response.json'))
                .replaceAll(noticeId, gone),
          );
        return inner(url, method, body);
      };
      await mount(
        tester,
        '/saved',
        390,
        browser: browser,
        mode: 'api',
        history: history,
      );
      history.attach(tester, browser);
      await tapText(tester, '최신 공개본에서 확인');
      expect(find.byType(NoticeDetailPage), findsOneWidget);
      await back(tester);
      expect(history.uri, '/saved');
      // 돌아온 화면에서 그 공지는 '목록에 없는 저장 소식'이 아니라 카드다.
      expect(find.text('최신 공개본에서 확인'), findsNothing);
      expect(focusedTag(), 'card:$gone');
    });
  });

  group('지난 소식 보기', () {
    // 시험의 오늘은 2026-11-15다. '신청 끝난 모집'의 신청은 11-01~11-14다.
    final toggle = button('지난 소식 포함');

    testWidgets('지난 날짜의 마감 조회에서는 지난 소식 포함 토글로 그날 마감 공지를 본다', (tester) async {
      await mount(
        tester,
        '/list?due=2026-11-14&district=$citywide',
        1200,
        browser: pastBrowser(),
        mode: 'api',
      );
      expect(cardTitles(tester), isEmpty);
      expect(toggle, findsOneWidget);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(cardTitles(tester), ['신청 끝난 모집']);
      expect(pastBadges(tester), {'신청 끝난 모집'});
      // 켠 뒤에도 끌 수 있다.
      expect(toggle, findsOneWidget);
    });

    for (final due in ['7d', '2026-11-15', '2026-11-20'])
      testWidgets('오늘부터의 마감 조회(due=$due)에는 토글을 두지 않는다', (tester) async {
        await mount(
          tester,
          '/list?due=$due&district=$citywide',
          1200,
          browser: pastBrowser(),
          mode: 'api',
        );
        expect(toggle, findsNothing);
      });

    testWidgets('지난 소식만 보기에서 동네로 좁혀 0건이면 동네 기준임을 밝히고 넓히게 한다', (tester) async {
      final browser = pastBrowser()
        ..values['yeogi-settings-v2'] = jsonEncode({
          'version': 2,
          'value': const Preferences(onboarded: true, district: '공도읍').toJson(),
        });
      await mount(
        tester,
        '/list?q=대덕&district=공도읍&past=only',
        1200,
        browser: browser,
        mode: 'api',
      );
      expect(find.text('지난 소식이 없어요.'), findsOneWidget);
      expect(find.text('공도읍 소식 중에서 찾았어요. 안성시 전체에서 다시 살펴보세요.'), findsOneWidget);
      expect(find.text('지금 소식 보기'), findsNothing);
      await tapText(tester, '안성시 전체에서 보기');
      // 넓힌 뒤에도 지난 소식만 보기다.
      expect(find.text('지난 소식 1건'), findsOneWidget);
      expect(cardTitles(tester), ['끝난 대덕면 행사']);
    });

    testWidgets('안성시 전체의 지난 소식만 보기 0건은 지금처럼 지금 소식 보기를 둔다', (tester) async {
      await mount(
        tester,
        '/list?q=없는말&district=$citywide&past=only',
        1200,
        browser: pastBrowser(),
        mode: 'api',
      );
      expect(find.text('지금 조건에서 끝난 공지를 찾지 못했어요.'), findsOneWidget);
      expect(find.text('지금 소식 보기'), findsOneWidget);
      expect(find.text('안성시 전체에서 보기'), findsNothing);
    });
  });

  testWidgets('쇼츠형 화면의 머리줄도 관련 분야를 모두 보인다', (tester) async {
    const id = '20000000-0000-4000-8000-000000000301';
    await open(
      tester,
      '/shorts?ids=$id',
      browser: shortsBrowser(
        notices: [
          listNotice()
            ..['event_id'] = id
            ..['categories'] = ['education', 'support'],
        ],
      ),
    );
    expect(find.text('교육·배움 · 지원·혜택'), findsOneWidget);
  });

  group('장소·목록을 받지 못했을 때', () {
    bool isPlaces(String url) => url.contains('/citizen/notices/places');

    testWidgets('장소를 못 받았을 때 동네 이름으로 찾은 0건을 결과 없음으로 단정하지 않는다', (tester) async {
      var placesDown = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => placesDown && isPlaces(url)
            ? const HttpResult(500, '{}')
            : fallback.request(url, method: method, body: body);
      await mount(
        tester,
        '/search?q=공도읍&district=$citywide',
        390,
        browser: browser,
        mode: 'api',
      );
      expect(
        find.text('동네 정보를 받지 못해 공도읍 소식을 고를 수 없어요. 안성시 전체 소식은 그대로 볼 수 있어요.'),
        findsOneWidget,
      );
      expect(find.textContaining('0건'), findsNothing);
      expect(find.text('조건에 맞는 소식이 없어요.'), findsNothing);
      // 다시 받으면 지역으로 찾은 결과가 나온다.
      placesDown = false;
      await tapText(tester, '동네 정보 다시 받기');
      expect(find.textContaining('동네 정보를 받지 못해'), findsNothing);
      expect(find.byType(NoticeCard), findsOneWidget);
      expect(find.text('일치: 지역'), findsOneWidget);
    });

    testWidgets('그 안내의 안성시 전체에서 보기는 검색어를 지우고 전체 소식을 보인다', (tester) async {
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => isPlaces(url)
            ? const HttpResult(500, '{}')
            : fallback.request(url, method: method, body: body);
      await mount(
        tester,
        '/search?q=공도읍&district=$citywide',
        390,
        browser: browser,
        mode: 'api',
      );
      await tapText(tester, '안성시 전체에서 보기');
      expect(find.byType(NoticeCard), findsOneWidget);
      expect(find.textContaining('검색: 공도읍'), findsNothing);
      expect(find.textContaining('동네 정보를 받지 못해'), findsNothing);
    });

    testWidgets('관심정보도 배포 중(503 MAINTENANCE)에는 업데이트 안내를 보이고 스스로 다시 확인한다', (
      tester,
    ) async {
      var updating = true;
      final browser = savedBrowser({
        noticeId: {'snapshot_id': 'old-snapshot', 'revision_id': 'saved-rev'},
      });
      final inner = browser.responder!;
      browser.responder = (url, method, body) async => updating && listUrl(url)
          ? HttpResult(
              503,
              jsonEncode({
                'error': {
                  'code': 'MAINTENANCE',
                  'message': '여기:it을 업데이트하고 있어요.',
                  'retryable': true,
                },
              }),
            )
          : inner(url, method, body);
      MaintenancePanel.reset();
      await mount(tester, '/saved', 390, browser: browser, mode: 'api');
      expect(find.byType(MaintenancePanel), findsOneWidget);
      expect(find.text('여기:it을 업데이트하고 있어요'), findsOneWidget);
      expect(find.text('공개 목록을 불러오지 못했어요.'), findsNothing);
      updating = false;
      await tester.pump(const Duration(seconds: 12));
      await tester.pumpAndSettle();
      expect(find.byType(MaintenancePanel), findsNothing);
      expect(find.byType(NoticeCard), findsOneWidget);
    });
  });

  for (final mode in ['api', 'prototype'])
    testWidgets('온보딩($mode) 이전 직후의 완료 누름은 받지 않으면 저장·알림도 하지 않는다', (
      tester,
    ) async {
      final browser = FakeBrowser(), history = FakeHistory(tester);
      final AppState state = await mount(
        tester,
        '/start?step=3',
        390,
        browser: browser,
        mode: mode,
        history: history,
      );
      history.attach(tester, browser);
      await tapText(tester, '맞춤 소식 설정하기');
      await tester.pump(const Duration(milliseconds: 600));
      await tester.tap(find.widgetWithText(UiButton, '이전'));
      await tester.pump(const Duration(milliseconds: 100));
      // 전환 중에는 나가는 단계와 들어오는 단계에 같은 단추가 함께 있을 수 있다(시제품 4단계).
      await tester.tap(find.text('지금 바로 둘러보기').last, warnIfMissed: false);
      await tester.pump();
      // 이동을 받지 않는 0.35초 안이다: 화면이 남았으면 완료로 저장하거나 알리지 않는다.
      expect(find.byType(OnboardingPage), findsOneWidget);
      expect(state.settings.onboarded, isFalse);
      expect(find.text('선택한 지역의 소식부터 살펴보세요.'), findsNothing);
      // 그 뒤에 누르면 한 번에 끝난다.
      await tester.pump(const Duration(milliseconds: 600));
      await tapText(tester, '지금 바로 둘러보기');
      expect(state.settings.onboarded, isTrue);
      expect(find.byType(HomePage), findsOneWidget);
      expect(find.text('선택한 지역의 소식부터 살펴보세요.'), findsOneWidget);
      await tester.pump(const Duration(seconds: 4));
    });
}
