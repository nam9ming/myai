"""브라우저를 열지 않고 빌드의 로컬 정적 자산 경로를 확인한다."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.request import urlopen
import sys
import gzip
import hashlib

root = Path(sys.argv[1] if len(sys.argv) > 1 else "build/web").resolve()
paths = ["index.html", "flutter_bootstrap.js", "main.dart.js", "canvaskit/canvaskit.wasm", "assets/assets/fonts/NotoSansKR.woff2", "assets/assets/fonts/NotoSerifKR.ttf", "assets/assets/posters/books.svg"]
# 시민 공지 분류 그림(소스의 모든 SVG)이 번들에 들어갔는지 확인한다.
kinds = sorted(p.name for p in (Path(__file__).resolve().parent.parent / "assets/posters/kinds").glob("*.svg"))
assert len(kinds) == 74, len(kinds)
paths += [f"assets/assets/posters/kinds/{name}" for name in kinds]
for path in paths:
    assert (root / path).is_file(), path
assert "A new Flutter project" not in (root / "index.html").read_text(encoding="utf-8")
for name in ["main.dart.js", "canvaskit/canvaskit.wasm", "canvaskit/chromium/canvaskit.wasm"]:
    compressed = (root / (name + ".gz")).read_bytes()
    assert gzip.decompress(compressed) == (root / name).read_bytes()
    assert hashlib.sha256(compressed).hexdigest()[:16] in (root / "flutter_bootstrap.js").read_text(encoding="utf-8")
assert "canvasKitBaseUrl" in (root / "flutter_bootstrap.js").read_text(encoding="utf-8")
# 캐시되는 초기 로더·지도 코드는 내용 해시 주소로 불린다(배포 직후 옛 코드 방지).
import json, re
table = re.search(r"/\*__YEOGI_STARTUP_ASSETS__\*/ (\{[^;]*?\});", (root / "flutter_bootstrap.js").read_text(encoding="utf-8"))
assert table, "초기 로더의 자산 버전 표가 없습니다."
table = json.loads(table.group(1))
for name in ["main.dart.js.gz", "canvaskit/canvaskit.wasm.gz", "canvaskit/chromium/canvaskit.wasm.gz", "main.dart.js", "kakao-map.js"]:
    assert table.get(name) == hashlib.sha256((root / name).read_bytes()).hexdigest()[:16], name
bootstrap_version = hashlib.sha256((root / "flutter_bootstrap.js").read_bytes()).hexdigest()[:16]
assert f'src="flutter_bootstrap.js?v={bootstrap_version}"' in (root / "index.html").read_text(encoding="utf-8")
server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    for path in paths:
        with urlopen(f"http://127.0.0.1:{server.server_port}/{path}", timeout=10) as response:
            assert response.status == 200
            assert response.read() == (root / path).read_bytes()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
print(f"PASS: {len(paths)} static routes incl. {len(kinds)} category illustrations, local CanvasKit/fonts/SVG; no browser or screen control")
