"""PDF(poppler)·이미지(tesseract) 판독. 글자층을 먼저 읽고 글자가 없는 쪽만 OCR한다(ACAREER 방식)."""
import math
import os
import re
import statistics
import tempfile
from collections import Counter
from pathlib import Path

from . import base
from .base import Stop, run

ROOT = Path(__file__).resolve().parents[2]
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_CROP = re.compile(rf"^Page\s+(\d+) CropBox:\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*$", re.M)
_PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">')
_WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)"')


def tessdata():
    """kor·eng 모델이 있는 폴더. TESSDATA_PREFIX가 없으면 저장소의 data/private/tessdata를 본다."""
    folder = Path(os.environ.get("TESSDATA_PREFIX") or ROOT / "data/private/tessdata")
    return folder if all((folder / f"{lang}.traineddata").is_file() for lang in ("kor", "eng")) else None


def read_pdf(path, doc):
    code, out, err = run(["pdfinfo", "-box", "-f", "1", "-l", base.MAX_PDF_PAGES, path], doc.left())
    if code != 0:
        raise Stop("pdf_password", "encrypted") if b"password" in err.lower() else Stop("pdf_malformed")
    info = out.decode("utf-8", "replace")
    match = re.search(r"^Pages:\s+(\d+)", info, re.M)
    if not match:
        raise Stop("pdf_malformed")
    pages = int(match[1])
    if re.search(r"^Encrypted:\s+yes", info, re.M):
        doc.flags.add("encrypted_permissions")  # 열람 암호 없이 열리고 복사·인쇄만 제한된 경우
    if re.search(r"^JavaScript:\s+yes", info, re.M):
        doc.flags.add("pdf_javascript")
    sizes = crop_sizes(info)
    last = min(pages, base.MAX_PDF_PAGES)
    if pages > last:
        doc.reason = "page_limit"
    doc.stats["pages"] = pages
    with tempfile.TemporaryDirectory(prefix="reading-") as folder:
        folder = Path(folder)
        output = folder / "text.txt"
        code, _, _ = run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", "1", "-l", last, path, output], doc.left())
        if code != 0:
            raise Stop("pdf_malformed")
        texts = _bounded(output, doc).split("\f")
        words = folder / "words.html"
        code, _, _ = run(["pdftotext", "-bbox", "-f", "1", "-l", last, path, words], doc.left())
        gaps = gutters(_bounded(words, doc, 32 * 1024 * 1024)) if code == 0 else []
        for page in range(1, last + 1):
            doc.check_time()
            text = texts[page - 1] if page <= len(texts) else ""
            gap = gaps[page - 1] if page <= len(gaps) else None
            parts = (gap and text.strip() and _columns(path, page, gap, folder, doc)) or [(None, text)]
            if len(parts) > 1:
                doc.flags.add("multi_column")  # 단을 나눠 (걸친 제목 →) 왼쪽 단 → 오른쪽 단 순서로 읽었다
                doc.stats["multi_column_pages"] += 1
            found = False
            for column, part in parts:
                lines = [line.strip() for line in part.splitlines() if line.strip()]
                for number, line in enumerate(lines, 1):
                    location = {"page": page, "line": number, **({"column": column} if column else {})}
                    doc.add("line", line, location, bare=True)
                found = found or bool(lines)
            if not found:
                _ocr_pdf_page(path, page, sizes.get(page), folder, doc)


def gutters(text):
    """쪽마다 2단 경계 (너비, 높이, 경계 x, 단이 시작하는 y)를 찾는다. 없으면 None. 세로 쪽은 보지 않는다."""
    result = []
    for chunk in text.split("<page ")[1:]:
        match = _PAGE.match("<page " + chunk)
        width, height = (float(match[1]), float(match[2])) if match else (0.0, 0.0)
        words = [tuple(map(float, word)) for word in _WORD.findall(chunk)]  # (x0, y0, x1, y1)
        result.append(_gutter(width, height, words) if width > height * 1.1 and len(words) >= 20 else None)
    return result


def _gutter(width, height, words):
    """가로 쪽 가운데(35~65%)에서 단어가 걸치지 않는 8pt 세로띠를 찾는다.

    - 양쪽 단에 걸친 제목: 글 영역 위쪽 25% 안에 있고 단어의 10% 이하면 허용하고, 그 아래부터 단으로 본다.
    - 양쪽 단어가 각각 25% 이상이어야 한다.
    - 좌우 행이 80% 이상 같은 높이로 맞물리고 왼쪽 행이 대부분 3단어 이하면 2열 표(항목|값)라 나누지 않는다.
    """
    top, bottom = min(w[1] for w in words), max(w[3] for w in words)
    title_zone = top + 0.25 * (bottom - top)
    best = None
    for x in range(int(width * 0.35), int(width * 0.65) + 1, 2):
        crossing = [w for w in words if w[0] < x + 4 and w[2] > x - 4]
        if len(crossing) > 0.1 * len(words) or any(w[1] > title_zone for w in crossing):
            continue
        start = max((w[3] for w in crossing), default=0.0)
        body = [w for w in words if w[1] >= start]
        left = [w for w in body if w[2] <= x - 4]
        right = [w for w in body if w[0] >= x + 4]
        if not left or not right or min(len(left), len(right)) < 0.25 * len(body) or _table_like(left, right):
            continue
        if best is None or min(len(left), len(right)) > best[0]:
            best = (min(len(left), len(right)), x, start)
    return None if best is None else (width, height, float(best[1]), best[2])


def _table_like(left, right):
    rows_left = Counter(round(w[1] / 3) for w in left)
    rows_right = Counter(round(w[1] / 3) for w in right)
    rows = set(rows_left) | set(rows_right)
    paired = len(set(rows_left) & set(rows_right))
    return paired >= 0.8 * len(rows) and statistics.median(rows_left.values()) <= 3


def _columns(path, page, gap, folder, doc):
    """2단 쪽을 잘라 (걸친 제목,) 왼쪽 단, 오른쪽 단 글자층을 따로 뽑는다. 실패하면 None."""
    width, height, x, start = gap
    top = math.floor(start)
    boxes = ([(None, 0, 0, math.ceil(width), max(1, top))] if top > 0 else []) + [
        (1, 0, top, math.ceil(x), math.ceil(height) - top),
        (2, math.floor(x), top, math.ceil(width - math.floor(x)), math.ceil(height) - top)]
    parts = []
    for column, left, upper, span, tall in boxes:
        output = folder / f"column-{page}-{column}.txt"
        code, _, _ = run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", page, "-l", page, "-x", left, "-y", upper,
                          "-W", span, "-H", tall, path, output], doc.left())
        if code != 0:
            return None
        parts.append((column, _bounded(output, doc).replace("\f", "")))
    return parts


def crop_sizes(info):
    """pdfinfo -box의 CropBox(pdftoppm -cropbox가 그리는 상자)로 쪽마다 너비·높이(pt)를 잰다."""
    sizes = {}
    for match in _CROP.finditer(info):
        x1, y1, x2, y2 = map(float, match.groups()[1:])
        width, height = abs(x2 - x1), abs(y2 - y1)
        if math.isfinite(width * height) and width > 0 and height > 0:
            sizes[int(match[1])] = (width, height)
    return sizes


def _skip(doc, reason):
    doc.reason = reason
    doc.stats["ocr_skipped_pages"] += 1


def _ocr_pdf_page(path, page, size, folder, doc):
    models = tessdata()
    if models is None:
        return _skip(doc, "ocr_model_missing")
    if size is None:
        return _skip(doc, "page_size_unknown")  # 크기를 모르면 픽셀 상한을 지킬 수 없다
    width, height = size
    # 300dpi를 기본으로, 큰 쪽은 픽셀 상한에 맞춰 낮춘다. 출력 픽셀은 -scale-to로 직접 정해
    # pdfinfo와 pdftoppm이 상자를 다르게 해석해도 상한을 넘지 않는다.
    dpi = min(300.0, (base.OCR_MAX_PIXELS / (width / 72 * height / 72)) ** 0.5)
    columns, rows = int(width / 72 * dpi), int(height / 72 * dpi)
    if columns < 1 or rows < 1 or columns * rows > base.OCR_MAX_PIXELS:
        return _skip(doc, "page_size_unknown")
    image = folder / f"page-{page}"
    try:
        code, _, _ = run(["pdftoppm", "-cropbox", "-scale-to-x", columns, "-scale-to-y", rows, "-f", page, "-l", page,
                          "-singlefile", "-png", path, image], doc.left())
    except Stop as error:
        if error.reason == "timeout":
            raise
        code = None  # 도구가 없으면 이 쪽만 건너뛰고 다음 쪽을 읽는다
    if code != 0 or not image.with_suffix(".png").is_file():
        doc.reason = "ocr_failed"
        return
    ocr(image.with_suffix(".png"), page, folder, doc, models, round(dpi))
    image.with_suffix(".png").unlink()


def read_image(path, data, doc):
    width, height = image_size(data)
    if width * height > base.OCR_MAX_PIXELS:
        raise Stop("image_pixel_limit")
    models = tessdata()
    if models is None:
        raise Stop("ocr_model_missing", "unsupported")
    with tempfile.TemporaryDirectory(prefix="reading-") as folder:
        ocr(path, 1, Path(folder), doc, models)


def ocr(image, page, folder, doc, models, dpi=None):
    """한 번 실행으로 txt(띄어쓰기 보존)와 tsv(줄별 신뢰도)를 만들어 줄 순서로 짝짓는다."""
    doc.stats["ocr_pages"] += 1
    output = folder / f"ocr-{page}"
    env = {**os.environ, "TESSDATA_PREFIX": str(models), "OMP_THREAD_LIMIT": "1"}
    # 별도 모델 폴더에는 configs/가 없으므로 txt·tsv 출력은 설정 변수로 켠다.
    try:
        code, _, _ = run(["tesseract", image, output, "-l", "kor+eng", "--psm", "6", "-c", "preserve_interword_spaces=1",
                          "-c", "tessedit_create_txt=1", "-c", "tessedit_create_tsv=1",
                          *(["--dpi", dpi] if dpi else [])], doc.left(), env=env)
    except Stop as error:
        if error.reason == "timeout":
            raise
        code = None
    text, table = output.with_suffix(".txt"), output.with_suffix(".tsv")
    if code != 0 or not text.is_file() or not table.is_file():
        doc.reason = "ocr_failed"
        return
    lines = [line.strip() for line in _bounded(text, doc).splitlines() if line.strip()]
    words = {}
    for row in _bounded(table, doc).splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            try:
                words.setdefault(tuple(cells[2:5]), []).append(float(cells[10]))
            except ValueError:
                continue
    scores = [sum(v for v in values if v >= 0) / max(1, sum(v >= 0 for v in values)) for values in words.values()]
    if len(scores) != len(lines):
        scores = [None] * len(lines)  # 줄 수가 맞지 않으면 신뢰도를 비워 둔다
    for number, (line, score) in enumerate(zip(lines, scores), 1):
        doc.add("ocr_line", line, {"page": page, "line": number},
                confidence=None if score is None else round(score, 1))


def _bounded(path, doc, limit=None):
    """하위 도구 출력은 상한까지만 읽는다. 한 바이트 더 읽어 잘렸으면 partial 사유를 남긴다."""
    limit = base.TEXT_LIMIT * 4 if limit is None else limit
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        doc.reason = "tool_output_limit"
        data = data[:limit]
    return data.decode("utf-8", "replace")


def image_size(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    i = 2
    while data.startswith(b"\xff\xd8") and i + 9 <= len(data):
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    raise Stop("image_malformed")
