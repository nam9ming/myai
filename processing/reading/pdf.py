"""PDF(poppler)·이미지(tesseract) 판독. 글자층을 먼저 읽고 글자가 없는 쪽만 OCR한다(ACAREER 방식)."""
import hashlib
import html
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
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"  # \d+\.?\d* 는 긴 숫자에서 제곱 시간
_CROP = re.compile(rf"^Page\s+(\d+) CropBox:\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s*$", re.M)
_PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">')
_WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)"')
_TOKEN = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="[\d.]+">([^<]*)</word>')
# 쪽 번호 줄("- 3 -", "3/10", "3쪽", "3 페이지", "Page 3", "p. 3", "Page 3 of 10", "Page 3/10")
_FURNITURE = re.compile(r"-\s*\d{1,3}\s*-|\d{1,3}\s*/\s*\d{1,3}|\d{1,3}\s*(?:쪽|페이지)"
                        r"|(?:[Pp]age|[Pp]\.)\s*\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?")
MAX_PICTURES = 20  # 문서 하나에서 OCR할 그림 수
SHRINK_MAX_PIXELS = 200_000_000  # 줄여서 읽는 JPEG의 선언 화소 상한(디코더가 선언 크기만큼 메모리를 잡는다)
_HANGUL4 = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[가-힣A-Za-z]")  # 쪽 번호·기호만 있는 글자층과 본문을 가른다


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
    tool_version(doc, "pdftotext", ["pdftotext", "-v"])
    done = set()
    try:
        with tempfile.TemporaryDirectory(prefix="reading-") as folder:
            folder = Path(folder)
            output = folder / "text.txt"
            code = _extract(["pdftotext", "-layout", "-enc", "UTF-8", "-f", "1", "-l", last, path, output], output, doc)
            if code != 0:
                raise Stop("pdf_malformed")
            texts = _bounded(output, doc).split("\f")
            words = folder / "words.html"
            code = _extract(["pdftotext", "-bbox", "-f", "1", "-l", last, path, words], words, doc, 32 * 1024 * 1024)
            boxes = _bounded(words, doc, 32 * 1024 * 1024) if code == 0 else ""
            gaps, tokens = gutters(boxes), page_tokens(boxes)
            seen = {}
            for page in range(1, last + 1):
                doc.check_time()
                text = texts[page - 1] if page <= len(texts) else ""
                gap = gaps[page - 1] if page <= len(gaps) else None
                parts = (gap and text.strip() and _columns(path, page, gap, folder, doc)) or [(None, text)]
                if len(parts) > 1:
                    doc.flags.add("multi_column")  # 단을 나눠 (걸친 제목 →) 왼쪽 단 → 오른쪽 단 순서로 읽었다
                    doc.stats["multi_column_pages"] += 1
                found = False
                # 2단으로 나눈 쪽은 단별 좌표를 확정할 수 없어 좌표를 싣지 않는다(틀린 좌표보다 빈 좌표)
                finder = _Finder(tokens[page - 1] if page <= len(tokens) and len(parts) == 1 else [])
                for column, part in parts:
                    lines = [line.strip() for line in part.splitlines() if line.strip()]
                    for number, line in enumerate(lines, 1):
                        location = {"page": page, "line": number, **({"column": column} if column else {})}
                        doc.add("line", line, location, bare=True, **_line_extra(line, finder))
                    found = found or _has_text(lines)
                if found or _ocr_pdf_page(path, page, sizes.get(page), folder, doc, seen):
                    done.add(page)
    finally:
        # 못 읽은 쪽(OCR 실패·모델 없음·시간 초과·쪽 상한 밖)을 남긴다
        doc.unread_pages = [page for page in range(1, pages + 1) if page not in done][:1000]


def _has_text(lines):
    """쪽 번호 줄을 뺀 글자층에 한글·영문이 있는지. 없으면("1", "1쪽", "- 3 -"만 있는 스캔 쪽 등) 읽은 것으로 치지 않고
    OCR한다."""
    return any(_LETTER.search(line) and not _FURNITURE.fullmatch(line) for line in lines)


def page_tokens(text):
    """-bbox 출력에서 쪽마다 (y, x, 글자) 단어 목록(위→아래, 왼→오른)."""
    result = []
    for chunk in text.split("<page ")[1:]:
        result.append(sorted((float(y), float(x), html.unescape(word)) for x, y, word in _TOKEN.findall(chunk)))
    return result


class _Finder:
    """-layout 줄의 토막 첫 단어를 같은 쪽 단어 상자에서 위에서부터 차례로 찾아 좌표를 붙인다."""

    def __init__(self, tokens):
        self.tokens, self.used, self.y = tokens, set(), -1.0

    def find(self, word):
        for index, (y, x, text) in enumerate(self.tokens):
            if index not in self.used and text == word and y >= self.y - 3:
                self.used.add(index)
                self.y = y
                return round(x, 1), round(y, 1)
        return None


def _line_extra(line, finder):
    """PDF 줄 블록의 가로·세로 위치(pt), 넓은 공백으로 토막이 붙은 줄의 표 표시와 토막별 위치, 쪽 번호 줄 표시."""
    segments = [part for part in re.split(r"\s{3,}", line) if part]
    spots = [finder.find(part.split()[0]) for part in segments]
    found = [spot for spot in spots if spot]
    if found and (max(y for _, y in found) - min(y for _, y in found) > 4
                  or any(a[0] >= b[0] for a, b in zip(found, found[1:]))):
        spots = [None] * len(segments)  # 토막들이 한 줄·왼→오른 순서가 아니면 다른 줄 단어를 잡은 것이라 좌표를 비운다
    extra = {}
    if spots[0]:
        extra["x"], extra["y"] = spots[0]
    if len(segments) >= 2:
        extra["table_like"] = True  # 표의 행이 한 줄로 붙었을 수 있다(행·열 구조는 복원하지 않음)
        extra["cells"] = [[spot[0] if spot else None, part] for spot, part in zip(spots, segments)]
    if _FURNITURE.fullmatch(line):
        extra["page_furniture"] = True
    return extra


_versions = {}


def tool_version(doc, name, command):
    """쓴 외부 도구의 판을 결과에 남긴다(PDF 줄 번호는 poppler 판에 묶인다)."""
    if name not in _versions:
        try:
            _, out, err = run(command, max(1.0, min(10.0, doc.left())))
            found = re.search(r"\d+\.\d+(?:\.\d+)?", (out + err).decode("utf-8", "replace"))
            _versions[name] = found.group() if found else None
        except Stop:
            _versions[name] = None
    doc.tools[name] = _versions[name]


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
        code = _extract(["pdftotext", "-layout", "-enc", "UTF-8", "-f", page, "-l", page, "-x", left, "-y", upper,
                         "-W", span, "-H", tall, path, output], output, doc)
        if code != 0:
            return None
        parts.append((column, _bounded(output, doc).replace("\f", "")))
    return parts


def _extract(command, output, doc, limit=None):
    """출력 파일을 쓰는 도구(pdftotext). 실행 중 출력이 상한을 넘으면 도구를 끄고, 잘린 파일은 _bounded가
    상한까지(다 읽은 줄까지) 읽으며 tool_output_limit을 남긴다."""
    try:
        code, _, _ = run(command, doc.left(), watch=[(output, base.TEXT_LIMIT * 4 if limit is None else limit)])
    except Stop as error:
        if error.reason != "tool_output_limit":
            raise
        doc.reason = "tool_output_limit"  # 다 읽은 줄은 쓰되 상한에 걸렸다는 사유는 남긴다(파일이 짧아도)
        doc.stats["tool_output_truncated"] += 1
        code = 0
    return code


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
    return False


def _ocr_pdf_page(path, page, size, folder, doc, seen):
    """글자층이 없는 쪽을 OCR한다. 읽었으면 True. 앞 쪽과 그림이 똑같은 쪽은 다시 읽지 않는다."""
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
        return False
    digest = hashlib.sha256(image.with_suffix(".png").read_bytes()).hexdigest()
    if digest in seen:
        doc.stats["ocr_duplicate_pages"] += 1
        doc.duplicate_pages.append({"page": page, "same_as": seen[digest]})
        image.with_suffix(".png").unlink()
        return True  # 같은 그림의 쪽: 앞 쪽(same_as)을 읽은 결과와 같다
    read = ocr(image.with_suffix(".png"), page, folder, doc, models, round(dpi))
    if read:
        seen[digest] = page  # 읽기에 성공한 쪽만 같은 그림의 다른 쪽에 다시 쓴다
    image.with_suffix(".png").unlink()
    return read


def read_image(path, data, doc):
    models = tessdata()
    if models is None:
        raise Stop("ocr_model_missing", "unsupported")
    with tempfile.TemporaryDirectory(prefix="reading-") as folder:
        image = _prepare(data, path, Path(folder), doc)
        if image is None:
            raise Stop("image_pixel_limit")
        ocr(image, 1, Path(folder), doc, models)


def _prepare(data, path, folder, doc):
    """OCR할 그림 파일. 4천만 화소를 넘는 JPEG는 PDF로 감싸 pdftoppm으로 상한에 맞춰 줄인다(새 도구 없이).
    줄일 수 없는 형식(큰 PNG 등)이면 None."""
    marker, width, height = _frame(data)
    if width * height <= base.OCR_MAX_PIXELS:
        if path is None:
            path = folder / ("picture.png" if data.startswith(b"\x89PNG") else "picture.jpg")
            path.write_bytes(data)
        return path
    if not data.startswith(b"\xff\xd8") or width * height > SHRINK_MAX_PIXELS or marker in (0xC2, 0xC6, 0xCA, 0xCE):
        return None  # 줄일 수 없는 형식(PNG), 선언 화소가 지나치게 큰 JPEG, 점진(progressive) JPEG
    scale = (base.OCR_MAX_PIXELS / (width * height)) ** 0.5
    columns, rows = max(1, int(width * scale)), max(1, int(height * scale))
    wrapper = folder / "large.pdf"
    wrapper.write_bytes(_jpeg_pdf(data, width, height))
    image = folder / "large"
    try:
        code, _, _ = run(["pdftoppm", "-scale-to-x", columns, "-scale-to-y", rows, "-singlefile", "-png", wrapper, image],
                         doc.left())
    except Stop as error:
        if error.reason == "timeout":
            raise
        return None
    doc.stats["images_shrunk"] += 1
    return image.with_suffix(".png") if code == 0 and image.with_suffix(".png").is_file() else None


def _jpeg_pdf(data, width, height):
    """JPEG 바이트를 그대로(DCTDecode) 쪽 하나에 깐 PDF."""
    components = _jpeg_components(data)
    space = {1: "/DeviceGray", 4: "/DeviceCMYK"}.get(components, "/DeviceRGB")
    decode = " /Decode [1 0 1 0 1 0 1 0]" if components == 4 else ""  # Adobe CMYK JPEG는 반전되어 저장된다
    content = f"q {width} 0 0 {height} 0 0 cm /Im0 Do Q".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Resources << /XObject << /Im0 4 0 R >> >>"
               f" /Contents 5 0 R >>".encode(),
               f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace {space}{decode}"
               f" /BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream",
               f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _jpeg_components(data):
    i = 2
    while i + 10 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return data[i + 9]
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return 3


def picture(doc, location, name, load, size=None, hidden=None):
    """문서 안 그림: 위치·이름·크기를 가진 picture 블록을 내고, 읽을 수 있으면 같은 위치의 ocr_line 블록으로 OCR한다.

    load()는 그림 바이트(못 꺼내면 None)를 돌려준다. 반복·모델·장수 상한은 풀기 전에 판정한다.
    hidden은 그림 전체가 보이는지 확정할 수 없는 사유("cropped": 잘라 낸 그림, "unplaced": 위치 미상,
    "fill_mode": 칸을 일부만 채우는 배경)다. 가려진 영역을 OCR로 되살리지 않도록 이때는 읽지 않는다.
    돌려주는 값은 그림 위치(캡션 등 그림에 딸린 블록에 쓴다)."""
    spot = doc.picture(location, name, size)
    done = (doc.media or {}).setdefault("ocr_done", set())  # 이 문서에서 이미 OCR한 BinData
    data, reason = None, None
    if hidden:
        reason = hidden
    elif name in done:
        reason = "repeat"  # 같은 그림을 여러 칸·쪽에 다시 쓴 경우. 글자는 처음 위치에 이미 있다
    elif tessdata() is None:
        reason = "model"
    elif doc.stats["pictures_ocr"] >= MAX_PICTURES:
        reason = "limit"
    else:
        data = load()
        try:
            width, height = image_size(data) if data else (0, 0)
        except Stop:  # PNG·JPEG가 아닌 그림(WMF·EMF·BMP 등). 양변 20mm 미만은 글머리·장식으로 본다
            reason = "small" if size and max(size) < 20 else "format"
        else:
            if not data:
                reason = "missing"
            elif width * height < 20_000 or min(width, height) < 24:
                reason = "small"  # 아이콘·선·장식
    if reason is None:
        with tempfile.TemporaryDirectory(prefix="reading-") as folder:
            image = _prepare(data, None, Path(folder), doc)
            if image is None:
                reason = "pixels"
            else:
                doc.stats["pictures_ocr"] += 1
                if ocr(image, None, Path(folder), doc, tessdata(), location=spot, track=False):
                    if not doc.ocr_quality[-1]["nothing_usable"]:
                        done.add(name)  # 쓸 줄을 얻은 그림만 같은 그림의 다른 자리에서 다시 쓴다
                else:
                    reason = "failed"  # OCR 도구가 없거나 실패: 본문은 다 읽었으니 그 그림만 미판독
    if reason == "repeat":
        doc.stats["pictures_repeated"] += 1
    elif reason and reason != "small":
        doc.stats[f"pictures_unread_{reason}"] += 1
        doc.flags.add("picture_text_unread")  # 그림 속 글자를 읽지 못한 그림이 있다(사람 확인)
    return spot


def ocr(image, page, folder, doc, models, dpi=None, location=None, track=True):
    """한 번 실행으로 txt(띄어쓰기 보존)와 tsv(줄별 신뢰도)를 만들어 줄 순서로 짝짓는다. 읽었으면 True.
    location이 있으면(문서 속 그림) 그 위치에 줄 번호를 붙이고 본문 번호 맥락(outline)은 바꾸지 않는다."""
    doc.stats["ocr_pages"] += 1
    tool_version(doc, "tesseract", ["tesseract", "--version"])
    output = folder / f"ocr-{doc.stats['ocr_pages']}"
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
        if location is None:
            doc.reason = "ocr_failed"  # 쪽 OCR 실패는 일부 판독. 문서 안 그림은 부르는 쪽이 그 그림만 미판독으로 센다
        return False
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
    base_location = location if location is not None else {"page": page}
    for number, (line, score) in enumerate(zip(lines, scores), 1):
        doc.add("ocr_line", line, {**base_location, "line": number}, track=track,
                confidence=None if score is None else round(score, 1))
    known = [score for score in scores if score is not None]
    usable = sum(1 for line, score in zip(lines, scores)
                 if score is not None and score >= 80 and len(_HANGUL4.findall(line)) >= 4)
    median = round(statistics.median(known), 1) if known else None
    # 쓸 만한 줄: 신뢰도 80 이상·한글 4자 이상. 근거 후보: 중앙 75 이상이고 쓸 만한 줄 5개 이상(OCR-품질 평가 기준)
    doc.ocr_quality.append({"source": {k: v for k, v in base_location.items() if k != "entry_index"},
                            "lines": len(lines), "median_confidence": median, "usable_lines": usable,
                            "evidence_ready": bool(median is not None and median >= 75 and usable >= 5),
                            "nothing_usable": usable == 0})
    return True


def _bounded(path, doc, limit=None):
    """하위 도구 출력은 상한까지만 읽는다. 한 바이트 더 읽어 잘렸으면 partial 사유를 남긴다."""
    limit = base.TEXT_LIMIT * 4 if limit is None else limit
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        doc.reason = "tool_output_limit"
        doc.stats["tool_output_truncated"] += 1  # 뒤의 OCR 누락 사유가 덮어써도 최종 사유에 남긴다
        data = data[:data.rfind(b"\n", 0, limit) + 1]  # 잘린 마지막 줄("금액 150…")은 버리고 다 읽은 줄까지만
    return data.decode("utf-8", "replace")


def image_size(data):
    return _frame(data)[1:]


def _frame(data):
    """(JPEG SOF 표지 또는 None, 너비, 높이). PNG·JPEG가 아니면 Stop."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return None, int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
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
            return marker, int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    raise Stop("image_malformed")
