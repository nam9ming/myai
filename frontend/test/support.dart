import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/browser_stub.dart';
import 'package:yeogi_it/data/repositories.dart';

Map<String, dynamic> fixture(String name) =>
    jsonDecode(File('test/fixtures/$name').readAsStringSync())
        as Map<String, dynamic>;

/// 상세 응답과 같은 공개본의 목록 응답을 만든다. 계약대로 목록의 공지에는 attachments가 없고 나머지 키는 상세와 같다.
Map<String, dynamic> listFromDetail(Map<String, dynamic> detail) {
  final data = Map<String, dynamic>.from(detail['data'] as Map);
  final notice = Map<String, dynamic>.from(data.remove('notice') as Map)
    ..remove('attachments');
  data.remove('history');
  return {
    ...detail,
    'data': {
      ...data,
      'notices': [notice],
    },
  };
}

PrototypeData prototype() => PrototypeData(
  jsonDecode(File('assets/prototype/notices.json').readAsStringSync()),
);

class FakeBrowser extends MemoryBrowserServices {
  final List<String> openedUrls = [];
  @override
  bool open(String url) {
    openedUrls.add(url);
    return true;
  }

  void Function()? onBack;
  @override
  void back() => onBack?.call();
  final List<({String url, String method, Map<String, dynamic>? body})>
  requests = [];
  Future<HttpResult> Function(String url, String method, String? body)?
  responder;
  bool failWrites = false;
  // 쿠키 전면 차단처럼 읽기까지 막힌 브라우저(localStorage 접근이 모두 SecurityError).
  bool failReads = false;
  bool locationAllowed = false;
  int locationRequests = 0;
  // 정하면 위치 응답을 이것이 끝날 때까지 늦춘다.
  Completer<bool>? locationReply;
  @override
  String? read(String key) {
    if (failReads) throw StateError('blocked');
    return super.read(key);
  }

  @override
  void write(String key, String value) {
    if (failWrites) throw StateError('blocked');
    super.write(key, value);
  }

  @override
  void remove(String key) {
    if (failWrites) throw StateError('blocked');
    super.remove(key);
  }

  // 다른 탭이 저장소를 바꿨을 때 브라우저가 보내는 storage 이벤트를 흉내 낸다(시험 동안만 쓰여 닫지 않는다).
  // ignore: close_sinks
  final storageEvents = StreamController<String?>.broadcast();
  @override
  Stream<String?> get storageChanges => storageEvents.stream;

  @override
  Future<bool> requestLocation() async {
    locationRequests++;
    return locationReply?.future ?? locationAllowed;
  }

  @override
  Future<HttpResult> request(
    String url, {
    String method = 'GET',
    String? body,
  }) async {
    requests.add((
      url: url,
      method: method,
      body: body == null ? null : jsonDecode(body),
    ));
    if (responder != null) return responder!(url, method, body);
    if (url.contains('/citizen/notices/places'))
      return HttpResult(
        200,
        jsonEncode(fixture('citizen-places-response.json')),
      );
    if (url.contains('/citizen/notices/changes')) {
      // 서버처럼 kinds가 있으면 그 종류만 돌려준다.
      final response = fixture('citizen-changes-response.json');
      final kinds = Uri.parse(url).queryParameters['kinds']?.split(',');
      if (kinds != null)
        (response['data']
            as Map)['changes'] = ((response['data'] as Map)['changes'] as List)
            .where((c) => kinds.contains((c as Map)['kind']))
            .toList();
      return HttpResult(200, jsonEncode(response));
    }
    if (url.contains('/citizen/notices/'))
      return HttpResult(
        200,
        jsonEncode(fixture('citizen-detail-response.json')),
      );
    if (url.endsWith('/citizen/notices'))
      return HttpResult(200, jsonEncode(fixture('citizen-list-response.json')));
    if (url.endsWith('/config'))
      return HttpResult(200, jsonEncode(fixture('config-response.json')));
    if (url.endsWith('/matches'))
      return HttpResult(200, jsonEncode(fixture('matches-response.json')));
    return HttpResult(200, jsonEncode(fixture('event-response.json')));
  }
}

PlatformRouteInformationProvider routeProvider(WidgetTester tester) =>
    tester
            .widgetList<Router<dynamic>>(
              find.byWidgetPredicate((w) => w is Router<dynamic>),
            )
            .first
            .routeInformationProvider!
        as PlatformRouteInformationProvider;

/// 브라우저 기록 흉내. 라우터가 엔진에 알린 항목(주소·상태·교체 여부)을 실제 브라우저처럼 쌓고,
/// 뒤로·앞으로는 그 항목을 상태째 돌려준다. 앱 뒤로(history.back)는 [attach]의 delay 뒤에 알린다.
class FakeHistory {
  final entries = <RouteInformation>[];
  var index = -1, backs = 0;
  late PlatformRouteInformationProvider provider;
  FakeHistory(WidgetTester tester) {
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.navigation, (call) async {
      if (call.method != 'routeInformationUpdated') return null;
      final args = call.arguments as Map;
      final info = RouteInformation(
        uri: Uri.parse(args['uri'] as String),
        state: args['state'],
      );
      if (args['replace'] == true && index >= 0) {
        entries[index] = info;
      } else {
        entries.removeRange(index + 1, entries.length);
        entries.add(info);
        index++;
      }
      return null;
    });
    addTearDown(
      () => messenger.setMockMethodCallHandler(SystemChannels.navigation, null),
    );
  }

  /// 앱을 띄운 뒤 부른다. respond가 false면 브라우저가 history.back을 받고도 알리지 않는다.
  void attach(
    WidgetTester tester,
    FakeBrowser browser, {
    Duration delay = const Duration(milliseconds: 5),
    bool respond = true,
  }) {
    provider = routeProvider(tester);
    browser.onBack = () {
      backs++;
      if (respond) Timer(delay, () => unawaited(go(-1)));
    };
  }

  Future<void> go(int delta) async {
    if (index + delta < 0 || index + delta >= entries.length) return;
    index += delta;
    await provider.didPushRouteInformation(entries[index]);
  }

  String get uri => entries[index].uri.toString();
}
