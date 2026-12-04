import 'browser_stub.dart'
    if (dart.library.js_interop) 'browser_web.dart'
    as platform;

class HttpResult {
  final int status;
  final String body;
  const HttpResult(this.status, this.body);
}

abstract class BrowserServices {
  String? read(String key);
  void write(String key, String value);
  void remove(String key);

  /// 다른 탭이 이 사이트의 브라우저 저장소를 바꾼 키(전체 비움이면 null).
  Stream<String?> get storageChanges;
  Future<HttpResult> request(String url, {String method = 'GET', String? body});
  Future<bool> requestLocation();
  bool open(String url);
  void back();
  bool get reducedMotion;
  Stream<bool> get reducedMotionChanges;
}

BrowserServices createBrowserServices() => platform.createBrowserServices();
