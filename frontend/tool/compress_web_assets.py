"""공용 서버 설정 변경 없이 브라우저에서 풀어 읽을 초기 자산을 생성한다."""
from pathlib import Path
import gzip
import hashlib
import json
import re
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else "build/web").resolve()
versions = {}
for name in ["main.dart.js", "canvaskit/canvaskit.wasm", "canvaskit/chromium/canvaskit.wasm"]:
    source = root / name
    data = source.read_bytes()
    compressed = gzip.compress(data, compresslevel=9, mtime=0)
    assert gzip.decompress(compressed) == data
    source.with_suffix(source.suffix + ".gz").write_bytes(compressed)
    versions[name + ".gz"] = hashlib.sha256(compressed).hexdigest()[:16]
    print(f"{name}: {len(data):,} -> {len(compressed):,} bytes")

# 앱이 나중에 붙이는 지도 코드도 내용 해시로 주소를 바꾼다(CDN이 4시간 캐시해도 배포 즉시 새 코드).
for name in ["main.dart.js", "kakao-map.js"]:
    versions[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()[:16]

bootstrap = root / "flutter_bootstrap.js"
text = bootstrap.read_text(encoding="utf-8")
text, count = re.subn(
    r"/\*__YEOGI_STARTUP_ASSETS__\*/\s*\{[^;]*?\}",
    lambda _: "/*__YEOGI_STARTUP_ASSETS__*/ " + json.dumps(versions, separators=(",", ":")),
    text,
)
assert count == 1, "초기 로더의 자산 버전 표시를 찾지 못했습니다."
bootstrap_bytes = text.encode("utf-8")
bootstrap.write_bytes(bootstrap_bytes)

# 캐시하지 않는 index.html이 초기 로더를 내용 해시 주소로 부르게 한다. 그래야 위 버전 표도 배포 즉시 바뀐다.
index = root / "index.html"
page, count = re.subn(
    r'src="flutter_bootstrap\.js(?:\?v=[0-9a-f]+)?"',
    f'src="flutter_bootstrap.js?v={hashlib.sha256(bootstrap_bytes).hexdigest()[:16]}"',
    index.read_text(encoding="utf-8"),
)
assert count == 1, "index.html의 초기 로더 주소를 찾지 못했습니다."
index.write_text(page, encoding="utf-8")
