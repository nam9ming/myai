"""공개 자산의 원본 보존과 포스터 글꼴 파생본 해시를 검사한다."""
from pathlib import Path
import hashlib
import json
import re

root = Path(__file__).resolve().parent.parent
manifest = json.loads((root / "assets/prototype/SOURCE_MANIFEST.json").read_text(encoding="utf-8"))
count = 0
for entry in manifest["source_files"]:
    if entry["path"].startswith("reference-prototype/assets/"):
        data = (root / "assets/posters" / Path(entry["path"]).name).read_bytes()
        assert len(data) == entry["bytes"], entry["path"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["path"]
        count += 1
fixture = (root / "assets/prototype/notices.json").read_bytes()
assert hashlib.sha256(fixture).hexdigest() == manifest["derived_fixture_sha256"]
data = json.loads(fixture)
assert len(data["items"]) == 16 and data["anchor"] == "2026-11-16"
serif = json.loads((root / "assets/fonts/SERIF-SUBSET.json").read_text(encoding="utf-8"))
assert hashlib.sha256((root / "assets/fonts/NotoSerifKR.ttf").read_bytes()).hexdigest() == serif["subset_sha256"]
assert (root / "assets/fonts/OFL.txt").is_file()
assert (root / "assets/fonts/OFL-NotoSerifKR.txt").is_file()
print(f"PASS: {count} original SVG files, 16 fixtures, font subset and licenses")

body = json.loads((root / "assets/fonts/BODY-COMPRESSION.json").read_text(encoding="utf-8"))
assert hashlib.sha256((root / "assets/fonts/NotoSansKR.ttf").read_bytes()).hexdigest() == body["source_sha256"]
assert hashlib.sha256((root / "assets/fonts/NotoSansKR.woff2").read_bytes()).hexdigest() == body["output_sha256"]
print(f"PASS: lossless body WOFF2 {body['output_bytes']} bytes; {body['glyphs']} characters")

# 첨부 근거 시험 자료는 계약 예시를 그대로 복사한 것이다. 복사할 때 적어 둔 SHA-256(test/fixtures/README.md의 표)과
# 네 파일을 모두 대조한다. 계약 예시가 같은 저장소에 없어도(통합 전 브랜치) 복사본이 바뀌면 여기서 걸린다.
recorded = dict(re.findall(
    r"`(citizen-attachment-[a-z]+\.json)` \|.*\| `([0-9a-f]{64})`",
    (root / "test/fixtures/README.md").read_text(encoding="utf-8"),
))
copied = sorted((root / "test/fixtures").glob("citizen-attachment-*.json"))
assert len(copied) == 4 and sorted(recorded) == [p.name for p in copied], (sorted(recorded), [p.name for p in copied])
examples = root.parent / "contracts/examples"
compared = 0
for path in copied:
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == recorded[path.name], f"{path.name}: 적어 둔 SHA-256과 다릅니다. 계약 예시를 다시 복사하고 README의 값을 맞춰 주세요."
    source = examples / path.name
    if source.is_file():
        assert data == source.read_bytes(), f"{path.name}: 계약 예시와 다릅니다. 다시 복사해 주세요."
        compared += 1
print(f"PASS: {len(copied)} attachment fixtures match recorded SHA-256; {compared} also compared with contracts/examples")
