import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/core/browser_stub.dart';
import 'package:yeogi_it/data/repositories.dart';

Map<String, dynamic> fixture(String name) =>
    jsonDecode(File('test/fixtures/$name').readAsStringSync())
        as Map<String, dynamic>;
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
    return locationAllowed;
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
