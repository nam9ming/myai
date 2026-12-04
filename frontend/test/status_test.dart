import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/maintenance.dart';
import 'package:yeogi_it/core/skeleton.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/features/dialogs.dart';
import 'package:yeogi_it/features/home/page.dart';
import 'package:yeogi_it/features/notices/list_page.dart';

import 'past_toggle_test.dart' show fact;
import 'screens_test.dart' show mount, tapText;
import 'support.dart';

/// 로딩·오류·운영 문구(2.0 기획 13). 운영(api) 모드에서 정상·빈 결과·일부 실패·오프라인·점검·복구를 구분한다.
void main() {
  HttpResult maintenance() => HttpResult(
    503,
    jsonEncode({
      'error': {
        'code': 'MAINTENANCE',
        'message': '여기:it을 업데이트하고 있어요.',
        'retryable': true,
      },
    }),
  );
  bool isList(String url) => url.endsWith('/citizen/notices');
  bool isPlaces(String url) => url.contains('/citizen/notices/places');

  group('지도', () {
    testWidgets('배포 중(503 MAINTENANCE)에는 0건 대신 공통 업데이트 안내를 보이고 스스로 다시 확인한다', (
      tester,
    ) async {
      var updating = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => updating && isList(url)
            ? maintenance()
            : fallback.request(url, method: method, body: body);
      MaintenancePanel.reset();
      await mount(tester, '/nearby', 390, browser: browser, mode: 'api');
      expect(find.byType(MaintenancePanel), findsOneWidget);
      expect(find.text('여기:it을 업데이트하고 있어요'), findsOneWidget);
      expect(find.text('소식을 불러오지 못했어요'), findsNothing);
      expect(find.textContaining('이 지역 소식'), findsNothing);
      expect(find.text('이 지역에는 소식이 없어요. 지도를 이동해보세요.'), findsNothing);
      expect(find.text('내 주변 소식'), findsOneWidget);
      updating = false;
      await tester.pump(const Duration(seconds: 12));
      await tester.pumpAndSettle();
      expect(find.byType(MaintenancePanel), findsNothing);
      expect(find.text('이 지역 소식 1건'), findsOneWidget);
    });

    testWidgets('연결이 끊기면 공통 오류와 다시 시도를 보이고, 다시 시도로 복구한다', (tester) async {
      var offline = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async {
          if (offline) throw StateError('offline');
          return fallback.request(url, method: method, body: body);
        };
      await mount(tester, '/nearby', 390, browser: browser, mode: 'api');
      expect(find.text('자료를 불러오지 못했어요.'), findsOneWidget);
      expect(find.text('서버에 연결하지 못했어요. 주소와 네트워크를 확인해주세요.'), findsOneWidget);
      expect(find.text('이 지역에는 소식이 없어요. 지도를 이동해보세요.'), findsNothing);
      offline = false;
      await tapText(tester, '다시 시도');
      expect(find.text('자료를 불러오지 못했어요.'), findsNothing);
      expect(find.text('이 지역 소식 1건'), findsOneWidget);
    });

    testWidgets('장소만 받지 못하면 소식 없음 대신 장소 실패를 알리고 다시 조회로 핀을 붙인다', (tester) async {
      var placesDown = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => placesDown && isPlaces(url)
            ? const HttpResult(500, '{}')
            : fallback.request(url, method: method, body: body);
      await mount(tester, '/nearby', 390, browser: browser, mode: 'api');
      expect(find.text('장소 정보를 받지 못했어요'), findsOneWidget);
      expect(find.text('이 지역에는 소식이 없어요. 지도를 이동해보세요.'), findsNothing);
      // 핀이 없을 뿐 소식이 0건인 것은 아니다. 누를 소식도 없으니 누르라는 안내도 숨긴다.
      expect(find.text('이 지역 소식 0건'), findsNothing);
      expect(find.text('내 주변 소식'), findsOneWidget);
      expect(find.text('소식을 누르면 자세한 내용을 볼 수 있어요.'), findsNothing);
      // 관심 동네를 고른 홈에서는 소식을 볼 수 없으므로 실제로 보이는 곳(목록의 안성시 전체)만 말한다.
      expect(find.textContaining('홈과 목록에서는'), findsNothing);
      expect(find.textContaining('목록에서 안성시 전체로 볼 수 있어요'), findsOneWidget);
      placesDown = false;
      await tapText(tester, '다시 조회');
      expect(find.text('장소 정보를 받지 못했어요'), findsNothing);
      expect(find.text('이 지역 소식 1건'), findsOneWidget);
    });

    const placeDetail =
        '/nearby/detail?id=50000000-0000-4000-8000-000000000001';
    testWidgets('지도 상세 주소로 바로 들어와도 배포 중이면 업데이트 안내를 보이고 스스로 다시 확인한다', (
      tester,
    ) async {
      var updating = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => updating && isList(url)
            ? maintenance()
            : fallback.request(url, method: method, body: body);
      MaintenancePanel.reset();
      await mount(tester, placeDetail, 390, browser: browser, mode: 'api');
      expect(find.byType(MaintenancePanel), findsOneWidget);
      expect(find.text('소식을 불러오지 못했어요'), findsNothing);
      updating = false;
      await tester.pump(const Duration(seconds: 12));
      await tester.pumpAndSettle();
      expect(find.byType(MaintenancePanel), findsNothing);
      expect(find.text('장소와 일정'), findsOneWidget);
    });

    testWidgets('지도 상세 주소로 바로 들어왔는데 장소만 받지 못하면 없는 소식 대신 장소 실패와 다시 조회를 보인다', (
      tester,
    ) async {
      var placesDown = true;
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => placesDown && isPlaces(url)
            ? const HttpResult(500, '{}')
            : fallback.request(url, method: method, body: body);
      await mount(tester, placeDetail, 390, browser: browser, mode: 'api');
      expect(find.text('장소 정보를 받지 못했어요'), findsOneWidget);
      expect(find.text('소식을 찾을 수 없어요'), findsNothing);
      placesDown = false;
      await tapText(tester, '다시 조회');
      expect(find.text('장소 정보를 받지 못했어요'), findsNothing);
      expect(find.text('장소와 일정'), findsOneWidget);
    });

    testWidgets('320px·200% 글자에서도 지도 업데이트 안내가 넘치지 않는다', (tester) async {
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async => isList(url)
            ? maintenance()
            : fallback.request(url, method: method, body: body);
      MaintenancePanel.reset();
      await mount(
        tester,
        '/nearby',
        320,
        scale: 2,
        browser: browser,
        mode: 'api',
      );
      expect(find.byType(MaintenancePanel), findsOneWidget);
      expect(tester.takeException(), isNull);
      // 화면 읽기에는 안내 제목이 읽히고 1초마다 바뀌는 남은 초는 읽히지 않는다.
      final semantics = tester.ensureSemantics();
      expect(
        find.bySemanticsLabel(RegExp('여기:it을 업데이트하고 있어요')),
        findsOneWidget,
      );
      expect(find.bySemanticsLabel(RegExp('초 뒤 다시 확인해요')), findsNothing);
      semantics.dispose();
      // 남은 자동 확인 타이머를 정리한다.
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('동네 조건', () {
    FakeBrowser placesDown() {
      final fallback = FakeBrowser();
      return FakeBrowser()
        ..responder = (url, method, body) async => isPlaces(url)
            ? const HttpResult(500, '{}')
            : fallback.request(url, method: method, body: body);
    }

    const notice = '동네 정보를 받지 못해 공도읍 소식을 고를 수 없어요. 안성시 전체 소식은 그대로 볼 수 있어요.';
    testWidgets('목록은 장소만 받지 못하면 동네로 거른 0건을 결과 없음과 구분해 알린다', (tester) async {
      final browser = placesDown();
      await mount(
        tester,
        '/list?district=공도읍',
        390,
        browser: browser,
        mode: 'api',
      );
      expect(find.text(notice), findsOneWidget);
      // 소식이 있는데 '결과 없음'으로 단정하지 않는다.
      expect(find.text('현재 불러온 0건 내 결과'), findsNothing);
      expect(find.text('조건에 맞는 소식이 없어요.'), findsNothing);
      browser.responder = null;
      await tapText(tester, '동네 정보 다시 받기');
      expect(find.text(notice), findsNothing);
      expect(find.text('합성 시민 공지 😀'), findsOneWidget);
    });

    testWidgets('안내의 안성시 전체에서 보기는 다른 조건을 지킨 채 동네만 넓힌다', (tester) async {
      await mount(
        tester,
        '/list?district=공도읍&cat=education&past=1',
        390,
        browser: placesDown(),
        mode: 'api',
      );
      expect(find.text(notice), findsOneWidget);
      await tapText(tester, '안성시 전체에서 보기');
      expect(
        tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.params,
        {'cat': 'education', 'district': citywide, 'past': '1'},
      );
      expect(find.text(notice), findsNothing);
      expect(find.text('합성 시민 공지 😀'), findsOneWidget);
      // 안성시 전체에서는 지역이 왜 비어 보이는지와 다시 받기를 함께 둔다.
      expect(find.textContaining('지역이 ‘지역 확인 필요’로 보여요'), findsOneWidget);
      await tapText(tester, '동네 정보 다시 받기');
      expect(find.text('동네 정보를 아직 받지 못했어요. 잠시 뒤 다시 시도해주세요.'), findsOneWidget);
      await tester.pump(const Duration(seconds: 4));
    });

    testWidgets('시 전체 목록에는 이 안내를 띄우지 않는다', (tester) async {
      await mount(tester, '/list', 390, browser: placesDown(), mode: 'api');
      expect(find.textContaining('동네 정보를 받지 못해'), findsNothing);
      expect(find.text('합성 시민 공지 😀'), findsOneWidget);
    });

    testWidgets('장소를 받았으면 동네 조건의 0건은 결과 없음으로 보인다', (tester) async {
      await mount(
        tester,
        '/list?district=공도읍&q=없는검색어',
        390,
        browser: FakeBrowser(),
        mode: 'api',
      );
      expect(find.textContaining('동네 정보를 받지 못해'), findsNothing);
      expect(find.text('조건에 맞는 소식이 없어요.'), findsOneWidget);
    });

    testWidgets('홈도 관심 동네가 있으면 같은 안내를 보이고, 다시 받지 못하면 알린다', (tester) async {
      final browser = placesDown()
        ..values['yeogi-settings-v2'] = jsonEncode({
          'version': 2,
          'value': const Preferences(onboarded: true, district: '공도읍').toJson(),
        });
      await mount(tester, '/home', 390, browser: browser, mode: 'api');
      expect(find.text(notice), findsOneWidget);
      expect(find.text('현재 이 지역의 공개 공지가 없어요.'), findsNothing);
      expect(find.textContaining('우리 동네 공개 공지'), findsNothing);
      // 고를 공지가 없는 구역은 제목만 남기지 않는다. 동네와 무관한 '달라진 소식'은 남는다.
      expect(find.text('공개된 소식'), findsNothing);
      expect(find.text('달라진 소식'), findsOneWidget);
      await tapText(tester, '동네 정보 다시 받기');
      expect(find.text('동네 정보를 아직 받지 못했어요. 잠시 뒤 다시 시도해주세요.'), findsOneWidget);
      expect(find.text(notice), findsOneWidget);
      await tester.pump(const Duration(seconds: 4));
      // 문구대로 안성시 전체 소식으로 바로 갈 수 있다.
      await tapText(tester, '안성시 전체에서 보기');
      expect(
        tester.widget<NoticeListPage>(find.byType(NoticeListPage)).query.params,
        {'district': citywide},
      );
      expect(find.text('합성 시민 공지 😀'), findsOneWidget);
    });

    testWidgets('320px·200% 글자에서도 동네 안내가 넘치지 않는다', (tester) async {
      await mount(
        tester,
        '/list?district=공도읍',
        320,
        scale: 2,
        browser: placesDown(),
        mode: 'api',
      );
      expect(find.text(notice), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('운영 문구', () {
    testWidgets('안성시 밖·지역 대화상자·설정 위치 안내는 예시나 시제품을 말하지 않는다', (tester) async {
      final browser = FakeBrowser()
        ..locationAllowed = true
        ..values['yeogi-settings-v2'] = jsonEncode({
          'version': 2,
          'value': const Preferences(onboarded: true, city: '평택시').toJson(),
        });
      final state = await mount(
        tester,
        '/home',
        390,
        browser: browser,
        mode: 'api',
      );
      expect(state.settings.city, '평택시');
      expect(find.text('평택시 소식은 준비 중이에요.'), findsOneWidget);
      expect(find.textContaining('경기도 안성시 소식만 제공해요'), findsOneWidget);
      expect(find.text('안성시 소식 보기'), findsOneWidget);
      unawaited(
        showRegionPicker(tester.element(find.byType(UnsupportedRegion)), state),
      );
      await tester.pumpAndSettle();
      expect(find.textContaining('경기도 안성시만 제공하고'), findsOneWidget);
      expect(find.textContaining('예시'), findsNothing);
      expect(find.textContaining('시제품'), findsNothing);
      await tapText(tester, '취소');
      await tapText(tester, '안성시 소식 보기');
      expect(state.settings.city, '안성시');
      expect(find.textContaining('예시'), findsNothing);
      await tester.tap(find.text('설정').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('지금은 위치로 지역을 자동 판별'), findsOneWidget);
      await tapText(tester, '위치 사용해보기');
      expect(
        find.text('위치 권한을 확인했어요. 소식은 직접 고른 지역 기준으로 보여드려요.'),
        findsOneWidget,
      );
      expect(find.textContaining('예시'), findsNothing);
      expect(find.textContaining('시제품'), findsNothing);
      await tester.pump(const Duration(seconds: 4));
    });

    testWidgets('원문 해석이 필요한 조건은 무엇이 막혔는지와 푸는 방법을 알린다', (tester) async {
      await mount(
        tester,
        '/list?cat=education&free=1',
        390,
        browser: FakeBrowser(),
        mode: 'api',
      );
      expect(find.text('이 정보는 아직 준비 중이에요.'), findsOneWidget);
      expect(find.textContaining('무료·이번 주 진행은'), findsOneWidget);
      expect(find.textContaining('이 분야·검색·신청 조건을 지원하지 않아요'), findsNothing);
      // 막힌 조건의 칩을 지우면 풀린다. 초기화는 이 칩 하나를 누른 것과 같아 따로 두지 않는다.
      expect(find.text('조건 초기화'), findsNothing);
      await tapText(tester, '무료');
      expect(find.text('이 정보는 아직 준비 중이에요.'), findsNothing);
      expect(find.text('합성 시민 공지 😀'), findsOneWidget);
    });
  });

  group('홈 스켈레톤', () {
    // 운영 목록 앞 3건의 제목 길이(22·40·3자)를 흉내 낸 합성 공지 3건. 통합 홈의 첫 구역이 일정표이므로
    // 세 건 모두 내일(시험의 오늘은 2026-11-15) 신청 마감으로 둔다.
    Map<String, dynamic> list() {
      final response = fixture('citizen-list-response.json');
      final notices = response['data']['notices'] as List;
      final base = Map<String, dynamic>.from(notices.first as Map);
      notices
        ..clear()
        ..addAll([
          for (final (i, title) in [
            '합성 공지 마정 마을길(소로) 개설 공사',
            '합성 공지 농업 기반 시설 사용 허가 신청에 따른 주민 의견 청취 공고.',
            '전야제',
          ].indexed)
            {
              ...base,
              'event_id': '20000000-0000-4000-8000-00000000010$i',
              'title': title,
              'application_period': fact('2026-11-10~2026-11-16'),
            },
        ]);
      return response;
    }

    for (final (width, interests) in [
      (390.0, <String>[]),
      (1200.0, ['education']),
      // 관심 분야가 여럿이면 좁은 화면에서 설명이 두세 줄로 꺾인다.
      (390.0, ['education', 'support', 'event']),
      (390.0, ['education', 'support', 'event', 'traffic', 'life']),
    ]) {
      testWidgets(
        '$width px·관심 ${interests.length}개 홈 스켈레톤은 공통 영역을 실제 크기로 잡아 로딩 뒤 크게 움직이지 않는다',
        (tester) async {
          Completer<void>? gate;
          final fallback = FakeBrowser();
          final browser = FakeBrowser()
            ..values['yeogi-settings-v2'] = jsonEncode({
              'version': 2,
              'value': Preferences(
                onboarded: true,
                interests: interests,
              ).toJson(),
            })
            ..responder = (url, method, body) async {
              if (!isList(url))
                return fallback.request(url, method: method, body: body);
              if (gate != null) await gate.future;
              return HttpResult(200, jsonEncode(list()));
            };
          final state = await mount(
            tester,
            '/home',
            width,
            browser: browser,
            mode: 'api',
          );
          gate = Completer<void>();
          unawaited(state.reload());
          await tester.pump();
          await tester.pump(Skeleton.delay);
          final skeleton = tester.getRect(
            find.byKey(const ValueKey('skeleton-due-calendar')),
          );
          gate.complete();
          await tester.pumpAndSettle();
          expect(find.byType(FeedSkeleton), findsNothing);
          final real = tester.getRect(
            find.byKey(const ValueKey('home-due-calendar')),
          );
          // 제목 줄(관심 분야 문구 포함) 아래 요일 띠가 같은 자리에서 시작하고, 끝은 제목 한 줄(약 23px) 안에서 맞는다.
          expect((real.top - skeleton.top).abs(), lessThan(1));
          expect((real.bottom - skeleton.bottom).abs(), lessThan(24));
        },
      );
    }
  });
}
