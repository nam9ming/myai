import 'dart:convert';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/ui.dart';
import 'package:yeogi_it/data/models.dart';

import 'screens_test.dart' show mount, tapText;
import 'support.dart';

/// 관심정보 전체 삭제·저장 상태(2.0 기획 14). 설정 키는 남기고, 저장 실패를 성공으로 알리지 않으며, 다른 탭과 건수를 맞춘다.
void main() {
  const settings = 'yeogi-settings-v2', current = 'yeogi-saved-v2-prototype';
  FakeBrowser savedBrowser() => FakeBrowser()
    ..values[settings] = jsonEncode({
      'version': 2,
      'value': const Preferences(
        onboarded: true,
        interests: ['education'],
      ).toJson(),
    })
    ..values[current] = jsonEncode({
      'version': 2,
      'items': {'edu-pottery': {}, 'evt-book': {}},
    })
    ..values['yeogi-saved-v1'] = jsonEncode(['edu-pottery']);

  test('전체 삭제는 지금 키와 예전 키만 지우고 지역·관심 설정은 그대로 읽힌다', () {
    final browser = savedBrowser();
    final state = AppState(prototype(), browser);
    expect(state.saved, hasLength(2));
    expect(state.clearSaved(), isTrue);
    expect(state.saved, isEmpty);
    expect(state.savedWriteFailed, isFalse);
    expect(browser.values.keys, [settings]);
    final reopened = AppState(prototype(), browser);
    expect(reopened.saved, isEmpty);
    expect(reopened.settings.onboarded, isTrue);
    expect(reopened.settings.interests, ['education']);
    expect(reopened.storageFailed, isFalse);
  });

  test('예전 키에서 옮겨 온 관심정보도 지운 뒤 다시 열면 되살아나지 않는다', () {
    final browser = FakeBrowser()
      ..values['yeogi-saved-v1'] = jsonEncode(['edu-pottery']);
    final state = AppState(prototype(), browser);
    expect(state.saved.keys, ['edu-pottery']);
    expect(state.clearSaved(), isTrue);
    expect(AppState(prototype(), browser).saved, isEmpty);
  });

  test('저장이 막히면 저장·해제·전체 삭제를 반영하지 못했다고 남긴다', () async {
    final browser = savedBrowser()..failWrites = true;
    final state = AppState(prototype(), browser);
    await state.reload();
    state.toggleSaved(state.items.last);
    expect(state.savedWriteFailed, isTrue);
    expect(state.storageFailed, isTrue);
    expect(state.clearSaved(), isFalse);
    // 화면에서는 지우되, 브라우저에는 그대로 남아 있음을 숨기지 않는다.
    expect(state.saved, isEmpty);
    expect(state.savedWriteFailed, isTrue);
    expect(browser.values[current], isNotNull);
    browser.failWrites = false;
    state.toggleSaved(state.items.first);
    expect(state.savedWriteFailed, isFalse);
  });

  test('다른 탭에서 저장하거나 지우면 이 탭의 관심정보도 다시 읽는다', () async {
    final browser = FakeBrowser();
    final a = AppState(prototype(), browser),
        b = AppState(prototype(), browser);
    addTearDown(a.dispose);
    addTearDown(b.dispose);
    await a.reload();
    a.toggleSaved(a.items.first);
    expect(b.saved, isEmpty);
    browser.storageEvents.add(current);
    await pumpEventQueue();
    expect(b.saved.keys, [a.items.first.id]);
    a.clearSaved();
    browser.storageEvents.add(current);
    await pumpEventQueue();
    expect(b.saved, isEmpty);
    // 지운 뒤 다른 탭에서 새로 저장해도 지운 항목을 되살리지 않는다.
    await b.reload();
    b.toggleSaved(b.items.last);
    expect(AppState(prototype(), browser).saved.keys, [b.items.last.id]);
    // 설정 같은 다른 키의 변경은 관심정보를 다시 읽지 않는다.
    var notified = 0;
    b.addListener(() => notified++);
    browser.storageEvents.add(settings);
    await pumpEventQueue();
    expect(notified, 0);
  });

  test('다른 탭의 이벤트를 받기 전에 저장·해제·갱신해도 그 사이 바뀐 관심정보를 덮어쓰지 않는다', () async {
    final browser = FakeBrowser();
    final a = AppState(prototype(), browser),
        b = AppState(prototype(), browser);
    addTearDown(a.dispose);
    addTearDown(b.dispose);
    await a.reload();
    await b.reload();
    final [x, y, z, ...] = a.items;
    Set<String> stored() => AppState(prototype(), browser).saved.keys.toSet();
    a.toggleSaved(x);
    browser.storageEvents.add(current);
    await pumpEventQueue();
    expect(b.saved.keys, [x.id]);
    // 첫 탭이 전체 삭제하고, 둘째 탭은 삭제 이벤트를 받기 전에 다른 공지를 저장한다.
    expect(a.clearSaved(), isTrue);
    b.toggleSaved(y);
    expect(stored(), {y.id});
    // 둘째 탭의 화면도 저장소의 최신 값으로 맞춰진다(지운 x가 남아 보이지 않는다).
    expect(b.saved.keys.toSet(), {y.id});
    // 첫 탭이 z를 저장한 이벤트를 받기 전에 둘째 탭이 y를 해제해도 z는 남는다.
    a.toggleSaved(z);
    b.toggleSaved(y);
    expect(stored(), {z.id});
    // 첫 탭이 z를 해제한 뒤, 이벤트를 받기 전의 둘째 탭이 z를 갱신해도 되살리지 않는다.
    browser.storageEvents.add(current);
    await pumpEventQueue();
    expect(b.saved.keys, [z.id]);
    a.toggleSaved(z);
    b.refreshSaved(z);
    expect(stored(), isEmpty);
    // 목록에 없는 저장 공지의 해제도 최신 값에서 그 공지만 뺀다.
    a.toggleSaved(x);
    a.toggleSaved(y);
    b.removeSaved(y.id);
    expect(stored(), {x.id});
  });

  test('쓰기에 실패했던 탭도 다른 탭이 지운 관심정보를 다음 저장 때 되살리지 않는다', () async {
    final browser = FakeBrowser();
    final a = AppState(prototype(), browser),
        b = AppState(prototype(), browser);
    addTearDown(a.dispose);
    addTearDown(b.dispose);
    await a.reload();
    await b.reload();
    final [x, y, z, ...] = a.items;
    Set<String> stored() => AppState(prototype(), browser).saved.keys.toSet();
    a.toggleSaved(x);
    browser.storageEvents.add(current);
    await pumpEventQueue();
    expect(b.saved.keys, [x.id]);
    // ① 둘째 탭의 y 저장이 막힌다(화면에는 있다).
    browser.failWrites = true;
    b.toggleSaved(y);
    expect(b.savedWriteFailed, isTrue);
    expect(b.saved.keys.toSet(), {x.id, y.id});
    // ② 첫 탭이 전체 삭제한다.
    browser.failWrites = false;
    expect(a.clearSaved(), isTrue);
    // ③ 삭제 이벤트를 받기 전에 둘째 탭이 z를 저장한다. 막혔던 y와 z만 최신 값(빈 저장소)에 얹는다.
    b.toggleSaved(z);
    expect(b.savedWriteFailed, isFalse);
    expect(stored(), {y.id, z.id});
    expect(b.saved.keys.toSet(), {y.id, z.id});
  });

  group('쓰기에 실패한 뒤 같은 공지를 두 탭에서 바꾼다(API 모드)', () {
    late FakeBrowser browser;
    late AppState a, b;
    Notice notice(String id, [String revision = 'r1']) => Notice(
      id: id,
      category: 'event',
      title: id,
      snapshotId: 's',
      revisionId: revision,
      synthetic: false,
    );
    Set<String> stored() =>
        AppState(prototype(), browser, mode: 'api').saved.keys.toSet();
    setUp(() {
      browser = FakeBrowser();
      a = AppState(prototype(), browser, mode: 'api');
      b = AppState(prototype(), browser, mode: 'api');
    });
    tearDown(() {
      a.dispose();
      b.dispose();
    });

    test('(가) 실패한 갱신은 다른 탭이 해제한 공지를 되살리지 않는다', () {
      a.toggleSaved(notice('x'));
      b.syncSaved();
      browser.failWrites = true;
      expect(a.refreshSaved(notice('x', 'r2')), isTrue);
      expect(a.savedWriteFailed, isTrue);
      browser.failWrites = false;
      b.toggleSaved(notice('x'));
      expect(stored(), isEmpty);
      a.toggleSaved(notice('y'));
      expect(stored(), {'y'});
      expect(a.saved.keys, ['y']);
    });

    test('(나) 실패한 해제는 저장소에서 이미 없어진 것을 본 뒤 끝나 다시 저장한 공지를 지우지 않는다', () {
      a.toggleSaved(notice('x'));
      b.syncSaved();
      browser.failWrites = true;
      a.toggleSaved(notice('x'));
      expect(a.saved, isEmpty);
      browser.failWrites = false;
      b.toggleSaved(notice('x'));
      a.syncSaved();
      b.toggleSaved(notice('x'));
      a.syncSaved();
      expect(a.saved.keys, ['x']);
      a.toggleSaved(notice('z'));
      expect(stored(), {'x', 'z'});
    });

    test('(다) 실패한 전체 삭제는 앞서 실패한 해제 대기를 버리지 않는다', () {
      a.toggleSaved(notice('x'));
      a.toggleSaved(notice('y'));
      b.syncSaved();
      browser.failWrites = true;
      a.toggleSaved(notice('x'));
      expect(a.saved.keys, ['y']);
      expect(a.clearSaved(), isFalse);
      browser.failWrites = false;
      b.toggleSaved(notice('z'));
      expect(stored(), {'x', 'y', 'z'});
      a.syncSaved();
      expect(a.saved.keys, ['z']);
      // 다음에 쓸 수 있을 때 x·y의 해제가 반영된다.
      a.toggleSaved(notice('w'));
      expect(stored(), {'z', 'w'});
    });

    test('(라) 저장에 실패한 공지를 갱신해도 저장 대기로 남아 화면에서 사라지지 않는다', () {
      browser.failWrites = true;
      a.toggleSaved(notice('x'));
      expect(a.saved.keys, ['x']);
      expect(a.refreshSaved(notice('x', 'r2')), isTrue);
      expect(a.saved.keys, ['x']);
      expect(a.saved['x']!['revision_id'], 'r2');
      // 쓸 수 있게 되면 갱신한 값으로 저장된다.
      browser.failWrites = false;
      a.toggleSaved(notice('y'));
      expect(stored(), {'x', 'y'});
      expect(
        AppState(prototype(), browser, mode: 'api').saved['x']!['revision_id'],
        'r2',
      );
    });
  });

  test('저장이 막힌 동안에는 이번 방문의 관심정보를 저장소 값으로 지우지 않는다', () async {
    final browser = FakeBrowser()..failWrites = true;
    final state = AppState(prototype(), browser);
    await state.reload();
    final [x, y, ...] = state.items;
    state.toggleSaved(x);
    state.toggleSaved(y);
    expect(state.saved.keys, [x.id, y.id]);
    state.syncSaved();
    expect(state.saved.keys, [x.id, y.id]);
    // 쓰기가 다시 되면 이번 방문의 관심정보가 저장된다.
    browser.failWrites = false;
    state.toggleSaved(x);
    expect(AppState(prototype(), browser).saved.keys, [y.id]);
  });

  test('API 모드의 전체 삭제는 시제품의 예전 저장 키를 지우지 않는다', () {
    final browser = FakeBrowser()
      ..values['yeogi-saved-v1'] = jsonEncode(['edu-pottery'])
      ..values['yeogi-saved-v2-api'] = jsonEncode({
        'version': 2,
        'items': {'20000000-0000-4000-8000-000000000004': {}},
      });
    final api = AppState(prototype(), browser, mode: 'api');
    expect(api.clearSaved(), isTrue);
    expect(browser.values.containsKey('yeogi-saved-v2-api'), isFalse);
    expect(browser.values['yeogi-saved-v1'], isNotNull);
    // 시제품을 다시 열면 예전 관심정보가 그대로 옮겨 온다.
    expect(AppState(prototype(), browser).saved.keys, ['edu-pottery']);
  });

  testWidgets('전체 삭제는 건수와 범위를 먼저 묻고, 취소하면 그대로 둔다', (tester) async {
    final browser = savedBrowser();
    final state = await mount(tester, '/saved', 390, browser: browser);
    expect(find.text('전체 2'), findsOneWidget);
    await tapText(tester, '전체 삭제');
    expect(find.text('관심정보 2건을 모두 지울까요?'), findsOneWidget);
    expect(find.textContaining('관심 지역·분야 설정은 그대로 남아요'), findsOneWidget);
    await tapText(tester, '취소');
    expect(find.text('관심정보 2건을 모두 지울까요?'), findsNothing);
    expect(state.saved, hasLength(2));
    expect(browser.values[current], isNotNull);
    await tapText(tester, '전체 삭제');
    await tapText(tester, '2건 모두 지우기');
    expect(find.text('관심정보 2건을 지웠어요.'), findsOneWidget);
    expect(find.text('전체 0'), findsOneWidget);
    expect(find.text('아직 저장한 소식이 없어요.'), findsOneWidget);
    expect(find.text('전체 삭제'), findsNothing);
    expect(browser.values.containsKey(current), isFalse);
    expect(browser.values[settings], isNotNull);
    await tester.pump(const Duration(seconds: 4));
  });

  test('읽기까지 막힌 브라우저는 남았는지 확인할 수 없음(null)으로 알린다', () {
    final browser = FakeBrowser()
      ..failWrites = true
      ..failReads = true;
    final state = AppState(prototype(), browser);
    expect(state.storageFailed, isTrue);
    expect(state.clearSaved(), isNull);
    expect(state.saved, isEmpty);
  });

  testWidgets('저장이 막히면 저장은 성공으로 알리지 않고, 남은 것이 없으면 전체 삭제는 지웠다고 알린다', (
    tester,
  ) async {
    final browser = FakeBrowser()..failWrites = true;
    await mount(tester, '/home', 390, browser: browser);
    final save = find.byType(SaveButton).first;
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(find.text('관심정보에 저장했어요.'), findsNothing);
    expect(find.textContaining('이 브라우저에 저장하지 못했어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
    await tester.tap(find.byTooltip('관심정보'));
    await tester.pumpAndSettle();
    await tapText(tester, '전체 삭제');
    await tapText(tester, '1건 모두 지우기');
    // 쓰기가 처음부터 막혀 브라우저에는 남은 것이 없다. 머리말('이번 방문 동안만')과 맞게 지웠다고 알린다.
    expect(browser.values.containsKey(current), isFalse);
    expect(find.text('관심정보 1건을 지웠어요.'), findsOneWidget);
    expect(find.textContaining('사이트 데이터를 지워주세요'), findsNothing);
    expect(find.textContaining('이번 방문 동안만 유지되며'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('읽기까지 막힌 브라우저는 사이트 데이터 삭제 대신 새로고침해도 다시 읽지 않는다고 알린다', (
    tester,
  ) async {
    final browser = FakeBrowser()
      ..failWrites = true
      ..failReads = true;
    await mount(tester, '/home', 390, browser: browser);
    final save = find.byType(SaveButton).first;
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 4));
    await tester.tap(find.byTooltip('관심정보'));
    await tester.pumpAndSettle();
    await tapText(tester, '전체 삭제');
    await tapText(tester, '1건 모두 지우기');
    expect(find.text('관심정보 1건을 지웠어요.'), findsNothing);
    expect(find.textContaining('사이트 데이터를 지워주세요'), findsNothing);
    expect(find.textContaining('새로고침해도 다시 읽지 않아요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('저장소에 실제로 남아 있을 때만 사이트 데이터 삭제를 안내하고, 설정도 지워진다고 알린다', (
    tester,
  ) async {
    final browser = savedBrowser()..failWrites = true;
    await mount(tester, '/saved', 390, browser: browser);
    await tapText(tester, '전체 삭제');
    await tapText(tester, '2건 모두 지우기');
    expect(browser.values[current], isNotNull);
    expect(find.textContaining('사이트 데이터를 지워주세요'), findsOneWidget);
    expect(find.textContaining('관심 지역·분야 설정도 함께 지워져요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('대화상자를 연 사이 다른 탭이 건수를 바꾸면 지우지 않고 다시 확인하게 한다', (tester) async {
    final browser = savedBrowser();
    final state = await mount(tester, '/saved', 390, browser: browser);
    await tapText(tester, '전체 삭제');
    expect(find.text('관심정보 2건을 모두 지울까요?'), findsOneWidget);
    // 다른 탭이 1건을 더 저장한다.
    browser.values[current] = jsonEncode({
      'version': 2,
      'items': {'edu-pottery': {}, 'evt-book': {}, 'evt-market': {}},
    });
    browser.storageEvents.add(current);
    await tester.pumpAndSettle();
    expect(find.text('전체 3'), findsOneWidget);
    await tapText(tester, '2건 모두 지우기');
    expect(state.saved, hasLength(3));
    expect(browser.values[current], isNotNull);
    expect(find.text('관심정보 2건을 지웠어요.'), findsNothing);
    expect(find.textContaining('다른 창에서 관심정보가 바뀌었어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  // 운영(api) 관심정보: 목록에 있는 저장 공지 하나와, 지금 공개 목록에 없는 저장 공지 하나.
  FakeBrowser apiSaved() =>
      FakeBrowser()
        ..values['yeogi-saved-v2-api'] = jsonEncode({
          'version': 2,
          'items': {
            '20000000-0000-4000-8000-000000000004': {
              'snapshot_id': 's',
              'revision_id': 'old',
            },
            '20000000-0000-4000-8000-0000000000ff': {
              'title': '지금 공개 목록에서 찾지 못한 제목이 긴 저장 소식',
            },
          },
        });

  testWidgets('대화상자를 연 사이 다른 탭이 바꾼 것을 아직 받지 못했어도 저장소를 다시 읽어 지우지 않는다', (
    tester,
  ) async {
    final browser = savedBrowser();
    final state = await mount(tester, '/saved', 390, browser: browser);
    await tapText(tester, '전체 삭제');
    // 다른 탭이 한 건을 다른 공지로 바꿨다(건수는 같고, storage 이벤트는 아직 오지 않았다).
    browser.values[current] = jsonEncode({
      'version': 2,
      'items': {'edu-pottery': {}, 'evt-market': {}},
    });
    await tapText(tester, '2건 모두 지우기');
    expect(browser.values[current], isNotNull);
    expect(state.saved.keys.toSet(), {'edu-pottery', 'evt-market'});
    expect(find.textContaining('다른 창에서 관심정보가 바뀌었어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('쓰기에 실패한 뒤에도 전체 삭제는 저장소를 다시 읽어 확인한 공지와 같을 때만 지운다', (
    tester,
  ) async {
    final browser = savedBrowser();
    final state = await mount(tester, '/saved', 390, browser: browser);
    // 이 탭의 저장 하나가 막혀 화면에만 있다.
    browser.failWrites = true;
    state.toggleSaved(
      state.items.firstWhere((n) => !state.saved.containsKey(n.id)),
    );
    await tester.pumpAndSettle();
    expect(find.text('전체 3'), findsOneWidget);
    browser.failWrites = false;
    await tapText(tester, '전체 삭제');
    // 다른 탭이 저장소를 다른 공지 하나로 바꿨다(이벤트는 아직 오지 않았다).
    browser.values[current] = jsonEncode({
      'version': 2,
      'items': {'evt-market': {}},
    });
    await tapText(tester, '3건 모두 지우기');
    expect(browser.values[current], contains('evt-market'));
    expect(find.textContaining('다른 창에서 관심정보가 바뀌었어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('390px·200% 글자에서도 운영 관심정보의 탭 줄과 목록에 없는 저장 공지 단추가 넘치지 않는다', (
    tester,
  ) async {
    for (final path in ['/saved', '/saved?changed=1']) {
      await tester.pumpWidget(const SizedBox());
      await mount(
        tester,
        path,
        390,
        scale: 2,
        browser: apiSaved(),
        mode: 'api',
      );
      expect(find.text('전체 2'), findsOneWidget, reason: path);
      expect(find.text('전체 삭제'), findsOneWidget, reason: path);
      expect(tester.takeException(), isNull, reason: path);
    }
  });

  testWidgets('목록에 없는 저장 공지의 해제도 저장이 막히면 성공으로 알리지 않는다', (tester) async {
    final browser = apiSaved();
    final state = await mount(
      tester,
      '/saved',
      390,
      browser: browser,
      mode: 'api',
    );
    browser.failWrites = true;
    await tapText(tester, '관심정보에서 해제');
    expect(state.saved, hasLength(1));
    expect(state.savedWriteFailed, isTrue);
    expect(find.text('관심정보에서 해제했어요.'), findsNothing);
    expect(find.textContaining('이 브라우저에 반영하지 못했어요'), findsOneWidget);
    await tester.pump(const Duration(seconds: 4));
  });

  testWidgets('320px·200% 글자에서도 전체 삭제와 확인 대화상자가 넘치지 않는다', (tester) async {
    await mount(tester, '/saved', 320, scale: 2, browser: savedBrowser());
    await tapText(tester, '전체 삭제');
    expect(find.text('2건 모두 지우기'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
