"""PDF(poppler)·이미지(tesseract) 판독. 글자층을 먼저 읽고 글자가 없는 쪽만 OCR한다(ACAREER 방식)."""
import math
import os
import re
import tempfile
from pathlib import Path

from . import base
from .base import Stop, run

ROOT = Path(__file__).resolve().parents[2]
_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_CROP = re.compile(rf"^Page\s+(\d+) CropBox:\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*$", re.M)
_PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">')
_WORD = re.compile(r'<word xMin="([\d.]+)" yMin="[\d.]+" xMax="([\d.]+)"')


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
        texts = _bounded(output).split("\f")
        words = folder / "words.html"
        code, _, _ = run(["pdftotext", "-bbox", "-f", "1", "-l", last, path, words], doc.left())
        gaps = gutters(_bounded(words, 32 * 1024 * 1024)) if code == 0 else []
        for page in range(1, last + 1):
            doc.check_time()
            text = texts[page - 1] if page <= len(texts) else ""
            gap = gaps[page - 1] if page <= len(gaps) else None
            columns = (gap and text.strip() and _columns(path, page, gap, folder, doc)) or [text]
            if len(columns) > 1:
                doc.flags.add("multi_column")  # 단을 나눠 왼쪽 단 전체 → 오른쪽 단 순서로 읽었다
                doc.stats["multi_column_pages"] += 1
            found = False
            for column, column_text in enumerate(columns, 1):
                lines = [line.strip() for line in column_text.splitlines() if line.strip()]
                for number, line in enumerate(lines, 1):
                    location = {"page": page, "line": number, **({"column": column} if len(columns) > 1 else {})}
                    doc.add("line", line, location, bare=True)
                found = found or bool(lines)
            if not found:
                _ocr_pdf_page(path, page, sizes.get(page), folder, doc)


def gutters(text):
    """쪽마다 2단 경계(너비, 높이, x)를 찾는다. 없으면 None.

    가로 쪽 가운데(35~65%)에 어떤 단어 상자도 걸치지 않는 8pt 이상 세로띠가 있고 양쪽에 단어가 각각
    25% 이상이면 2단(모아찍기 포함)으로 본다. 세로 쪽은 2열 표(항목|값)를 잘못 나눌 수 있어 보지 않는다.
    """
    result = []
    for chunk in text.split("<page ")[1:]:
        match = _PAGE.match("<page " + chunk)
        width, height = (float(match[1]), float(match[2])) if match else (0.0, 0.0)
        words = [(float(left), float(right)) for left, right in _WORD.findall(chunk)]
        gap = None
        if width > height * 1.1 and len(words) >= 20:
            edge = 0.0
            for left, right in sorted(words):
                middle = (edge + left) / 2
                if left - edge >= 8 and width * 0.35 <= middle <= width * 0.65:
                    before = sum(r <= edge for _, r in words)
                    after = sum(l >= left for l, _ in words)
                    if min(before, after) >= 0.25 * len(words):
                        gap = (width, height, middle)
                        break
                edge = max(edge, right)
        result.append(gap)
    return result


def _columns(path, page, gap, folder, doc):
    """2단 쪽을 세로띠에서 잘라 왼쪽 단·오른쪽 단 글자층을 따로 뽑는다. 실패하면 None."""
    width, height, x = gap
    parts = []
    for left, span in ((0, math.ceil(x)), (math.floor(x), math.ceil(width - math.floor(x)))):
        output = folder / f"column-{page}-{left}.txt"
        code, _, _ = run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", page, "-l", page, "-x", left, "-y", 0,
                          "-W", span, "-H", math.ceil(height), path, output], doc.left())
        if code != 0:
            return None
        parts.append(_bounded(output).replace("\f", ""))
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
    lines = [line.strip() for line in _bounded(text).splitlines() if line.strip()]
    words = {}
    for row in _bounded(table).splitlines()[1:]:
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


def _bounded(path, limit=None):
    """하위 도구 출력은 상한까지만 읽는다."""
    with path.open("rb") as stream:
        return stream.read(base.TEXT_LIMIT * 4 if limit is None else limit).decode("utf-8", "replace")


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
